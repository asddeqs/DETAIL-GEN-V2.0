"""G2 harmless owned-Job integration and performance; never browser/PNG."""
import ast
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from ecommerce_visual.production.candidates.main_edge61_contract import load_contract,sha,Edge61Error,CONTRACT_ID
from ecommerce_visual.production.candidates.main_edge61_supervisor import run_worker,_run_supervised,_kernel
from ecommerce_visual.production.candidates.main_edge61_bridge import read_worker_reply,_with_job_evidence
from test_main_job_observer import ENGINE,REPO,HARMLESS_WORKER,harmless_request,observation

APPROVAL=REPO/'03_交付产物/MCS_P01_R08_G2_IMPLEMENTATION/OWNER_DEVELOPMENT_AUTHORIZATION.json'
REQUIRED={'job_id','worker_pid','worker_create_time','descendant_processes','job_members','exit_status','cleanup_started_at',
          'cleanup_finished_at','cleanup_result','cleanup_errors','manual_reconciliation_required'}
PERFORMANCE=[]
JOB_AUDITS=[]

def harmless_run(count=2,code=HARMLESS_WORKER,timeout=90,cleanup_timeout=5,kernel_factory=None):
    request=harmless_request()
    command=[sys.executable,'-I','-B',*(['-O'] if sys.flags.optimize else []),'-c',code,str(ENGINE),str(count)]
    kwargs={'cwd':ENGINE,'timeout':timeout,'cleanup_timeout':cleanup_timeout,'observation':observation(request)}
    if kernel_factory:
        result=_run_supervised(command,request,**kwargs,kernel_factory=kernel_factory)
    else:result=run_worker(command,request,**kwargs)
    JOB_AUDITS.append(result.supervision)
    return result


class ContractAndSourceTests(unittest.TestCase):
    def load(self):return load_contract(ENGINE,manifest_sha256=sha(ENGINE/'compatibility_manifest.json'),approval_path=APPROVAL)
    def test_c02_manifest_36_profile(self):
        c,d=self.load();self.assertEqual(d['manifest']['contract_id'],'MAIN-EDGE61-CONTRACT-C02');self.assertEqual(len(d['profile']),36)
    def test_c01_profile_bytes_unchanged(self):
        self.assertEqual((ENGINE/'profile.json').read_bytes(),(ENGINE.parent/'main_gen_edge61_c01/profile.json').read_bytes())
    def test_six_sources_byte_identical(self):
        for name in ('api.py','modules/template_io.py','modules/image_fill.py','modules/text_fill.py','modules/composition.py','modules/png_output.py'):
            self.assertEqual((ENGINE/name).read_bytes(),(ENGINE.parent/'main_gen_edge61_c01'/name).read_bytes())
    def test_original_c01_browser_hash_preserved(self):
        self.assertEqual(sha(ENGINE.parent/'main_gen_edge61_c01/modules/browser_render.py'),'a319c174bcbd72819c40d2de61c15a1ab26d762b1dc62e04294db70b1d38ca5f')
    def test_sandbox_and_render_algorithms_unchanged(self):
        def nodes(root):return {n.name:n for n in ast.parse((root/'modules/browser_render.py').read_bytes()).body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
        old=nodes(ENGINE.parent/'main_gen_edge61_c01');new=nodes(ENGINE)
        for name in ('_sandbox','_frame','_inputs','_load_resources','_verify_dom','_take_samples'):
            self.assertEqual(ast.dump(old[name]),ast.dump(new[name]))
    def test_playwright_launch_call_unchanged(self):
        def call(root):
            return [ast.dump(n) for n in ast.walk(ast.parse((root/'modules/browser_render.py').read_bytes())) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='launch_persistent_context']
        self.assertEqual(call(ENGINE),call(ENGINE.parent/'main_gen_edge61_c01'))
    def test_runtime_grant_still_required_before_any_job(self):
        from ecommerce_visual.production.candidates.main_edge61_bridge import process_edge61
        from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
        c,_=self.load()
        with self.assertRaises(Edge61Error) as e:process_edge61(c,python='unused',dependency_lock_path='unused',technical_approval_path='unused',identity=TaskIdentity('TEST_ONLY','task','run','MAIN','MAIN-01'))
        self.assertEqual(e.exception.code,'INTEGRATION_NOT_AUTHORIZED')
    def test_modified_source_rejected_even_if_manifest_rehashed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'engine';shutil.copytree(ENGINE,root)
            path=root/'functions.py';path.write_bytes(path.read_bytes()+b'\n# unapproved\n')
            m=json.loads((root/'compatibility_manifest.json').read_bytes());m['source_pins']['functions.py']=sha(path)
            (root/'compatibility_manifest.json').write_text(json.dumps(m),encoding='utf-8')
            with self.assertRaises(Edge61Error) as e:load_contract(root,manifest_sha256=sha(root/'compatibility_manifest.json'),approval_path=APPROVAL)
            self.assertEqual(e.exception.code,'DIFF_SCOPE_INVALID')


@unittest.skipUnless(os.name=='nt','Native Windows Job required')
class OwnedObserverTests(unittest.TestCase):
    def test_native_complete_metadata_and_fresh_cleanup(self):
        r=harmless_run(3);data=json.loads(r.stdout);self.assertTrue(all(x['metadata_complete'] for x in data['samples']))
        self.assertEqual([x['sequence'] for x in data['client_evidence']],[1,2,3]);self.assertEqual(data['samples'][-1]['phase'],'cleanup')
        self.assertEqual(r.supervision['observer']['state'],'STOPPED');self.assertEqual(r.supervision['job_members'],[])
        self.assertTrue(REQUIRED<=r.supervision.keys())
    def test_worker_exception_keeps_cleanup_evidence(self):
        r=harmless_run(code='raise RuntimeError("TEST_ONLY_WORKER_FAILURE")')
        self.assertNotEqual(r.returncode,0);self.assertTrue(REQUIRED<=r.supervision.keys());self.assertEqual(r.supervision['cleanup_result'],'VERIFIED_EMPTY')
    def test_protocol_error_keeps_job_evidence(self):
        r=harmless_run(code='print("TEST_ONLY_INVALID_PROTOCOL")')
        with self.assertRaises(Edge61Error) as e:
            _with_job_evidence(r,Path(tempfile.gettempdir())/'TEST_ONLY_NOT_CREATED.dat',lambda _:read_worker_reply(r.stdout,identity=None,request_sha256='a'*64))
        self.assertEqual(e.exception.code,'WORKER_PROTOCOL_INVALID');self.assertTrue(REQUIRED<=e.exception.evidence['supervision'].keys())
    def test_job_assignment_failure_blocks_broker_resume(self):
        class FailAssignment:
            def __init__(self):self.k=_kernel()
            def __getattr__(self,n):return getattr(self.k,n)
            def AssignProcessToJobObject(self,*args):return 0
        with self.assertRaises(Edge61Error) as e:harmless_run(kernel_factory=FailAssignment)
        audit=e.exception.evidence['supervision'];JOB_AUDITS.append(audit)
        self.assertFalse(audit['worker_resumed']);self.assertTrue(REQUIRED<=audit.keys())
    def test_state_audit_write_failure_blocks_worker_resume(self):
        request=harmless_request();seen=[]
        def sink(audit):
            seen.append(audit)
            if audit.get('worker_pid'):raise OSError('TEST_ONLY_PERSISTENCE_FAILURE')
        with self.assertRaises(Edge61Error) as e:
            run_worker([sys.executable,'-I','-B','-c','print("MUST_NOT_RUN")'],request,cwd=ENGINE,observation=observation(request),audit_sink=sink)
        audit=e.exception.evidence['supervision'];JOB_AUDITS.append(audit)
        self.assertFalse(audit['worker_resumed']);self.assertIn('TEST_ONLY_PERSISTENCE_FAILURE',str(e.exception))
    def test_outer_budget_cannot_be_increased(self):
        with self.assertRaises(Edge61Error) as e:harmless_run(timeout=91)
        self.assertIn('WORKER_TIMEOUT_INVALID',str(e.exception))
    def test_cleanup_budget_cannot_be_increased(self):
        with self.assertRaises(Edge61Error) as e:harmless_run(cleanup_timeout=6)
        self.assertIn('WORKER_TIMEOUT_INVALID',str(e.exception))
    def test_nonce_mismatch_blocks_observation(self):
        code=HARMLESS_WORKER.replace("client=ProcessObserver(r.pop('process_observer_transport'),", "t=r.pop('process_observer_transport');t['binding']['nonce']='f'*32\nclient=ProcessObserver(t,")
        try:
            r=harmless_run(code=code);audit=r.supervision;self.assertNotEqual(r.returncode,0)
        except Edge61Error as e:audit=e.evidence['supervision'];JOB_AUDITS.append(audit)
        self.assertIn('binding',audit['observer']['server_error'].lower());self.assertTrue(REQUIRED<=audit.keys())
    def test_snapshot_audit_failure_never_replies_success(self):
        request=harmless_request();seen=[]
        def sink(audit):
            if audit.get('observer',{}).get('snapshots'):
                seen.append(audit);raise OSError('TEST_ONLY_SNAPSHOT_AUDIT_FAILURE')
        with self.assertRaises(Edge61Error) as e:
            run_worker([sys.executable,'-I','-B','-c',HARMLESS_WORKER,str(ENGINE),'2'],request,cwd=ENGINE,
                       observation=observation(request),audit_sink=sink)
        a=e.exception.evidence['supervision'];JOB_AUDITS.append(a)
        self.assertTrue(seen);self.assertTrue(REQUIRED<=a.keys());self.assertIn('SNAPSHOT_AUDIT_FAILURE',str(e.exception))
    def test_query_native_failure_never_returns_empty_success(self):
        class DenyImageQuery:
            def __init__(self):
                self.k=_kernel();self.QueryFullProcessImageNameW=lambda *args:0
            def __getattr__(self,n):return getattr(self.k,n)
        r=harmless_run(kernel_factory=DenyImageQuery)
        self.assertNotEqual(r.returncode,0)
        snapshots=r.supervision['observer']['snapshots'];self.assertTrue(snapshots)
        self.assertFalse(snapshots[0]['ok']);self.assertEqual(snapshots[0]['error'],'OBSERVER_NATIVE_FAILED')
    def test_cleanup_failure_is_structured_not_success(self):
        class FailedJobClose:
            def __init__(self):self.k=_kernel();self.job=None
            def __getattr__(self,n):return getattr(self.k,n)
            def CreateJobObjectW(self,*args):
                self.job=self.k.CreateJobObjectW(*args);return self.job
            def CloseHandle(self,h):
                result=self.k.CloseHandle(h)
                return 0 if h==self.job else result # TEST_ONLY: actual own handle closes, status reports failure.
        with self.assertRaises(Edge61Error) as e:harmless_run(kernel_factory=FailedJobClose)
        audit=e.exception.evidence['supervision'];JOB_AUDITS.append(audit)
        self.assertTrue(audit['cleanup_errors']);self.assertEqual(audit['cleanup_result'],'FAILED_OR_UNVERIFIED')
        self.assertTrue(audit['manual_reconciliation_required']);self.assertTrue(REQUIRED<=audit.keys())
    def test_broker_crash_before_ready_blocks_worker(self):
        class CrashBroker:
            def __init__(self):self.k=_kernel();self.process=None
            def __getattr__(self,n):return getattr(self.k,n)
            def CreateProcessW(self,*args):
                from ecommerce_visual.production.candidates.main_edge61_supervisor import _PI
                import ctypes as C
                result=self.k.CreateProcessW(*args)
                if result:self.process=C.cast(args[-1],C.POINTER(_PI)).contents.hProcess
                return result
            def ResumeThread(self,h):
                result=self.k.ResumeThread(h);self.k.TerminateProcess(self.process,77);return result
        with self.assertRaises(Edge61Error) as e:harmless_run(kernel_factory=CrashBroker)
        audit=e.exception.evidence['supervision'];JOB_AUDITS.append(audit)
        self.assertFalse(audit['worker_resumed']);self.assertTrue(REQUIRED<=audit.keys())
    def test_ready_timeout_no_worker_and_no_retry(self):
        class SuspendedBroker:
            def __init__(self):self.k=_kernel();self.resumes=0
            def __getattr__(self,n):return getattr(self.k,n)
            def ResumeThread(self,h):self.resumes+=1;return 1 # TEST_ONLY fault: never actually resumes owned broker.
        start=time.monotonic()
        with self.assertRaises(Edge61Error) as e:harmless_run(kernel_factory=SuspendedBroker)
        audit=e.exception.evidence['supervision'];JOB_AUDITS.append(audit)
        self.assertFalse(audit['worker_resumed']);self.assertTrue(REQUIRED<=audit.keys())
        self.assertLess(time.monotonic()-start,11.5)
    def test_existing_external_process_not_managed(self):
        p=subprocess.Popen([sys.executable,'-I','-B','-c','import time;time.sleep(30)'],creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            r=harmless_run();self.assertIsNone(p.poll());self.assertNotIn(p.pid,[x['pid'] for x in r.owned_processes])
        finally:p.terminate();p.wait(timeout=5) # Direct handle for this TEST_ONLY child, never global PID cleanup.
    def test_timeout_preserves_structured_cleanup(self):
        start=time.monotonic()
        try:
            r=harmless_run(code='import time;time.sleep(30)',timeout=5,cleanup_timeout=1)
            audit=r.supervision;self.assertNotEqual(r.reason,'NORMAL')
        except Edge61Error as e:audit=e.evidence['supervision'];JOB_AUDITS.append(audit)
        self.assertTrue(REQUIRED<=audit.keys());self.assertLess(time.monotonic()-start,7.5)


@unittest.skipUnless(os.name=='nt','Native harmless performance sample')
class ObservationPerformanceTests(unittest.TestCase):
    def test_twenty_cold_runs(self):
        failures=[]
        for index in range(20):
            try:
                r=harmless_run(2);a=r.supervision
                sample={'kind':'COLD','sample':index+1,'audit':a,'client':json.loads(r.stdout)}
                if a['observer']['timing']['ready_seconds']>5:failures.append(index)
                if not all(x.get('ok') and x['total_seconds']<=(1.5 if x['phase']=='cleanup' else 2) for x in a['observer']['snapshots']):failures.append(index)
                if not all(x.get('ok') and x['rpc_client_seconds']<=(1.5 if x['phase']=='cleanup' else 2) for x in sample['client']['client_evidence']):failures.append(index)
            except BaseException as exc:
                sample={'kind':'COLD','sample':index+1,'error':str(exc),'evidence':getattr(exc,'evidence',None)};failures.append(index)
            PERFORMANCE.append(sample)
        self.assertFalse(failures,str(failures))
    def test_twenty_hot_queries(self):
        r=harmless_run(21);a=r.supervision;client=json.loads(r.stdout)
        for index,snapshot in enumerate(a['observer']['snapshots']):
            PERFORMANCE.append({'kind':'HOT','sample':index+1,'timing':snapshot,'client':client['client_evidence'][index],
                                'bootstrap':a['observer']['timing'],'job_id':a['job_id']})
        self.assertGreaterEqual(len(a['observer']['snapshots']),20)
        self.assertTrue(all(x['ok'] and x['total_seconds']<=(1.5 if x['phase']=='cleanup' else 2) for x in a['observer']['snapshots']))
        self.assertTrue(all(x['ok'] and x['rpc_client_seconds']<=(1.5 if x['phase']=='cleanup' else 2) for x in client['client_evidence']))
