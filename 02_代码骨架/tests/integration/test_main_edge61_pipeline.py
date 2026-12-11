"""Real integration suite factory, NEVER auto-enabled by environment variables.

Default discovery runs denial boundary tests only. A separately authorized future
caller must provide a pinned config/grant/review to build the real suite. No real
engine invocation or PNG creation is allowed by the present development grant.
"""
import json
from pathlib import Path
import unittest

from ecommerce_visual.production.candidates.main_edge61_contract import (
    load_contract, sha, Edge61Error, runtime_authorization)
from ecommerce_visual.production.candidates.main_edge61_bridge import process_edge61
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity

REPO=Path(__file__).resolve().parents[3]
ROOT=REPO/'02_代码骨架/engines/main_gen_edge61_c01'
APPROVAL=REPO/'03_交付产物/MCS_P01_R08_E_IMPLEMENTATION/OWNER_DEVELOPMENT_AUTHORIZATION.json'


def authorized_runtime_suite(config_path):
    """Future-only suite, gated before even reading an image or starting a Job."""
    config=json.loads(Path(config_path).read_text('utf-8'))
    contract,_=load_contract(Path(config['engine_root']),manifest_sha256=config['manifest_sha256'],
                             approval_path=Path(config['development_approval_path']))
    identity=TaskIdentity(**config['identity'])
    runtime_authorization(contract,config.get('runtime_approval_path'),
                          config.get('runtime_approval_sha256'),identity)
    def genuine_pipeline():
        image=Path(config['image_path']).read_bytes()
        result=process_edge61(contract,python=config['python'],dependency_lock_path=config['dependency_lock_path'],
            technical_approval_path=config['technical_approval_path'],
            runtime_approval_path=config['runtime_approval_path'],runtime_approval_sha256=config['runtime_approval_sha256'],
            identity=identity,expected_product_id=config['expected_product_id'],pipeline_config=config['pipeline_config'],
            photo_identity=config['photo_identity'],image_bytes=image,image_sha256=config['image_sha256'],
            texts=config['texts'],filename=config['filename'])
        if result['render_evidence']['browser_version_observed']!='158.0.4370.61' or not result['supervision']['job_empty_verified']:
            raise AssertionError('Real runtime/cleanup evidence differs')
        log=Path(config['integration_receipt_path'])
        with log.open('x',encoding='utf-8') as f:json.dump(result,f,ensure_ascii=False,indent=2)
    return unittest.TestSuite([unittest.FunctionTestCase(genuine_pipeline,
        description='Authorized real Edge61 original-algorithm postprocess; not product generation')])


class CurrentDevelopmentGrantDenialTests(unittest.TestCase):
    def test_default_call_cannot_launch_engine_under_development_grant(self):
        contract,_=load_contract(ROOT,manifest_sha256=sha(ROOT/'compatibility_manifest.json'),approval_path=APPROVAL)
        with self.assertRaises(Edge61Error) as caught:
            process_edge61(contract,python='not-used',dependency_lock_path='not-used',
                technical_approval_path='not-used',identity=TaskIdentity('fixture','task','run','MAIN','MAIN-01'))
        self.assertEqual(caught.exception.code,'INTEGRATION_NOT_AUTHORIZED')

    def test_development_record_cannot_be_promoted_by_reusing_its_sha(self):
        contract,_=load_contract(ROOT,manifest_sha256=sha(ROOT/'compatibility_manifest.json'),approval_path=APPROVAL)
        with self.assertRaises(Edge61Error) as caught:
            runtime_authorization(contract,APPROVAL,sha(APPROVAL),TaskIdentity('fixture','task','run','MAIN','MAIN-01'))
        self.assertEqual(caught.exception.code,'INTEGRATION_NOT_AUTHORIZED')


if __name__=='__main__':unittest.main(verbosity=2)
