"""Bounded final-window regressions for the two reviewed defects only."""
import copy,hashlib,json,os,subprocess,sys,unittest
from unittest import mock
import compiler as api
import contracts as co
from support import make,reseal,ROOT
from repair_support import full,renamed,plan,focus

class FinalConvergenceTests(unittest.TestCase):
    def pair(self):a=renamed(make('CAROUSEL'),1);return a,renamed(a,2)
    def compile(self,r):
        o=api.compile_prompt(**r);self.assertIn(o['compile_status'],('PASS','WARNING'),o['validation_errors']);return o
    def fingerprint(self,r):return self.compile(r)['carousel_content']['content_fingerprint']
    def duplicate(self,a,b):
        self.assertEqual(self.fingerprint(a),self.fingerprint(b));out=api.compile_carousel([a,b]);self.assertEqual([x['compile_status'] for x in out],['PASS','FAIL']);self.assertFalse(out[1]['compiled_prompt']);return out
    def distinct(self,a,b):
        self.assertNotEqual(self.fingerprint(a),self.fingerprint(b));out=api.compile_carousel([a,b]);self.assertEqual([x['compile_status'] for x in out],['PASS','PASS']);return out
    def bad(self,r):
        o=api.compile_prompt(**r);self.assertIn(o['compile_status'],('FAIL','BLOCKED'));self.assertFalse(o['compiled_prompt']);self.assertTrue(o['validation_errors']);return o
    def legal_task(self,r):r['task_context']['compile_slots']=list(r['prompt_profile']['compile_slots']);return r
    def test_carousel_01_task_identity(self):a,b=self.pair();b=renamed(a,2,image_slot_id=a['task_context']['image_slot_id']);self.duplicate(a,b)
    def test_carousel_02_record_identity(self):a,b=self.pair();b['task_context']['record_id']='SIM-RECORD-B';self.duplicate(a,b)
    def test_carousel_03_image_identity(self):a,b=self.pair();b=renamed(a,2,task_id=a['task_context']['task_id']);self.duplicate(a,b)
    def test_carousel_04_add_binding_metadata(self):
        a,b=self.pair();b['task_context']['binding_metadata']={'debug':'extra','sequence':99};b['task_context']['action']=b['slot_inputs']['SLOT-CHARACTER_ACTION_CONSTRAINT']['exchange']['slot_payload']['pose'];b['prompt_profile']['context_bindings']['action']={'slot_id':'SLOT-CHARACTER_ACTION_CONSTRAINT','field':'pose'};reseal(b);self.duplicate(a,b)
    def test_carousel_05_delete_binding_metadata(self):a,b=self.pair();del b['prompt_profile']['context_bindings']['composition'];reseal(b);self.duplicate(a,b)
    def test_carousel_06_reorder_metadata_and_fields(self):
        a,b=self.pair();p=b['prompt_profile']
        for key in ('context_bindings','variables','slot_mapping','field_types'):p[key]=dict(reversed(list(p[key].items())))
        b['task_context']=dict(reversed(list(b['task_context'].items())));b['slot_inputs']=dict(reversed(list(b['slot_inputs'].items())));reseal(b);self.duplicate(a,b)
    def test_carousel_07_unmeaningful_random(self):a,b=self.pair();b['task_context']['random_serial']='RANDOM-ONLY-CHANGED';self.duplicate(a,b)
    def test_carousel_08_source_refs_only(self):
        a,b=self.pair();sid='SLOT-PRODUCT_CONSTRAINT';item=b['slot_inputs'][sid];ex=item['exchange']
        for field in ('source_refs','inherited_data'):
            for ref in ex[field]:ref['source_version']='2.0'
        item['source_refs']=copy.deepcopy(ex['source_refs']);item['input_sha256']=co.digest(ex);self.duplicate(a,b)
    def test_carousel_09_selling_point_id_only(self):a,b=self.pair();a['task_context']['selling_point_id']='ID-A';b['task_context']['selling_point_id']='ID-B';self.duplicate(a,b)
    def test_carousel_10_composition_id_only(self):a,b=self.pair();a['task_context']['composition_id']='ID-A';b['task_context']['composition_id']='ID-B';self.duplicate(a,b)
    def test_carousel_11_real_selling_point(self):a,b=self.pair();self.distinct(plan(a,selling_point='整体外观展示'),plan(b,selling_point='展示包装数量'))
    def test_carousel_12_real_composition(self):a,b=self.pair();self.distinct(plan(a,composition='平视完整全景'),plan(b,composition='上方俯拍局部近景'))
    def test_carousel_13_real_focus(self):a,b=self.pair();self.distinct(focus(a,'完整轮廓'),focus(b,'边缘纹理'))
    def test_carousel_14_real_action(self):
        a,b=self.pair()
        for r,value in [(a,'站立展示'),(b,'坐姿屈膝展示')]:
            p=r['prompt_profile'];sid='SLOT-CHARACTER_ACTION_CONSTRAINT';r['task_context']['action']=value;p['variables']['final_action']={'source':'task_context','slot_id':sid,'field':'action'};p['required_variables'].append('final_action');p['context_types']['action']={'type':'string'};p['slot_mapping'][sid]+='\nAction: {{final_action}}';reseal(r)
        self.distinct(a,b)
    def test_carousel_15_real_scene(self):
        a,b=self.pair();p=b['prompt_profile'];binding=p['context_bindings']['scene'];b['task_context']['scene']='室外公园道路';item=b['slot_inputs'][binding['slot_id']];item['exchange']['slot_payload'][binding['field']]=b['task_context']['scene'];item['input_sha256']=co.digest(item['exchange']);self.distinct(a,b)
    def test_carousel_16_effective_prompt_literal(self):
        a,b=self.pair();b['prompt_profile']['slot_mapping']['SLOT-VISUAL_PARAMETER']+='\nAdd a soft diagonal background pattern.';reseal(b);self.assertNotEqual(self.fingerprint(a),self.fingerprint(b));out=api.compile_carousel([a,b]);self.assertEqual(out[1]['compile_status'],'WARNING');self.assertEqual(out[1]['content_independence_status'],'NEEDS_REVISION')
    def test_carousel_17_four_genuine_images_shared_facts(self):
        base=make('CAROUSEL');items=[plan(renamed(base,i),composition=c,selling_point=s) for i,(c,s) in enumerate(zip(['平视','俯拍','侧拍','局部近景'],['外观','包装','轮廓','纹理']))];out=api.compile_carousel(items);self.assertEqual([x['compile_status'] for x in out],['PASS']*4);self.assertEqual(len({x['carousel_content']['content_fingerprint'] for x in out}),4);self.assertTrue(all(x['slot_inputs']['SLOT-PRODUCT_CONSTRAINT']['exchange']['slot_payload']==items[0]['slot_inputs']['SLOT-PRODUCT_CONSTRAINT']['exchange']['slot_payload'] for x in items))
    def test_carousel_18_batch_duplicate(self):a,b=self.pair();self.duplicate(a,b)
    def test_carousel_19_isolated_failure(self):
        a,b=self.pair();b=plan(b,composition='独立俯拍');bad=renamed(a,3);bad['slot_inputs'].pop('SLOT-STYLE_CONFIRMATION');out=api.compile_carousel([a,bad,b]);self.assertEqual([x['compile_status'] for x in out],['PASS','FAIL','PASS'])
    def test_carousel_20_repeat_in_fresh_process(self):
        code="import sys;sys.path.insert(0,'tests');from support import make;from compiler import compile_prompt;print(compile_prompt(**make('CAROUSEL'))['carousel_content']['content_fingerprint'])";cmd=[sys.executable,'-B','-c',code];env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8');a=subprocess.check_output(cmd,cwd=ROOT,env=env);b=subprocess.check_output(cmd,cwd=ROOT,env=env);self.assertEqual(a,b);self.assertRegex(a.decode().strip(),'^[0-9a-f]{64}$')
    def test_carousel_21_projection_canonical_identity(self):
        r=make('CAROUSEL');c=self.compile(r)['carousel_content'];self.assertEqual(c['projection']['projection_type'],'CarouselContentProjection');self.assertEqual(c['content_fingerprint'],hashlib.sha256(json.dumps(c['projection'],ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest());self.assertNotIn('binding_metadata',json.dumps(c['projection']));r['task_context']['image_ratio']='4:3';self.assertNotEqual(c['content_fingerprint'],self.fingerprint(r))
    def test_carousel_22_single_batch_boundary(self):
        a,b=self.pair();single=self.compile(a);self.assertNotIn('content_independence_status',single);self.assertEqual(single['carousel_content']['comparison_scope'],'SINGLE_IMAGE_ONLY_BATCH_NOT_CHECKED');self.assertEqual(api.compile_carousel([a])[0]['compiled_prompt'],single['compiled_prompt'])
    def test_profile_01_valid_without_task(self):self.assertEqual(self.compile(make())['compile_status'],'PASS')
    def test_profile_02_valid_with_task(self):r=self.legal_task(make());r['task_context']['compile_slots'].reverse();self.assertEqual(self.compile(r)['compile_status'],'PASS')
    def test_profile_03_invalid_with_valid_task(self):r=self.legal_task(make());r['prompt_profile']['compile_slots']=['BAD'];reseal(r);self.bad(r)
    def test_profile_04_duplicate_with_valid_task(self):r=self.legal_task(make());r['prompt_profile']['compile_slots']*=2;reseal(r);self.bad(r)
    def test_profile_05_unknown_with_valid_task(self):r=self.legal_task(make());r['prompt_profile']['compile_slots'].append('UNKNOWN');reseal(r);self.bad(r)
    def test_profile_06_missing_required_with_valid_task(self):r=self.legal_task(make());r['prompt_profile']['compile_slots'].pop();reseal(r);self.bad(r)
    def test_profile_07_bad_variable_mapping(self):r=self.legal_task(make());v=next(iter(r['prompt_profile']['variables']));r['prompt_profile']['variables'][v]['slot_id']='UNKNOWN';reseal(r);self.bad(r)
    def test_profile_08_bad_template_contract(self):r=self.legal_task(make());del r['prompt_profile']['template_version'];reseal(r);self.bad(r)
    def test_profile_09_profile_and_task_both_bad(self):r=make();r['prompt_profile']['compile_slots']=['BAD'];r['task_context']['compile_slots']=['OTHER'];reseal(r);o=self.bad(r);self.assertIn('prompt_profile.compile_slots',o['validation_errors'][0]['path'])
    def test_profile_10_task_duplicate(self):r=self.legal_task(make());r['task_context']['compile_slots']*=2;self.bad(r)
    def test_profile_11_task_unknown(self):r=self.legal_task(make());r['task_context']['compile_slots'].append('UNKNOWN');self.bad(r)
    def test_profile_12_task_missing_required(self):r=self.legal_task(make());r['task_context']['compile_slots'].pop();self.bad(r)
    def test_profile_13_reverse_actual_prompt(self):
        r=self.legal_task(make());r['task_context']['compile_slots'].reverse();o=self.compile(r);rows={x['slot_id']:x for x in o['slot_reports']};self.assertEqual(o['compiled_prompt'],'\n\n'.join(rows[s]['slot_name']+'\n'+rows[s]['compiled_text'] for s in r['task_context']['compile_slots']))
    def test_profile_14_custom_actual_prompt(self):
        r=self.legal_task(make());ids=r['task_context']['compile_slots'];r['task_context']['compile_slots']=ids[2:]+ids[:2];o=self.compile(r);rows={x['slot_id']:x for x in o['slot_reports']};positions=[o['compiled_prompt'].index(rows[s]['slot_name']+'\n') for s in r['task_context']['compile_slots']];self.assertEqual(positions,sorted(positions))
    def test_profile_15_required_variable_independent(self):
        r=self.legal_task(make());p=r['prompt_profile'];sid='SLOT-PRODUCT_CONSTRAINT';name=next(v for v in p['required_variables'] if p['variables'][v]['slot_id']==sid);p['slot_mapping'][sid]=p['slot_mapping'][sid].replace('{{'+name+'}}','');reseal(r);self.bad(r)
    def test_profile_16_missing_native_slot_identity(self):r=self.legal_task(make());r['prompt_profile']['slot_mapping'].pop('SLOT-FINAL_IMAGE_OUTPUT');reseal(r);self.bad(r)
    def test_profile_17_direct_profile_preflight(self):
        r=make();p=r['prompt_profile'];p['compile_slots']=['BAD'];reseal(r)
        with self.assertRaises(co.InputError):co.validate_profile(p)
    def test_profile_18_no_task_processing_before_profile_valid(self):
        r=self.legal_task(make());r['prompt_profile']['compile_slots']=['BAD'];reseal(r)
        with mock.patch.object(api,'_compilation_order',wraps=api._compilation_order) as order:self.bad(r);order.assert_not_called()

if __name__=='__main__':unittest.main(verbosity=2)
