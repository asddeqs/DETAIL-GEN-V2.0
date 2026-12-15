"""LOCK-02 scoped file tests. No default assembly change outside a disposable fixture."""
import json
import os
import tempfile
import unittest
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from ecommerce_visual.product_constraints.structure import StructureLock, PROFILE, MODE
from ecommerce_visual.product_facts import core
from ecommerce_visual.repositories.product.reader import SourceRef
from test_product_repository import ProductFixture
from test_sku_authority_source import SKUAuthorityTests

KEY = 'repositories/product/repository.py'
PIN = 'f7498af826f91fcc6ba5d342d3d5482c47b2324b54f39c6e5f447f7e22e069b3'
CANDIDATE = '833acf3477b1b91e7f989308dfa58a45a8b670af00a5254674b212d1839c81e4'
MET = 'STRUCTURE_REQUIREMENTS_MET'


def piece(name, position, link=(), needs=(), count=1):
    return dict(component_id=name, component_name='synthetic '+name,
                component_status='PRESENT', quantity=count, position=position,
                connection=list(link), depends_on=list(needs))


def belt():
    # Invented topology only. No real brand or product facts.
    return dict(product_type='fixture-belt', components={
        'back':piece('back','rear'),
        'supports':piece('supports','rear-center',['back'],['back'],2),
        'left':piece('left','left-side',['back']),
        'right':piece('right','right-side',['back']),
        'K1':piece('K1','front-left',['left'],['back','left']),
        'K2':piece('K2','front-right',['right'],['back','right']),
        'seam':piece('seam','perimeter',['back','lining'],['lining'],2),
        'lining':piece('lining','inside',['back']),
        'outer':piece('outer','outside',['back'])})


def knee():
    return dict(product_type='fixture-sleeve', components={
        'knit':piece('knit','body'),
        'inverted-V':piece('inverted-V','front',['knit'],['knit']),
        'upper-rib':piece('upper-rib','top',['knit']),
        'lower-rib':piece('lower-rib','bottom',['knit']),
        'tab':piece('tab','bottom',['lower-rib'],['lower-rib']),
        'edge':piece('edge','side',['knit'])})


class StructureTests(unittest.TestCase):
    def setUp(self):
        self.assertEqual(core.PINS[KEY], PIN)
        dest=os.environ.get('LOCK02_EVIDENCE')
        if dest:
            self.root=Path(dest)/self._testMethodName
            self.root.mkdir()
        else:
            folder=tempfile.TemporaryDirectory()
            self.addCleanup(folder.cleanup)
            self.root=Path(folder.name)
        self.counter=0
        if self._testMethodName!='test_default_guard':
            scope=patch.dict(core.PINS,{KEY:CANDIDATE})
            scope.start()
            self.addCleanup(scope.stop)

    def create(self, structure, *, skus=False):
        f=self.f=ProductFixture()
        f.root=self.root
        f.binding=dict(device_id='P2_SYNTHETIC',roots={'PRODUCT_ROOT':str(f.root)},scope=MODE)
        master=dict(id='P',version='R1',color='black')
        if structure is not None:
            master['structure']=structure
        f.build([dict(id='P',payload=master)])
        self.master=f.master_refs['master_0.json']
        kwargs={}
        if skus:
            src=SKUAuthorityTests.sku_source(f,records=[
                dict(product_id='P',sku_id=s,label='SINGLE') for s in ('S1','S2')])
            app=SKUAuthorityTests.applicability(f,f.sku_ref,self.master)
            kwargs=dict(sku_source=src,sku_master_binding_ref=app)
        self.repo=f.repo(**kwargs)
        self.reader=core.ProductFactReader.open(repository=self.repo,device_binding=f.binding)
        self.use('S1' if skus else None)

    def use(self, sku):
        self.sku=sku
        self.view=self.reader.read('P',fields=(core.FactField('product_id','/id'),),
                                   expected_snapshot_id=self.repo.snapshot_id,sku_id=sku)
        self.ctx=self.view.source.to_dict()['context']

    def bind(self, proof, *, version=PROFILE, mode=MODE):
        self.counter+=1
        review=dict(mode=mode,context=self.ctx,source_digest=self.view.source.digest,
                    structure=proof,criticality={k:k!='edge' for k in proof['components']})
        if version is not None:
            review['version']=version
        self.ref=self.f.ref('review%d.json'%self.counter,review,PROFILE)
        self.engine=StructureLock(frozenset([self.ref]))

    def decide(self, case, proposal, reason=None, *, flags=None, **overrides):
        params=dict(product_id='P',sku_id=self.sku,master_ref=self.master,task_scope=None,
                    review_ref=self.ref,proposal=proposal,variations=flags)
        params.update(overrides)
        result=self.engine.evaluate(self.view,**params)
        expect='BLOCKED' if reason else MET
        record=dict(case=case,expected=expect,reason=reason,
                    query={k:asdict(v) if isinstance(v,SourceRef) else v for k,v in params.items()},
                    result=result)
        with (self.root/(case+'.json')).open('x',encoding='utf8') as fd:
            json.dump(record,fd,ensure_ascii=True,indent=2)
        self.assertEqual(result['decision'],expect,result['issues'])
        self.assertFalse(result['production_ready'] or result['generation_authorized'])
        self.assertEqual(result['numeric_thresholds'],'DISABLED')
        if reason:
            self.assertIn(reason,[x['reason'] for x in result['issues'] if x['blocking']])
        return result

    def test_default_guard(self):
        with self.assertRaises(core.ProductFactError) as caught:
            self.create(belt())
        self.assertEqual((caught.exception.code,caught.exception.location),
                         ('DEPENDENCY_PIN_MISMATCH',KEY))

    def test_topology(self):
        self.create(belt())
        self.bind(belt())
        good=self.decide('09-P',belt())
        self.assertEqual(len(good['components']),9)
        for row in good['components']:
            self.assertEqual(row['verification_status'],'VERIFIED')
            self.assertEqual(row['evidence_sha256'],self.ref.sha256)
            self.assertEqual(row['source_reference'],asdict(self.master))
        self.assertEqual(self.view.facts[0].to_dict()['evidence_status'],'UNVERIFIED')
        for name,key,field,value,error in [
                ('count','supports','quantity',1,'QUANTITY_CONFLICT'),
                ('wrong-link','K2','connection',['left'],'CONNECTION_CONFLICT'),
                ('part-id','K1','component_id','K2','COMPONENT_ID_CONFLICT'),
                ('name','K2','component_name','other','COMPONENT_NAME_CONFLICT'),
                ('position','supports','position','front','POSITION_CONFLICT'),
                ('dependency','K1','depends_on',['right'],'DEPENDS_ON_CONFLICT'),
                ('bool','K1','quantity',True,'CLAIM_UNVERIFIED')]:
            with self.subTest(name=name):
                claim=belt()
                claim['components'][key][field]=value
                self.decide('09-N-'+name,claim,error)
        claim=belt()
        del claim['components']['K2']
        self.decide('09-N-omitted',claim,'COMPONENT_OMITTED')
        claim=belt()
        del claim['components']['lining']
        self.decide('09-N-target',claim,'MISSING_TARGET')

    def test_evidence_distinctions(self):
        raw=knee()
        nw=raw['components']
        del nw['tab']['position']
        nw['upper-rib']['position']='UNKNOWN'
        nw['knit']['connection']=dict(status='NOT_APPLICABLE',basis='fixture anchor')
        proof=deepcopy(raw)
        proof['components']['lower-rib']['quantity']=2
        self.create(raw)
        self.bind(proof)
        before=self.view.source.original_bytes()
        res=self.decide('10-N-fields',raw,'EVIDENCE_CONFLICT')
        rows={x['entry_id']:x for x in res['components']}
        self.assertEqual(rows['tab']['fields']['position']['status'],'NOT_PROVIDED')
        self.assertEqual(rows['upper-rib']['fields']['position']['status'],'UNVERIFIED')
        self.assertEqual(rows['knit']['fields']['connection']['status'],'NOT_APPLICABLE')
        self.assertEqual(rows['lower-rib']['verification_status'],'CONFLICT')
        self.assertEqual(rows['lower-rib']['fields']['quantity']['evidence_value'],2)
        self.assertEqual(rows['lower-rib']['quantity'],1)
        self.assertEqual(self.view.source.original_bytes(),before)

    def test_missing_structure(self):
        self.create(None)
        self.bind(knee())
        self.assertEqual(self.decide('10-N-source',knee(),'STRUCTURE_SOURCE_MISSING')
                         ['verification_status'],'MISSING')

    def test_unreviewed_field(self):
        self.create(belt())
        proof=belt()
        del proof['components']['supports']['quantity']
        self.bind(proof)
        self.decide('10-N-unreviewed',belt(),'EVIDENCE_UNVERIFIED')
        self.engine=StructureLock()
        self.decide('10-N-unpinned',belt(),'REVIEW_NOT_PINNED')

    def test_identity_and_sku(self):
        self.create(knee(),skus=True)
        self.bind(knee())
        self.decide('05-P-S1',knee())
        self.decide('05-N-product',knee(),'PRODUCT_IDENTITY_CONFLICT',product_id='OTHER')
        self.decide('05-N-sku',knee(),'PRODUCT_IDENTITY_CONFLICT',sku_id='S2')
        self.use('S2')
        self.decide('05-N-replay',knee(),'REVIEW_BINDING_MISMATCH')
        self.bind(knee())
        self.assertEqual(self.decide('05-P-S2',knee())['sku_id'],'S2')

    def test_structure_variations(self):
        self.create(knee())
        self.bind(knee())
        self.decide('10-P',knee())
        claim=knee()
        claim['components']['inverted-V']['component_status']='OCCLUDED'
        out=self.decide('10-N-occluded',claim,'CLAIM_UNVERIFIED')
        self.assertNotIn('COMPONENT_ABSENT',[x['reason'] for x in out['issues']])
        self.decide('11-P',knee())
        self.decide('11-N',dict(knee(),product_type='other'),'TYPE_CONFLICT')
        for case,key,flag in [('30-P-view','knit','NORMAL_PERSPECTIVE'),
                              ('30-P-load','upper-rib','NORMAL_DEFORMATION'),
                              ('31-P','edge','MINOR_EDGE'),
                              ('34-P','edge','MINOR_TEXTURE'),
                              ('35-P','edge','NONCRITICAL_UNMEASURED'),
                              ('12-P-free','knit','PHOTOGRAPHIC_ONLY')]:
            with self.subTest(flag=flag):
                res=self.decide(case,knee(),flags={key:[flag]})
                self.assertEqual(res['issues'][0]['severity'],'L3' if flag=='PHOTOGRAPHIC_ONLY' else 'L2')
        self.decide('12-N',knee(),'CRITICALITY_DOWNGRADE',flags={'knit':['MINOR_EDGE']})
        self.decide('35-N',knee(),'CRITICALITY_DOWNGRADE',flags={'knit':['NONCRITICAL_UNMEASURED']})
        missing=knee()
        missing['components']['knit']['component_status']='ABSENT'
        self.decide('34-N',missing,'COMPONENT_ABSENT',flags={'edge':['MINOR_TEXTURE']})
        shifted=knee()
        shifted['components']['lower-rib']['position']='top'
        self.decide('31-N',shifted,'POSITION_CONFLICT',flags={'edge':['MINOR_EDGE']})
        self.decide('30-N',shifted,'POSITION_CONFLICT',flags={'knit':['NORMAL_DEFORMATION']})

    def test_review_and_source_drift(self):
        self.create(knee())
        self.bind(knee())
        review=self.root/self.ref.relative_path
        raw=review.read_bytes()
        (self.root/'original-review.bin').write_bytes(raw)
        review.write_bytes(raw+b' ')
        self.decide('01-N-review',knee(),'SOURCE_SHA_MISMATCH')
        review.write_bytes(raw)
        self.decide('01-P',knee())
        master=self.root/self.master.relative_path
        raw=master.read_bytes()
        (self.root/'original-master.bin').write_bytes(raw)
        master.write_bytes(raw+b' ')
        try:
            first=self.decide('01-N-master',knee(),'FACT_SNAPSHOT_INVALIDATED')
            self.assertEqual(first['issues'][0]['severity'],'L0')
        finally:
            master.write_bytes(raw)
        self.decide('02-N-old',knee(),'FACT_SNAPSHOT_INVALIDATED')

    def test_dangling_dependency(self):
        raw=belt()
        raw['components']['supports']['depends_on']=['unknown-anchor']
        self.create(raw)
        self.bind(raw)
        self.decide('09-N-dangling',raw,'INVALID_TARGET')

    def test_review_record_version(self):
        self.create(knee())
        for case, version, mode, reason in [
                ('match', PROFILE, MODE, None),
                ('other', 'synthetic-structure-review/2', MODE, 'REVIEW_BINDING_MISMATCH'),
                ('missing', None, MODE, 'REVIEW_BINDING_MISMATCH'),
                ('mode', PROFILE, 'SYNTHETIC_TEST_NONE', 'REVIEW_BINDING_MISMATCH')]:
            with self.subTest(case=case):
                self.bind(knee(), version=version, mode=mode)
                path=self.root/self.ref.relative_path
                original=path.read_bytes()
                result=self.decide('V-'+case,knee(),reason)
                self.assertEqual(result['review_ref'],asdict(self.ref))
                self.assertEqual(path.read_bytes(),original)
                if reason:
                    self.assertEqual(result['issues'][0]['severity'],'L0')
                    self.assertEqual(result['components'],[])
        other=SourceRef(**{**asdict(self.ref),'version':'synthetic-structure-review/2'})
        with self.assertRaises(ValueError):
            StructureLock(frozenset([other]))

    def test_connection_evidence(self):
        raw=knee()
        na=dict(status='NOT_APPLICABLE',basis='fixture anchor')
        raw['components']['knit']['connection']=na
        self.create(raw)
        for case, value, expected in [
                ('same',na,'NOT_APPLICABLE'),
                ('null',None,'UNVERIFIED'),
                ('unknown','UNKNOWN','UNVERIFIED'),
                ('invalid',{'status':'NOT_APPLICABLE'},'UNVERIFIED'),
                ('array',[],'CONFLICT'),
                ('missing-review',None,'UNVERIFIED')]:
            with self.subTest(case=case):
                proof=deepcopy(raw)
                part=proof['components']['knit']
                if case=='missing-review':
                    del part['connection']
                else:
                    part['connection']=value
                self.bind(proof)
                reason=None if expected=='NOT_APPLICABLE' else 'EVIDENCE_'+expected
                result=self.decide('C-'+case,raw,reason)
                row=next(c for c in result['components'] if c['entry_id']=='knit')
                field=row['fields']['connection']
                self.assertEqual(field['status'],expected)
                self.assertEqual(field['raw'],na)
                self.assertEqual(field['evidence_value'],value)
                self.assertEqual(field['reviewed'],case!='missing-review')
                self.assertEqual(row['verification_status'],expected if reason else 'VERIFIED')
                self.assertEqual(row['review_reference'],asdict(self.ref))

    def test_source_and_proof_distinctions(self):
        raw=belt()
        del raw['components']['outer']['position']
        raw['components']['lining']['position']='UNKNOWN'
        proof=belt()
        proof['components']['lining']['position']=dict(status='NOT_APPLICABLE',basis='fixture')
        proof['components']['K2']['connection']=['left']
        self.create(raw)
        self.bind(proof)
        result=self.decide('C-reverse',belt(),'EVIDENCE_CONFLICT')
        rows={r['entry_id']:r for r in result['components']}
        for key, name, expected in [('outer','position','NOT_PROVIDED'),
                                   ('lining','position','UNVERIFIED'),
                                   ('K2','connection','CONFLICT'),
                                   ('K1','connection','VERIFIED')]:
            with self.subTest(key=key):
                field=rows[key]['fields'][name]
                self.assertEqual(field['provided'],key!='outer')
                self.assertEqual(field['status'],expected)
                self.assertEqual(field['raw'],raw['components'][key].get(name))
                self.assertEqual(field['evidence_value'],proof['components'][key][name])
                self.assertEqual([i['reason'] for i in result['issues'] if i['component_id']==key],
                                 [] if expected=='VERIFIED' else ['EVIDENCE_'+expected])
