import copy,json,hashlib,tempfile,unittest,uuid
from pathlib import Path
from unittest import mock
import compiler as api
import contracts as co
from support import make,reseal,change,ROOT
from repair_support import full,renamed,plan,focus

class RepairTests(unittest.TestCase):
    def setUp(self):self.r=make()
    def compile(self,r=None):return api.compile_prompt(**(self.r if r is None else r))
    def failure(self,r,code,status='FAIL'):
        out=self.compile(r);self.assertEqual(out['compile_status'],status,out['validation_errors']);self.assertEqual(out['compiled_prompt'],'');self.assertIn(code,[x['code'] for x in out['validation_errors']]);self.assertTrue(out['input_sha256']);return out
    def actual_order(self,out):
        rows=[r for r in out['slot_reports'] if r['compiled_text']];return [r['slot_id'] for r in sorted(rows,key=lambda r:out['compiled_prompt'].index(r['slot_name']+'\n'))]
    def pair(self):base=make('CAROUSEL');return [renamed(base,1),renamed(base,2)]
    def both_pass(self,requests):
        out=api.compile_carousel(requests);self.assertTrue(all(x['compile_status']=='PASS' for x in out),[(x['compile_status'],x['validation_errors'],x['warnings']) for x in out]);return out
    def duplicate(self,requests):
        out=api.compile_carousel(requests);self.assertEqual(out[0]['compile_status'],'PASS');self.assertEqual(out[1]['compile_status'],'FAIL');self.assertEqual(out[1]['compiled_prompt'],'');return out
    def test_order_01_schema_default(self):r=full();r['prompt_profile'].pop('compile_slots');reseal(r);out=self.compile(r);self.assertEqual(out['compile_status'],'PASS');self.assertEqual(self.actual_order(out),out['order_trace']['schema_registry_order']);self.assertEqual(out['order_trace']['source'],'schema_registry')
    def test_order_02_profile_reverse(self):r=self.r;r['prompt_profile']['compile_slots'].reverse();reseal(r);out=self.compile();self.assertEqual(self.actual_order(out),r['prompt_profile']['compile_slots']);self.assertEqual(out['compile_status'],'PASS')
    def test_order_03_task_reverse(self):self.r['task_context']['compile_slots']=list(reversed(self.r['prompt_profile']['compile_slots']));out=self.compile();self.assertEqual(self.actual_order(out),self.r['task_context']['compile_slots']);self.assertEqual(out['order_trace']['source'],'task_context')
    def test_order_04_task_overrides_profile(self):p=self.r['prompt_profile'];p['compile_slots'].reverse();reseal(self.r);self.r['task_context']['compile_slots']=p['compile_slots'][2:]+p['compile_slots'][:2];out=self.compile();self.assertEqual(self.actual_order(out),self.r['task_context']['compile_slots']);self.assertNotEqual(self.actual_order(out),p['compile_slots'])
    def test_order_05_duplicate(self):r=self.r;r['task_context']['compile_slots']=r['prompt_profile']['compile_slots']+[r['prompt_profile']['compile_slots'][0]];self.failure(r,'MAPPING_CONFLICT')
    def test_order_06_unknown(self):self.r['task_context']['compile_slots']=self.r['prompt_profile']['compile_slots']+['UNKNOWN'];self.failure(self.r,'MAPPING_CONFLICT')
    def test_order_07_missing_required(self):self.r['task_context']['compile_slots']=self.r['prompt_profile']['compile_slots'][:-1];self.failure(self.r,'REQUIRED_MISSING')
    def test_order_08_optional_data_absent(self):p=self.r['prompt_profile'];p['compile_slots']=list(p['slot_mapping']);reseal(self.r);out=self.compile();self.assertEqual(out['compile_status'],'WARNING');self.assertEqual(len(out['order_trace']['unprovided_optional_slots']),2);self.assertEqual(len(self.actual_order(out)),6)
    def test_order_09_optional_not_selected(self):p=self.r['prompt_profile'];p['compile_slots']=list(p['slot_mapping']);reseal(self.r);self.r['task_context']['compile_slots']=list(p['required_slots']);out=self.compile();self.assertEqual(out['compile_status'],'WARNING');self.assertEqual(len(out['order_trace']['omitted_optional_slots']),2)
    def test_order_10_empty(self):self.r['task_context']['compile_slots']=[];self.failure(self.r,'MAPPING_CONFLICT')
    def test_order_11_type(self):self.r['task_context']['compile_slots']='all';self.failure(self.r,'MAPPING_CONFLICT')
    def test_order_12_incomplete(self):self.r['task_context']['compile_slots']=[self.r['prompt_profile']['compile_slots'][0]];self.failure(self.r,'REQUIRED_MISSING')
    def test_order_13_english(self):r=make(language='en');r['task_context']['compile_slots']=list(reversed(r['prompt_profile']['compile_slots']));out=self.compile(r);self.assertEqual(out['compile_status'],'PASS');self.assertEqual(self.actual_order(out),r['task_context']['compile_slots'])
    def test_order_14_all_trace_stages(self):self.r['task_context']['compile_slots']=list(reversed(self.r['prompt_profile']['compile_slots']));out=self.compile();trace=out['order_trace'];self.assertEqual(trace['task_compile_slots'],trace['effective_order']);self.assertEqual(trace['effective_order'],trace['slot_mapping_order']);self.assertEqual(trace['effective_order'],trace['template_compile_order']);self.assertEqual(trace['effective_order'],trace['final_prompt_slot_order']);self.assertEqual(trace['variable_binding_order'],list(dict.fromkeys(trace['variable_occurrence_order'])))
    def test_order_15_native_identity_preserved(self):before=copy.deepcopy(self.r);self.r['task_context']['compile_slots']=list(reversed(self.r['prompt_profile']['compile_slots']));out=self.compile();self.assertEqual(out['slot_inputs'],before['slot_inputs']);self.assertEqual([r['slot_id'] for r in out['slot_reports']],list(before['slot_inputs']))
    def test_order_16_required_input_still_missing(self):self.r['task_context']['compile_slots']=list(reversed(self.r['prompt_profile']['compile_slots']));self.r['slot_inputs'].pop(self.r['prompt_profile']['required_slots'][0]);self.failure(self.r,'REQUIRED_MISSING')
    def test_order_17_profile_empty(self):self.r['prompt_profile']['compile_slots']=[];reseal(self.r);self.failure(self.r,'TEMPLATE_MAPPING_INVALID')
    def test_order_18_absent_optional_identity_rejected(self):self.r['slot_inputs'].pop(next(s for s,v in self.r['slot_inputs'].items() if v['exchange'] is None));self.failure(self.r,'REQUIRED_MISSING')
    def test_carousel_01_only_task_id(self):a=renamed(make('CAROUSEL'),1);b=renamed(make('CAROUSEL'),2,image_slot_id=a['task_context']['image_slot_id']);self.duplicate([a,b])
    def test_carousel_02_only_image_id(self):a=renamed(make('CAROUSEL'),1);b=renamed(make('CAROUSEL'),2,task_id=a['task_context']['task_id']);self.duplicate([a,b])
    def test_carousel_03_both_ids_only(self):out=self.duplicate(self.pair());self.assertEqual(out[0]['carousel_content']['content_fingerprint'],out[1]['carousel_content']['content_fingerprint'])
    def test_carousel_04_different_points(self):a,b=self.pair();self.both_pass([plan(a,selling_point='轻盈便携',selling_point_id='POINT-PORTABLE'),plan(b,selling_point='清晰展示包装',selling_point_id='POINT-PACK')])
    def test_carousel_05_same_point_different_composition(self):a,b=self.pair();self.both_pass([plan(a,composition='左侧近景',composition_id='LEFT',selling_point_id='POINT'),plan(b,composition='右侧俯视',composition_id='RIGHT',selling_point_id='POINT')])
    def test_carousel_06_same_composition_different_focus(self):a,b=self.pair();self.both_pass([focus(a,'展示完整轮廓'),focus(b,'展示边缘纹理')])
    def test_carousel_07_random_context_only(self):a,b=self.pair();a['task_context']['random_token']=str(uuid.uuid4());b['task_context']['random_token']=str(uuid.uuid4());self.duplicate([a,b])
    def test_carousel_08_record_only(self):a,b=self.pair();a['task_context']['record_id']='RECORD-A';b['task_context']['record_id']='RECORD-B';self.duplicate([a,b])
    def test_carousel_09_fake_plan_ids_only(self):a,b=self.pair();a['task_context'].update(composition_id='A',selling_point_id='X');b['task_context'].update(composition_id='B',selling_point_id='Y');self.duplicate([a,b])
    def test_carousel_10_four_points(self):base=make('CAROUSEL');rs=[plan(renamed(base,i),selling_point=p,selling_point_id='P'+str(i)) for i,p in enumerate(['携带','材质细节','颜色呈现','包装数量'])];self.both_pass(rs)
    def test_carousel_11_four_compositions(self):base=make('CAROUSEL');self.both_pass([plan(renamed(base,i),composition=p,composition_id='C'+str(i)) for i,p in enumerate(['平视全景','斜侧近景','上方俯视','局部放大'])])
    def test_carousel_12_shared_facts_style(self):a,b=self.pair();out=self.both_pass([plan(a,composition='全景'),plan(b,composition='近景')]);self.assertEqual(a['slot_inputs']['SLOT-PRODUCT_CONSTRAINT']['exchange']['slot_payload'],b['slot_inputs']['SLOT-PRODUCT_CONSTRAINT']['exchange']['slot_payload']);self.assertNotEqual(out[0]['carousel_content']['content_fingerprint'],out[1]['carousel_content']['content_fingerprint'])
    def test_carousel_13_bad_member_isolated(self):rs=[make('CAROUSEL',index=i) for i in range(3)];rs[1]['slot_inputs'].pop('SLOT-STYLE_CONFIRMATION');out=api.compile_carousel(rs);self.assertEqual([r['compile_status'] for r in out],['PASS','FAIL','PASS'])
    def test_carousel_14_exact_prompt_duplicate(self):r=make('CAROUSEL');self.duplicate([r,copy.deepcopy(r)])
    def test_carousel_15_case_spacing_near(self):a,b=self.pair();self.duplicate([plan(a,composition='Close up, LEFT'),plan(b,composition='close-up left')])
    def test_carousel_16_minor_secondary_difference_review(self):a,b=self.pair();change(b,'SLOT-PRODUCT_CONSTRAINT','appearance',b['slot_inputs']['SLOT-PRODUCT_CONSTRAINT']['exchange']['slot_payload']['appearance']+' 细微');out=api.compile_carousel([a,b]);self.assertEqual(out[0]['compile_status'],'PASS');self.assertEqual(out[1]['compile_status'],'WARNING');self.assertEqual(out[1]['content_independence_status'],'NEEDS_REVISION')
    def test_carousel_17_english(self):base=make('CAROUSEL',language='en');self.both_pass([plan(renamed(base,1),composition='front panorama'),plan(renamed(base,2),composition='top close-up')])
    def test_carousel_18_single_has_fingerprint(self):out=self.compile(make('CAROUSEL'));self.assertEqual(out['compile_status'],'PASS');self.assertRegex(out['carousel_content']['content_fingerprint'],'^[0-9a-f]{64}$')
    def test_carousel_19_uuid_focus_not_distinct(self):a,b=self.pair();self.duplicate([focus(a,str(uuid.uuid4())),focus(b,str(uuid.uuid4()))])
    def test_carousel_20_unmapped_visual_focus_not_counted(self):a,b=self.pair();a['task_context']['visual_focus']='全景';b['task_context']['visual_focus']='细节';self.duplicate([a,b])
    def test_carousel_21_random_rendered_variable(self):
        rs=[]
        # An unknown context extension may enter a template, but does not prove
        # a visual change merely because it is rendered.
        for i in (1,2):
            r=renamed(make('CAROUSEL'),i);r['task_context']['random_serial']=str(uuid.uuid4());p=r['prompt_profile'];p['variables']['serial']={'source':'task_context','slot_id':'SLOT-VISUAL_PARAMETER','field':'random_serial'};p['context_types']['random_serial']={'type':'string'};p['required_variables'].append('serial');p['slot_mapping']['SLOT-VISUAL_PARAMETER']+='\nSerial: {{serial}}';reseal(r);rs.append(r)
        self.duplicate(rs)
    def test_carousel_22_plan_ref_conflict(self):a,b=self.pair();out=api.compile_carousel([plan(a,composition='前方',composition_id='SAME'),plan(b,composition='后方',composition_id='SAME')]);self.assertEqual(out[0]['compile_status'],'PASS');self.assertEqual(out[1]['compile_status'],'FAIL')
    def test_carousel_23_template_only_uncertain(self):a,b=self.pair();b['prompt_profile']['slot_mapping']['SLOT-VISUAL_PARAMETER']+='\nextra decoration';reseal(b);out=api.compile_carousel([a,b]);self.assertEqual(out[1]['compile_status'],'WARNING');self.assertEqual(out[1]['content_independence_status'],'NEEDS_REVISION')
    def test_carousel_24_source_hash_only(self):a,b=self.pair();b['slot_inputs']['SLOT-PRODUCT_CONSTRAINT']['source_sha256']={'different-ref':'b'*64};self.duplicate([a,b])
    def test_carousel_25_generated_time_only(self):a,b=self.pair();a['task_context']['created_at']='2026-12-11T01:00:00';b['task_context']['created_at']='2026-12-11T02:00:00';self.duplicate([a,b])
    def test_carousel_26_fingerprint_stable(self):r=make('CAROUSEL');self.assertEqual(self.compile(r)['carousel_content'],self.compile(r)['carousel_content'])
    def test_carousel_27_missing_both_reference_forms(self):r=make('CAROUSEL');r['prompt_profile']['identity_fields']=['task_id','image_slot_id'];r['task_context'].pop('composition');r['task_context'].pop('selling_point');reseal(r);self.failure(r,'REQUIRED_MISSING')
    def test_carousel_28_explicit_refs_bind_native_values(self):r=make('CAROUSEL');r['prompt_profile']['identity_fields']=['task_id','image_slot_id','composition_id','selling_point_id'];r['task_context'].pop('composition');r['task_context'].pop('selling_point');r['task_context'].update(composition_id='COMP',selling_point_id='POINT');reseal(r);out=self.compile(r);self.assertEqual(out['compile_status'],'PASS');self.assertIn('mapped.composition',out['carousel_content']['normalized_core_content'])
    def test_config_01_missing_id(self):self.r['prompt_profile'].pop('template_id');self.failure(self.r,'TEMPLATE_CONFIG_MISSING')
    def test_config_02_missing_version(self):self.r['prompt_profile'].pop('template_version');self.failure(self.r,'TEMPLATE_CONFIG_MISSING')
    def test_config_03_root_list(self):self.r['prompt_profile']=[];self.failure(self.r,'TEMPLATE_CONFIG_MALFORMED')
    def test_config_04_line_error(self):self.r['prompt_profile']['production_line']='BAD';reseal(self.r);self.failure(self.r,'TEMPLATE_PROFILE_MISMATCH')
    def test_config_05_slot_mapping_list(self):self.r['prompt_profile']['slot_mapping']=[];reseal(self.r);self.failure(self.r,'TEMPLATE_CONFIG_MALFORMED')
    def test_config_06_required_type(self):self.r['prompt_profile']['required_variables']='BAD';reseal(self.r);self.failure(self.r,'TEMPLATE_VARIABLE_INVALID')
    def test_config_07_optional_type(self):self.r['prompt_profile']['optional_variables']={};reseal(self.r);self.failure(self.r,'TEMPLATE_VARIABLE_INVALID')
    def test_config_08_default_type(self):self.r['prompt_profile']['default_values']=[];reseal(self.r);self.failure(self.r,'TEMPLATE_CONFIG_MALFORMED')
    def test_config_09_unknown_key(self):self.r['prompt_profile']['unknown_config']=True;reseal(self.r);self.failure(self.r,'TEMPLATE_CONFIG_MALFORMED')
    def test_config_10_duplicate_variable(self):p=self.r['prompt_profile'];p['required_variables'].append(p['required_variables'][0]);reseal(self.r);self.failure(self.r,'TEMPLATE_VARIABLE_INVALID')
    def test_config_11_profile_mismatch(self):self.r['prompt_profile']['production_line']='DETAIL';reseal(self.r);self.failure(self.r,'TEMPLATE_PROFILE_MISMATCH')
    def test_config_12_sha(self):self.r['prompt_profile']['template_sha256']='0'*64;self.failure(self.r,'TEMPLATE_SHA_MISMATCH','BLOCKED')
    def test_config_13_bad_version(self):self.r['prompt_profile']['template_version']='bad version / here';reseal(self.r);self.failure(self.r,'TEMPLATE_VERSION_INVALID')
    def test_config_14_context_types_list(self):self.r['prompt_profile']['context_types']=[];reseal(self.r);host=api.Compiler();out=host.compile_prompt(**self.r);self.assertEqual(out['compile_status'],'FAIL');self.assertEqual(out['validation_errors'][0]['code'],'TEMPLATE_CONFIG_MALFORMED');self.assertEqual(host.get_internal_errors(),[])
    def test_config_15_context_bindings_bad(self):self.r['prompt_profile']['context_bindings']={'scene':[]};reseal(self.r);self.failure(self.r,'TEMPLATE_MAPPING_INVALID')
    def test_config_16_field_types_bad_rule(self):self.r['prompt_profile']['field_types']['SLOT-PRODUCT_CONSTRAINT']['appearance']={'type':'alien'};reseal(self.r);self.failure(self.r,'TEMPLATE_CONFIG_MALFORMED')
    def test_config_17_internal_keyerror(self):
        host=api.Compiler()
        with mock.patch.object(api,'_render_verified',side_effect=KeyError('internal bug')):out=host.compile_prompt(**self.r)
        self.assertEqual(out['error_class'],'SYSTEM_ERROR');self.assertEqual(out['validation_errors'][0]['code'],'INTERNAL_SYSTEM_ERROR');self.assertEqual(out['compiled_prompt'],'');self.assertTrue(host.get_internal_errors())
    def test_config_18_internal_runtime(self):
        host=api.Compiler()
        with mock.patch.object(api,'_render_verified',side_effect=RuntimeError('internal bug')):out=host.compile_prompt(**self.r)
        self.assertEqual(out['error_class'],'SYSTEM_ERROR');self.assertEqual(out['compiled_prompt'],'');self.assertIn('internal bug',host.get_internal_errors()[0]['traceback'])
    def test_config_19_internal_typeerror(self):
        host=api.Compiler()
        with mock.patch.object(api,'_render_verified',side_effect=TypeError('internal bug')):out=host.compile_prompt(**self.r)
        self.assertEqual(out['error_class'],'SYSTEM_ERROR');self.assertTrue(host.get_internal_errors())
    def test_config_20_dependency_missing(self):
        with mock.patch.object(api,'load_contracts',side_effect=FileNotFoundError('missing schema')):out=self.compile()
        self.assertEqual(out['compile_status'],'BLOCKED');self.assertEqual(out['validation_errors'][0]['code'],'TEMPLATE_DEPENDENCY_UNAVAILABLE');self.assertEqual(out['compiled_prompt'],'')
    def load_fault(self,name,error):
        saved=Path.read_bytes
        def read(p):
            if p.name==name:raise error
            return saved(p)
        with mock.patch.object(Path,'read_bytes',read):
            with self.assertRaises(co.InputError) as cm:co.load_profile('MAIN')
        return cm.exception
    def test_config_21_profile_file_missing(self):e=self.load_fault('zh.json',FileNotFoundError('missing profile'));self.assertEqual(e.code,'TEMPLATE_DEPENDENCY_UNAVAILABLE');self.assertEqual(e.status,'BLOCKED')
    def test_config_22_profile_permission(self):e=self.load_fault('zh.json',PermissionError('denied'));self.assertEqual(e.code,'TEMPLATE_DEPENDENCY_UNAVAILABLE');self.assertEqual(e.status,'BLOCKED')
    def test_config_23_index_json_syntax(self):
        saved=Path.read_bytes
        with mock.patch.object(Path,'read_bytes',lambda p:b'{' if p.name=='index.json' else saved(p)):
            with self.assertRaises(co.InputError) as cm:co.load_profile('MAIN')
        self.assertEqual(cm.exception.code,'TEMPLATE_CONFIG_MALFORMED');self.assertEqual(cm.exception.status,'FAIL')
    def test_config_24_index_root_array(self):
        saved=Path.read_bytes
        with mock.patch.object(Path,'read_bytes',lambda p:b'[]' if p.name=='index.json' else saved(p)):
            with self.assertRaises(co.InputError) as cm:co.load_profile('MAIN')
        self.assertEqual(cm.exception.code,'TEMPLATE_CONFIG_MALFORMED')
    def test_config_25_missing_reference(self):
        with self.assertRaises(co.InputError) as cm:co.load_profile('NOT_EXISTING')
        self.assertEqual(cm.exception.code,'TEMPLATE_DEPENDENCY_UNAVAILABLE')
    def test_config_26_invalid_regex(self):self.r['prompt_profile']['context_types']['image_ratio']['pattern']='[';reseal(self.r);self.failure(self.r,'TEMPLATE_CONFIG_MALFORMED')
    def test_config_27_no_default_template_fallback(self):self.r['prompt_profile']['slot_mapping']=None;reseal(self.r);out=self.failure(self.r,'TEMPLATE_CONFIG_MALFORMED');self.assertEqual(out['template_id'],self.r['prompt_profile']['template_id'])
    def test_config_28_diagnostic_calls_equal(self):self.r['prompt_profile']['context_types']=[];reseal(self.r);self.assertEqual(api.compile_prompt(*self.r.values()),api.compile_prompt(**self.r));self.assertEqual(api.compile_prompt(**self.r),api.compile_prompt(self.r['task_context'],self.r['slot_inputs'],prompt_profile=self.r['prompt_profile']))
    def test_config_29_trace_on_failure(self):self.r['prompt_profile']['context_types']=[];reseal(self.r);out=self.failure(self.r,'TEMPLATE_CONFIG_MALFORMED');self.assertEqual(out['slot_inputs'],self.r['slot_inputs']);self.assertTrue(out['source_refs']);self.assertEqual(out['source_sha256']['SLOT-PRODUCT_CONSTRAINT'],self.r['slot_inputs']['SLOT-PRODUCT_CONSTRAINT']['source_sha256'])
    def test_config_30_no_modification(self):before=copy.deepcopy(self.r);self.compile();self.assertEqual(before,self.r)
    def malformed_profile_file(self,raw):
        saved=Path.read_bytes;index=json.loads((ROOT/'profiles/index.json').read_bytes());index['MAIN:zh']['sha256']=hashlib.sha256(raw).hexdigest();encoded=json.dumps(index).encode()
        def read(p):
            if p==ROOT/'profiles/index.json':return encoded
            if p==ROOT/'profiles/MAIN/zh.json':return raw
            return saved(p)
        with mock.patch.object(Path,'read_bytes',read):
            with self.assertRaises(co.InputError) as cm:co.load_profile('MAIN')
        return cm.exception
    def test_config_31_profile_json_syntax(self):error=self.malformed_profile_file(b'{');self.assertEqual(error.code,'TEMPLATE_CONFIG_MALFORMED');self.assertEqual(error.status,'FAIL')
    def test_config_32_profile_json_root_list(self):error=self.malformed_profile_file(b'[]');self.assertEqual(error.code,'TEMPLATE_CONFIG_MALFORMED')
    def test_config_33_profile_json_duplicate_key(self):error=self.malformed_profile_file(b'{"template_id":"A","template_id":"B"}');self.assertEqual(error.code,'TEMPLATE_CONFIG_MALFORMED');self.assertIn('duplicate',error.path)
    def test_config_34_empty_version_component(self):self.r['prompt_profile']['template_version']='1..2';reseal(self.r);self.failure(self.r,'TEMPLATE_VERSION_INVALID')
    def test_config_35_invalid_array_rule_bounds(self):self.r['prompt_profile']['context_types']['image_ratio']={'type':'array','minItems':5,'maxItems':2};reseal(self.r);self.failure(self.r,'TEMPLATE_CONFIG_MALFORMED')
    def test_config_36_file_error_input_digest(self):error=self.malformed_profile_file(b'{');self.assertEqual(error.input_sha256,hashlib.sha256(b'{').hexdigest());self.assertEqual(error.input_sha_scope,'template_config_bytes')
    def test_config_37_missing_file_reference_digest(self):error=self.load_fault('zh.json',FileNotFoundError('missing'));self.assertEqual(error.input_sha256,co.digest({'production_line':'MAIN','language':'zh'}));self.assertEqual(error.input_sha_scope,'profile_reference')
if __name__=='__main__':unittest.main(verbosity=2)
