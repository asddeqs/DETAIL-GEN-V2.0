import hashlib
import json
import sys
import unittest
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

import sample
from ecommerce_visual.production.main.prompt_r01 import assembly, mapping, registry
from ecommerce_visual.production.main.prompt_r01.modules import marketing
from ecommerce_visual.product_facts.core import ProductFactError
from ecommerce_visual.product_facts.task_facts import TaskFactRequirements
from ecommerce_visual.production.main.prompt_r01.native import compile_native
from ecommerce_visual.production.main.prompt_r01.upstream import PreviewSource
from ecommerce_visual.production.main.prompt_r01.registry import Blocked, encode, digest, invoke, load


class Modules(unittest.TestCase):
    def packet(self, scene='ordinary'):
        t, source = sample.prepare(self, scene)
        return t, source.read(t)

    def render(self,t,p,**options):
        return assembly.assemble(t,PreviewSource(encode(p)),**options)

    def test_registry(self):
        self.assertEqual(list(registry.REGISTRY),[f'M{i:02}' for i in range(1,11)])
        for spec in registry.REGISTRY.values():
            self.assertEqual(set(dict(spec.input_schema)),set(spec.required_fields+spec.optional_fields))
            self.assertIsInstance(spec.priority,int)
            self.assertTrue(spec.export()['slots'])
        with self.assertRaises(TypeError):
            registry.REGISTRY['M02']=None

    def test_single_task(self):
        t,_=self.packet()
        self.assertEqual(invoke('M01',t,{})['task']['production_line'],'MAIN')
        del t['sku_id']
        self.assertNotIn('sku_id',invoke('M01',t,{})['task'])

    def test_optional_defaults(self):
        self.assertEqual(invoke('M06',{'scene':'窗边'},{'M01':{}})['environment'],
                         dict(scene='窗边',elements=[],exclude=[]))

    def test_no_direct_slot(self):
        t,p=self.packet()
        t['slot_inputs']={}
        with self.assertRaisesRegex(Blocked,'UNKNOWN_FIELD'):
            self.render(t,p)

    def test_no_task_drift(self):
        t,p=self.packet()
        t['task_id']='ANOTHER'
        with self.assertRaisesRegex(Blocked,'TASK_DRIFT'):
            self.render(t,p)

    def test_cross_line(self):
        t,p=self.packet()
        t['image_slot_id']='CAR-01'
        with self.assertRaisesRegex(Blocked,'MAIN_ONLY'):
            self.render(t,p)

    def test_ratio(self):
        t,p=self.packet()
        t['width']=799
        with self.assertRaisesRegex(Blocked,'CANVAS_RATIO'):
            self.render(t,p)

    def test_missing_task_field(self):
        t,p=self.packet()
        del t['purpose']
        with self.assertRaisesRegex(Blocked,'purpose'):
            self.render(t,p)

    def test_absent_module(self):
        t,p=self.packet('wear')
        del p['inputs']['M05']
        with self.assertRaisesRegex(Blocked,'MISSING_MODULE M05'):
            self.render(t,p)

    def test_switch(self):
        self.assertNotIn('M08',load('ordinary'))
        self.assertIn('M06',load('ordinary',['M06']))
        with self.assertRaisesRegex(Blocked,'REQUIRED_MODULE'):
            load('function',disabled=['M08'])
        with self.assertRaisesRegex(Blocked,'MODULE_SWITCH'):
            load('wear',['M11'])

    def test_no_bypass_hard_rule(self):
        t,p=self.packet()
        with self.assertRaisesRegex(Blocked,'LOCKED_RULES'):
            self.render(t,p,disable=['M09'])

    def test_data_isolation(self):
        t,p=self.packet('wear')
        before=deepcopy(p)
        outputs=self.render(t,p)['module_outputs']
        outputs['M04']['display']['emphasis'].clear()
        self.assertEqual(p,before)
        self.assertEqual(outputs['M02']['facts']['key_structures'],['袋身','隔层'])

    def test_scope(self):
        t,p=self.packet()
        p['inputs']['M09']['rules'].append(dict(rule_id='EDIT',scope='edit/left',target='scene',text='局部移除杯子'))
        self.assertNotIn('局部移除杯子',self.render(t,p)['final_prompt'])
        t['edit_scope']=p['task']['edit_scope']='left'
        self.assertIn('局部移除杯子',self.render(t,p)['final_prompt'])

    def test_reference_permission(self):
        t,p=self.packet()
        p['inputs']['M03']['references'][1]['inherit']=['structure']
        with self.assertRaisesRegex(Blocked,'REFERENCE_SCOPE'):
            self.render(t,p)

    def test_conflicting_reference(self):
        t,p=self.packet()
        refs=p['inputs']['M03']['references']
        refs.append(dict(refs[0],role='base',inherit=['crop']))
        with self.assertRaisesRegex(Blocked,'REFERENCE_COLLISION'):
            self.render(t,p)

    def test_wrong_product_bytes(self):
        t,p=self.packet()
        p['inputs']['M03']['references'][0]['sha256']='0'*64
        with self.assertRaisesRegex(Blocked,'PRODUCT_REFERENCE'):
            self.render(t,p)

    def test_repeated(self):
        t,p=self.packet('marketing')
        result=self.render(t,p)
        for mid,field in [('M03','references'),('M04','emphasis'),('M08','points'),('M09','rules')]:
            p['inputs'][mid][field]*=2
        again=self.render(t,p,enable=['M08','M08'])
        self.assertEqual(result['final_prompt'],again['final_prompt'])
        self.assertEqual(len(again['modules']),len(result['modules']))

    def test_no_mutated_master(self):
        t,p=self.packet()
        p['inputs']['M02']['product']['master']['verified_facts']['color']='白色'
        with self.assertRaisesRegex(Blocked,'PRODUCT_DRIFT'):
            self.render(t,p)

    def test_no_unverified_material(self):
        t,p=self.packet('material')
        master=p['inputs']['M02']['product']['master']
        master['fact_states']['materials']='UNVERIFIED'
        master['snapshot_sha256']=digest({k:v for k,v in master.items() if k!='snapshot_sha256'})
        with self.assertRaisesRegex(Blocked,'UNVERIFIED'):
            self.render(t,p)

    def test_priority(self):
        t,p=self.packet()
        p['inputs']['M07']['visual']['parameters']['material_rendering']='金属'
        with self.assertRaisesRegex(Blocked,'M02 > M07 HARD_FACT_LOCK'):
            self.render(t,p)

    def test_visual_source(self):
        t,p=self.packet()
        p['inputs']['M07']['visual']['snapshot']['parameter_values']['camera.iso']=[800,None]
        with self.assertRaisesRegex(Blocked,'VISUAL_SOURCE'):
            self.render(t,p)

    def test_locked_person(self):
        t,p=self.packet('wear')
        p['inputs']['M04']['relation']='改成手提'
        with self.assertRaisesRegex(Blocked,'LOCKED_RELATION'):
            self.render(t,p)

    def test_environment_conflict(self):
        t,p=self.packet('wear')
        p['inputs']['M06']['elements']=['杂物']
        with self.assertRaisesRegex(Blocked,'SCENE_CONFLICT'):
            self.render(t,p)

    def test_marketing_minimum(self):
        t,p=self.packet('marketing')
        result=self.render(t,p)
        self.assertEqual(result['positive'][mapping.COPY]['subheadline'],'分类放，取用好找')
        for row in result['claims']:
            self.assertEqual(row['status'],'DRAFT')
            self.assertEqual(row['ref'],result['evidence']['master'])
            self.assertEqual(row['field_sha256'],digest(sample.MASTER[row['field']]))

    def test_no_unverified_claim(self):
        t,p=self.packet('marketing')
        p['inputs']['M08']['points']=['临床效果']
        with self.assertRaisesRegex(Blocked,'CLAIM_UNSUPPORTED'):
            self.render(t,p)

    def test_no_free_copy(self):
        t,p=self.packet('marketing')
        p['inputs']['M08']['layout']['headline']='未经证实的数字'
        with self.assertRaisesRegex(Blocked,'UNKNOWN_FIELD'):
            self.render(t,p)

    def test_copy_drift(self):
        t,p=self.packet('marketing')
        result=self.render(t,p)
        rows=result['claims']
        rows[0]['benefit']='百分百保证'
        with self.assertRaisesRegex(Blocked,'CLAIM_EVIDENCE'):
            marketing.verify(rows,marketing.write(rows),result['module_outputs']['M02'])

    def test_fact_gate(self):
        self.assertIn('material',TaskFactRequirements.required('MATERIAL_FEATURE'))
        self.assertIn('color',TaskFactRequirements.required('MAIN_COLOR'))
        with self.assertRaises(ProductFactError):
            TaskFactRequirements().evaluate({},'MAIN')

    def test_native_gate_fails_closed(self):
        with self.assertRaisesRegex(ProductFactError,'DEPENDENCY_PIN_MISMATCH') as err:
            sample.prepare(self,rehearsal=False)
        print('Native upstream non-admission:',err.exception,file=sys.stderr)

    def test_module_version_trace(self):
        t,p=self.packet()
        before=self.render(t,p)
        old=registry.REGISTRY['M04']
        changed=dict(registry.REGISTRY,M04=replace(old,module_version='1.0.1'))
        with patch.object(registry,'REGISTRY',changed),patch.object(assembly,'REGISTRY',changed),patch(
                'ecommerce_visual.production.main.prompt_r01.modules.output.REGISTRY',changed):
            after=self.render(t,p)
        self.assertEqual(before['prompt_fingerprint'],after['prompt_fingerprint'])
        self.assertNotEqual(before['assembly_trace_sha256'],after['assembly_trace_sha256'])
        self.assertNotEqual(before['native']['input_sha256'],after['native']['input_sha256'])
        self.assertEqual([r['module_id'] for r,s in zip(before['modules'],after['modules']) if r!=s],
                         ['M04','M10'])

    def test_scene_only_delta(self):
        t,p=self.packet('wear')
        before=self.render(t,p)
        p['inputs']['M06']['elements']=['窗台']
        after=self.render(t,p)
        self.assertEqual([k for k,v in before['positive'].items() if v!=after['positive'][k]], [mapping.VISUAL])
        self.assertNotEqual(before['prompt_fingerprint'],after['prompt_fingerprint'])

    def test_native_compatibility(self):
        mapping.verify()
        example=json.loads((mapping.FROZEN/'examples/MAIN_zh.json').read_bytes())
        self.assertEqual(compile_native(example)['compiled_prompt_sha256'],
                         'b070bdc1e1c1ed06e6aefd0ec906df0a778191ceb8b58b2486002750f8b93d12')

    def test_frozen_drift(self):
        with patch.object(mapping,'PINS',{'compiler.py':'0'*64}), self.assertRaisesRegex(ValueError,'FROZEN_DRIFT'):
            mapping.verify()


def scenario_test(scene):
    def test(self):
        t,p=self.packet(scene)
        result=self.render(t,p)
        native=result['native']
        self.assertEqual(native['compile_status'],'PASS')
        self.assertFalse(result['production_authorized'])
        self.assertEqual(native['production_line'],'MAIN')
        self.assertEqual(native['order_trace']['final_prompt_slot_order'],list(mapping.OWNERS)[:6])
        self.assertEqual(len(native['slot_reports']),8)
        self.assertEqual(set(native['slot_inputs']),set(mapping.OWNERS))
        self.assertIsNone(native['slot_inputs'][mapping.TEXT]['exchange'])
        self.assertIsNone(native['slot_inputs'][mapping.FINAL]['exchange'])
        self.assertEqual(hashlib.sha256(result['final_prompt'].encode()).hexdigest(),result['prompt_fingerprint'])
        self.assertNotIn('carousel_content',native)
        self.assertEqual('M05' in result['module_outputs'],scene=='wear')
        self.assertEqual('M08' in result['module_outputs'],scene in ('marketing','material','function','multi'))
        self.assertIn('禁止增减隔层',result['final_prompt'])
    return test


for scene in registry.SCENES:
    setattr(Modules,'test_scene_'+scene,scenario_test(scene))
