"""E3 P1/P2 targeted boundary tests. No browser, real MAIN-GEN or PNG."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import ctypes
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.production.candidates.main_edge61_contract import Edge61Error
from ecommerce_visual.production.candidates.main_edge61_state import RunStateStore
from ecommerce_visual.production.candidates.main_edge61_bridge import _with_run_gate, require_worker_success, _with_job_evidence, read_worker_reply
from ecommerce_visual.production.candidates.main_edge61_supervisor import run_worker, _run_supervised, _kernel

SAMPLES=[]
REPO=Path(__file__).resolve().parents[3]
REQUIRED={'job_id','worker_pid','worker_create_time','descendant_processes','job_members','exit_status',
          'cleanup_started_at','cleanup_finished_at','cleanup_result','cleanup_errors','manual_reconciliation_required'}

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def write(path,data):Path(path).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');return sha(path)


class ReadOnlyStore(RunStateStore):
    def _connect(self):
        c=super()._connect();c.execute('PRAGMA query_only=ON');return c


class LateReadOnlyStore(RunStateStore):
    fail_writes=False
    def _connect(self):
        c=super()._connect()
        if self.fail_writes:c.execute('PRAGMA query_only=ON')
        return c


class DurableRunGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='edge61-e3-state-');self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.db=self.root/'state.sqlite';self.anchor=self.root/'anchor.json'
        self.store=RunStateStore.create(self.db,anchor_path=self.anchor,store_id='TEST_ONLY_STORE')
        self.identity=TaskIdentity('TEST_ONLY_PRODUCT','TEST_ONLY_TASK','TEST_ONLY_RUN','MAIN','MAIN-01')
        self.request='a'*64;self.target=self.root/'artifact.dat'
    def reopen(self,cls=RunStateStore):
        return cls(self.db,anchor_path=self.anchor,expected_anchor_sha256=self.store.expected_anchor_sha256)
    def error(self,code,fn):
        with self.assertRaises(Edge61Error) as caught:fn()
        self.assertEqual(caught.exception.code,code);return caught.exception
    def unresolved(self):
        ticket=self.store.reserve(self.identity,self.request,self.target)
        self.store.finish(ticket,state='UNKNOWN_EXECUTION',receipt={'TEST_ONLY':True,'reason':'lost receipt'})
        return ticket
    def record(self,ticket,decision='ALLOW_RETRY',*,artifact_sha=None,cleanup='VERIFIED_EMPTY'):
        receipt={'identity':self.identity.to_dict(),'request_sha256':self.request,'attempt':ticket['attempt'],
            'manual_reconciliation_complete':True,'cleanup_result':cleanup,'fixture':'SCHEMA_ONLY_NOT_REAL_APPROVAL'}
        receipt_path=self.root/'manual-execution-receipt.json';digest=write(receipt_path,receipt)
        record={'identity':self.identity.to_dict(),'store_id':self.store.store_id,
            'state_anchor_sha256':self.store.expected_anchor_sha256,'request_sha256':self.request,
            'attempt':ticket['attempt'],'reviewer':'TEST_ONLY_REVIEWER','decision':decision,
            'manual_identity_artifact_sha_receipt_checked':True,
            'execution_receipt':{'path':str(receipt_path),'sha256':digest},
            'artifact':{'path':str(self.target),'exists':self.target.exists(),'sha256':artifact_sha}}
        path=self.root/'manual-reconciliation.json';return path,write(path,record)
    def test_running_is_committed_before_operation(self):
        def operation(ticket):
            self.assertEqual(self.reopen().read(self.identity)['state'],'RUNNING')
            return {'TEST_ONLY_OPERATION':True}
        result=_with_run_gate(self.store,self.identity,self.request,self.target,operation)
        self.assertEqual(result['execution_state'],'COMPLETED')
    def test_unknown_is_persistent(self):
        self.unresolved();self.assertEqual(self.reopen().read(self.identity)['state'],'UNKNOWN_EXECUTION')
    def test_unknown_survives_a_fresh_python_process(self):
        self.unresolved()
        code="from pathlib import Path;import sys,json;sys.path.insert(0,sys.argv[1]);from ecommerce_visual.production.candidates.main_edge61_state import RunStateStore;from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity;s=RunStateStore(Path(sys.argv[2]),anchor_path=Path(sys.argv[3]),expected_anchor_sha256=sys.argv[4]);print(s.read(TaskIdentity(**json.loads(sys.argv[5])))['state'])"
        r=subprocess.run([sys.executable,'-I','-B',*(['-O'] if sys.flags.optimize else []),'-c',code,str(REPO/'02_代码骨架/src'),str(self.db),str(self.anchor),
            self.store.expected_anchor_sha256,json.dumps(self.identity.to_dict())],capture_output=True,text=True,timeout=10,check=True)
        self.assertEqual(r.stdout.strip(),'UNKNOWN_EXECUTION')
    def test_same_run_cannot_retry(self):
        self.unresolved();self.error('RUN_RECONCILIATION_REQUIRED',lambda:self.store.reserve(self.identity,self.request,self.target))
    def test_renamed_output_cannot_bypass_unknown(self):
        self.unresolved();self.error('RUN_RECONCILIATION_REQUIRED',lambda:self.store.reserve(self.identity,self.request,self.root/'renamed.dat'))
    def test_new_run_cannot_bypass_unresolved_task(self):
        self.unresolved();other=replace(self.identity,run_id='new-run')
        self.error('TASK_RECONCILIATION_REQUIRED',lambda:self.store.reserve(other,self.request,self.target))
    def test_run_cannot_move_to_another_task(self):
        self.unresolved();other=replace(self.identity,task_id='other-task')
        self.error('STATE_IDENTITY_CONFLICT',lambda:self.store.reserve(other,self.request,self.target))
    def test_task_cannot_move_to_another_product(self):
        self.unresolved();other=replace(self.identity,run_id='other-run',product_id='other-product')
        self.error('STATE_IDENTITY_CONFLICT',lambda:self.store.reserve(other,self.request,self.target))
    def test_concurrent_submit_only_one_running(self):
        def submit(_):
            try:return self.reopen().reserve(self.identity,self.request,self.target)['attempt']
            except Edge61Error as e:return e.code
        with ThreadPoolExecutor(max_workers=2) as pool:result=list(pool.map(submit,range(2)))
        self.assertEqual(result.count('RUN_RECONCILIATION_REQUIRED'),1)
        self.assertEqual(self.store.read(self.identity)['state'],'RUNNING')
    def test_independent_processes_share_one_atomic_reservation(self):
        code="""import sys,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from ecommerce_visual.production.candidates.main_edge61_state import RunStateStore
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.production.candidates.main_edge61_contract import Edge61Error
s=RunStateStore(Path(sys.argv[2]),anchor_path=Path(sys.argv[3]),expected_anchor_sha256=sys.argv[4])
try:s.reserve(TaskIdentity(**json.loads(sys.argv[5])),'a'*64,Path(sys.argv[6]));print('RESERVED')
except Edge61Error as exc:print(exc.code)
"""
        cmd=[sys.executable,'-I','-B',*(['-O'] if sys.flags.optimize else []),'-c',code,str(REPO/'02_代码骨架/src'),str(self.db),str(self.anchor),self.store.expected_anchor_sha256,json.dumps(self.identity.to_dict()),str(self.target)]
        children=[subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for _ in range(2)]
        results=[]
        for child in children:
            out,err=child.communicate(timeout=10);self.assertEqual(child.returncode,0,err);results.append(out.strip())
        self.assertCountEqual(results,['RESERVED','RUN_RECONCILIATION_REQUIRED'])
    def test_write_failure_blocks_operation(self):
        calls=[];fault=self.reopen(ReadOnlyStore)
        self.error('STATE_STORAGE_FAILURE',lambda:_with_run_gate(fault,self.identity,self.request,self.target,lambda t:calls.append(t)))
        self.assertEqual(calls,[]);self.assertIsNone(self.store.read(self.identity))
    def test_unknown_write_failure_keeps_running_and_original_error(self):
        store=self.reopen(LateReadOnlyStore)
        def operation(ticket):
            store.fail_writes=True;raise Edge61Error('PRIMARY_SENTINEL','preserve me')
        exc=self.error('PRIMARY_SENTINEL',lambda:_with_run_gate(store,self.identity,self.request,self.target,operation))
        self.assertIsNotNone(exc.evidence['state_write_error'])
        self.assertEqual(self.store.read(self.identity)['state'],'RUNNING')
        self.error('RUN_RECONCILIATION_REQUIRED',lambda:self.store.check_available(self.identity))
    def test_completion_write_failure_never_returns_success(self):
        store=self.reopen(LateReadOnlyStore)
        def operation(ticket):store.fail_writes=True;return {'TEST_ONLY_RESULT':True}
        self.error('STATE_FINALIZATION_FAILED',lambda:_with_run_gate(store,self.identity,self.request,self.target,operation))
        self.assertEqual(self.store.read(self.identity)['state'],'RUNNING')
    def test_running_from_crash_is_not_auto_reset(self):
        self.store.reserve(self.identity,self.request,self.target)
        row=self.reopen().read(self.identity);self.assertTrue(row['manual_reconciliation_required'])
        self.error('RUN_RECONCILIATION_REQUIRED',lambda:self.reopen().check_available(self.identity))
    def test_existing_artifact_blocks_first_execution(self):
        self.target.write_bytes(b'TEST_ONLY_ARTIFACT_NOT_PNG')
        self.error('OUTPUT_EXISTS',lambda:self.store.reserve(self.identity,self.request,self.target))
        self.assertIsNone(self.store.read(self.identity))
    def test_human_reconciliation_allows_same_payload_retry(self):
        ticket=self.unresolved();path,pin=self.record(ticket)
        self.assertEqual(self.store.reconcile(self.identity,record_path=path,expected_sha256=pin),'RETRY_ALLOWED')
        next_ticket=self.store.reserve(self.identity,self.request,self.target)
        self.assertNotEqual(ticket['attempt'],next_ticket['attempt'])
        with closing(sqlite3.connect(self.db)) as c, c:self.assertGreaterEqual(c.execute('SELECT count(*) FROM events').fetchone()[0],4)
    def test_reconciled_retry_cannot_change_request(self):
        ticket=self.unresolved();path,pin=self.record(ticket);self.store.reconcile(self.identity,record_path=path,expected_sha256=pin)
        self.error('RECONCILIATION_SCOPE_MISMATCH',lambda:self.store.reserve(self.identity,'b'*64,self.target))
    def test_existing_artifact_forbids_human_retry(self):
        ticket=self.unresolved();self.target.write_bytes(b'TEST_ONLY_EXISTING_ARTIFACT')
        path,pin=self.record(ticket,artifact_sha=sha(self.target))
        self.error('OUTPUT_EXISTS',lambda:self.store.reconcile(self.identity,record_path=path,expected_sha256=pin))
    def test_wrong_artifact_sha_blocks_reconciliation(self):
        ticket=self.unresolved();self.target.write_bytes(b'TEST_ONLY_EXISTING_ARTIFACT')
        path,pin=self.record(ticket,decision='CLOSE_NO_RETRY',artifact_sha='0'*64)
        self.error('RECONCILIATION_INVALID',lambda:self.store.reconcile(self.identity,record_path=path,expected_sha256=pin))
    def test_wrong_receipt_identity_blocks_reconciliation(self):
        ticket=self.unresolved();path,pin=self.record(ticket);record=json.loads(path.read_text('utf-8'))
        receipt=Path(record['execution_receipt']['path']);data=json.loads(receipt.read_text('utf-8'));data['identity']['run_id']='other'
        record['execution_receipt']['sha256']=write(receipt,data);pin=write(path,record)
        self.error('RECONCILIATION_INVALID',lambda:self.store.reconcile(self.identity,record_path=path,expected_sha256=pin))
    def test_unverified_cleanup_blocks_reconciliation(self):
        ticket=self.unresolved();path,pin=self.record(ticket,cleanup='UNVERIFIED')
        self.error('RECONCILIATION_INVALID',lambda:self.store.reconcile(self.identity,record_path=path,expected_sha256=pin))
    def test_reconciliation_record_must_match_fixed_sha(self):
        ticket=self.unresolved();path,pin=self.record(ticket);path.write_text('{}')
        self.error('PIN_MISMATCH',lambda:self.store.reconcile(self.identity,record_path=path,expected_sha256=pin))
    def test_state_database_deletion_is_not_reinitialized(self):
        self.unresolved();self.db.unlink()
        self.error('STATE_STORE_MISSING',lambda:self.store.check_available(self.identity))
        self.assertFalse(self.db.exists())
    def test_database_replacement_is_blocked(self):
        self.unresolved();replacement=self.root/'other.sqlite';RunStateStore.create(replacement,anchor_path=self.root/'other-anchor.json',store_id='OTHER')
        os.replace(replacement,self.db)
        self.error('STATE_STORE_REPLACED',lambda:self.store.check_available(self.identity))
    def test_sql_delete_does_not_clear_history(self):
        self.unresolved()
        with closing(sqlite3.connect(self.db)) as c, c:
            with self.assertRaises(sqlite3.DatabaseError):c.execute('DELETE FROM runs')
            with self.assertRaises(sqlite3.DatabaseError):c.execute('DELETE FROM events')
        self.assertEqual(self.store.read(self.identity)['state'],'UNKNOWN_EXECUTION')
    def test_enrollment_never_overwrites_existing_store(self):
        self.error('STATE_ENROLLMENT_EXISTS',lambda:RunStateStore.create(self.db,anchor_path=self.anchor,store_id='TEST_ONLY_STORE'))
    def test_runtime_grant_must_pin_store_anchor(self):
        self.error('STATE_STORE_UNAPPROVED',lambda:self.store.bind_runtime_grant({'state_store_id':self.store.store_id,'state_anchor_sha256':'0'*64}))
    def test_job_audit_survives_reopen(self):
        ticket=self.store.reserve(self.identity,self.request,self.target)
        self.store.record_job_audit(ticket,{'job_id':'TEST_ONLY_JOB','worker_pid':123,'worker_create_time':456})
        row=self.reopen().read(self.identity);self.assertEqual(row['receipt']['supervision']['job_id'],'TEST_ONLY_JOB')


class KernelFault:
    """Explicit private test backend: real native calls except one denied API. No monkey patch."""
    def __init__(self,native,operation,*,raise_cleanup=False):
        self.native=native;self.operation=operation;self.fired=False;self.raise_cleanup=raise_cleanup
    def __getattr__(self,name):
        fn=getattr(self.native,name)
        if name!=self.operation:return fn
        def call(*args):
            if not self.fired:
                self.fired=True;ctypes.set_last_error(5)
                if self.raise_cleanup:raise RuntimeError('TEST_ONLY_CLEANUP_EXCEPTION')
                return 0
            return fn(*args)
        return call


def isolated_supervisor():
    """Local clock seam shared by the native cancellation and inert deadline tests."""
    source = Path(_run_supervised.__code__.co_filename)
    name = _run_supervised.__module__
    scope = {'__name__': name, '__package__': name.rpartition('.')[0]}
    exec(compile(source.read_bytes(), str(source), 'exec'), scope)
    return scope


@unittest.skipUnless(os.name=='nt','Native Windows Job tests')
class StructuredJobAuditTests(unittest.TestCase):
    def run_code(self,code,*,fault=None,**options):
        command=[sys.executable,'-I','-B','-c',code]
        if fault:return _run_supervised(command,{},cwd=REPO,kernel_factory=lambda:fault,**options)
        return run_worker(command,{},cwd=REPO,**options)
    def audit(self,value):
        a=value.supervision if hasattr(value,'supervision') else value.evidence['supervision']
        self.assertTrue(REQUIRED<=set(a));self.assertIsNotNone(a['cleanup_started_at']);self.assertIsNotNone(a['cleanup_finished_at'])
        SAMPLES.append(a);return a
    def test_normal_exit_has_complete_audit(self):
        r=self.run_code("print('TEST_ONLY_OK')",timeout=5);a=self.audit(r)
        self.assertEqual(a['cleanup_result'],'VERIFIED_EMPTY');self.assertEqual(a['job_members'],[])
        self.assertTrue(a['worker_pid']);self.assertTrue(a['worker_create_time']);self.assertFalse(a['manual_reconciliation_required'])
    def test_worker_error_preserves_exit_status_and_cleanup(self):
        r=self.run_code("import sys;sys.exit(7)",timeout=5);a=self.audit(r)
        self.assertEqual(a['exit_status']['worker_returncode'],7);self.assertEqual(a['cleanup_result'],'VERIFIED_EMPTY')
        self.assertTrue(a['manual_reconciliation_required'])
    def test_protocol_encoding_error_retains_job_audit_and_raw_bytes(self):
        with self.assertRaises(Edge61Error) as caught:self.run_code('import sys;sys.stdout.buffer.write(bytes([255]))',timeout=5)
        self.assertEqual(caught.exception.code,'WORKER_PROTOCOL_INVALID');a=self.audit(caught.exception)
        self.assertEqual(a['primary_error']['type'],'UnicodeDecodeError');self.assertEqual(a['stdout_base64'],'/w==')
        self.assertEqual(a['cleanup_result'],'VERIFIED_EMPTY')
    def test_soft_timeout_has_structured_receipt(self):
        code="import sys,json,time;from pathlib import Path;p=Path(json.load(sys.stdin)['cancel_file']);\nwhile not p.exists():time.sleep(.01)"
        # Trigger the deadline after ResumeThread, independent of host startup latency.
        # Use real native Job, control directory, cancellation file and cleanup time.
        import time
        from types import SimpleNamespace
        scope = isolated_supervisor()
        resumed_at = None

        def checkpoint(row):
            nonlocal resumed_at
            if row['worker_resumed'] and resumed_at is None:
                resumed_at = time.monotonic()

        def clock():
            return 0.0 if resumed_at is None else .2 + (time.monotonic() - resumed_at)

        scope['time'] = SimpleNamespace(monotonic=clock, sleep=time.sleep)
        r = scope['run_worker']([sys.executable, '-I', '-B', '-c', code], {}, cwd=REPO,
                                timeout=.2, cleanup_timeout=2, audit_sink=checkpoint)
        a = self.audit(r)
        self.assertTrue(a['worker_resumed'])
        self.assertTrue(a['exit_status']['worker_timed_out'])
        self.assertFalse(r.forced_cleanup)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.reason,'TIMEOUT');self.assertEqual(a['cleanup_result'],'VERIFIED_EMPTY');self.assertTrue(a['manual_reconciliation_required'])
    def test_hard_timeout_cleans_only_owned_descendants(self):
        sentinel=subprocess.Popen([sys.executable,'-I','-B','-c','import time;time.sleep(2)'])
        try:
            code="import subprocess,sys,time;subprocess.Popen([sys.executable,'-I','-B','-c','import time;time.sleep(30)']);time.sleep(30)"
            r=self.run_code(code,timeout=.25,cleanup_timeout=.2);a=self.audit(r)
            self.assertTrue(a['descendant_processes']);self.assertEqual(a['job_members'],[])
            self.assertIsNone(sentinel.poll());self.assertTrue(r.forced_cleanup)
        finally:sentinel.wait(timeout=5)
    def test_job_assignment_failure_blocks_resume_and_preserves_identity(self):
        with self.assertRaises(Edge61Error) as caught:
            self.run_code('raise RuntimeError("MUST_NOT_RUN")',fault=KernelFault(_kernel(),'AssignProcessToJobObject'),timeout=5)
        self.assertEqual(caught.exception.code,'JOB_OPERATION_FAILED');a=self.audit(caught.exception)
        self.assertFalse(a['worker_resumed']);self.assertTrue(a['worker_pid']);self.assertEqual(a['cleanup_result'],'VERIFIED_EMPTY')
    def test_job_member_query_failure_retains_cleanup_audit(self):
        with self.assertRaises(Edge61Error) as caught:
            self.run_code('import time;time.sleep(.2)',fault=KernelFault(_kernel(),'QueryInformationJobObject'),timeout=5)
        self.assertEqual(caught.exception.code,'JOB_OPERATION_FAILED');a=self.audit(caught.exception)
        self.assertTrue(a['manual_reconciliation_required']);self.assertEqual(a['cleanup_result'],'VERIFIED_EMPTY')
    def test_pipe_preparation_failure_has_structured_evidence(self):
        with self.assertRaises(Edge61Error) as caught:
            self.run_code('pass',fault=KernelFault(_kernel(),'CreatePipe'),timeout=5)
        a=self.audit(caught.exception);self.assertIsNone(a['worker_pid']);self.assertEqual(a['cleanup_result'],'VERIFIED_EMPTY')
    def test_job_creation_failure_has_not_started_audit(self):
        with self.assertRaises(Edge61Error) as caught:self.run_code('raise RuntimeError()',fault=KernelFault(_kernel(),'CreateJobObjectW'),timeout=5)
        a=self.audit(caught.exception);self.assertIsNone(a['worker_pid']);self.assertEqual(a['cleanup_result'],'NOT_STARTED')
    def test_cleanup_exception_does_not_mask_primary_failure(self):
        # A 200 ms native bootstrap can expire before the worker is resumed.
        # Exercise two distinct faults on a real owned Job without a startup race.
        cleanup = KernelFault(_kernel(), 'TerminateJobObject', raise_cleanup=True)
        fault = KernelFault(cleanup, 'SetInformationJobObject')
        with self.assertRaises(Edge61Error) as caught:
            self.run_code('raise RuntimeError("MUST_NOT_RUN")', fault=fault, timeout=.2, cleanup_timeout=.2)
        self.assertTrue(fault.fired and cleanup.fired)
        self.assertEqual(caught.exception.code, 'JOB_OPERATION_FAILED')
        a = self.audit(caught.exception)
        self.assertIn('Kill-on-close Job', a['primary_error']['message'])
        self.assertIn('TEST_ONLY_CLEANUP_EXCEPTION', str(a['cleanup_errors']))
        self.assertEqual(a['cleanup_result'], 'FAILED_OR_UNVERIFIED')
        self.assertTrue(a['manual_reconciliation_required'])
    def test_cleanup_error_never_returns_success(self):
        with self.assertRaises(Edge61Error) as caught:
            self.run_code("print('TEST_ONLY_OK')",fault=KernelFault(_kernel(),'TerminateJobObject'),timeout=5)
        self.assertEqual(caught.exception.code,'JOB_CLEANUP_UNVERIFIED');self.assertTrue(self.audit(caught.exception)['cleanup_errors'])
    def test_audit_write_failure_before_resume_blocks_worker(self):
        snapshots=[]
        def sink(a):
            snapshots.append(a)
            if a['worker_pid'] and a['job_assigned']:raise Edge61Error('STATE_STORAGE_FAILURE','TEST_ONLY_DB_WRITE_FAILURE')
        with self.assertRaises(Edge61Error) as caught:
            self.run_code("print('MUST_NOT_EXECUTE')",audit_sink=sink,timeout=5)
        a=self.audit(caught.exception);self.assertFalse(a['worker_resumed']);self.assertEqual(caught.exception.code,'STATE_STORAGE_FAILURE')
    def test_final_audit_persistence_failure_returns_failed_evidence(self):
        def sink(a):
            if a['cleanup_finished_at']:raise Edge61Error('STATE_STORAGE_FAILURE','TEST_ONLY_FINAL_SINK_FAILURE')
        with self.assertRaises(Edge61Error) as caught:self.run_code("print('TEST_ONLY_OK')",audit_sink=sink,timeout=5)
        a=self.audit(caught.exception);self.assertEqual(a['cleanup_result'],'FAILED_OR_UNVERIFIED')
        self.assertEqual(caught.exception.code,'STATE_STORAGE_FAILURE');self.assertTrue(a['manual_reconciliation_required'])
    def test_missing_worker_receipt_keeps_audit(self):
        r=self.run_code('pass',timeout=5)
        with self.assertRaises(Edge61Error) as caught:
            _with_job_evidence(r,REPO/'TEST_ONLY_ABSENT.dat',lambda a:read_worker_reply(r.stdout,identity=None,request_sha256='a'*64))
        a=self.audit(caught.exception);self.assertEqual(a['cleanup_result'],'VERIFIED_EMPTY')
        self.assertTrue(a['manual_reconciliation_required'])
    def test_protocol_json_error_keeps_audit(self):
        r=self.run_code("print('INVALID_JSON')",timeout=5)
        with self.assertRaises(Edge61Error) as caught:
            _with_job_evidence(r,REPO/'TEST_ONLY_ABSENT.dat',lambda a:read_worker_reply(r.stdout,identity=None,request_sha256='a'*64))
        self.assertEqual(caught.exception.code,'WORKER_PROTOCOL_INVALID');self.audit(caught.exception)
    def test_browser_launch_error_envelope_keeps_audit_without_browser(self):
        # Protocol fixture only. No browser or renderer is invoked.
        r=self.run_code("print('{\"ok\":false,\"message\":\"TEST_ONLY_BROWSER_LAUNCH_FAILED\"}')",timeout=5)
        with self.assertRaises(Edge61Error) as caught:
            _with_job_evidence(r,REPO/'TEST_ONLY_ABSENT.dat',lambda a:read_worker_reply(r.stdout,identity=None,request_sha256='a'*64))
        self.assertEqual(caught.exception.code,'ENGINE_FAILURE');self.audit(caught.exception)
        self.assertEqual(caught.exception.evidence['original_evidence']['message'],'TEST_ONLY_BROWSER_LAUNCH_FAILED')
    def test_postcondition_error_keeps_audit_and_primary(self):
        r=self.run_code("print('TEST_ONLY_OK')",timeout=5)
        def failed(a):raise Edge61Error('OUTPUT_SHA_MISMATCH','TEST_ONLY_POSTCHECK')
        with self.assertRaises(Edge61Error) as caught:_with_job_evidence(r,REPO/'TEST_ONLY_ABSENT.dat',failed)
        self.assertEqual(caught.exception.code,'OUTPUT_SHA_MISMATCH');self.audit(caught.exception)
        self.assertIsInstance(caught.exception.__cause__,Edge61Error)
    def test_owned_child_abnormal_exit_is_recorded(self):
        r=self.run_code("import subprocess,sys,time;subprocess.Popen([sys.executable,'-I','-B','-c','import time;time.sleep(.15);raise RuntimeError(\"TEST_ONLY_CHILD_FAILURE\")']);time.sleep(.3)",timeout=5)
        a=self.audit(r);self.assertTrue(a['descendant_processes']);self.assertEqual(a['job_members'],[])
    def test_unknown_receipt_is_persisted_with_job_evidence(self):
        with tempfile.TemporaryDirectory(prefix='edge61-e3-combined-') as folder:
            root=Path(folder);store=RunStateStore.create(root/'runs.sqlite',anchor_path=root/'anchor.json',store_id='TEST_ONLY_COMBINED')
            ident=TaskIdentity('TEST_ONLY_PRODUCT','TEST_ONLY_COMBINED','TEST_ONLY_RUN','MAIN','MAIN-01');target=root/'never-created.dat'
            def operation(ticket):
                r=self.run_code('import time;time.sleep(30)',timeout=.2,cleanup_timeout=.2,
                    audit_sink=lambda a:store.record_job_audit(ticket,a))
                require_worker_success(r,target);return {'TEST_ONLY':True}
            with self.assertRaises(Edge61Error):_with_run_gate(store,ident,'b'*64,target,operation)
            row=store.read(ident);self.assertEqual(row['state'],'UNKNOWN_EXECUTION')
            self.assertIn('supervision',row['receipt']['original_evidence'])
            with self.assertRaises(Edge61Error):store.reserve(ident,'b'*64,root/'renamed.dat')


@unittest.skipUnless(os.name == 'nt', 'Windows supervisor ABI')
class SupervisorDeadlineTests(unittest.TestCase):
    """R11.2: run the actual supervisor with an isolated clock and inert native interfaces."""

    def setUp(self):
        import asyncio
        import threading
        from types import SimpleNamespace

        scope = isolated_supervisor()
        self.supervise = scope['_run_supervised']
        self.now = 0.0
        self.exit_at = 89.990
        self.exit_code = 0
        self.empty_delay = self.audit_delay = self.after_signal_delay = 0.0
        self.control_enter_at = self.control_delay = 0.0
        self.control_error = self.query_error = None
        self.control_events = []
        self.active_member = False
        self.assigned_at, self.running_fault_at = 89.990, 96.0
        self.signal_pending = False
        self.fault_checkpoint = None
        self.late_checkpoint = self.wait_expired = False
        self.primary = self.sink_error = None
        self.cancel_error = asyncio.CancelledError('test cancellation')
        self.snapshots, self.waits, self.cancels = [], [], []
        self.resumed = False
        case = self

        class ControlDirectory:
            def __init__(self, *, prefix):
                case.assertEqual(prefix, 'main-edge61-control-')

            def __enter__(self):
                case.now = max(case.now, case.control_enter_at)
                case.control_events.append(('enter', case.now))
                return 'inert'

            def __exit__(self, kind, error, tb):
                case.control_events.append(('exit', case.now, kind, error, tb))
                case.now += case.control_delay
                if case.control_error is not None:
                    raise case.control_error
                return False

        class ControlPath(Path):
            def touch(self, **kwargs):
                case.cancels.append(case.now)

        class InertThread:
            def __init__(self, **kwargs): pass
            def start(self): pass
            def join(self, timeout): pass
            def is_alive(self): return False

        class Kernel:
            handle = 100
            closed = False
            exited = False

            def CreateJobObjectW(self, *args): return 1
            def SetInformationJobObject(self, *args): return True
            def SetHandleInformation(self, *args): return True
            def CloseHandle(self, *args): return True
            def UpdateProcThreadAttribute(self, *args): return True
            def DeleteProcThreadAttributeList(self, *args): pass
            def AssignProcessToJobObject(self, *args): return True

            def InitializeProcThreadAttributeList(self, *args):
                args[-1]._obj.value = 64
                return True

            def CreatePipe(self, left, right, *args):
                self.handle += 2
                left._obj.value, right._obj.value = self.handle, self.handle + 1
                return True

            def CreateProcessW(self, *args):
                pi = args[-1]._obj
                pi.hProcess, pi.hThread, pi.dwProcessId = 10, 11, 12
                return True

            def GetProcessTimes(self, handle, created, *args):
                created._obj.dwLowDateTime = 42
                return True

            def IsProcessInJob(self, handle, job, member):
                member._obj.value = True
                return True

            def ResumeThread(self, handle):
                case.resumed = True
                case.now = max(case.now, case.assigned_at)
                return 1

            def OpenProcess(self, access, inherit, pid):
                case.assertEqual(pid, 17)
                return 117

            def WaitForSingleObject(self, handle, milliseconds):
                if handle == 117:
                    return 258
                if self.exited:
                    return 0
                case.waits.append((case.now, milliseconds))
                if case.wait_expired:
                    case.wait_expired = False
                    case.now = 90.0
                    return 258
                case.now = max(case.now, case.exit_at)
                case.signal_pending = True
                self.exited = True
                return 0

            def TerminateProcess(self, *args):
                self.exited = True
                return True

            def TerminateJobObject(self, *args):
                self.closed = self.exited = True
                return True

            def QueryInformationJobObject(self, job, info, buffer, *args):
                # The supervisor supplies a zeroed count. Delay the final empty check.
                if self.closed:
                    case.now += case.empty_delay
                    if case.query_error is not None:
                        raise case.query_error
                    if case.active_member:
                        counts = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_uint32))
                        counts[0] = counts[1] = 1
                        ctypes.c_size_t.from_buffer(buffer, 8).value = 17
                return True

            def GetExitCodeProcess(self, handle, code):
                code._obj.value = case.exit_code
                return True

        # Only the isolated execution namespace uses substitutes. Never start
        # processes, create native Jobs, write cancellation files or sleep.
        def clock():
            observed = self.now
            if self.signal_pending:
                self.signal_pending = False
                self.now += self.after_signal_delay
            return observed

        scope.update(time=SimpleNamespace(monotonic=clock),
                     _utc=lambda: str(self.now),
                     threading=SimpleNamespace(Thread=InertThread, Event=threading.Event),
                     tempfile=SimpleNamespace(TemporaryDirectory=ControlDirectory),
                     Path=ControlPath)
        self.kernel = Kernel

    def sink(self, data):
        self.snapshots.append(data)
        if data['cleanup_finished_at']:
            self.now += self.audit_delay
            if self.sink_error is not None:
                raise self.sink_error
        elif self.fault_checkpoint == 'initial' and not data['job_created']:
            raise self.primary
        elif self.fault_checkpoint == 'running' and data['worker_resumed']:
            self.now = self.running_fault_at
            raise self.primary
        elif data['job_assigned'] and not data['worker_resumed']:
            before = sum(r['job_assigned'] and not r['worker_resumed'] for r in self.snapshots)
            if before == 1:
                self.now = self.assigned_at
            elif before == 2:
                if self.late_checkpoint:
                    self.now = 90.005
                if self.fault_checkpoint is None and self.primary is not None:
                    raise self.primary

    def execute(self):
        return self.supervise([str(REPO/'inert.exe')], {}, cwd=REPO, timeout=90,
                              cleanup_timeout=5, kernel_factory=self.kernel, audit_sink=self.sink)

    def rejected(self):
        with self.assertRaises(Edge61Error) as caught:
            self.execute()
        audit = caught.exception.evidence['supervision']
        self.assertTrue(REQUIRED <= audit.keys())
        self.assertTrue(audit['manual_reconciliation_required'])
        return caught.exception, audit

    def verify_on_time(self):
        result = self.execute()
        audit = require_worker_success(result, REPO/'inert.dat')
        self.assertTrue(REQUIRED <= audit.keys())
        self.assertEqual((result.reason, result.returncode), ('NORMAL', 0))
        self.assertEqual(audit['cleanup_result'], 'VERIFIED_EMPTY')
        self.assertTrue(audit['job_empty_verified'])
        self.assertFalse(audit['cleanup_timed_out'])
        self.assertFalse(audit['manual_reconciliation_required'])

    def verify_late_exit(self):
        result = self.execute()
        self.assertEqual(result.reason, 'TIMEOUT')
        self.assertTrue(result.supervision['exit_status']['worker_timed_out'])
        self.assertEqual(result.supervision['exit_status']['signal_elapsed_seconds'], self.exit_at)
        self.assertEqual(result.returncode, self.exit_code)
        self.assertEqual(result.supervision['exit_status']['worker_returncode'], self.exit_code)
        self.assertTrue(result.supervision['manual_reconciliation_required'])
        self.assertEqual(self.waits[0][0], 89.990)
        self.assertLessEqual(self.waits[0][1], 10)
        with self.assertRaises(Edge61Error) as caught:
            require_worker_success(result, REPO/'inert.dat')
        self.assertEqual(caught.exception.code, 'UNKNOWN_EXECUTION')

    def verify_late_cleanup(self):
        exc, audit = self.rejected()
        self.assertEqual(exc.code, 'JOB_CLEANUP_UNVERIFIED')
        self.assertEqual(audit['cleanup_result'], 'FAILED_OR_UNVERIFIED')
        self.assertEqual(audit['job_members'], [])
        self.assertTrue(audit['job_empty_verified'])
        self.assertTrue(audit['cleanup_timed_out'])
        self.assertTrue(audit['cleanup_errors'])
        self.assertEqual(audit['exit_status']['worker_returncode'], 0)
        self.assertEqual(bool(self.snapshots[-1]['cleanup_finished_at']), self.control_delay + self.empty_delay < 5.0)
        self.assertEqual(audit['cleanup_finished_at'], str(self.now))
        self.assertNotEqual(self.snapshots[-1]['cleanup_result'], 'VERIFIED_EMPTY')
        self.assertTrue(self.snapshots[-1]['manual_reconciliation_required'])

    def test_worker_89_990_accepted(self):
        self.verify_on_time()
        self.assertTrue(self.resumed)
        self.assertEqual(len(self.waits), 1)
        self.assertLessEqual(self.waits[0][1], 10)

    def test_worker_90_000_signal_rejected(self):
        self.exit_at = 90.000
        self.verify_late_exit()

    def test_worker_90_005_signal_rejected_even_with_exit_zero(self):
        self.exit_at = 90.005
        self.verify_late_exit()

    def test_late_nonzero_exit_retained(self):
        self.exit_at, self.exit_code = 90.005, 7
        self.verify_late_exit()

    def test_cancel_then_exit_preserves_timeout(self):
        self.wait_expired, self.exit_at = True, 90.005
        self.verify_late_exit()
        self.assertEqual(self.cancels, [90.0])

    def test_checkpoint_crossing_90_blocks_resume(self):
        self.late_checkpoint = True
        _, audit = self.rejected()
        self.assertFalse(self.resumed)
        self.assertTrue(audit['exit_status']['worker_timed_out'])
        self.assertFalse(audit['worker_resumed'])
        self.assertEqual(self.waits, [])

    def test_clock_gap_after_signal_does_not_refresh_cleanup(self):
        self.after_signal_delay = 5.005
        _, audit = self.rejected()
        self.assertEqual(audit['exit_status']['signal_elapsed_seconds'], 89.990)
        self.assertAlmostEqual(audit['cleanup_elapsed_seconds'], 5.005)
        self.assertTrue(audit['cleanup_timed_out'])
        self.assertTrue(audit['job_empty_verified'])
        self.assertEqual(audit['cleanup_result'], 'FAILED_OR_UNVERIFIED')

    def test_late_worker_signal_spends_cleanup_allowance(self):
        self.exit_at = 96.0
        _, audit = self.rejected()
        self.assertEqual(audit['exit_status']['state'], 'TIMEOUT')
        self.assertEqual(audit['exit_status']['worker_returncode'], 0)
        self.assertTrue(audit['job_empty_verified'])
        self.assertTrue(audit['cleanup_timed_out'])
        self.assertEqual(audit['cleanup_elapsed_seconds'], 6.0)

    def test_running_checkpoint_failure_cannot_refresh_cleanup(self):
        self.primary = Edge61Error('TEST_CHECKPOINT', 'over both deadlines')
        self.fault_checkpoint = 'running'
        exc, audit = self.rejected()
        self.assertIs(exc.__cause__, self.primary)
        self.assertTrue(audit['job_empty_verified'])
        self.assertTrue(audit['cleanup_timed_out'])
        self.assertEqual(audit['cleanup_elapsed_seconds'], 6.0)

    def test_initial_checkpoint_failure_times_sink_without_job(self):
        self.primary = Edge61Error('TEST_INITIAL', 'initial checkpoint')
        self.fault_checkpoint = 'initial'
        self.audit_delay = 5.005
        exc, audit = self.rejected()
        self.assertIs(exc.__cause__, self.primary)
        self.assertFalse(audit['job_created'])
        self.assertEqual(audit['cleanup_result'], 'NOT_STARTED')
        self.assertTrue(audit['cleanup_timed_out'])
        self.assertEqual(audit['cleanup_finished_at'], str(self.now))

    def test_cleanup_4_999_accepted(self):
        self.empty_delay = 4.999
        self.verify_on_time()

    def test_cleanup_5_000_not_accepted(self):
        self.empty_delay = 5.000
        self.verify_late_cleanup()

    def test_empty_job_at_5_005_not_accepted(self):
        self.empty_delay = 5.005
        self.verify_late_cleanup()

    def test_audit_at_5_005_not_accepted(self):
        self.audit_delay = 5.005
        self.verify_late_cleanup()

    def test_empty_check_and_final_audit_share_one_deadline(self):
        self.empty_delay, self.audit_delay = 3.0, 2.0
        self.verify_late_cleanup()

    def test_primary_preserved_if_cleanup_and_final_sink_fail(self):
        self.primary = Edge61Error('TEST_PRIMARY', 'primary checkpoint')
        self.sink_error = OSError('final sink failure')
        self.audit_delay = 5.005
        exc, audit = self.rejected()
        self.assertIs(exc.__cause__, self.primary)
        self.assertEqual(exc.code, 'TEST_PRIMARY')
        self.assertEqual(audit['primary_error']['code'], 'TEST_PRIMARY')
        self.assertTrue(audit['cleanup_timed_out'])
        self.assertIn('final sink failure', str(audit['cleanup_errors']))
        self.assertEqual(audit['cleanup_finished_at'], str(self.now))

    def test_cancelled_checkpoint_not_masked_by_late_cleanup(self):
        self.primary = self.cancel_error
        self.empty_delay = 5.005
        exc, audit = self.rejected()
        self.assertIs(exc.__cause__, self.cancel_error)
        self.assertEqual(audit['primary_error']['type'], 'CancelledError')
        self.assertTrue(audit['cleanup_timed_out'])
        self.assertFalse(self.resumed)

    def control_fault(self, delay, *, running=False, cancelled=False, denied=False):
        self.assigned_at = self.running_fault_at = 2.5
        self.control_delay = delay
        self.primary = self.cancel_error if cancelled else Edge61Error('TEST_ORIGINAL', 'checkpoint original')
        if running:
            self.fault_checkpoint = 'running'
        if denied:
            self.control_error = PermissionError('directory denied')
        exc, audit = self.rejected()
        self.assertEqual(self.resumed, running)
        self.assertEqual([event[0] for event in self.control_events], ['enter', 'exit'])
        _, started, kind, original, tb = self.control_events[1]
        self.assertIs(kind, type(self.primary))
        self.assertIs(original, self.primary)
        self.assertIsNotNone(tb)
        self.assertIs(exc.__cause__, self.primary)
        self.assertEqual(audit['primary_error']['type'], kind.__name__)
        self.assertEqual(audit['primary_error']['message'], str(self.primary))
        self.assertIn('in sink', audit['primary_error']['traceback'])
        self.assertEqual(float(audit['cleanup_started_at']), started)
        self.assertEqual(float(audit['cleanup_finished_at']), self.now)
        self.assertAlmostEqual(audit['cleanup_elapsed_seconds'], self.now - started)
        self.assertTrue(audit['job_empty_verified'])
        self.assertEqual(audit['job_members'], [])
        return exc, audit

    def test_control_hard_timeout_termination_failure(self):
        # Drive the original TerminateJobObject fault at the forced-reap boundary.
        case = self

        class Stalled(self.kernel):
            def WaitForSingleObject(self, handle, milliseconds):
                if self.closed:
                    return super().WaitForSingleObject(handle, milliseconds)
                case.now = 90.0 if not case.cancels else 94.5
                return 258

        fault = KernelFault(Stalled(), 'TerminateJobObject', raise_cleanup=True)
        self.kernel = lambda: fault
        exc, audit = self.rejected()
        self.assertTrue(self.resumed and fault.fired)
        self.assertEqual(self.cancels, [90.0])
        self.assertTrue(audit['exit_status']['worker_timed_out'])
        self.assertEqual(exc.code, 'JOB_OPERATION_FAILED')
        self.assertIn('Terminate owned Job only', audit['primary_error']['message'])
        self.assertIn('TEST_ONLY_CLEANUP_EXCEPTION', str(audit['cleanup_errors']))
        self.assertEqual(audit['cleanup_result'], 'FAILED_OR_UNVERIFIED')
        self.assertTrue(audit['job_empty_verified'])

    def test_control_bootstrap_expired_before_resume(self):
        # Cover the other outcome of the old 200 ms wall-clock race explicitly.
        self.assigned_at = .190
        self.control_enter_at = .200
        with self.assertRaises(Edge61Error) as caught:
            self.supervise([str(REPO/'inert.exe')], {}, cwd=REPO, timeout=.2, cleanup_timeout=2,
                           kernel_factory=self.kernel, audit_sink=self.sink)
        audit = caught.exception.evidence['supervision']
        self.assertEqual(caught.exception.code, 'WORKER_TIMEOUT_INVALID')
        self.assertFalse(self.resumed)
        self.assertTrue(audit['exit_status']['worker_timed_out'])
        self.assertTrue(audit['manual_reconciliation_required'])
        self.assertEqual([e[0] for e in self.control_events], ['enter', 'exit'])
        self.assertEqual(audit['cleanup_result'], 'VERIFIED_EMPTY')

    def test_control_normal_exit_is_counted_once(self):
        self.control_delay = 4.999
        audit = self.execute().supervision
        self.assertEqual([e[0] for e in self.control_events], ['enter', 'exit'])
        self.assertEqual(self.control_events[1][2:], (None, None, None))
        self.assertAlmostEqual(audit['cleanup_elapsed_seconds'], 4.999)
        self.assertEqual(audit['cleanup_result'], 'VERIFIED_EMPTY')
        self.assertIsNone(audit['primary_error'])
        self.assertFalse(audit['manual_reconciliation_required'])
        self.assertFalse(audit['cleanup_timed_out'])
        self.assertEqual(audit['cleanup_errors'], [])

    def test_control_exception_at_4_999_only_cleanup_passes(self):
        exc, audit = self.control_fault(4.999)
        self.assertEqual(exc.code, 'TEST_ORIGINAL')
        self.assertFalse(audit['cleanup_timed_out'])
        self.assertEqual(audit['cleanup_result'], 'VERIFIED_EMPTY')

    def test_control_exception_at_5_000_is_late(self):
        _, audit = self.control_fault(5.000)
        self.assertTrue(audit['cleanup_timed_out'])
        self.assertEqual(audit['cleanup_result'], 'FAILED_OR_UNVERIFIED')

    def test_control_exception_at_5_005_before_resume(self):
        exc, audit = self.control_fault(5.005)
        self.assertEqual(exc.code, 'TEST_ORIGINAL')
        self.assertTrue(audit['cleanup_timed_out'])
        self.assertEqual(audit['cleanup_errors'][0]['step'], 'control_directory_exit')
        self.assertEqual(audit['cleanup_result'], 'FAILED_OR_UNVERIFIED')
        self.assertFalse(self.snapshots[-1]['cleanup_finished_at'])

    def test_control_exception_at_5_005_running(self):
        _, audit = self.control_fault(5.005, running=True)
        self.assertTrue(audit['cleanup_timed_out'])
        self.assertEqual(audit['cleanup_result'], 'FAILED_OR_UNVERIFIED')

    def test_control_normal_worker_late_exit(self):
        self.control_delay = 5.005
        self.verify_late_cleanup()

    def test_control_job_and_sink_share_deadline(self):
        self.control_delay, self.empty_delay, self.audit_delay = 2.0, 1.0, 2.0
        self.verify_late_cleanup()

    def test_control_exception_then_empty_check_crosses_deadline(self):
        self.empty_delay = 2.005
        _, audit = self.control_fault(3.0)
        self.assertTrue(audit['cleanup_timed_out'])
        self.assertEqual(audit['cleanup_errors'][0]['step'], 'verify_job_empty')
        self.assertFalse(self.snapshots[-1]['cleanup_finished_at'])

    def test_control_exception_then_sink_crosses_deadline(self):
        self.audit_delay = 1.005
        _, audit = self.control_fault(4.0)
        self.assertTrue(audit['cleanup_timed_out'])
        self.assertEqual(audit['cleanup_errors'][0]['step'], 'persist_final_job_audit')
        self.assertTrue(self.snapshots[-1]['cleanup_finished_at'])

    def verify_directory_denied(self, audit):
        self.assertEqual(audit['cleanup_result'], 'FAILED_OR_UNVERIFIED')
        errors = [e for e in audit['cleanup_errors'] if e['step'] == 'control_directory_exit'
                  and e.get('type') == 'PermissionError']
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]['message'], 'directory denied')
        self.assertIn('in __exit__', errors[0]['traceback'])

    def test_control_denied_preserves_primary_and_sink_failure(self):
        self.sink_error = OSError('sink denied')
        exc, audit = self.control_fault(0, denied=True)
        self.assertEqual(exc.code, 'TEST_ORIGINAL')
        self.verify_directory_denied(audit)
        self.assertIn('sink denied', str(audit['cleanup_errors']))

    def test_control_denied_preserves_late_running_primary(self):
        exc, audit = self.control_fault(5.005, running=True, denied=True)
        self.assertEqual(exc.code, 'TEST_ORIGINAL')
        self.assertTrue(audit['cleanup_timed_out'])
        self.verify_directory_denied(audit)

    def test_control_denied_preserves_cancellation(self):
        exc, audit = self.control_fault(0.1, cancelled=True, denied=True)
        self.assertIs(exc.__cause__, self.cancel_error)
        self.verify_directory_denied(audit)

    def test_control_denied_after_worker_success_blocks(self):
        self.control_error = PermissionError('directory denied')
        exc, audit = self.rejected()
        self.assertEqual(exc.code, 'JOB_CLEANUP_UNVERIFIED')
        self.assertEqual(audit['exit_status']['worker_returncode'], 0)
        self.assertIsNone(audit['primary_error'])
        self.assertFalse(audit['cleanup_timed_out'])
        self.verify_directory_denied(audit)

    def test_control_timeout_with_active_member(self):
        self.control_delay, self.active_member = 5.005, True
        exc, audit = self.rejected()
        self.assertEqual(exc.code, 'JOB_CLEANUP_UNVERIFIED')
        self.assertTrue(audit['cleanup_timed_out'])
        self.assertFalse(audit['job_empty_verified'])
        self.assertEqual(audit['job_members'], [17])
        self.assertIn('Owned Job still active', str(audit['cleanup_errors']))

    def test_control_missing_membership_evidence(self):
        self.query_error = OSError('enumeration failed')
        exc, audit = self.rejected()
        self.assertEqual(exc.code, 'JOB_CLEANUP_UNVERIFIED')
        self.assertIsNone(audit['job_members'])
        self.assertFalse(audit['job_empty_verified'])
        self.assertFalse(audit['cleanup_timed_out'])
        self.assertIn('enumeration failed', str(audit['cleanup_errors']))


if __name__=='__main__':unittest.main(verbosity=2)
