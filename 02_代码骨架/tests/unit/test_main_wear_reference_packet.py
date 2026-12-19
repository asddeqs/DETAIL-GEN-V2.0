from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from PIL import Image

from ecommerce_visual.entrypoints.main_wear_reference_packet import WearReference, prepare_wear_reference_packet
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity, TaskError


class WearPacketTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.identity = TaskIdentity('HX28','T','R','MAIN','MAIN-01')
        self.refs = []
        for role, use, color in [('product','appearance','blue'),('model','identity','white'),('light','tone','grey')]:
            path = Path(temp.name) / (role + '.png')
            Image.new('RGB',(4,4),color).save(path)
            self.refs.append(WearReference(role,'R1',sha256(path.read_bytes()).hexdigest(),role,(use,),'HX28',path))
        self.facts = dict(task=dict(product_id='HX28',task_id='T',run_id='R',production_line='MAIN',
            image_slot_id='MAIN-01',sku_id=None),status='BLOCKED',blockers=[dict(code='PRODUCT_FACT_REVIEW_REQUIRED')])
        self.template = dict(resource_id='MAIN',version='R02.2',sha256='0'*64)

    def prepare(self):
        return prepare_wear_reference_packet(identity=self.identity,read_references=lambda _: self.refs,
            facts=self.facts,template_ref=self.template)

    def test_three_roles_frozen_and_unapproved_facts_stay_blocked(self):
        result = self.prepare()
        self.assertEqual(result['status'],'REFERENCES_READY')
        self.assertFalse(result['generation_authorized'])
        self.assertEqual(result['blockers'],self.facts['blockers'])
        packet = result['frozen'].read()['inputs']
        self.assertEqual([r['role'] for r in packet['reference_rules']],['product','model','light'])
        self.assertNotIn('local_files',packet)

    def test_missing_model(self):
        self.refs.pop(1)
        with self.assertRaisesRegex(TaskError,'REFERENCE_SCOPE'):
            self.prepare()

    def test_cross_product_and_role_escape(self):
        original = self.refs[0]
        self.refs[0] = replace(original,product_id='HX57')
        with self.assertRaisesRegex(TaskError,'REFERENCE_SCOPE'):
            self.prepare()
        self.refs[0] = replace(original,inherit=('identity',))
        with self.assertRaisesRegex(TaskError,'REFERENCE_SCOPE'):
            self.prepare()

    def test_changed_file_and_wrong_facts(self):
        self.refs[0].path.write_bytes(b'changed')
        with self.assertRaisesRegex(TaskError,'SOURCE_CHANGED'):
            self.prepare()
        self.facts['task']['run_id'] = 'other'
        with self.assertRaisesRegex(TaskError,'TASK_DRIFT'):
            self.prepare()
