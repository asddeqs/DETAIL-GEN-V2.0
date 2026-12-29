"""Only signed visual values, format stability and previously fixed gates."""
import copy,hashlib,json,unittest
from pathlib import Path
import compiler as api
from support import make,reseal,change
from repair_support import renamed,plan,focus
FIXTURE=Path(__file__).with_name('sign_original_cases.json')
VIS='SLOT-VISUAL_PARAMETER'
class SignNormalizationTests(unittest.TestCase):
    def pair(self):a=renamed(make('CAROUSEL'),1);return a,renamed(a,2)
    def compiled(self,r):o=api.compile_prompt(**r);self.assertEqual(o['compile_status'],'PASS',o['validation_errors']);return o
    def fp(self,r):return self.compiled(r)['carousel_content']['content_fingerprint']
    def different(self,a,b):
        self.assertNotEqual(self.fp(a),self.fp(b));out=api.compile_carousel([a,b]);self.assertEqual(out[0]['compile_status'],'PASS');self.assertIn(out[1]['compile_status'],('PASS','WARNING'));self.assertTrue(out[1]['compiled_prompt']);self.assertFalse(any('duplicate rendered content' in e.get('path','') for e in out[1]['validation_errors']))
    def equal(self,a,b):self.assertEqual(self.fp(a),self.fp(b));out=api.compile_carousel([a,b]);self.assertEqual([r['compile_status'] for r in out],['PASS','FAIL'])
    def original(self,n):
        case=json.loads(FIXTURE.read_bytes())[n];a,b=copy.deepcopy(case['requests']);before=copy.deepcopy([a,b]);self.different(a,b);self.assertEqual([a,b],before)
    def values(self,field,a,b):x,y=self.pair();change(x,VIS,field,a);change(y,VIS,field,b);return x,y
    def test_A01_original_exposure_requests(self):self.original(0)
    def test_A02_original_camera_requests(self):self.original(1)
    def test_B01_signed_one_ev(self):self.different(*self.values('exposure','-1 EV','+1 EV'))
    def test_B02_signed_two_ev(self):self.different(*self.values('exposure','-2 EV','+2 EV'))
    def test_B03_signed_45_degrees(self):self.different(*self.values('camera_angle','-45°','+45°'))
    def test_B04_signed_30_degrees(self):self.different(*self.values('camera_angle','-30°','+30°'))
    def test_B05_other_existing_light_direction(self):self.different(*self.values('light_direction','-15°','+15°'))
    def test_B06_signed_decimal(self):self.different(*self.values('exposure','-0.5 EV','+0.5 EV'))
    def test_B07_magnitude_decimal_not_deleted(self):self.different(*self.values('exposure','-1.5 EV','-15 EV'))
    def test_B08_explicit_plus_not_dropped(self):self.different(*self.values('exposure','+1 EV','1 EV'))
    def test_C01_json_order(self):a,b=self.values('exposure','-1 EV','-1 EV');b['task_context']=dict(reversed(list(b['task_context'].items())));b['slot_inputs']=dict(reversed(list(b['slot_inputs'].items())));self.equal(a,b)
    def test_C02_whitespace(self):self.equal(*self.values('exposure','-1 EV','  -  1   EV  '))
    def test_C03_newlines(self):self.equal(*self.values('camera_angle','-45°','\n - \n 45 \n ° \n'))
    def test_C04_metadata_count(self):a,b=self.pair();b['task_context']['binding_metadata']={'unimportant':[1,2,3]};b['prompt_profile']['context_bindings'].pop('composition');reseal(b);self.equal(a,b)
    def test_C05_source_refs(self):
        a,b=self.pair();item=b['slot_inputs']['SLOT-PRODUCT_CONSTRAINT'];ex=item['exchange'];ex['source_refs'][0]['source_version']='2.0';item['source_refs']=copy.deepcopy(ex['source_refs']);item['input_sha256']=api.digest(ex);self.equal(a,b)
    def test_C06_task_id(self):a,b=self.pair();b=renamed(a,2,image_slot_id=a['task_context']['image_slot_id']);self.equal(a,b)
    def test_C07_image_slot_id(self):a,b=self.pair();b=renamed(a,2,task_id=a['task_context']['task_id']);self.equal(a,b)
    def test_C08_unrendered_random_record(self):a,b=self.pair();b['task_context'].update(record_id='RANDOM-B',created_at='2031-01-01',random_serial='RND-002');self.equal(a,b)
    def test_C09_unicode_minus_format(self):self.equal(*self.values('exposure','-1 EV','− 1 EV'))
    def test_D01_same_field_opposite_sign(self):self.different(*self.values('exposure','-2 EV','+2 EV'))
    def test_D02_field_names_are_bound(self):
        a,b=self.pair();change(a,VIS,'exposure','-1 EV');change(a,VIS,'light_intensity','+1 EV');change(b,VIS,'exposure','+1 EV');change(b,VIS,'light_intensity','-1 EV');self.different(a,b)
    def test_D03_units_not_merged(self):self.different(*self.values('camera_angle','-30°','-30 radians'))
    def test_D04_symbol_units_not_deleted(self):self.different(*self.values('exposure','-2%','-2°'))
    def test_D05_same_number_other_visual_parameter(self):a,b=self.values('exposure','-1 EV','-1 EV');b=plan(b,composition='上方俯视近景');self.different(a,b)
    def test_E01_duplicate_content_still_rejected(self):self.equal(*self.pair())
    def test_E02_add_binding_metadata(self):
        a,b=self.pair();b['task_context']['action']=b['slot_inputs']['SLOT-CHARACTER_ACTION_CONSTRAINT']['exchange']['slot_payload']['pose'];b['prompt_profile']['context_bindings']['action']={'slot_id':'SLOT-CHARACTER_ACTION_CONSTRAINT','field':'pose'};reseal(b);self.equal(a,b)
    def test_E03_selling_points(self):a,b=self.pair();self.assertTrue(all(o['compile_status']=='PASS' for o in api.compile_carousel([plan(a,selling_point='完整轮廓'),plan(b,selling_point='包装数量')])) )
    def test_E04_compositions(self):a,b=self.pair();self.assertTrue(all(o['compile_status']=='PASS' for o in api.compile_carousel([plan(a,composition='平视全景'),plan(b,composition='俯拍局部')])) )
    def test_E05_focus(self):a,b=self.pair();self.assertTrue(all(o['compile_status']=='PASS' for o in api.compile_carousel([focus(a,'完整轮廓'),focus(b,'表面纹理')])) )
    def test_E06_action(self):
        a,b=self.pair()
        for r,value in [(a,'站立举手'),(b,'坐姿屈膝')]:
            p=r['prompt_profile'];r['task_context']['action']=value;p['variables']['sign_action']={'source':'task_context','slot_id':VIS,'field':'action'};p['required_variables'].append('sign_action');p['context_types']['action']={'type':'string'};p['slot_mapping'][VIS]+='\nAction: {{sign_action}}';reseal(r)
        self.assertTrue(all(o['compile_status']=='PASS' for o in api.compile_carousel([a,b])))
    def test_E07_scene(self):
        a,b=self.pair();binding=b['prompt_profile']['context_bindings']['scene'];b['task_context']['scene']='室外林荫道路';change(b,binding['slot_id'],binding['field'],b['task_context']['scene']);self.assertTrue(all(o['compile_status']=='PASS' for o in api.compile_carousel([a,b])))
    def test_E08_sign_direction_changes_fp(self):self.different(*self.values('camera_angle','camera tilt -45 degrees','camera tilt +45 degrees'))
    def test_E09_four_different_images(self):
        base=make('CAROUSEL');items=[plan(renamed(base,i),composition=c,selling_point=s) for i,(c,s) in enumerate(zip(['平视全景','侧面近景','上方俯视','局部放大'],['外观','包装','排列','纹理']))];out=api.compile_carousel(items);self.assertEqual([o['compile_status'] for o in out],['PASS']*4)
    def test_E10_metadata_order(self):a,b=self.pair();b['prompt_profile']['context_bindings']=dict(reversed(list(b['prompt_profile']['context_bindings'].items())));reseal(b);self.equal(a,b)
    def test_E11_stable_digest(self):r=make('CAROUSEL');change(r,VIS,'exposure','-1.5 EV');a=self.compiled(r)['carousel_content'];b=self.compiled(r)['carousel_content'];self.assertEqual(a,b);self.assertEqual(a['content_fingerprint'],hashlib.sha256(json.dumps(a['projection'],ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest())

if __name__=='__main__':unittest.main(verbosity=2)
