"""C01 boundary-only tests. No browser, real engine call or PNG output.

Native Job tests launch only harmless Python workers; protocol dictionaries are
component fixtures, never renderer substitutes or integration evidence.
"""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from ecommerce_visual.production.candidates.main_edge61_contract import (
    Edge61Error, load_contract, sha, digest, decode, runtime_authorization, PROFILE_ID, browser_identity)
from ecommerce_visual.production.candidates.main_edge61_bridge import (
    validate_request, process_edge61, check_render_evidence, canonical, read_worker_reply)
from ecommerce_visual.production.candidates.main_edge61_supervisor import run_worker, _check
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity

REPO = Path(__file__).resolve().parents[3]
ENGINE = REPO / '02_代码骨架/engines/main_gen_edge61_c01'
APPROVAL = REPO / '03_交付产物/MCS_P01_R08_E_IMPLEMENTATION/OWNER_DEVELOPMENT_AUTHORIZATION.json'


class ContractBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='edge61-contract-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'engine'
        shutil.copytree(ENGINE, self.root)
        self.manifest = json.loads((self.root/'compatibility_manifest.json').read_text('utf-8'))
        self.profile = json.loads((self.root/'profile.json').read_text('utf-8'))
        self.pin = sha(self.root/'compatibility_manifest.json')
        self.identity = TaskIdentity('fixture-product', 'fixture-task', 'fixture-run', 'MAIN', 'MAIN-01')

    def error(self, code, fn):
        with self.assertRaises(Edge61Error) as caught: fn()
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def load(self):
        return load_contract(self.root, manifest_sha256=self.pin, approval_path=APPROVAL)

    def repin_manifest(self):
        (self.root/'compatibility_manifest.json').write_text(json.dumps(self.manifest), encoding='utf-8')
        self.pin = sha(self.root/'compatibility_manifest.json')

    def repin_profile(self):
        (self.root/'profile.json').write_text(json.dumps(self.profile), encoding='utf-8')
        self.manifest['profile_sha256'] = sha(self.root/'profile.json'); self.repin_manifest()

    @unittest.skipUnless(os.name == 'nt', 'Read-only Authenticode requires Windows')
    def test_current_browser_file_identity_readonly_not_browser_launch(self):
        info=browser_identity(self.profile)
        self.assertEqual(info['signature'],'Valid')
        self.assertEqual(info['file_version'],'158.0.4370.61')

    def test_valid_snapshot_manifest_and_36_field_profile(self):
        contract, data = self.load()
        self.assertEqual(data['profile']['profile_id'], PROFILE_ID)
        self.assertEqual(len(data['profile']), 36)
        self.assertEqual(contract.verify(), data)

    def test_untrusted_manifest_digest_rejected(self):
        self.pin = '0'*64; self.error('PIN_MISMATCH', self.load)

    def test_manifest_content_change_after_freeze_rejected(self):
        c, _ = self.load(); (self.root/'compatibility_manifest.json').write_text('{}')
        self.error('PIN_MISMATCH', c.verify)

    def test_wrong_runtime_root(self):
        self.error('RUNTIME_ROOT_INVALID', lambda: load_contract(self.root/'missing', manifest_sha256=self.pin, approval_path=APPROVAL))

    def test_portable_review_rejected(self):
        path = self.root.parent/'portable_review'; shutil.copytree(self.root, path)
        self.error('RUNTIME_ROOT_INVALID', lambda: load_contract(path, manifest_sha256=self.pin, approval_path=APPROVAL))

    def test_wrong_engine_id(self):
        self.manifest['engine_id'] = 'MAIN-GEN'; self.repin_manifest()
        self.error('CONTRACT_VERSION_MISMATCH', self.load)

    def test_wrong_version(self):
        self.manifest['version'] = '0.2'; self.repin_manifest()
        self.error('CONTRACT_VERSION_MISMATCH', self.load)

    def test_wrong_contract_id(self):
        self.manifest['contract_id'] = 'legacy'; self.repin_manifest()
        self.error('CONTRACT_VERSION_MISMATCH', self.load)

    def test_source_set_missing(self):
        del self.manifest['source_pins']['api.py']; self.repin_manifest()
        self.error('SOURCE_SET_INVALID', self.load)

    def test_source_set_path_traversal(self):
        self.manifest['source_pins']['../other.py'] = '0'*64; self.repin_manifest()
        self.error('SOURCE_SET_INVALID', self.load)

    def test_original_source_pin_cannot_be_rebased(self):
        self.manifest['original_source_pins']['api.py'] = '0'*64; self.repin_manifest()
        self.error('SOURCE_SET_INVALID', self.load)

    def test_unexpected_executable_file(self):
        (self.root/'modules/unreviewed.py').write_text('raise RuntimeError()')
        self.error('SOURCE_SET_INVALID', self.load)

    def test_unexpected_bytecode(self):
        (self.root/'cached.pyc').write_bytes(b'untrusted')
        self.error('SOURCE_SET_INVALID', self.load)

    def test_source_sha_tamper(self):
        with (self.root/'api.py').open('ab') as f: f.write(b'\n#changed')
        self.error('SOURCE_SHA_MISMATCH', self.load)

    def test_rehash_does_not_allow_changes_to_seven_original_files(self):
        with (self.root/'api.py').open('ab') as f: f.write(b'\n#changed')
        self.manifest['source_pins']['api.py'] = sha(self.root/'api.py'); self.repin_manifest()
        self.error('DIFF_SCOPE_INVALID', self.load)

    def test_rehash_does_not_allow_removed_renderer_guard(self):
        path = self.root/'modules/browser_render.py';raw = path.read_bytes()
        path.write_bytes(raw.replace(b'_require(values == _PROFILE, "PROFILE_MISMATCH")', b'pass'))
        self.manifest['source_pins']['modules/browser_render.py'] = sha(path); self.repin_manifest()
        self.error('DIFF_SCOPE_INVALID', self.load)

    def test_allowed_diff_scope_cannot_expand(self):
        self.manifest['allowed_profile_changes'].append('sandbox'); self.repin_manifest()
        self.error('DIFF_SCOPE_INVALID', self.load)

    def test_profile_byte_sha(self):
        (self.root/'profile.json').write_text('{}'); self.error('PIN_MISMATCH', self.load)

    def test_profile_missing_field(self):
        del self.profile['locale']; self.repin_profile(); self.error('PROFILE_MISMATCH', self.load)

    def test_profile_extra_field(self):
        self.profile['disable_checks'] = True; self.repin_profile(); self.error('PROFILE_MISMATCH', self.load)

    def test_profile_wrong_type(self):
        self.profile['width'] = 800.0; self.repin_profile(); self.error('PROFILE_MISMATCH', self.load)

    def test_old_profile_not_auto_upgraded(self):
        self.profile['browser_version'] = '158.0.4370.45'; self.repin_profile()
        self.error('PROFILE_MISMATCH', self.load)

    def test_browser_sha_cannot_change_with_same_version(self):
        self.profile['browser_sha256'] = '0'*64; self.repin_profile(); self.error('PROFILE_MISMATCH', self.load)

    def test_sandbox_cannot_disable(self):
        self.profile['sandbox'] = False; self.repin_profile(); self.error('PROFILE_MISMATCH', self.load)

    def test_nan_rejected(self):
        self.error('JSON_INVALID', lambda: decode(b'{"x":NaN}'))

    def test_duplicate_json_keys_rejected(self):
        self.error('JSON_DUPLICATE_KEY', lambda: decode(b'{"x":1,"x":2}'))

    def test_missing_approval(self):
        self.error('RESOURCE_UNAVAILABLE', lambda: load_contract(self.root, manifest_sha256=self.pin, approval_path=self.root/'missing.json'))

    def test_wrong_development_approval_digest(self):
        self.manifest['development_approval']['sha256'] = '0'*64; self.repin_manifest()
        self.error('PIN_MISMATCH', self.load)

    def test_development_record_does_not_authorize_browser(self):
        c, _ = self.load()
        self.error('INTEGRATION_NOT_AUTHORIZED', lambda: runtime_authorization(c, APPROVAL, sha(APPROVAL), self.identity))

    def test_fake_contract_object_cannot_skip_verification(self):
        self.error('CONTRACT_INVALID', lambda: runtime_authorization(object(), None, None, self.identity))

    def test_no_runtime_grant(self):
        c, _ = self.load()
        self.error('INTEGRATION_NOT_AUTHORIZED', lambda: runtime_authorization(c, None, None, self.identity))

    def test_dependency_lock_mismatch_before_environment_execution(self):
        c, _ = self.load(); path = self.root.parent/'bad.lock'; path.write_text('fixture')
        self.error('DEPENDENCY_LOCK_MISMATCH', lambda: c.binding(python=Path(sys.executable), dependency_lock_path=path))

    def test_interpreter_sha_mismatch_before_environment_execution(self):
        c, _ = self.load(); path = self.root.parent/'not-python';path.write_text('fixture')
        self.error('PYTHON_SHA_MISMATCH', lambda: c.binding(python=path,
            dependency_lock_path=REPO/'03_交付产物/MCS_P01_R07/candidate_requirements.lock'))

    def test_expired_runtime_grant(self):
        c, _ = self.load(); path = self.root.parent/'expired.json'
        grant={'stage':'REAL_TECHNICAL_INTEGRATION','engine_id':self.manifest['engine_id'],
            'contract_id':self.manifest['contract_id'],'manifest_sha256':self.pin,
            'allow_browser':True,'allow_real_engine':True,'allow_png':True,'allow_production':False,
            'identity':self.identity.to_dict(),'expires_at':(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()}
        path.write_text(json.dumps(grant));self.error('INTEGRATION_NOT_AUTHORIZED',lambda:runtime_authorization(c,path,sha(path),self.identity))

    def test_wrong_runtime_task(self):
        c, _ = self.load(); path = self.root.parent/'wrong-task.json'
        grant={'stage':'REAL_TECHNICAL_INTEGRATION','engine_id':self.manifest['engine_id'],
            'contract_id':self.manifest['contract_id'],'manifest_sha256':self.pin,
            'allow_browser':True,'allow_real_engine':True,'allow_png':True,'allow_production':False,
            'identity':replace(self.identity,run_id='other').to_dict()}
        path.write_text(json.dumps(grant));self.error('INTEGRATION_NOT_AUTHORIZED',lambda:runtime_authorization(c,path,sha(path),self.identity))


    def test_extra_native_module_cannot_shadow_pinned_source(self):
        (self.root/'api.pyd').write_bytes(b'not executable fixture')
        self.error('SOURCE_SET_INVALID', self.load)

    def test_manifest_array_is_not_contract(self):
        (self.root/'compatibility_manifest.json').write_text('[]')
        self.pin=sha(self.root/'compatibility_manifest.json')
        self.error('MANIFEST_INVALID', self.load)

    def grant_fixture(self):
        c,_=self.load(); review=self.root.parent/'review.json'
        review.write_text(json.dumps({'decision':'APPROVED_FOR_TECHNICAL_INTEGRATION','manifest_sha256':self.pin}))
        grant={'stage':'REAL_TECHNICAL_INTEGRATION','engine_id':self.manifest['engine_id'],
            'contract_id':self.manifest['contract_id'],'manifest_sha256':self.pin,
            'allow_browser':True,'allow_real_engine':True,'allow_png':True,'allow_production':False,
            'identity':self.identity.to_dict(),'expires_at':(datetime.now(timezone.utc)+timedelta(minutes=1)).isoformat(),
            'independent_review':{'path':str(review),'sha256':sha(review)}}
        return c,grant

    def test_valid_review_reference_is_schema_only_no_execution(self):
        c,grant=self.grant_fixture();path=self.root.parent/'SCHEMA_FIXTURE_ONLY.json';path.write_text(json.dumps(grant))
        data=runtime_authorization(c,path,sha(path),self.identity)
        self.assertEqual(data['profile']['profile_id'],PROFILE_ID)
        self.assertFalse((self.root/'any.png').exists())

    def test_integer_one_is_not_true_authorization(self):
        c,grant=self.grant_fixture();grant['allow_browser']=1
        path=self.root.parent/'bad-scope.json';path.write_text(json.dumps(grant))
        self.error('INTEGRATION_NOT_AUTHORIZED',lambda:runtime_authorization(c,path,sha(path),self.identity))

    def test_missing_independent_review_blocks_future_grant(self):
        c,grant=self.grant_fixture();del grant['independent_review']
        path=self.root.parent/'bad-review.json';path.write_text(json.dumps(grant))
        self.error('INDEPENDENT_REVIEW_REQUIRED',lambda:runtime_authorization(c,path,sha(path),self.identity))

    def test_changed_review_bytes_rejected(self):
        c,grant=self.grant_fixture();Path(grant['independent_review']['path']).write_text('{}')
        path=self.root.parent/'changed-review.json';path.write_text(json.dumps(grant))
        self.error('PIN_MISMATCH',lambda:runtime_authorization(c,path,sha(path),self.identity))


class RequestBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='edge61-request-test-');self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.identity=TaskIdentity('fixture-product','fixture-task','fixture-run','MAIN','MAIN-01')
        self.photo={'logical_root':'MAIN_PROJECT_ROOT','relative_path':'templates/main/MAIN-01.svg',
                    'template_version':'FIXTURE','template_sha256':'a'*64,'object_id':'photo'}
        self.kwargs=dict(identity=self.identity,expected_product_id='fixture-product',
            pipeline_config={'root_bindings':{},'registered_identities':[self.photo],
            'font_bindings':[],'approved_text_by_identity':[],'output_root':str(self.root)},
            photo_identity=self.photo,image_bytes=b'boundary input only',image_sha256=digest(b'boundary input only'),
            texts=[],filename='not-created.png')
    def error(self, code):
        with self.assertRaises(Edge61Error) as caught: validate_request(**self.kwargs)
        self.assertEqual(caught.exception.code, code)
    def test_valid_request_preserves_parameters_and_never_writes_output(self):
        config,target=validate_request(**self.kwargs)
        self.assertEqual(config,self.kwargs['pipeline_config']);self.assertEqual(target,self.root/'not-created.png')
        self.assertFalse(target.exists())
    def test_wrong_product(self):
        self.kwargs['expected_product_id']='other';self.error('PRODUCT_MISMATCH')
    def test_wrong_business_module(self):
        self.kwargs['identity']=TaskIdentity('fixture-product','t','r','CAROUSEL','CAR-01');self.error('TASK_SLOT_INVALID')
    def test_wrong_image_sha(self):
        self.kwargs['image_sha256']='0'*64;self.error('IMAGE_SHA_MISMATCH')
    def test_cross_slot_template(self):
        self.kwargs['photo_identity']=dict(self.photo,relative_path='templates/carousel/CAR-01.svg');self.error('TEMPLATE_SLOT_MISMATCH')
    def test_path_escape_filename(self):
        self.kwargs['filename']='../out.png';self.error('OUTPUT_NAME_INVALID')
    def test_existing_target_is_not_touched(self):
        target=self.root/'not-created.png';target.mkdir();(target/'sentinel.txt').write_text('keep')
        self.error('OUTPUT_EXISTS');self.assertEqual((target/'sentinel.txt').read_text(),'keep')
    def test_duplicate_identity(self):
        self.kwargs['pipeline_config']['registered_identities'].append(self.photo);self.error('DUPLICATE_BINDING')
    def test_duplicate_text_binding(self):
        self.kwargs['texts']=[{'identity':self.photo,'text':'a'}]*2;self.error('DUPLICATE_BINDING')
    def test_unknown_pipeline_parameter(self):
        self.kwargs['pipeline_config']['unchecked']='x';self.error('PAYLOAD_INVALID')
    def test_unregistered_photo(self):
        self.kwargs['pipeline_config']['registered_identities']=[];self.error('TEMPLATE_BINDING_INVALID')
    def test_personal_user_data_output_forbidden(self):
        path=self.root/'User Data';path.mkdir();self.kwargs['pipeline_config']['output_root']=str(path)
        self.error('OUTPUT_ROOT_INVALID')
    def test_missing_actual_browser_evidence_rejected(self):
        with self.assertRaises(Edge61Error) as caught:check_render_evidence({}, {'browser_version':'158.0.4370.61'})
        self.assertEqual(caught.exception.code,'RENDER_EVIDENCE_MISMATCH')


    def test_malformed_text_payload_has_explicit_code(self):
        self.kwargs['texts']=[{'text':'missing identity'}];self.error('PAYLOAD_INVALID')
    def test_missing_font_identity_has_explicit_code(self):
        self.kwargs['pipeline_config']['font_bindings']=[{}];self.error('PAYLOAD_INVALID')
    def test_return_identity_mismatch(self):
        value={'ok':True,'identity':replace(self.identity,run_id='other').to_dict(),'request_sha256':'a'*64}
        with self.assertRaises(Edge61Error) as caught:
            read_worker_reply(json.dumps(value),identity=self.identity,request_sha256='a'*64)
        self.assertEqual(caught.exception.code,'RETURN_IDENTITY_MISMATCH')
    def test_engine_original_error_and_cleanup_preserved(self):
        value={'ok':False,'message':'ORIGINAL_SENTINEL','error_type':'builtins.ValueError',
               'stage':'render','code':'PROFILE_MISMATCH','cleanup_errors':['original cleanup detail']}
        with self.assertRaises(Edge61Error) as caught:
            read_worker_reply(json.dumps(value),identity=self.identity,request_sha256='a'*64)
        self.assertEqual(caught.exception.code,'ENGINE_FAILURE');self.assertEqual(caught.exception.evidence,value)
    def test_worker_protocol_malformed_json(self):
        with self.assertRaises(Edge61Error) as caught:
            read_worker_reply('not json',identity=self.identity,request_sha256='a'*64)
        self.assertEqual(caught.exception.code,'WORKER_PROTOCOL_INVALID')
    def test_worker_protocol_requires_boolean_ok(self):
        with self.assertRaises(Edge61Error) as caught:
            read_worker_reply('{"ok":1}',identity=self.identity,request_sha256='a'*64)
        self.assertEqual(caught.exception.code,'WORKER_PROTOCOL_INVALID')


@unittest.skipUnless(os.name=='nt','Native Windows Job boundary requires Windows')
class NativeJobBoundaryTests(unittest.TestCase):
    def run_code(self, code, **kwargs):
        return run_worker([sys.executable,'-I','-B','-c',code],{},cwd=Path.cwd(),**kwargs)
    def test_normal_job_assignment_and_empty_cleanup(self):
        r=self.run_code("import json,sys;v=json.load(sys.stdin);print(json.dumps({'received_cancel_token':bool(v['cancel_file'])}))",timeout=5)
        self.assertEqual(r.reason,'NORMAL');self.assertEqual(r.returncode,0);self.assertTrue(r.job_empty_verified)
        self.assertTrue(json.loads(r.stdout)['received_cancel_token']);self.assertTrue(r.owned_processes[0]['created_filetime'])
    def test_worker_failure_reaped(self):
        r=self.run_code("import sys;sys.stderr.write('BOUNDARY_FAILURE');sys.exit(9)",timeout=5)
        self.assertEqual(r.returncode,9);self.assertTrue(r.job_empty_verified);self.assertIn('BOUNDARY_FAILURE',r.stderr)
    def test_hard_timeout_reaps_descendants_without_touching_unrelated_process(self):
        sentinel=subprocess.Popen([sys.executable,'-I','-B','-c','import time;time.sleep(2)'])
        try:
            code="import subprocess,sys,time;subprocess.Popen([sys.executable,'-I','-B','-c','import time;time.sleep(30)']);time.sleep(30)"
            r=self.run_code(code,timeout=.3,cleanup_timeout=.2)
            self.assertEqual(r.reason,'TIMEOUT');self.assertTrue(r.forced_cleanup);self.assertTrue(r.job_empty_verified)
            self.assertGreaterEqual(len(r.owned_processes),2);self.assertIsNone(sentinel.poll())
        finally:sentinel.wait(timeout=5)  # Normal exit only; never terminate outside our Job.
    def test_cooperative_timeout(self):
        code="import json,sys,time;from pathlib import Path;p=Path(json.load(sys.stdin)['cancel_file']);\nwhile not p.exists():time.sleep(.01)\nprint('cooperative-exit')"
        r=self.run_code(code,timeout=.2,cleanup_timeout=2)
        self.assertEqual(r.reason,'TIMEOUT');self.assertFalse(r.forced_cleanup);self.assertEqual(r.returncode,0)
    def test_orphaned_descendant_is_owned_and_reaped(self):
        code="import subprocess,sys;subprocess.Popen([sys.executable,'-I','-B','-c','import time;time.sleep(30)']);print('parent-exit')"
        r=self.run_code(code,timeout=5,cleanup_timeout=2)
        self.assertEqual(r.reason,'ORPHANED_DESCENDANTS');self.assertTrue(r.forced_cleanup);self.assertTrue(r.job_empty_verified)
    def test_output_bound_failure(self):
        r=self.run_code("print('x'*100000)",timeout=5,output_limit=1024)
        self.assertEqual(r.reason,'OUTPUT_LIMIT');self.assertLessEqual(len(r.stdout),1024)
    def test_nonexistent_executable_fails_closed(self):
        with self.assertRaises(Edge61Error) as caught:
            run_worker([str(Path.cwd()/'missing-edge61-worker.exe')],{},cwd=Path.cwd(),timeout=1)
        self.assertEqual(caught.exception.code,'JOB_OPERATION_FAILED')
    def test_invalid_timeout_has_no_worker(self):
        with self.assertRaises(Edge61Error) as caught:self.run_code('raise RuntimeError()',timeout=float('nan'))
        self.assertEqual(caught.exception.code,'WORKER_TIMEOUT_INVALID')
    def test_caller_cannot_supply_cancellation_path(self):
        with self.assertRaises(Edge61Error) as caught:
            run_worker([sys.executable],{'cancel_file':'unauthorized'},cwd=Path.cwd())
        self.assertEqual(caught.exception.code,'WORKER_REQUEST_INVALID')
    def test_job_operation_errors_do_not_fallback_to_global_kill(self):
        with self.assertRaises(Edge61Error) as caught:_check(False,'boundary-fixture')
        self.assertEqual(caught.exception.code,'JOB_OPERATION_FAILED')


if __name__=='__main__':unittest.main(verbosity=2)
