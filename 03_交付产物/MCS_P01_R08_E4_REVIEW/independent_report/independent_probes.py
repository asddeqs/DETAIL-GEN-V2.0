from pathlib import Path
import sys, json, hashlib, subprocess, sqlite3, tempfile, unittest, ctypes, time, os
from contextlib import closing
from dataclasses import replace
REPO=Path(sys.argv[1]); EV=Path(sys.argv[2]); MODE=sys.argv[3]
sys.path.insert(0,str(REPO/'02_代码骨架/src'))
from ecommerce_visual.production.candidates.main_edge61_state import RunStateStore
from ecommerce_visual.production.candidates.main_edge61_supervisor import run_worker, _run_supervised, _kernel
from ecommerce_visual.production.candidates.main_edge61_bridge import _with_run_gate, _with_job_evidence, read_worker_reply
from ecommerce_visual.production.candidates.main_edge61_contract import Edge61Error, load_contract, runtime_authorization
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
SAMPLES=[]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,obj):p.write_text(json.dumps(obj,indent=2),encoding='utf-8');return sha(p)
class Fault:
 def __init__(self,name,permanent=False): self.native=_kernel();self.name=name;self.permanent=permanent;self.fired=False
 def __getattr__(self,name):
  fn=getattr(self.native,name)
  if name!=self.name:return fn
  def call(*args):
   if not self.fired or self.permanent:self.fired=True;ctypes.set_last_error(5);return 0
   return fn(*args)
  return call
class Review(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='e4-owned-',dir=EV);self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  self.db=self.root/'state.sqlite';self.anchor=self.root/'anchor.json'
  self.s=RunStateStore.create(self.db,anchor_path=self.anchor,store_id='E4_TEST_ONLY')
  self.i=TaskIdentity('E4_PRODUCT','E4_TASK','E4_RUN','MAIN','MAIN-01');self.target=self.root/'artifact.dat';self.h='a'*64
 def err(self,code,fn):
  with self.assertRaises(Edge61Error) as caught:fn()
  self.assertEqual(caught.exception.code,code);return caught.exception
 def reopen(self):return RunStateStore(self.db,anchor_path=self.anchor,expected_anchor_sha256=self.s.expected_anchor_sha256)
 def worker(self,code,**kw):return run_worker([sys.executable,'-I','-B','-c',code],{},cwd=self.root,timeout=5,cleanup_timeout=.2,**kw)
 def manual(self,ticket,decision='ALLOW_RETRY',attempt=None):
  receipt={'identity':self.i.to_dict(),'request_sha256':self.h,'attempt':attempt or ticket['attempt'],'manual_reconciliation_complete':True,'cleanup_result':'VERIFIED_EMPTY','purpose':'E4_TEST_ONLY_NO_AUTHORIZATION'}
  p=self.root/'receipt.json';pin=write(p,receipt)
  record={'identity':self.i.to_dict(),'store_id':self.s.store_id,'state_anchor_sha256':self.s.expected_anchor_sha256,'request_sha256':self.h,'attempt':ticket['attempt'],'reviewer':'E4_TEST_FIXTURE_NOT_REAL_REVIEWER','decision':decision,'manual_identity_artifact_sha_receipt_checked':True,'execution_receipt':{'path':str(p),'sha256':pin},'artifact':{'path':str(self.target),'exists':self.target.exists(),'sha256':sha(self.target) if self.target.exists() else None}}
  r=self.root/'manual.json';return r,write(r,record)
 def test_01_cross_process_commit_and_renamed_unknown_block(self):
  t=self.s.reserve(self.i,self.h,self.target)
  code="import sys,json;from pathlib import Path;sys.path.insert(0,sys.argv[1]);from ecommerce_visual.production.candidates.main_edge61_state import RunStateStore;from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity;from ecommerce_visual.production.candidates.main_edge61_contract import Edge61Error;s=RunStateStore(Path(sys.argv[2]),anchor_path=Path(sys.argv[3]),expected_anchor_sha256=sys.argv[4]);i=TaskIdentity(**json.loads(sys.argv[5]));print(s.read(i)['state']);\ntry:s.reserve(i,'a'*64,Path(sys.argv[6]));print('BAD_RESERVED')\nexcept Edge61Error as e:print(e.code)"
  cmd=[sys.executable,'-I','-B','-c',code,str(REPO/'02_代码骨架/src'),str(self.db),str(self.anchor),self.s.expected_anchor_sha256,json.dumps(self.i.to_dict()),str(self.root/'renamed.dat')]
  p=subprocess.run(cmd,capture_output=True,text=True,timeout=10,check=True);self.assertEqual(p.stdout.splitlines(),['RUNNING','RUN_RECONCILIATION_REQUIRED'])
  self.s.finish(t,state='UNKNOWN_EXECUTION',receipt={'TEST_ONLY':'lost reply'})
  p=subprocess.run(cmd,capture_output=True,text=True,timeout=10,check=True);self.assertEqual(p.stdout.splitlines(),['UNKNOWN_EXECUTION','RUN_RECONCILIATION_REQUIRED'])
  self.err('TASK_RECONCILIATION_REQUIRED',lambda:self.s.reserve(replace(self.i,run_id='E4_NEW_RUN'),self.h,self.root/'new.dat'))
 def test_02_cross_process_atomic_reservation(self):
  code="import sys,json;from pathlib import Path;sys.path.insert(0,sys.argv[1]);from ecommerce_visual.production.candidates.main_edge61_state import RunStateStore;from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity;from ecommerce_visual.production.candidates.main_edge61_contract import Edge61Error;s=RunStateStore(Path(sys.argv[2]),anchor_path=Path(sys.argv[3]),expected_anchor_sha256=sys.argv[4]);\ntry:s.reserve(TaskIdentity(**json.loads(sys.argv[5])),'a'*64,Path(sys.argv[6]));print('RESERVED')\nexcept Edge61Error as e:print(e.code)"
  cmd=[sys.executable,'-I','-B','-c',code,str(REPO/'02_代码骨架/src'),str(self.db),str(self.anchor),self.s.expected_anchor_sha256,json.dumps(self.i.to_dict()),str(self.target)]
  ps=[subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for _ in range(3)]
  results=[]
  for p in ps:
   out,err=p.communicate(timeout=10);self.assertEqual(p.returncode,0,err);results.append(out.strip())
  self.assertCountEqual(results,['RESERVED','RUN_RECONCILIATION_REQUIRED','RUN_RECONCILIATION_REQUIRED'])
 def test_03_in_place_truncation_blocks_without_reinitialization(self):
  self.s.reserve(self.i,self.h,self.target)
  with self.db.open('r+b') as f:f.truncate(128)
  self.err('STATE_STORAGE_FAILURE',lambda:self.reopen().check_available(self.i));self.assertEqual(self.db.stat().st_size,128)
 def test_04_event_corruption_is_detected(self):
  self.s.reserve(self.i,self.h,self.target)
  with closing(sqlite3.connect(self.db)) as c,c:
   c.execute('DROP TRIGGER no_event_update');c.execute("UPDATE events SET body='{}'")
  self.err('STATE_HISTORY_CORRUPT',lambda:self.reopen().check_available(self.i))
 def test_05_actual_dat_written_but_reply_lost_stays_unknown(self):
  def op(ticket):
   cmd=[sys.executable,'-I','-B','-c',"from pathlib import Path;import sys;Path(sys.argv[1]).write_bytes(b'E4_DAT_NOT_PNG');print('bad json')",str(self.target)]
   r=run_worker(cmd,{},cwd=self.root,timeout=5,cleanup_timeout=.2,audit_sink=lambda a:self.s.record_job_audit(ticket,a))
   return _with_job_evidence(r,self.target,lambda a:read_worker_reply(r.stdout,identity=self.i,request_sha256=self.h))
  self.err('WORKER_PROTOCOL_INVALID',lambda:_with_run_gate(self.s,self.i,self.h,self.target,op))
  row=self.reopen().read(self.i);self.assertEqual(row['state'],'UNKNOWN_EXECUTION');self.assertEqual(self.target.read_bytes(),b'E4_DAT_NOT_PNG')
  a=row['receipt']['original_evidence']['supervision'];self.assertEqual(a['cleanup_result'],'VERIFIED_EMPTY');SAMPLES.append(a)
  self.err('RUN_RECONCILIATION_REQUIRED',lambda:self.s.reserve(self.i,self.h,self.root/'renamed.dat'))
  t={'attempt':row['attempt']};rp,pin=self.manual(t);self.err('OUTPUT_EXISTS',lambda:self.s.reconcile(self.i,record_path=rp,expected_sha256=pin))
  rp,pin=self.manual(t,decision='CLOSE_NO_RETRY');self.assertEqual(self.s.reconcile(self.i,record_path=rp,expected_sha256=pin),'RECONCILED_CLOSED')
  self.err('RUN_RECONCILIATION_REQUIRED',lambda:self.s.check_available(self.i))
 def test_06_reconciliation_pins_attempt_and_retry_payload(self):
  t=self.s.reserve(self.i,self.h,self.target);self.s.finish(t,state='UNKNOWN_EXECUTION',receipt={})
  rp,pin=self.manual(t,attempt='WRONG');self.err('RECONCILIATION_INVALID',lambda:self.s.reconcile(self.i,record_path=rp,expected_sha256=pin))
  rp,pin=self.manual(t);self.err('PIN_MISMATCH',lambda:self.s.reconcile(self.i,record_path=rp,expected_sha256='0'*64))
  self.assertEqual(self.s.reconcile(self.i,record_path=rp,expected_sha256=pin),'RETRY_ALLOWED')
  self.err('RECONCILIATION_SCOPE_MISMATCH',lambda:self.s.reserve(self.i,'b'*64,self.target))
  self.err('RECONCILIATION_SCOPE_MISMATCH',lambda:self.s.reserve(self.i,self.h,self.root/'renamed.dat'))
  self.assertNotEqual(self.s.reserve(self.i,self.h,self.target)['attempt'],t['attempt'])
 def test_07_invalid_utf8_plus_final_cleanup_failure_preserve_both(self):
  f=Fault('TerminateJobObject')
  e=self.err('WORKER_PROTOCOL_INVALID',lambda:_run_supervised([sys.executable,'-I','-B','-c','import sys;sys.stdout.buffer.write(bytes([255]))'],{},cwd=self.root,timeout=5,cleanup_timeout=.2,kernel_factory=lambda:f))
  a=e.evidence['supervision'];SAMPLES.append(a);self.assertEqual(a['primary_error']['type'],'UnicodeDecodeError');self.assertEqual(a['stdout_base64'],'/w==');self.assertTrue(a['cleanup_errors']);self.assertEqual(a['cleanup_result'],'FAILED_OR_UNVERIFIED');self.assertTrue(a['manual_reconciliation_required'])
 def test_08_permanent_member_query_failure_never_certifies_cleanup(self):
  f=Fault('QueryInformationJobObject',permanent=True)
  e=self.err('JOB_OPERATION_FAILED',lambda:_run_supervised([sys.executable,'-I','-B','-c','import time;time.sleep(1)'],{},cwd=self.root,timeout=5,cleanup_timeout=.2,kernel_factory=lambda:f))
  a=e.evidence['supervision'];SAMPLES.append(a);self.assertEqual(a['cleanup_result'],'FAILED_OR_UNVERIFIED');self.assertIsNone(a['job_members']);self.assertTrue(a['worker_exit_verified']);self.assertTrue(a['manual_reconciliation_required'])
 def test_09_native_descendants_cleanup_and_owned_sentinel_untouched(self):
  sentinel=subprocess.Popen([sys.executable,'-I','-B','-c','import time;time.sleep(3)'])
  try:
   code="import sys,subprocess,time;subprocess.Popen([sys.executable,'-I','-B','-c','import time;time.sleep(4)']);time.sleep(4)"
   r=run_worker([sys.executable,'-I','-B','-c',code],{},cwd=self.root,timeout=.25,cleanup_timeout=.2)
   a=r.supervision;SAMPLES.append(a);self.assertEqual(r.reason,'TIMEOUT');self.assertEqual(a['cleanup_result'],'VERIFIED_EMPTY');self.assertTrue(a['descendant_processes']);self.assertIsNone(sentinel.poll());self.assertNotIn(sentinel.pid,[x['pid'] for x in a['observed_job_members']])
  finally:sentinel.wait(timeout=6)
 def test_10_normal_nonzero_and_assignment_failure_have_audit(self):
  for code,expected in [("print('E4_OK')",0),("import sys;sys.exit(19)",19)]:
   r=self.worker(code);a=r.supervision;SAMPLES.append(a);self.assertEqual(r.returncode,expected);self.assertEqual(a['cleanup_result'],'VERIFIED_EMPTY');self.assertEqual(a['manual_reconciliation_required'],bool(expected));self.assertTrue(a['worker_pid']);self.assertTrue(a['worker_create_time'])
  f=Fault('AssignProcessToJobObject');e=self.err('JOB_OPERATION_FAILED',lambda:_run_supervised([sys.executable,'-I','-B','-c',"raise RuntimeError('MUST_NOT_RUN')"],{},cwd=self.root,timeout=5,cleanup_timeout=.2,kernel_factory=lambda:f))
  a=e.evidence['supervision'];SAMPLES.append(a);self.assertFalse(a['worker_resumed']);self.assertEqual(a['cleanup_result'],'VERIFIED_EMPTY')
 def test_11_fixed_contract_and_default_runtime_denial(self):
  engine=REPO/'02_代码骨架/engines/main_gen_edge61_c01';m=json.loads((engine/'compatibility_manifest.json').read_text('utf-8'))
  contract,data=load_contract(engine,manifest_sha256=sha(engine/'compatibility_manifest.json'),approval_path=REPO/'03_交付产物'/m['development_approval']['ref'])
  self.err('INTEGRATION_NOT_AUTHORIZED',lambda:runtime_authorization(contract,None,None,self.i))
  self.s.bind_runtime_grant({'state_store_id':self.s.store_id,'state_anchor_sha256':self.s.expected_anchor_sha256})
  self.err('STATE_STORE_UNAPPROVED',lambda:self.s.bind_runtime_grant({'state_store_id':self.s.store_id,'state_anchor_sha256':'0'*64}))
r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Review))
summary={'mode':MODE,'python':sys.version,'test_count':r.testsRun,'failures':len(r.failures),'errors':len(r.errors),'skipped':len(r.skipped),'success':r.wasSuccessful(),'scope':'INDEPENDENT_HARMLESS_ONLY_NO_BROWSER_NO_ENGINE_NO_PNG'}
write(EV/(MODE+'_summary.json'),summary);write(EV/(MODE+'_raw_job_audits.local.json'),SAMPLES);print(json.dumps(summary));sys.exit(0 if r.wasSuccessful() else 1)
