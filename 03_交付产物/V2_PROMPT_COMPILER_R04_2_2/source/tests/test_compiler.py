import copy,hashlib,json,unittest
from pathlib import Path
from unittest import mock
import compiler as api
from contracts import load_contracts,load_profile,read_slots,InputError,digest,BASE
from core import _render_verified
from support import make,reseal,change,variable,ROOT
STYLE='SLOT-STYLE_CONFIRMATION';VISUAL='SLOT-VISUAL_PARAMETER';PRODUCT='SLOT-PRODUCT_CONSTRAINT';FINAL='SLOT-FINAL_IMAGE_OUTPUT'
class DataFlowTests(unittest.TestCase):
    def setUp(self):self.r=make()
    def run_compile(self):return api.compile_prompt(**self.r)
    def bad(self,code=None,status=None):
        out=self.run_compile();self.assertIn(out['compile_status'],('FAIL','BLOCKED'));self.assertEqual(out['compiled_prompt'],'')
        if code:self.assertIn(code,[e['code'] for e in out['validation_errors']])
        if status:self.assertEqual(out['compile_status'],status)
        return out
    def test_01_eight_slots(self):o=self.run_compile();self.assertEqual(len(o['slot_reports']),8);self.assertEqual(o['compile_status'],'PASS')
    def test_02_single_read(self):self.assertEqual(read_slots(self.r['slot_inputs'],[STYLE]),{STYLE:self.r['slot_inputs'][STYLE]})
    def test_03_multi_read(self):self.assertEqual(len(read_slots(self.r['slot_inputs'],[STYLE,VISUAL])),2)
    def test_04_missing_slot(self):del self.r['slot_inputs'][STYLE];self.assertIn(STYLE,self.bad('REQUIRED_MISSING')['missing_slots'])
    def test_05_wrong_field_type(self):change(self.r,PRODUCT,'structure',77);self.bad('TYPE_MISMATCH')
    def test_06_unknown_field(self):change(self.r,PRODUCT,'extra',77);self.bad('UNKNOWN_FIELD')
    def test_07_chinese(self):self.assertIn('合成蓝色展示件',self.run_compile()['compiled_prompt'])
    def test_08_english(self):self.r=make(language='en');self.assertIn('synthetic blue object',self.run_compile()['compiled_prompt'])
    def test_09_correct_mapping(self):o=self.run_compile();self.assertIn(self.r['slot_inputs'][PRODUCT]['exchange']['slot_payload']['appearance'],o['compiled_prompt'])
    def test_10_variable_rename(self):
        p=self.r['prompt_profile'];old=variable(self.r,PRODUCT,'appearance');new='PRODUCT_APPEARANCE';p['variables'][new]=p['variables'].pop(old);p['required_variables'][p['required_variables'].index(old)]=new;p['slot_mapping'][PRODUCT]=p['slot_mapping'][PRODUCT].replace('{{'+old+'}}','{{'+new+'}}');reseal(self.r);self.assertEqual(self.run_compile()['compile_status'],'PASS')
    def test_11_variable_value(self):change(self.r,PRODUCT,'appearance','EXACT_VALUE_雪');self.assertIn('EXACT_VALUE_雪',self.run_compile()['compiled_prompt'])
    def test_12_wrong_slot(self):name=variable(self.r,PRODUCT,'appearance');self.r['prompt_profile']['variables'][name]['slot_id']=STYLE;reseal(self.r);self.bad('MAPPING_CONFLICT')
    def test_13_overwrite_value(self):name=variable(self.r,PRODUCT,'appearance');self.r['slot_inputs'][PRODUCT]['variables'][name]='OTHER';self.bad('MAPPING_CONFLICT')
    def test_14_lost_variable(self):p=self.r['prompt_profile'];name=variable(self.r,PRODUCT,'appearance');p['slot_mapping'][PRODUCT]=p['slot_mapping'][PRODUCT].replace('{{'+name+'}}','');reseal(self.r);self.bad('MAPPING_CONFLICT')
    def test_15_duplicate_declaration(self):p=self.r['prompt_profile'];p['required_variables'].append(p['required_variables'][0]);reseal(self.r);self.bad('MAPPING_CONFLICT')
    def test_16_unknown_variable(self):self.r['prompt_profile']['slot_mapping'][STYLE]+='{{UNKNOWN}}';reseal(self.r);self.bad('UNKNOWN_VARIABLE')
    def test_17_required_missing(self):item=self.r['slot_inputs'][PRODUCT];del item['exchange']['slot_payload']['appearance'];item['input_sha256']=digest(item['exchange']);self.bad('REQUIRED_MISSING')
    def test_18_optional_missing(self):
        p=self.r['prompt_profile'];name='optional_reference';p['variables'][name]={'slot_id':STYLE,'field':'style_reference_asset_ids'};p['optional_variables'].append(name);p['slot_mapping'][STYLE]+='\nreference: {{'+name+'}}';reseal(self.r);o=self.run_compile();self.assertEqual(o['compile_status'],'WARNING');self.assertEqual(o['warnings'],[{'code':'OPTIONAL_MISSING','path':name}])
    def test_19_template_loading(self):self.assertEqual(load_profile('MAIN')['template_id'],self.r['prompt_profile']['template_id'])
    def test_20_template_version(self):a=self.run_compile();self.r['prompt_profile']['template_version']='candidate-2';reseal(self.r);b=self.run_compile();self.assertNotEqual(a['input_sha256'],b['input_sha256']);self.assertEqual(b['template_version'],'candidate-2')
    def test_21_substitution_no_tokens(self):self.assertNotIn('{{',self.run_compile()['compiled_prompt'])
    def test_22_template_missing(self):self.r['prompt_profile']={};self.bad()
    def test_23_template_sha(self):self.r['prompt_profile']['template_version']='tamper';self.bad('TEMPLATE_SHA_MISMATCH','BLOCKED')
    def test_24_language_mismatch(self):self.r['task_context']['language']='en';self.bad('MAPPING_CONFLICT')
    def test_25_multi_product_template(self):
        a=self.run_compile();self.r['task_context']['product_id']='PRODUCT-2'
        for item in self.r['slot_inputs'].values():
            if item['exchange'] is not None:
                ex=item['exchange'];ex['product_id']='PRODUCT-2'
                if 'product_id' in ex['slot_payload']:ex['slot_payload']['product_id']='PRODUCT-2'
                item['input_sha256']=digest(ex)
        b=self.run_compile();self.assertEqual(b['compile_status'],'PASS');self.assertNotEqual(a['input_sha256'],b['input_sha256'])
    def test_26_main(self):o=self.run_compile();self.assertEqual(o['production_line'],'MAIN');self.assertTrue(o['compiled_prompt'])
    def test_27_carousel(self):o=api.compile_carousel([make('CAROUSEL',index=i) for i in range(4)]);self.assertTrue(all(r['compile_status']=='PASS' for r in o));self.assertEqual(len({r['compiled_prompt_sha256'] for r in o}),4)
    def test_28_carousel_failure_isolated(self):tasks=[make('CAROUSEL',index=i) for i in range(3)];tasks[1]['slot_inputs'].pop(STYLE);o=api.compile_carousel(tasks);self.assertEqual([r['compile_status'] for r in o],['PASS','FAIL','PASS'])
    def test_29_sku_data(self):self.r=make('SKU');o=self.run_compile();self.assertEqual(o['compile_status'],'PASS');self.assertIn('packaging_quantity',o['compiled_prompt']);self.assertIn('SIM-blue',o['compiled_prompt'])
    def test_30_detail_module(self):self.r=make('DETAIL');o=api.compile_detail(**self.r);self.assertEqual(o['module_id'],self.r['task_context']['module_id']);self.assertEqual(o['compile_status'],'PASS')
    def test_31_detail_screen(self):self.r=make('DETAIL');self.r['task_context'].pop('screen_id');self.bad('REQUIRED_MISSING')
    def test_32_four_profiles(self):self.assertEqual(len({load_profile(line)['template_id'] for line in ('MAIN','CAROUSEL','SKU','DETAIL')}),4)
    def test_33_output_contract(self):o=self.run_compile();self.assertTrue({'prompt_id','prompt_version','task_id','product_id','sku_id','production_line','image_slot_id','slot_inputs','compiled_prompt','missing_slots','warnings','validation_errors','source_refs','source_sha256','template_id','template_version','template_sha256','compiled_prompt_sha256','compile_status'}<=set(o))
    def test_34_source_refs(self):o=self.run_compile();self.assertEqual(next(x for x in o['source_refs'] if x['slot_id']==PRODUCT)['source_refs'],self.r['slot_inputs'][PRODUCT]['source_refs'])
    def test_35_source_sha(self):self.assertEqual(self.run_compile()['source_sha256'][PRODUCT],self.r['slot_inputs'][PRODUCT]['source_sha256'])
    def test_36_template_sha_preserved(self):self.assertEqual(self.run_compile()['template_sha256'],self.r['prompt_profile']['template_sha256'])
    def test_37_compiled_sha(self):o=self.run_compile();self.assertEqual(o['compiled_prompt_sha256'],hashlib.sha256(o['compiled_prompt'].encode()).hexdigest())
    def test_38_deterministic(self):self.assertEqual(self.run_compile(),self.run_compile())
    def test_39_different_template(self):a=self.run_compile();self.r['prompt_profile']['slot_mapping'][STYLE]='New template\n'+self.r['prompt_profile']['slot_mapping'][STYLE];reseal(self.r);self.assertNotEqual(a['compiled_prompt'],self.run_compile()['compiled_prompt'])
    def test_40_different_line(self):self.assertNotEqual(api.compile_prompt(**make('MAIN'))['compiled_prompt'],api.compile_prompt(**make('SKU'))['compiled_prompt'])
    def test_41_positional(self):self.assertEqual(api.compile_prompt(*self.r.values()),self.run_compile())
    def test_42_keyword(self):self.assertEqual(api.compile_prompt(**self.r),self.run_compile())
    def test_43_mixed(self):self.assertEqual(api.compile_prompt(self.r['task_context'],slot_inputs=self.r['slot_inputs'],prompt_profile=self.r['prompt_profile']),self.run_compile())
    def test_44_missing_upstream(self):o=api.Compiler().compile_from_upstream('TASK',self.r['prompt_profile']);self.assertEqual(o['compile_status'],'BLOCKED')
    def test_45_unavailable_upstream(self):port=mock.Mock();port.get_task_inputs.side_effect=TimeoutError('unavailable');o=api.Compiler(port).compile_from_upstream('TASK',self.r['prompt_profile']);self.assertEqual(o['compile_status'],'BLOCKED');self.assertEqual(o['compiled_prompt'],'')
    def test_46_unknown_input(self):self.r['slot_inputs']=[];self.bad('TYPE_MISMATCH')
    def test_47_compile_exception(self):
        host=api.Compiler()
        with mock.patch.object(api,'_render_verified',side_effect=KeyError('internal bug')):o=host.compile_prompt(**self.r)
        self.assertEqual(o['compile_status'],'BLOCKED');self.assertEqual(o['error_class'],'SYSTEM_ERROR');self.assertIn('internal bug',host.get_internal_errors()[0]['traceback']);self.assertEqual(o['compiled_prompt'],'')
    def test_48_optimized_checks(self):self.r['slot_inputs'][PRODUCT]['exchange']['product_id']='OTHER';self.bad('IDENTITY_CONFLICT','BLOCKED')
    def test_49_upstream_variables(self):name=variable(self.r,PRODUCT,'appearance');self.r['slot_inputs'][PRODUCT]['variables'][name]=self.r['slot_inputs'][PRODUCT]['exchange']['slot_payload']['appearance'];self.assertEqual(self.run_compile()['compile_status'],'PASS')
    def test_50_duplicate_upstream(self):name=variable(self.r,PRODUCT,'appearance');self.r['slot_inputs'][STYLE]['variables'][name]='bad';self.r['slot_inputs'][PRODUCT]['variables'][name]='bad';self.bad('MAPPING_CONFLICT')
    def test_51_unknown_upstream(self):self.r['slot_inputs'][PRODUCT]['variables']['UNKNOWN']='bad';self.bad('UNKNOWN_VARIABLE')
    def test_52_no_defaults(self):p=self.r['prompt_profile'];p['default_values']={p['required_variables'][0]:'invented'};reseal(self.r);self.bad('UNAUTHORIZED_DEFAULT')
    def test_53_cross_product(self):self.r['slot_inputs'][PRODUCT]['exchange']['product_id']='OTHER';self.bad('IDENTITY_CONFLICT','BLOCKED')
    def test_54_cross_sku(self):self.r=make('SKU');self.r['slot_inputs'][PRODUCT]['exchange']['sku_ids']=['OTHER'];self.bad('IDENTITY_CONFLICT','BLOCKED')
    def test_55_wrong_sku_payload(self):self.r=make('SKU');v=copy.deepcopy(self.r['slot_inputs'][PRODUCT]['exchange']['slot_payload']['sku_specific_constraints']);v['sku_id']='OTHER';change(self.r,PRODUCT,'sku_specific_constraints',v);self.bad('IDENTITY_CONFLICT','BLOCKED')
    def test_56_input_sha(self):self.r['slot_inputs'][PRODUCT]['input_sha256']='0'*64;self.bad('INPUT_SHA_MISMATCH','BLOCKED')
    def test_57_input_not_mutated(self):before=copy.deepcopy(self.r);self.run_compile();self.assertEqual(before,self.r)
    def test_58_no_downstream_fabrication(self):o=self.run_compile();self.assertIsNone(o['slot_inputs'][FINAL]['exchange']);self.assertEqual(next(x for x in o['slot_reports'] if x['slot_id']==FINAL)['availability'],'NOT_PROVIDED')
    def test_59_invalid_native_version(self):self.r['slot_inputs'][STYLE]['exchange']['slot_version']='1.x';self.bad('MAPPING_CONFLICT')
    def test_60_missing_read(self):self.assertRaises(InputError,read_slots,self.r['slot_inputs'],['UNKNOWN'])
    def test_61_upstream_source_format(self):self.r['slot_inputs'][PRODUCT]['source_refs']=7;o=self.bad('MAPPING_CONFLICT');self.assertEqual(next(x for x in o['source_refs'] if x['slot_id']==PRODUCT)['source_refs'],7)
    def test_62_diagnostic_call_equivalence(self):
        self.r['slot_inputs'].pop(STYLE);a=api.compile_prompt(*self.r.values());b=api.compile_prompt(**self.r);c=api.compile_prompt(self.r['task_context'],self.r['slot_inputs'],prompt_profile=self.r['prompt_profile']);self.assertEqual(a,b);self.assertEqual(a,c);self.assertTrue(a['source_refs']);self.assertTrue(a['input_sha256'])
    def test_63_unknown_provider_keyerror(self):
        port=mock.Mock();port.get_task_inputs.side_effect=KeyError('provider bug');host=api.Compiler(port);o=host.compile_from_upstream('TASK',self.r['prompt_profile']);self.assertEqual(o['error_class'],'SYSTEM_ERROR');self.assertEqual(o['retry_class'],'MANUAL_REVIEW');self.assertTrue(host.get_internal_errors())
    def test_64_unknown_provider_typeerror(self):
        port=mock.Mock();port.get_task_inputs.side_effect=TypeError('provider bug');host=api.Compiler(port);o=host.compile_from_upstream('TASK',self.r['prompt_profile']);self.assertEqual(o['error_class'],'SYSTEM_ERROR');self.assertEqual(o['compiled_prompt'],'')
    def test_65_cross_slot_declared(self):
        p=self.r['prompt_profile'];name=variable(self.r,PRODUCT,'appearance');p['slot_mapping'][STYLE]+='\n{{'+name+'}}';p['slot_transfers']=[{'variable':name,'from_slot':PRODUCT,'to_slot':STYLE}];reseal(self.r);self.assertEqual(self.run_compile()['compile_status'],'PASS')
    def test_66_cross_slot_undeclared(self):name=variable(self.r,PRODUCT,'appearance');self.r['prompt_profile']['slot_mapping'][STYLE]+='\n{{'+name+'}}';reseal(self.r);self.bad('MAPPING_CONFLICT')
    def test_67_template_version_mismatch(self):self.r['task_context']['expected_template_version']='wrong';self.bad('TEMPLATE_VERSION_MISMATCH')
    def test_68_raw_core_rejects(self):self.assertRaises(InputError,_render_verified,'raw unbound text')
    def test_69_no_recursive_substitution(self):change(self.r,PRODUCT,'appearance','{{OTHER}}');self.bad('UNRESOLVED_VARIABLE')
    def test_70_batch_bad_structure_isolated(self):tasks=[make('CAROUSEL',index=1),{'task_context':['bad'],'slot_inputs':{},'prompt_profile':{}},make('CAROUSEL',index=3)];o=api.compile_carousel(tasks);self.assertEqual(o[0]['compile_status'],'PASS');self.assertIn(o[1]['compile_status'],('FAIL','BLOCKED'));self.assertEqual(o[2]['compile_status'],'PASS')
    def test_71_no_repeat_workflow(self):self.assertFalse(hasattr(api.Compiler(),'project_post'));self.assertFalse(hasattr(api.Compiler(),'project_execution'))
    def test_72_compliance_delegated(self):change(self.r,PRODUCT,'structure','upstream supplied cure text');o=self.run_compile();self.assertEqual(o['compile_status'],'PASS');self.assertEqual(o['checks']['semantic_compliance'],'DELEGATED_NOT_RUN')
    def test_73_profile_byte_sha(self):index=json.loads((ROOT/'profiles/index.json').read_bytes());self.assertTrue(all(hashlib.sha256((ROOT/ref['path']).read_bytes()).hexdigest()==ref['sha256'] for ref in index.values()))
    def test_74_schema_identity(self):schema,reg,refs=load_contracts();self.assertEqual((ROOT/refs['schema']['path']).stat().st_size,14141);self.assertEqual(refs['schema']['sha256'],'10a53ff5c4bd59983173681f370b3f138c27ad9e20a56e235e87bfba80b93e5e');self.assertEqual({s['status'] for s in reg['slots']},{'SPECIFIED_NOT_ACTIVE'})
    def test_75_r01_golden_templates(self):
        for item in json.loads((ROOT/'tests/golden_R01.json').read_bytes()):
            req=api.adapt_r01_request(**item['request'],language=item['language'],screen_id='SYNTHETIC-COMPAT-SCREEN');out=api.compile_prompt(**req);self.assertEqual(out['compile_status'],'PASS',out['validation_errors']);self.assertEqual(out['compiled_prompt'],item['compiled_prompt'])
    def test_76_dependency_missing(self):
        with mock.patch.object(api,'load_contracts',side_effect=FileNotFoundError('schema missing')):o=self.run_compile()
        self.assertEqual(o['compile_status'],'BLOCKED');self.assertEqual(o['compiled_prompt'],'');self.assertTrue(o['input_sha256'])
    def test_77_duplicate_batch_prompt(self):r=make('CAROUSEL');x=copy.deepcopy(r);x['task_context']['task_id']='OTHER';x['task_context']['image_slot_id']='OTHER';o=api.compile_carousel([r,x]);self.assertEqual(o[0]['compile_status'],'PASS');self.assertIn(o[1]['compile_status'],('FAIL','BLOCKED'))
    def test_78_detailed_input_versions(self):o=self.run_compile();self.assertTrue(all(r['input_version']=='1.0' for r in o['slot_reports']))
    def test_79_no_traces_deleted_on_error(self):self.r['prompt_profile']['template_sha256']='0'*64;o=self.bad('TEMPLATE_SHA_MISMATCH');self.assertEqual(o['source_sha256'][PRODUCT],self.r['slot_inputs'][PRODUCT]['source_sha256']);self.assertEqual(o['slot_inputs'],self.r['slot_inputs'])
    def test_80_strict_source_sha_type(self):self.r['slot_inputs'][PRODUCT]['source_sha256']={'source':'not sha'};self.bad('TYPE_MISMATCH')
    def test_81_upstream_task_conflict_trace(self):
        port=mock.Mock();port.get_task_inputs.return_value={k:v for k,v in self.r.items() if k!='prompt_profile'};out=api.Compiler(port).compile_from_upstream('OTHER',self.r['prompt_profile']);self.assertEqual(out['compile_status'],'BLOCKED');self.assertEqual(out['validation_errors'][0]['code'],'IDENTITY_CONFLICT');self.assertTrue(out['source_refs']);self.assertEqual(out['slot_inputs'],self.r['slot_inputs'])
    def test_82_upstream_valid(self):
        port=mock.Mock();port.get_task_inputs.return_value={k:v for k,v in self.r.items() if k!='prompt_profile'};out=api.Compiler(port).compile_from_upstream(self.r['task_context']['task_id'],self.r['prompt_profile']);self.assertEqual(out['compiled_prompt'],self.run_compile()['compiled_prompt'])
    def test_83_detail_no_invented_screen(self):
        item=next(i for i in json.loads((ROOT/'tests/golden_R01.json').read_bytes()) if i['request']['task_context']['production_line']=='DETAIL');self.assertRaises(InputError,api.adapt_r01_request,**item['request'])
    def test_84_invalid_binding_shape(self):self.r['prompt_profile']['context_bindings']={'scene':[]};reseal(self.r);self.bad('MAPPING_CONFLICT','FAIL')
    def test_85_invalid_required_slot_type(self):self.r['prompt_profile']['required_slots']=[{}];reseal(self.r);self.bad('MAPPING_CONFLICT','FAIL')
    def test_86_missing_variable_mapping(self):name=variable(self.r,PRODUCT,'appearance');del self.r['prompt_profile']['variables'][name];reseal(self.r);self.bad('MAPPING_CONFLICT','FAIL')
    def test_87_duplicate_variable_endpoint(self):p=self.r['prompt_profile'];name=variable(self.r,PRODUCT,'appearance');p['variables']['copy_alias']=copy.deepcopy(p['variables'][name]);p['optional_variables'].append('copy_alias');reseal(self.r);self.bad('MAPPING_CONFLICT')
    def test_88_context_variable_mapping(self):
        p=self.r['prompt_profile'];self.r['task_context']['custom_ratio']='3:2';p['variables']['ctx_ratio']={'source':'task_context','slot_id':VISUAL,'field':'custom_ratio'};p['context_types']['custom_ratio']={'type':'string'};p['required_variables'].append('ctx_ratio');p['slot_mapping'][VISUAL]+='\nTASK_RATIO={{ctx_ratio}}';reseal(self.r);self.assertIn('TASK_RATIO=3:2',self.run_compile()['compiled_prompt'])
    def test_89_context_variable_wrong_type(self):
        self.r['prompt_profile']['context_types']['image_ratio']={'type':'integer'};reseal(self.r);self.bad('TYPE_MISMATCH')
    def test_90_unavailable_upstream_task_trace(self):
        host=api.Compiler();a=host.compile_from_upstream('TASK-A',self.r['prompt_profile']);b=host.compile_from_upstream('TASK-B',self.r['prompt_profile']);self.assertEqual(a['task_id'],'TASK-A');self.assertNotEqual(a['input_sha256'],b['input_sha256']);self.assertEqual(a['failure_stage'],'UPSTREAM_READ')
if __name__=='__main__':unittest.main(verbosity=2)
