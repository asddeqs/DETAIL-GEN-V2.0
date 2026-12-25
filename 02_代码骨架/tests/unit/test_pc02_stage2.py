"""Isolated end-to-end file decisions. No online data or real approval sources."""
from copy import deepcopy
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ecommerce_visual.product_constraints import evaluator as pc, structure
from ecommerce_visual.product_facts import core, task_facts
from test_pc02_structure import KEY, PIN, CANDIDATE, knee
from test_product_repository import ProductFixture
from test_sku_authority_source import SKUAuthorityTests

MAIN = 'MAIN'
TRIPLE = 'STRUCTURE_MATERIAL_COLOR'
NA = dict(status='NOT_APPLICABLE', basis='fixture only')
MEASURE = dict(size_or_spec='M', definition='width', value=12, unit='cm',
               method='flat', load='REST')


def fixture():
    blend = dict(category='fabric', assembly=dict(relation='BLEND', members=['A', 'B']),
                 shares=dict(basis='LAYER_MASS', unit='%', percent=dict(A=60, B=40)))
    trim = dict(category='polymer', assembly=dict(relation='SINGLE', members=['C']))
    return dict(id='P', version='R1', structure=knee(), color='black',
                materials={'knit': {'outer': blend}, 'edge': {'inner': trim}},
                component_colors={'knit': {'inner': 'grey', 'outer': 'black'},
                                  'edge': {'seam': 'white'}},
                measurements={'S1': deepcopy(MEASURE)})


class StageTests(unittest.TestCase):
    def setUp(self):
        self.assertEqual(core.PINS[KEY], PIN)
        dest = os.environ.get('STAGE2_EVIDENCE')
        if dest:
            self.root = Path(dest) / self._testMethodName
            self.root.mkdir()
        else:
            temp = tempfile.TemporaryDirectory()
            self.addCleanup(temp.cleanup)
            self.root = Path(temp.name)
        scope = patch.dict(core.PINS, {KEY: CANDIDATE})
        scope.start()
        self.addCleanup(scope.stop)
        self.serial = 0

    def create(self, *, sku=None, count=1, master=None):
        self.f = f = ProductFixture()
        f.root = self.root
        f.binding = dict(device_id='P2_SYNTHETIC', roots={'PRODUCT_ROOT': str(f.root)}, scope=pc.MODE)
        self.master = master if master is not None else fixture()
        f.build([dict(id='P', payload=self.master)])
        self.ref = f.master_refs['master_0.json']
        options = {}
        if sku:
            label = 'SINGLE' if count == 1 else 'PAIR'
            rows = [dict(product_id='P', sku_id=k, pieces=count, label=label) for k in ('S1','S2')]
            authority = SKUAuthorityTests.sku_source(f, records=rows)
            binding = SKUAuthorityTests.applicability(f, f.sku_ref, self.ref)
            options.update(sku_source=authority, sku_master_binding_ref=binding)
        self.repo = f.repo(**options)
        self.reader = core.ProductFactReader.open(repository=self.repo, device_binding=f.binding)
        self.select(sku)

    def select(self, sku):
        self.sku = sku
        self.view = self.reader.read('P', fields=(core.FactField('product_id', '/id'),),
                                     expected_snapshot_id=self.repo.snapshot_id, sku_id=sku)
        packet = self.view.source.to_dict()
        self.ctx, self.item = packet['context'], packet['sku']

    def prepare(self, task, *, ratio=False, omit=(), version=pc.PROFILE):
        self.serial += 1
        prefix = str(self.serial)
        plan = dict(version=version, mode=pc.MODE, task_type=task, context=self.ctx,
                    source_digest=self.view.source.digest)
        claim = {}
        required = pc.TASKS[task]
        if 'structure' in required:
            tree = self.master['structure']
            doc = dict(version=structure.PROFILE, mode=pc.MODE, context=self.ctx,
                       source_digest=plan['source_digest'], structure=tree,
                       criticality={k:k != 'edge' for k in tree['components']})
            plan['structure_ref'] = asdict(self.f.ref(prefix+'-structure.json',doc,structure.PROFILE))
            claim['structure'] = deepcopy(tree)
        if 'materials' in required:
            layers = deepcopy(self.master['materials'])
            if not ratio:
                layers['knit']['outer'].pop('shares',None)
            plan['materials'] = layers
            claim['materials'] = deepcopy(layers)
        if 'colors' in required:
            colors = dict(base=self.master['color'], zones=deepcopy(self.master['component_colors']))
            if self.sku:
                colors['sku'] = self.item['color']
            plan['colors'] = colors
            claim['colors'] = deepcopy(colors)
        if 'specification' in required and self.item:
            package = self.item['packaging']
            attrs = dict(sku_id=self.sku, pieces_per_sales_unit=package['pieces_per_sales_unit'],
                         sales_spec=package['sales_unit_label'],size_or_spec=self.item['size_or_spec'])
            proofs = {}
            for k, v in dict(product_id='P', **attrs).items():
                if k not in omit:
                    proofs[k] = dict(attribute=k,value=v,applicable=True,method='DOCUMENT_REVIEW',
                                     source_ref=self.item['source'] if k!='product_id' else asdict(self.ref))
            doc = dict(version=task_facts.REVIEW, mode=pc.MODE, task=task, sku_id=self.sku,
                       product_id='P', task_scope=None, source_digest=plan['source_digest'],
                       attributes=proofs)
            plan['sku_review_ref'] = asdict(self.f.ref(prefix+'-gate.json',doc,task_facts.REVIEW))
            if task == 'SIZE_COMPARISON':
                plan['measurement'] = deepcopy(MEASURE)
                claim['specification'] = dict(size_or_spec='M',measurement=deepcopy(MEASURE))
            else:
                claim['specification'] = dict(pieces_per_sales_unit=attrs['pieces_per_sales_unit'],
                                               sales_spec=attrs['sales_spec'])
        return plan, claim

    def decide(self, name, plan, claim, reason=None, *, variations=None, task=None,
               product='P', tamper=False, unpinned=False):
        ref = self.f.ref(name+'-plan.json',plan,pc.PROFILE)
        if tamper:
            ref = replace(ref,sha256='0'*64)
        engine = pc.ProductConstraintEvaluator(frozenset() if unpinned else frozenset([ref]))
        args = dict(product_id=product, sku_id=self.sku, master_ref=self.ref, task_scope=None,
                    task_type=task or plan['task_type'], review_ref=ref,
                    proposal=claim, variations=variations)
        result = engine.evaluate(self.view,**args)
        expected = 'BLOCKED' if reason else 'CONSTRAINT_REQUIREMENTS_MET'
        record = dict(case=name, expected=expected, reason=reason, pinned=not unpinned,
                      request=dict(args, master_ref=asdict(self.ref),review_ref=asdict(ref)),
                      result=result)
        with (self.root/(name+'.decision.json')).open('x',encoding='utf8') as fh:
            json.dump(record,fh,ensure_ascii=True,indent=2)
        self.assertEqual(result['decision'],expected,result.get('error') or result['block_reasons'])
        if reason:
            self.assertIn(reason,result['block_reasons'])
        else:
            self.assertEqual(result['block_reasons'],[])
            self.assertEqual(result['fact_status'],'VERIFIED')
        for row in [result,*result['locks']]:
            self.assertFalse(row['generation_authorized'] or row['production_ready'])
            self.assertEqual(row['numeric_thresholds'],'DISABLED')
            self.assertEqual(row['evidence_sha256'],row['evidence_reference']['sha256'])
        return {r['lock_id']:r for r in result['locks']}

    def test_main_and_compounds(self):
        self.create()
        for task in [MAIN,'MATERIAL_FEATURE','COLOR_DISPLAY','STRUCTURE_MATERIAL',
                     'MATERIAL_COLOR',TRIPLE]:
            with self.subTest(task=task):
                plan, claim = self.prepare(task)
                locks = self.decide(task,plan,claim)
                self.assertNotIn('LOCK-05',locks)
                if task in (MAIN,'MATERIAL_COLOR',TRIPLE):
                    self.assertEqual(set(locks),{'LOCK-01','LOCK-02','LOCK-03','LOCK-04'})
        plan, claim = self.prepare(TRIPLE)
        self.decide('visual',plan,claim,variations={'knit':['NORMAL_PERSPECTIVE','NORMAL_DEFORMATION'],
                                                  'edge':['MINOR_EDGE','MINOR_TEXTURE','PHOTOGRAPHIC_ONLY']})
        for k in claim:
            with self.subTest(omitted=k):
                self.decide('missing-'+k,plan,{n:v for n,v in claim.items() if n!=k},
                            'TASK_PROJECTION_MISMATCH')
        claim['structure']['components']['knit']['component_status']='ABSENT'
        claim['materials']['edge']['inner']['category']='substitute'
        claim['colors']['base']='white'
        locks=self.decide('multiple',plan,claim,'LOCK-02:COMPONENT_ABSENT',
                          variations={'edge':['MINOR_TEXTURE']})
        for k in ('LOCK-02','LOCK-03','LOCK-04'):
            self.assertEqual(locks[k]['decision'],'BLOCKED')

    def test_materials(self):
        self.create(sku='S1')
        plan, claim = self.prepare('MATERIAL_FEATURE',ratio=True)
        row=self.decide('blend',plan,claim)['LOCK-03']
        self.assertEqual(next(f for f in row['facts'] if f['attribute']=='/materials/knit/outer/shares')
                         ['raw']['percent']['A'],60)
        for key,value in [('category','leather'),('assembly',dict(relation='SINGLE',members=['A'])),
                          ('shares',dict(basis='LAYER_MASS',unit='%',percent={'A':30,'B':70}))]:
            with self.subTest(attribute=key):
                alt=deepcopy(claim)
                alt['materials']['knit']['outer'][key]=value
                self.decide('wrong-'+key,plan,alt,'LOCK-03:/materials/knit/outer/'+key+':CLAIM_CONFLICT')
        del plan['materials']['knit']['outer']['shares']
        self.decide('no-percent-proof',plan,claim,'LOCK-03:/materials/knit/outer/shares:UNVERIFIED')
        claim['materials']['knit']['outer'].pop('shares')
        self.decide('category-only',plan,claim)
        plan['materials']['alien']=plan['materials'].pop('edge')
        self.decide('alien',plan,claim,'LOCK-03:COMPONENT_BINDING_INVALID:alien')

    def test_material_six_states(self):
        master=fixture()
        del master['materials']['knit']['outer']['shares']
        self.create(master=master)
        plan,claim=self.prepare('MATERIAL_FEATURE')
        claim['materials']['knit']['outer']['shares']=fixture()['materials']['knit']['outer']['shares']
        self.decide('absent-share',plan,claim,'LOCK-03:/materials/knit/outer/shares:NOT_PROVIDED')
        for tag,value,status in [('unknown','UNKNOWN','UNVERIFIED'),('opposite','leather','CONFLICT'),
                                 ('malformed',False,'UNVERIFIED')]:
            with self.subTest(case=tag):
                plan,claim=self.prepare('MATERIAL_FEATURE')
                plan['materials']['knit']['outer']['category']=value
                locks=self.decide(tag,plan,claim,'LOCK-03:/materials/knit/outer/category:'+status)
                self.assertEqual(locks['LOCK-03']['fact_status'],status)

    def test_color_zones(self):
        self.create(sku='S1')
        plan,claim=self.prepare('COLOR_DISPLAY')
        self.decide('colors',plan,claim)
        for tag,path in [('base',['base']),('sku',['sku']),('inner',['zones','knit','inner']),
                         ('outer',['zones','knit','outer']),('local',['zones','edge','seam'])]:
            with self.subTest(zone=tag):
                alt=deepcopy(claim)
                part=alt['colors']
                for key in path[:-1]:
                    part=part[key]
                part[path[-1]]='red'
                result=self.decide(tag,plan,alt,'LOCK-04:'+(
                    {'base':'/color','sku':self.item['field_sources']['color']['pointer']}.get(tag)
                    or '/component_colors/'+'/'.join(path[1:]))+':CLAIM_CONFLICT')
                self.assertEqual(result['LOCK-04']['fact_status'],'VERIFIED')
        plan['colors']['sku']='skin'
        self.decide('sku-conflict',plan,claim,'LOCK-04:/records/0/color:CONFLICT')
        self.select('S2')
        self.decide('replay',plan,claim,'REVIEW_BINDING_MISMATCH')
        self.decide('second',*self.prepare('COLOR_DISPLAY'))

    def test_unknown_and_na(self):
        master=fixture()
        master['component_colors']['knit']['inner']=NA
        master['component_colors']['edge']['seam']='UNKNOWN'
        self.create(master=master)
        row=self.decide('na',*self.prepare('COLOR_DISPLAY'),
                        'LOCK-04:/component_colors/knit/inner:NOT_APPLICABLE')['LOCK-04']
        self.assertEqual([f['fact_status'] for f in row['facts'] if f['attribute'].endswith('/seam')],
                         ['UNVERIFIED'])
        self.assertEqual(row['fact_status'],'UNVERIFIED')
        plan,claim=self.prepare('SKU_SINGLE')
        claim['specification']={}
        self.decide('no-sku',plan,claim,'BOUND_SKU_REQUIRED')

    def test_measurement(self):
        self.create(sku='S1')
        plan,claim=self.prepare('SIZE_COMPARISON')
        self.decide('size',plan,claim)
        plan['measurement']['load']='STRETCHED'
        self.decide('load',plan,claim,'LOCK-05:/measurements/S1:CONFLICT')
        del plan['measurement']
        self.decide('no-measurement',plan,claim,'LOCK-05:/measurements/S1:UNVERIFIED')
        self.decide('size-proof',*self.prepare('SIZE_COMPARISON',omit=('size_or_spec',)),
                    'LOCK-05:size_or_spec:UNVERIFIED')

    def test_single(self):
        self.create(sku='S1')
        self.decide('single',*self.prepare('SKU_SINGLE'))
        row=self.decide('no-spec',*self.prepare('SKU_SINGLE',omit=('sales_spec',)),
                        'LOCK-05:sales_spec:UNVERIFIED')['LOCK-05']
        self.assertEqual(row['gate']['decision'],'FACT_REQUIREMENTS_MET')
        self.decide('pair-instead',*self.prepare('SKU_PAIR'),
                    'LOCK-05:pieces_per_sales_unit:TASK_QUANTITY_MISMATCH')

    def test_pair(self):
        self.create(sku='S1',count=2)
        self.decide('pair',*self.prepare('SKU_PAIR'))
        self.decide('no-label-proof',*self.prepare('SKU_PAIR',omit=('sales_spec',)),
                    'LOCK-05:sales_spec:UNVERIFIED')
        self.decide('single-instead',*self.prepare('SKU_SINGLE'),
                    'LOCK-05:pieces_per_sales_unit:TASK_QUANTITY_MISMATCH')

    def test_binding(self):
        self.create()
        plan,claim=self.prepare('COLOR_DISPLAY')
        self.decide('different-task',plan,claim,'REVIEW_BINDING_MISMATCH',task=MAIN)
        self.decide('id',plan,claim,'PRODUCT_IDENTITY_CONFLICT',product='Q')
        self.decide('unpinned',plan,claim,'REVIEW_NOT_PINNED',unpinned=True)
        self.decide('sha',plan,claim,'SOURCE_SHA_MISMATCH',tamper=True)
        plan['version']='synthetic-constraint-review/2'
        self.decide('version',plan,claim,'REVIEW_BINDING_MISMATCH')
        del plan['version']
        self.decide('no-version',plan,claim,'REVIEW_BINDING_MISMATCH')
