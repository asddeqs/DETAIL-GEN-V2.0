"""Approved P2 plan groups 01-15 and 24-30; synthetic local files only."""
import base64
from copy import deepcopy
import csv
from dataclasses import asdict, replace
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceRef, COLUMNS, DESCRIPTOR_VERSION
from ecommerce_visual.repositories.product.repository import ProductRepository, RESULT_VERSION, SELECTION_VERSION
from ecommerce_visual.repositories.product.sku_source import ProductReadError, digest, canonical, TEST_SCOPE


class ProductFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.binding = dict(device_id='P2_SYNTHETIC', roots={'PRODUCT_ROOT':str(self.root)}, scope=TEST_SCOPE)
        self.task = dict(task_id='TASK1',run_id='RUN1')

    def ref(self, name, value, version='R1'):
        raw = value if type(value) is bytes else canonical(value)
        path = self.root/name; path.write_bytes(raw)
        ref = SourceRef('PRODUCT_ROOT',name,hashlib.sha256(raw).hexdigest(),version)
        capture = os.environ.get('P2_FIXTURE_EVIDENCE')
        if capture:
            dest=Path(capture)/self.id().split('.')[-1]/ref.sha256
            dest.mkdir(parents=True,exist_ok=True);(dest/name).write_bytes(raw)
        return ref

    def build(self, specs=None):
        specs = specs if specs is not None else [dict(id='P')]
        rows=[]; masters=[];self.master_refs={}
        for i,spec in enumerate(specs):
            pid=spec['id']; name=spec.get('file',f'master_{i}.json')
            ref=self.ref(name,spec.get('payload',dict(id=pid,version='R1',color=spec.get('color','black'))))
            self.master_refs[name]=ref
            rows.append([name,spec.get('index_id',pid),spec.get('name','TEST_ONLY'),spec.get('status','CANDIDATE'),ref.sha256,'SYNTHETIC_ONLY',f'derived/{name}'])
            masters.append(dict(index_relative_path=name,source=asdict(ref)))
        out=io.StringIO(newline='');w=csv.writer(out);w.writerow(COLUMNS);w.writerows(rows)
        self.index_ref=self.ref('index.csv',out.getvalue().encode())
        self.descriptor_ref=self.ref('descriptor.json',dict(version=DESCRIPTOR_VERSION,index_profile='product-index-csv/1.0.0',
            master_profile='product-master-id/1.0.0',index=asdict(self.index_ref),masters=masters),DESCRIPTOR_VERSION)
        return self.descriptor_ref

    def repo(self, **kwargs):
        if not hasattr(self,'descriptor_ref'):self.build()
        return ProductRepository.open(descriptor_ref=self.descriptor_ref,device_binding=self.binding,**kwargs)

    def selection(self, rules):
        rows=[]
        for i,rule in enumerate(rules):
            core=dict(product_id=rule['product_id'],task_scope=rule.get('task_scope'),master_ref=asdict(rule['master_ref']))
            auth=self.ref(f'selection_auth_{i}.json',dict(version='R1',record_type='MASTER_SELECTION',scope=TEST_SCOPE,selection_sha256=digest(core)))
            rows.append(dict(**core,authority_ref=asdict(auth)))
        return self.ref('selection.json',dict(version=SELECTION_VERSION,descriptor_sha256=self.descriptor_ref.sha256,
            index_sha256=self.index_ref.sha256,selections=rows),SELECTION_VERSION)

    def get(self, repo, pid='P', **kw):
        return repo.get(pid,expected_snapshot_id=repo.snapshot_id,**kw)

    def listing(self, repo, **kw):
        return repo.list(expected_snapshot_id=repo.snapshot_id,**kw)

    def error(self, code, operation):
        with self.assertRaises(ProductReadError) as caught:operation()
        self.assertEqual(caught.exception.code,code)
        return caught.exception


class ProductRepositoryTests(ProductFixture):
    def test_P2_01_normal(self):
        repo=self.repo();result=self.get(repo)
        self.assertEqual(result['status'],'OK');self.assertEqual(result['product']['product_id'],'P')
        self.assertEqual(result['product']['authorization'],'NOT_EVALUATED')
        self.assertEqual(result['product']['source_fields'],['id']);self.assertNotIn('production_ready',result)

    def test_P2_02_missing_vs_read_error(self):
        repo=self.repo();self.assertEqual(self.get(repo,'ABSENT')['status'],'NOT_FOUND')
        (self.root/'master_0.json').unlink()
        error=self.error('SOURCE_UNAVAILABLE',lambda:self.get(repo))
        self.assertIsNotNone(error.__cause__);self.assertEqual(error.upstream['code'],'SOURCE_UNAVAILABLE')

    def test_P2_03_query_types_exactness(self):
        repo=self.repo()
        for value in ['', ' ',None,True,[],123]:
            with self.subTest(value=repr(value)):self.error('QUERY_INVALID',lambda:self.get(repo,value))
        for value in ['p',' P','P ']:
            with self.subTest(exact=value):self.assertEqual(self.get(repo,value)['status'],'NOT_FOUND')
        self.error('SNAPSHOT_MISMATCH',lambda:repo.get('P',expected_snapshot_id='other'))
        self.error('QUERY_INVALID',lambda:self.get(repo,'ABSENT',master_ref='untrusted string'))

    def test_P2_04_unresolved_rows(self):
        self.build([dict(id='P'),dict(id='',index_id=''),dict(id='W',index_id=' ')])
        repo=self.repo();page=self.listing(repo)
        self.assertEqual(page['total'],1);self.assertEqual(page['unresolved_row_count'],2)
        self.assertEqual(len(repo.diagnostics['unresolved_rows']),2)

    def test_P2_05_multiple_masters(self):
        self.build([dict(id='P',file='old.json',color='black'),dict(id='P',file='latest.json',color='pink')])
        repo=self.repo();item=self.listing(repo)['items'][0]
        self.assertEqual(item['master_count'],2);self.assertEqual(len(item['candidates']),2)
        self.error('AMBIGUOUS_PRODUCT_MASTER',lambda:self.get(repo))
        self.build([dict(id='P',file='sameA.json'),dict(id='P',file='sameB.json')])
        self.assertEqual(self.master_refs['sameA.json'].sha256,self.master_refs['sameB.json'].sha256)
        repo=self.repo();self.error('AMBIGUOUS_PRODUCT_MASTER',lambda:self.get(repo))

    def test_P2_06_scoped_selection(self):
        self.build([dict(id='P',file='black.json'),dict(id='P',file='pink.json',color='pink')])
        selected=self.master_refs['pink.json'];sel=self.selection([dict(product_id='P',task_scope=self.task,master_ref=selected)])
        repo=self.repo(selection_ref=sel);p=self.get(repo,task_scope=self.task,master_ref=selected)['product']
        self.assertEqual(p['master_ref'],asdict(selected));self.assertEqual(p['source_payload']['color'],'pink')
        self.assertEqual(p['identity_scope'],'SCOPED_SYNTHETIC_SELECTION')

    def test_P2_07_selection_refusals(self):
        self.build([dict(id='P',file='a.json'),dict(id='P',file='b.json')]);selected=self.master_refs['a.json']
        self.error('MASTER_SELECTION_UNVERIFIED',lambda:self.get(self.repo(),master_ref=selected))
        sel=self.selection([dict(product_id='P',task_scope=self.task,master_ref=selected)]);repo=self.repo(selection_ref=sel)
        self.error('MASTER_SCOPE_REQUIRED',lambda:self.get(repo))
        self.error('MASTER_SELECTION_UNVERIFIED',lambda:self.get(repo,task_scope=dict(task_id='TASK2',run_id='RUN1')))
        self.error('MASTER_SELECTION_UNVERIFIED',lambda:self.get(repo,task_scope=self.task,master_ref=self.master_refs['b.json']))
        (self.root/'selection_auth_0.json').write_bytes(b'{}')
        self.error('SOURCE_SHA_MISMATCH',lambda:self.get(repo,task_scope=self.task))
        sel=self.selection([dict(product_id='P',task_scope=self.task,master_ref=selected)]*2)
        self.error('SELECTION_CONFLICT',lambda:self.repo(selection_ref=sel))

    def test_P2_08_master_contract_failures(self):
        examples=[(dict(id='P'),'SOURCE_VERSION_MISMATCH'),(dict(id='P',product_id='OTHER',version='R1'),'PRODUCT_ID_CONFLICT'),(dict(id='P',version='R2'),'SOURCE_VERSION_MISMATCH')]
        for payload,code in examples:
            with self.subTest(code=code,payload=payload):
                self.build([dict(id='P',payload=payload)]);self.error(code,lambda:self.get(self.repo()))
        self.build();repo=self.repo();(self.root/'master_0.json').write_bytes(b'{"id":"P","version":"R1"}')
        self.error('SOURCE_SHA_MISMATCH',lambda:self.get(repo))

    def test_P2_09_descriptor_chain(self):
        self.build();dref=self.descriptor_ref
        reader=ProductSourceReader(roots=self.binding['roots']);d=reader.load_descriptor(dref)
        other=self.ref('other.csv',(self.root/'index.csv').read_bytes())
        original=ProductSourceReader.load_descriptor
        calls=[]
        def forged(instance,ref):
            value=original(instance,ref);calls.append(True)
            return replace(value,index=other) if len(calls)==1 else value
        with patch.object(ProductSourceReader,'load_descriptor',new=forged):
            self.error('DESCRIPTOR_INVALID',lambda:self.repo())

    def test_P2_10_live_source_drift(self):
        for name in ['descriptor.json','index.csv','master_0.json']:
            with self.subTest(source=name):
                self.build();repo=self.repo();(self.root/name).write_bytes(b'changed')
                self.error('SOURCE_SHA_MISMATCH',lambda:self.get(repo))

    def test_P2_11_defensive_copies(self):
        repo=self.repo();old=repo.snapshot_id;self.binding['roots']['PRODUCT_ROOT']='Z:/not_a_real_root'
        result=self.get(repo);result['product']['source_payload']['id']='OTHER';result['product']['index_values'][1]='OTHER'
        page=self.listing(repo);page['items'][0]['candidates'].clear()
        self.assertEqual(self.get(repo)['product']['product_id'],'P');self.assertEqual(repo.snapshot_id,old)
        self.assertEqual(len(self.listing(repo)['items'][0]['candidates']),1)
        with self.assertRaises(AttributeError):repo.snapshot_id='changed'

    def test_P2_12_pagination(self):
        self.build([dict(id='C'),dict(id='A'),dict(id='B'),dict(id='B',file='B2.json'),dict(id='')]);repo=self.repo()
        for limit in [1,2,20,100]:
            with self.subTest(limit=limit):
                page=self.listing(repo,limit=limit);items=page['items'];seen=set()
                while page['next_cursor']:
                    self.assertNotIn(page['next_cursor'],seen);seen.add(page['next_cursor'])
                    page=self.listing(repo,limit=limit,cursor=page['next_cursor']);items+=page['items']
                self.assertEqual([i['product_id'] for i in items],['A','B','C']);self.assertEqual(page['total'],3)
                self.assertEqual(items[1]['master_count'],2)
        self.build([]);self.assertEqual(self.listing(self.repo())['total'],0)

    def test_P2_13_status_filter_preserves_conflict(self):
        self.build([dict(id='P',status='OLD'),dict(id='P',status='CURRENT',file='current.json'),dict(id='Q',status='OLD')]);repo=self.repo()
        page=self.listing(repo,status_filter='CURRENT');self.assertEqual(page['total'],1);self.assertEqual(page['items'][0]['master_count'],2)
        self.error('AMBIGUOUS_PRODUCT_MASTER',lambda:self.get(repo))
        self.assertEqual(self.listing(repo,status_filter='absent')['items'],[])

    def test_P2_14_cursor_validation(self):
        self.build([dict(id='P'),dict(id='Q')]);repo=self.repo();cursor=self.listing(repo,limit=1)['next_cursor']
        for kw in [dict(limit=2,cursor=cursor),dict(limit=1,cursor=cursor,status_filter='CANDIDATE'),dict(cursor='!bad')]:
            with self.subTest(query=kw):self.error('CURSOR_INVALID',lambda:self.listing(repo,**kw))
        value=json.loads(base64.urlsafe_b64decode(cursor))
        for key,new in [('snapshot_id','other'),('contract','asset-view'),('offset',-1),('offset',True)]:
            with self.subTest(field=key,value=new):
                bad={**value,key:new};token=base64.urlsafe_b64encode(canonical(bad)).decode()
                self.error('CURSOR_INVALID',lambda:self.listing(repo,limit=1,cursor=token))
        for limit in [0,101,True,None,'1']:
            with self.subTest(limit=limit):self.error('QUERY_INVALID',lambda:self.listing(repo,limit=limit))
        value['offset']=100;page=self.listing(repo,limit=1,cursor=base64.urlsafe_b64encode(canonical(value)).decode())
        self.assertEqual(page['items'],[]);self.assertEqual(page['total'],2)

    def test_P2_15_static_snapshot_reopen(self):
        self.build([dict(id='P'),dict(id='Q')]);old=self.repo();cursor=self.listing(old,limit=1)['next_cursor']
        self.build([dict(id='A')]);new=self.repo()
        self.assertNotEqual(old.snapshot_id,new.snapshot_id);self.assertEqual(self.listing(old)['total'],2)
        self.error('CURSOR_INVALID',lambda:self.listing(new,limit=1,cursor=cursor))
        self.error('SOURCE_SHA_MISMATCH',lambda:self.get(old));self.assertEqual(self.get(new,'A')['status'],'OK')

    def test_P2_24_same_product_different_color_scope(self):
        self.build([dict(id='TMT',file='black.json',color='black'),dict(id='TMT',file='skin.json',color='skin')])
        black=self.task;skin={**self.task,'task_id':'SKIN_TASK'}
        selection=self.selection([dict(product_id='TMT',task_scope=black,master_ref=self.master_refs['black.json']),dict(product_id='TMT',task_scope=skin,master_ref=self.master_refs['skin.json'])]);repo=self.repo(selection_ref=selection)
        self.assertEqual(self.get(repo,'TMT',task_scope=black)['product']['source_payload']['color'],'black')
        self.assertEqual(self.get(repo,'TMT',task_scope=skin)['product']['source_payload']['color'],'skin')
        self.error('MASTER_SCOPE_REQUIRED',lambda:self.get(repo,'TMT'))

    def test_P2_25_origin_and_shared_sha(self):
        self.build([dict(id='P',file='packageA.json'),dict(id='P',file='packageB.json')]);repo=self.repo()
        refs=self.listing(repo)['items'][0]['candidates'];self.assertEqual(len(refs),2)
        self.assertNotEqual(refs[0]['master_ref']['relative_path'],refs[1]['master_ref']['relative_path'])
        self.assertEqual(refs[0]['master_ref']['sha256'],refs[1]['master_ref']['sha256'])
        self.error('AMBIGUOUS_PRODUCT_MASTER',lambda:self.get(repo))

    def test_P2_26_error_chains(self):
        self.build();repo=self.repo()
        from ecommerce_visual.repositories.product.reader import SourceReadError
        with patch.object(ProductSourceReader,'read_master',side_effect=SourceReadError('SYNTHETIC_ERROR','p','blocked')):
            error=self.error('SYNTHETIC_ERROR',lambda:self.get(repo));self.assertIsInstance(error.__cause__,SourceReadError)
        with patch.object(ProductSourceReader,'load_descriptor',side_effect=PermissionError('synthetic')):
            error=self.error('SOURCE_READ_FAILED',lambda:self.repo());self.assertIsInstance(error.__cause__,PermissionError)

    def test_P2_27_no_side_effect_or_production_imports(self):
        self.build();before={p.name:p.read_bytes() for p in self.root.iterdir()};modules=set(sys.modules)
        repo=self.repo();self.get(repo);self.listing(repo)
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.root.iterdir()})
        added=set(sys.modules)-modules
        self.assertFalse(any('approval_store' in n or '.production.' in n or '.adapters.legacy.detail' in n or '.repositories.asset' in n for n in added))
        self.assertFalse(any(hasattr(repo,n) for n in ['import_data','upsert','create','delete','update','refresh']))

    def test_P2_28_legacy_anta_structural_negative(self):
        # Synthetic structural analogue, never load or rewrite actual historical data.
        self.build([dict(id='ANTA_WARM_KNEE',payload=dict(id='ANTA_WARM_KNEE',authority='synthetic'))]);repo=self.repo()
        self.error('SOURCE_VERSION_MISMATCH',lambda:self.get(repo,'ANTA_WARM_KNEE'))
        self.assertNotIn('version',json.loads((self.root/'master_0.json').read_bytes()))

    def test_P2_29_path_limits(self):
        self.build();bad=replace(self.descriptor_ref,relative_path='../escape.json')
        self.error('SOURCE_PATH_INVALID',lambda:ProductRepository.open(descriptor_ref=bad,device_binding=self.binding))
        for binding in [{},dict(self.binding,scope='PRODUCTION')]:
            with self.subTest(binding=binding):self.error('DEVICE_BINDING_INVALID',lambda:ProductRepository.open(descriptor_ref=self.descriptor_ref,device_binding=binding))
        self.assertEqual(self.get(self.repo())['status'],'OK')
        # Historical seven real symlink scenarios remain out of this synthetic test's claim.

    def test_P2_30_integrity_and_statistics(self):
        self.build();before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.iterdir()}
        repo=self.repo();self.get(repo);self.error('SKU_SOURCE_UNCONFIGURED',lambda:repo.resolve_sku('P','S',expected_snapshot_id=repo.snapshot_id))
        self.assertEqual(before,{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.iterdir()})
        with self.assertRaises(TypeError):ProductRepository()
        with patch('pathlib.Path.read_bytes',return_value=b'changed Reader'):
            self.error('P1_BASELINE_MISMATCH',lambda:self.repo())


if __name__=='__main__':unittest.main(verbosity=2)
