"""Q02-Q41: actual components unless test_layer explicitly marks fault injection."""
import base64
from copy import deepcopy
from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import patch
from test_query_snapshot import QFixture
from ecommerce_visual.repositories.product.sku_source import canonical
from ecommerce_visual.repositories.asset.registry import JsonAssetRepository
from ecommerce_visual.services.query_snapshot import SyntheticAssetSource, MODE
from ecommerce_visual.services.synthetic_permission_provider import SyntheticPermissionProvider
from ecommerce_visual.services.product_asset_query import ProductAssetQuery


class ProductAssetQueryTests(QFixture):
    def test_Q02_invalid_context(self):
        self.make()
        for key in ['mode','product_id','task_scope','uses','request_ref']:
            with self.subTest(missing=key):
                ctx=deepcopy(self.ctx);ctx.pop(key);self.qerror('CONTEXT_REQUIRED',lambda:self.run_query(ctx))
        ctx=deepcopy(self.ctx);ctx['mode']='REAL';self.qerror('CONTEXT_REQUIRED',lambda:self.run_query(ctx))

    def test_Q03_assembly_not_dataclass_assertion(self):
        self.make();fake=SimpleNamespace(binding=self.assets.binding,query=self.assets.query,get=self.assets.get)
        self.qerror('SOURCE_BINDING_INVALID',lambda:ProductAssetQuery(asset_source=fake,product_repository=self.product,permission_provider=self.provider,device_binding=self.binding))
        source=self.assets.binding();source['raw_sha256']='0'*64
        self.assertNotEqual(source,self.assets.binding())

    def test_Q04_all_core_pages(self):
        for size in [100,1000,1001]:
            with self.subTest(records=size):
                snapshot=self.make(records=[self.asset(f'A{i:04}',permission='DENY') for i in range(size)])
                ev=snapshot.export_evidence();self.assertEqual(ev['candidate_total'],size)
                self.assertEqual(len(ev['D']),size);self.assertEqual(ev['usable_total'],0)
                self.assertEqual('B:1000' in ev['core_calls'],size>=1000)

    def test_Q05_zero_usable_page_does_not_stop(self):
        records=[self.asset(f'A{i:04}',permission='ALLOW_SCOPE' if i==0 else 'DENY') for i in range(2000)]+[self.asset('ZLAST')]
        ev=self.make(records=records).export_evidence()
        self.assertEqual(ev['candidate_total'],2001);self.assertEqual([v['asset_id'] for v in ev['U']],['A0000','ZLAST']);self.assertIn('B:2000',ev['core_calls'])

    def test_Q06_explicit_cross_product_and_null(self):
        self.setup_assets([self.asset('X',product_id='OTHER'),self.asset('N',product_id=None)])
        snap=self.make(task_entries=[self.entry('X'),self.entry('N')]);ev=snap.export_evidence()
        self.assertEqual(ev['candidate_total'],2);self.assertEqual(ev['usable_total'],2)
        self.assertEqual({v['record']['product_id'] for v in ev['D']},{None,'OTHER'})

    def test_Q07_special_candidates_are_not_permissions(self):
        self.setup_assets([self.asset('X',product_id='OTHER')]);entry=self.entry('X')
        snap=self.make(scope_entries=[entry],policy_args=dict(grant_ids=[]));ev=snap.export_evidence()
        self.assertEqual(ev['D'][0]['decision'],'INDETERMINATE');self.assertEqual(ev['D'][0]['candidate_origins'][0]['kind'],'E_scope')
        self.qerror('USABLE_SET_UNAVAILABLE',lambda:self.usable(snap))

    def test_Q08_sku_base_and_product_reference(self):
        self.setup_product(sku=True);ctx=self.context(sku=True)
        self.setup_assets([self.asset('S',sku_id='S1'),self.asset('G')])
        first=self.make(ctx=ctx);self.assertEqual(first.export_evidence()['candidate_total'],1)
        snap=self.make(ctx=ctx,task_entries=[self.entry('G')]);self.assertEqual(snap.export_evidence()['usable_total'],2)

    def test_Q09_id_dedup_keeps_all_origins(self):
        self.setup_assets();entry=self.entry('A')
        ev=self.make(task_entries=[entry,entry],scope_entries=[entry]).export_evidence()
        self.assertEqual(len(ev['C']),1);self.assertEqual(len(ev['D']),1);self.assertEqual(len(ev['C'][0]['origins']),4)

    def test_Q10_same_sha_distinct_identity(self):
        ev=self.make(records=[self.asset('A'),self.asset('B',permission='DENY')]).export_evidence()
        self.assertEqual(ev['D'][0]['record']['sha256'],ev['D'][1]['record']['sha256'])
        self.assertEqual([v['decision'] for v in ev['D']],['ALLOW','DENY']);self.assertEqual(ev['usable_total'],1)

        self.setup_assets([self.asset('A'),self.asset('B',permission='DENY',product_id='OTHER')])
        ev=self.make(task_entries=[self.entry('B')]).export_evidence()
        self.assertEqual([v['decision'] for v in ev['D']],['ALLOW','DENY'])
        self.assertEqual(ev['D'][1]['record']['product_id'],'OTHER')
        self.assertEqual(ev['D'][0]['record']['sha256'],ev['D'][1]['record']['sha256'])

    def test_Q11_snapshot_record_conflicts(self):
        for field in ['asset_snapshot_id','record_digest']:
            with self.subTest(field=field):
                self.setup_assets();ev=self.make(task_entries=[self.entry('A',**{field:'0'*64})]).export_evidence()
                self.assertEqual(ev['candidate_status'],'INCOMPLETE');self.assertIsNone(ev['usable_total'])
                self.assertTrue(any(v['code'] in ['SNAPSHOT_CONFLICT','RECORD_CONFLICT'] for v in ev['findings']))

    def test_Q12_missing_and_unregistered_reference(self):
        self.setup_assets()
        for aid,code in [('MISSING','REFERENCE_ASSET_NOT_FOUND'),(None,'UNSUPPORTED_UNREGISTERED_REFERENCE')]:
            with self.subTest(asset_id=aid):
                ev=self.make(task_entries=[self.entry(aid)]).export_evidence()
                self.assertTrue(any(v['code']==code for v in ev['findings']));self.assertEqual(len(ev['C']),1)
                self.assertIsNone(ev['candidate_total']);self.assertNotIn(aid,[v['asset_id'] for v in ev['C']])

    def test_Q13_incomplete_source_not_empty_success(self):
        self.make();self.task_ref=self.candidate_doc('E_task',self.ctx,[],complete=False)
        snap=self.run_query();ev=snap.export_evidence();self.assertIsNone(ev['candidate_total']);self.assertTrue(ev['findings'])
        self.qerror('USABLE_SET_UNAVAILABLE',lambda:self.usable(snap))

        for case in ['missing','bad_json','wrong_context']:
            with self.subTest(source_failure=case):
                self.make()
                if case=='missing':(self.root/'E_task.json').unlink()
                elif case=='bad_json':
                    from ecommerce_visual.services.product_asset_query import CANDIDATE_VERSION
                    self.task_ref=self.ref('invalid_candidates.json',b'{',CANDIDATE_VERSION)
                else:self.task_ref=self.candidate_doc('E_task',self.ctx,[],context_digest='0'*64)
                snap=self.run_query();self.assertIsNone(snap.export_evidence()['candidate_total'])
                self.qerror('USABLE_SET_UNAVAILABLE',lambda:self.usable(snap))

    def test_Q14_explicit_reference_kept_when_filter_mismatches(self):
        self.setup_assets([self.asset(category='CHARACTER')]);ctx=self.context(filters={'category':'COLOR'})
        ev=self.make(ctx=ctx,task_entries=[self.entry('A')]).export_evidence()
        self.assertEqual(ev['candidate_total'],1);self.assertEqual(ev['D'][0]['decision'],'DENY')

    def test_Q15_deny_cannot_upgrade(self):
        ev=self.make(records=[self.asset(permission='DENY')]).export_evidence()
        self.assertEqual(ev['D'][0]['decision'],'DENY');self.assertEqual(ev['U'],[])
        self.assertEqual(ev['D'][0]['record']['usage_permission'],'DENY')

    def test_Q16_review_cannot_upgrade(self):
        ev=self.make(records=[self.asset(permission='REVIEW_REQUIRED')]).export_evidence()
        self.assertEqual(ev['D'][0]['decision'],'REVIEW_REQUIRED');self.assertEqual(ev['usable_total'],0)

    def test_Q17_positive_label_needs_evidence(self):
        ev=self.make(records=[self.asset(permission='APPROVED')],policy_args={'grant_ids':[]}).export_evidence()
        self.assertEqual(ev['D'][0]['decision'],'INDETERMINATE');self.assertIsNone(ev['usable_total'])

        for permission in ['ALLOW_SCOPE','USER_DESIGNATED_REFERENCE','APPROVED_REFERENCE_USE','USER_APPROVED_M04_T01_USE']:
            with self.subTest(permission=permission):
                ev=self.make(records=[self.asset(permission=permission)],policy_args={'grant_ids':[]}).export_evidence()
                self.assertEqual(ev['D'][0]['decision'],'INDETERMINATE');self.assertIsNone(ev['usable_total'])

    def test_Q18_provider_results_must_be_bound(self):
        ctx=self.context(layer='TEST_FAULT_INJECTION');self.make(ctx=ctx)
        original=SyntheticPermissionProvider.evaluate
        for field,value in [('record_digest','wrong'),('context_digest','wrong'),('use_digest','wrong'),('mode','REAL'),('binding',{}),('contract','wrong'),('decision','APPROVED'),('evidence',None),('reason_codes',[])]:
            with self.subTest(field=field):
                def faulty(instance,*args,field=field,value=value,**kwargs):
                    result=original(instance,*args,**kwargs);result[field]=value;return result
                with patch.object(SyntheticPermissionProvider,'evaluate',new=faulty):
                    ev=self.run_query().export_evidence();self.assertEqual(ev['D'][0]['decision'],'BLOCKED')

    def test_Q19_exact_special_scope_and_request(self):
        self.setup_assets([self.asset('X',product_id=None)])
        good=self.make(scope_entries=[self.entry('X')]);self.assertEqual(good.export_evidence()['usable_total'],1)
        bad=self.context();bad['request_ref']=asdict(self.ref('wrong_request.json',dict(version='R1',mode=MODE,kind='REQUEST',product_id='OTHER',sku_id=None,task_scope=self.task)))
        ev=self.make(ctx=bad,scope_entries=[self.entry('X')]).export_evidence()
        self.assertEqual(ev['D'][0]['decision'],'BLOCKED');self.assertIsNone(ev['usable_total'])

        from ecommerce_visual.repositories.product.sku_source import digest
        self.setup_assets([self.asset('X',product_id=None)]);entry=self.entry('X');ctx=self.context()
        for field in ['product_id','sku_id','request_ref','module','object','task','run','use_object','use_purpose']:
            with self.subTest(policy_scope=field):
                other=deepcopy(ctx)
                if field in ['product_id','sku_id']:other[field]='OTHER'
                elif field=='request_ref':other[field]['sha256']='0'*64
                elif field in ['module','object','task','run']:other['task_scope'][field+'_id']='OTHER'
                elif field=='use_object':other['uses'][0]['object_id']='OTHER'
                else:other['uses'][0]['purpose']='SIM_VISUAL_COMPOSITION'
                ev=self.make(ctx=ctx,scope_entries=[entry],policy_args={'mutate_rule':lambda r:r.update(context_digest=digest(other))}).export_evidence()
                self.assertEqual(ev['D'][0]['decision'],'INDETERMINATE');self.assertIsNone(ev['usable_total'])
        ev=self.make(ctx=ctx,scope_entries=[entry],policy_args={'mutate_rule':lambda r:r['master_ref'].update(sha256='0'*64)}).export_evidence()
        self.assertEqual(ev['D'][0]['decision'],'BLOCKED')

    def test_Q20_multiple_uses_do_not_expand_permission(self):
        style=self.context()['uses'][0];color={**style,'purpose':'SIM_VISUAL_COMPOSITION','kind':'COMPOSITION','object_id':'OBJ2'}
        ctx=self.context(uses=[style,color]);ev=self.make(ctx=ctx,policy_args={'decisions':{('A','SIM_VISUAL_COMPOSITION'):'DENY'}}).export_evidence()
        self.assertEqual(ev['candidate_total'],1);self.assertEqual(ev['D'][0]['decision'],'DENY')
        self.assertEqual([v['decision'] for v in ev['D'][0]['use_decisions']],['ALLOW','DENY'])

    def test_Q21_unknown_restriction_and_protocol(self):
        ev=self.make(records=[self.asset(usage_restrictions=['not a declared synthetic rule'])]).export_evidence()
        self.assertEqual(ev['D'][0]['decision'],'INDETERMINATE')
        ctx=self.context(layer='TEST_FAULT_INJECTION');self.make(records=[self.asset()],ctx=ctx)
        with patch.object(SyntheticPermissionProvider,'evaluate',return_value={'decision':'APPROVED'}):
            ev=self.run_query().export_evidence();self.assertEqual(ev['D'][0]['decision'],'BLOCKED')

    def test_Q22_product_and_sku_prerequisites(self):
        self.setup_product(payload={'id':'P'});ev=self.make().export_evidence()
        self.assertEqual(ev['D'][0]['decision'],'BLOCKED');self.assertIsNone(ev['usable_total'])
        self.setup_product();ctx=self.context(sku=True);ev=self.make(records=[self.asset(sku_id='S1')],ctx=ctx).export_evidence()
        self.assertEqual(ev['D'][0]['decision'],'BLOCKED');self.assertTrue(ev['findings'])

        from ecommerce_visual.repositories.product.repository import ProductRepository
        for case in ['NOT_FOUND','MULTI_MASTER','SKU_BINDING_MISSING']:
            with self.subTest(prerequisite=case):
                if case=='NOT_FOUND':self.build([dict(id='OTHER')]);self.product=ProductRepository.open(descriptor_ref=self.descriptor_ref,device_binding=self.binding);ctx=self.context()
                elif case=='MULTI_MASTER':self.build([dict(id='P'),dict(id='P')]);self.product=ProductRepository.open(descriptor_ref=self.descriptor_ref,device_binding=self.binding);ctx=self.context()
                else:
                    self.build();source=self.sku_source([dict(sku_id='S1',task_scope=self.task)])
                    self.product=ProductRepository.open(descriptor_ref=self.descriptor_ref,device_binding=self.binding,sku_source=source);ctx=self.context(sku=True)
                ev=self.make(records=[self.asset(sku_id='S1' if case=='SKU_BINDING_MISSING' else None)],ctx=ctx).export_evidence()
                self.assertEqual(ev['D'][0]['decision'],'BLOCKED');self.assertIsNone(ev['usable_total'])

    def test_Q23_same_scope_color_conflict(self):
        self.setup_product(sku=True,sku_color='skin');ctx=self.context(sku=True,purpose='SIM_COLOR_REFERENCE')
        ev=self.make(records=[self.asset(sku_id='S1')],ctx=ctx).export_evidence()
        self.assertIsNone(ev['usable_total']);self.assertTrue(any('SKU_MASTER_FACT_CONFLICT' in str(f) for f in ev['findings']))

    def test_Q24_color_compatible_only(self):
        self.setup_product(sku=True);ctx=self.context(sku=True,purpose='SIM_COLOR_REFERENCE')
        ev=self.make(records=[self.asset(sku_id='S1')],ctx=ctx).export_evidence()
        self.assertEqual(ev['usable_total'],1);self.assertEqual(ev['limitations']['unverified_master_facts'],['packaging','size_or_spec'])
        self.assertEqual(ev['product_evidence']['sku']['authorization'],'NOT_EVALUATED')
        self.assertEqual(ev['core_calls']['B:0']['authorization'],'NOT_EVALUATED');self.assertIs(ev['production_ready'],False)

    def test_Q25_unverified_package_and_spec_block(self):
        for purpose in ['SIM_PACKAGE_FACT','SIM_SIZE_FACT']:
            with self.subTest(purpose=purpose):
                ctx=self.context(purpose=purpose);snap=self.make(ctx=ctx);ev=snap.export_evidence()
                self.assertEqual(ev['D'][0]['decision'],'BLOCKED');self.assertIsNone(ev['usable_total'])
                self.qerror('USABLE_SET_UNAVAILABLE',lambda:self.usable(snap))

        for purpose in ['SIM_PACKAGE_FACT','SIM_SIZE_FACT','UNKNOWN_SYNTHETIC_PURPOSE']:
            with self.subTest(empty_candidates_purpose=purpose):
                ctx=self.context(purpose=purpose);snap=self.make(records=[],ctx=ctx);ev=snap.export_evidence()
                self.assertEqual(ev['candidate_total'],0);self.assertEqual(ev['D'],[])
                self.assertEqual(ev['evaluation_status'],'INCOMPLETE');self.assertIsNone(ev['usable_total'])
                self.assertTrue(any(f['code']=='UNVERIFIED_MASTER_FACTS' for f in ev['findings']))
                self.qerror('USABLE_SET_UNAVAILABLE',lambda:self.usable(snap))

    def test_Q26_visual_use_does_not_drop_limits(self):
        self.setup_product(sku=True);ctx=self.context(sku=True)
        ev=self.make(records=[self.asset(sku_id='S1')],ctx=ctx).export_evidence()
        self.assertEqual(ev['usable_total'],1);self.assertEqual(ev['limitations']['unverified_master_facts'],['packaging','size_or_spec'])
        self.assertEqual(ev['product_evidence']['product']['product']['fact_authority'],'NOT_EVALUATED')

    def test_Q27_unknown_and_historical_incompatibility(self):
        self.qerror('SKU_FIELDS_INCOMPLETE',lambda:self.setup_product(sku=True,sku_color=' UNKNOWN\t'))
        self.setup_product(payload={'id':'P','authority':'synthetic analogue, not actual ANTA'})
        ev=self.make().export_evidence();self.assertTrue(any('SOURCE_VERSION_MISMATCH' in str(v) for v in ev['findings']))

        self.setup_product();(self.root/'master_0.json').unlink()
        ev=self.make().export_evidence();self.assertTrue(any('SOURCE_UNAVAILABLE' in str(v) for v in ev['findings']))

    def test_Q28_decisions_and_usable_separate_pages(self):
        snap=self.make(records=[self.asset('A'),self.asset('B',permission='DENY'),self.asset('C',permission='REVIEW_REQUIRED'),self.asset('D')])
        first=self.decisions(snap,limit=2);second=self.decisions(snap,limit=2,cursor=first['next_cursor'])
        self.assertEqual([v['asset_id'] for v in first['items']],['A','B']);self.assertEqual([v['asset_id'] for v in second['items']],['C','D'])
        self.assertEqual(first['total'],4);self.assertEqual([v['asset_id'] for v in self.usable(snap)['items']],['A','D'])
        self.qerror('CURSOR_INVALID',lambda:self.usable(snap,limit=2,cursor=first['next_cursor']))

    def test_Q29_complete_empty_and_denied_sets(self):
        for records in [[],[self.asset('A',permission='DENY'),self.asset('B',permission='REVIEW_REQUIRED')]]:
            with self.subTest(records=len(records)):
                snap=self.make(records=records);ev=snap.export_evidence();self.assertEqual(ev['evaluation_status'],'COMPLETE')
                self.assertEqual(self.usable(snap)['total'],0);self.assertEqual(self.usable(snap)['items'],[])

    def test_Q30_late_error_never_publishes_partial_allow(self):
        records=[self.asset('A0000')]+[self.asset(f'A{i:04}',permission='DENY') for i in range(1,1001)]
        ctx=self.context(layer='TEST_FAULT_INJECTION');self.make(records=records,ctx=ctx)
        original=SyntheticAssetSource.query
        def fail_second(instance,**kw):
            if kw['offset']>=1000:raise OSError('TEST_FAULT_INJECTION second page')
            return original(instance,**kw)
        with patch.object(SyntheticAssetSource,'query',new=fail_second):snap=self.run_query()
        ev=snap.export_evidence();self.assertIsNone(ev['usable_total']);self.assertTrue(ev['D'][0]['provisional'])
        self.assertEqual(ev['D'][0]['decision'],'ALLOW');self.qerror('USABLE_SET_UNAVAILABLE',lambda:self.usable(snap))

    def test_Q31_coverage_is_not_completeness(self):
        snap=self.make(policy_args={'grant_ids':[]});ev=snap.export_evidence()
        self.assertEqual(ev['decision_coverage'],'COMPLETE');self.assertEqual(ev['decision_total'],1)
        self.assertEqual(ev['evaluation_status'],'INCOMPLETE');self.assertIsNone(ev['usable_total'])

    def test_Q32_unknown_totals_for_incomplete_candidates(self):
        self.setup_assets();ev=self.make(task_entries=[self.entry('MISSING')]).export_evidence()
        self.assertIsNone(ev['candidate_total']);self.assertIsNone(ev['decision_total']);self.assertIsNone(ev['usable_total'])
        self.assertEqual(ev['partial_decision_count'],1);self.assertTrue(ev['findings'])

    def test_Q33_cursor_parameters_and_view_binding(self):
        snap=self.make(records=[self.asset('A'),self.asset('B'),self.asset('C')]);page=self.decisions(snap,limit=1);token=page['next_cursor']
        for limit in [0,101,True,'1']:
            with self.subTest(limit=limit):self.qerror('QUERY_INVALID',lambda:self.decisions(snap,limit=limit))
        self.qerror('CURSOR_INVALID',lambda:self.decisions(snap,cursor='!bad'))
        self.qerror('CURSOR_INVALID',lambda:self.decisions(snap,limit=2,cursor=token))
        value=__import__('json').loads(base64.urlsafe_b64decode(token))
        for off in [-1,True]:
            with self.subTest(offset=off):
                bad=base64.urlsafe_b64encode(canonical({**value,'offset':off})).decode()
                self.qerror('CURSOR_INVALID',lambda:self.decisions(snap,limit=1,cursor=bad))
        value['offset']=100;last=self.decisions(snap,limit=1,cursor=base64.urlsafe_b64encode(canonical(value)).decode())
        self.assertEqual(last['total'],3);self.assertEqual(last['items'],[])
        self.qerror('STALE_CURSOR',lambda:snap.list_decisions(evaluation_id='other'))

        self.assertEqual(len(self.decisions(snap,limit=100)['items']),3)
        other=self.make(records=[self.asset('A'),self.asset('B')],ctx=self.context(evaluation_epoch=1))
        self.qerror('CURSOR_INVALID',lambda:self.decisions(other,limit=1,cursor=token))

    def test_Q34_partial_review_is_not_usable(self):
        self.setup_assets();snap=self.make(task_entries=[self.entry('MISSING')]);page=self.decisions(snap)
        self.assertEqual(page['audience'],'REVIEW_PARTIAL');self.assertIsNone(page['total']);self.assertEqual(len(page['items']),1)
        self.qerror('USABLE_SET_UNAVAILABLE',lambda:self.usable(snap))
        self.assertFalse(snap.export_evidence()['current_use_authorized'])

    def test_Q35_product_source_drift_despite_same_snapshot_id(self):
        snap=self.make();old=self.product.snapshot_id;raw=(self.root/'master_0.json').read_bytes()
        (self.root/'master_0.json').write_bytes(b'changed')
        self.assertEqual(old,self.product.snapshot_id);self.qerror('EVALUATION_INVALIDATED',lambda:self.usable(snap))
        (self.root/'master_0.json').write_bytes(raw)
        self.qerror('EVALUATION_INVALIDATED',lambda:self.usable(snap));self.capture_snapshot(snap,'invalidated')

        for name in ['descriptor.json','skus.json','applicability.json','applicability_evidence_0.json','sku_authority.json']:
            with self.subTest(source=name):
                self.setup_product(sku=True);ctx=self.context(sku=True)
                snap=self.make(records=[self.asset(sku_id='S1')],ctx=ctx)
                (self.root/name).write_bytes(b'{}')
                self.qerror('EVALUATION_INVALIDATED',lambda:self.usable(snap))

    def test_Q36_asset_or_candidate_source_drift(self):
        for name in ['q_registry.json','E_task.json','E_scope.json']:
            with self.subTest(source=name):
                self.setup_product();snap=self.make(records=[self.asset()]);(self.root/name).write_bytes((self.root/name).read_bytes()+b' ')
                self.assertEqual(self.assets.get('A')['records'][0]['asset_id'],'A')
                self.qerror('EVALUATION_INVALIDATED',lambda:self.usable(snap));self.capture_snapshot(snap,'invalidated')

    def test_Q37_policy_epoch_and_explicit_revocation(self):
        snap=self.make();self.policy(self.ctx,decisions={'A':'DENY'},epoch=1)
        self.qerror('EVALUATION_INVALIDATED',lambda:self.usable(snap))
        self.service=ProductAssetQuery(asset_source=self.assets,product_repository=self.product,permission_provider=self.provider,device_binding=self.binding)
        new=self.run_query();self.assertNotEqual(new.evaluation_id,snap.evaluation_id);self.assertEqual(new.export_evidence()['D'][0]['decision'],'DENY')
        self.assertEqual(self.usable(new)['total'],0)

        previous=new.evaluation_id
        new=self.make(ctx=self.context(evaluation_epoch=2))
        self.assertNotEqual(new.evaluation_id,previous)

    def test_Q38_mid_evaluation_and_final_page_guard(self):
        ctx=self.context(layer='TEST_FAULT_INJECTION');self.make(ctx=ctx);original=SyntheticPermissionProvider.evaluate
        def drift(instance,*a,**kw):
            result=original(instance,*a,**kw);(self.root/'q_policy.json').write_bytes(b'{}');return result
        with patch.object(SyntheticPermissionProvider,'evaluate',new=drift):snap=self.run_query()
        self.assertEqual(snap.export_evidence()['evaluation_status'],'INCOMPLETE')
        self.qerror('EVALUATION_INVALIDATED',lambda:self.usable(snap));self.capture_snapshot(snap,'invalidated')
        self.make(ctx=ctx);snap=self.run_query();calls=[];original_get=type(self.product).get
        def late(instance,*a,**kw):
            result=original_get(instance,*a,**kw);calls.append(1)
            if len(calls)==2:(self.root/'E_scope.json').write_bytes(b'{}')
            return result
        with patch.object(type(self.product),'get',new=late):self.qerror('EVALUATION_INVALIDATED',lambda:self.decisions(snap))

    def test_Q39_invalidated_evidence_is_retained(self):
        snap=self.make();old=snap.export_evidence();(self.root/'q_policy.json').write_bytes(b'{}')
        self.qerror('EVALUATION_INVALIDATED',lambda:self.decisions(snap))
        audit=snap.export_evidence();self.assertEqual(audit['D'],old['D']);self.assertTrue(audit['invalidated'])
        self.assertFalse(audit['current_use_authorized']);self.assertEqual(audit['audience'],'FROZEN_REVIEW_ONLY')
        self.capture_snapshot(snap,'invalidated')

    def test_Q40_defensive_copies_and_no_inspect_file(self):
        ctx=self.context(layer='TEST_FAULT_INJECTION')
        with patch.object(JsonAssetRepository,'inspect_file',side_effect=AssertionError('forbidden asset-file call')):
            snap=self.make(ctx=ctx);audit=snap.export_evidence();audit['D'].clear();ctx['uses'].clear()
            self.assertEqual(len(self.decisions(snap)['items']),1);self.assertEqual(len(self.usable(snap)['items']),1)
        self.assertIs(snap.export_evidence()['production_ready'],False)
        self.assertEqual(self.assets.get('A')['authorization'],'NOT_EVALUATED')

    def test_Q41_real_validator_rejects_invalid_registry(self):
        for records,code in [([self.asset(permission='UNKNOWN')],'REGISTRY_INVALID'),([self.asset(),self.asset(asset_name='SYNTHETIC same-ID second record')],'DUPLICATE_ASSET_ID')]:
            with self.subTest(code=code):self.qerror(code,lambda:self.setup_assets(records))
