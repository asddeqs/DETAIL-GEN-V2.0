"""G2 process-observation boundaries. NO Edge, pipeline invocation or PNG."""
import copy
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

from ecommerce_visual.production.candidates.main_edge61_contract import Edge61Error
from ecommerce_visual.production.candidates.main_edge61_job_observer import (
    validate_snapshot_rows,validate_rpc,validate_observation,policy,Pipe,MAX_FRAME)
from ecommerce_visual.production.candidates.main_edge61_supervisor import _kernel,_SA
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity

REPO=Path(__file__).resolve().parents[3]
ENGINE=REPO/'02_代码骨架/engines/main_gen_edge61_c02'
IDENTITY=TaskIdentity('TEST_ONLY_G2_PRODUCT','TEST_ONLY_G2_TASK','TEST_ONLY_G2_RUN','MAIN','MAIN-01').to_dict()

def observation(request):
    return {'identity':IDENTITY,'attempt':'TEST_ONLY_ATTEMPT','request_sha256':request['request_sha256'],
            'manifest_sha256':request['manifest_sha256'],'policy':policy()}

def harmless_request():
    return {'identity':IDENTITY,'state_attempt_id':'TEST_ONLY_ATTEMPT','manifest_sha256':'b'*64,'request_sha256':'a'*64}

HARMLESS_WORKER=r'''
import sys,json,time,os,subprocess
from pathlib import Path
r=json.load(sys.stdin);r.pop('cancel_file')
sys.path.insert(0,sys.argv[1])
from modules.browser_render import ProcessObserver
client=ProcessObserver(r.pop('process_observer_transport'),{'identity':r['identity'],'attempt':r['state_attempt_id'],'request_sha256':r['request_sha256'],'manifest_sha256':r['manifest_sha256']})
samples=[]
try:
 for i in range(int(sys.argv[2])):
  phase='cleanup' if i==int(sys.argv[2])-1 else 'launch'
  rows=client.snapshot(timeout=1.5 if phase=='cleanup' else 2,phase=phase)
  samples.append({'pids':[x['pid'] for x in rows],'created':[x['created'] for x in rows],
    'metadata_complete':all(x['command'] and x['image_path'] and x['in_job'] for x in rows),'phase':phase})
 print(json.dumps({'TEST_ONLY':True,'samples':samples,'client_evidence':client.evidence}))
finally:
 errors=client.close()
 if errors:raise RuntimeError(str(errors))
'''


class MetadataBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.before={100:{'pid':100,'created':133000000000000001,'image_path':r'C:\TestOnly\python.exe'}}
        self.after=copy.deepcopy(self.before)
        self.rows=[{'pid':100,'parent':10,'command':'python "中文 quoted path" --flag=value','cim_created':133000000000000000}]
    def fail(self,code,fn):
        with self.assertRaises(Edge61Error) as e:fn()
        self.assertEqual(e.exception.code,code)
    def merge(self):return validate_snapshot_rows(self.before,self.after,self.rows,[])
    def test_native_filetime_keeps_integer_precision(self):
        self.assertEqual(self.merge()[0]['created'],133000000000000001)
    def test_complete_unicode_quoted_command(self):self.assertEqual(self.merge()[0]['command'],self.rows[0]['command'])
    def test_long_command_not_truncated(self):
        self.rows[0]['command']='x'*100000;self.assertEqual(len(self.merge()[0]['command']),100000)
    def test_missing_live_row_fails(self):
        self.rows=[];self.fail('OBSERVER_METADATA_MISSING',self.merge)
    def test_null_command_fails(self):
        self.rows[0]['command']=None;self.fail('OBSERVER_METADATA_MISSING',self.merge)
    def test_empty_command_fails(self):
        self.rows[0]['command']='';self.fail('OBSERVER_METADATA_MISSING',self.merge)
    def test_cross_job_pid_fails(self):
        self.rows[0]['pid']=200;self.fail('OBSERVER_PROTOCOL_INVALID',self.merge)
    def test_duplicate_pid_fails(self):
        self.rows*=2;self.fail('OBSERVER_PROTOCOL_INVALID',self.merge)
    def test_pid_reuse_fails(self):
        self.after[100]['created']+=100;self.fail('OBSERVER_IDENTITY_CHANGED',self.merge)
    def test_cim_identity_mismatch_fails(self):
        self.rows[0]['cim_created']+=100;self.fail('OBSERVER_IDENTITY_CHANGED',self.merge)
    def test_new_member_requires_fresh_capture(self):
        self.after[200]=dict(self.before[100],pid=200);self.assertIsNone(self.merge())
    def test_exited_member_requires_fresh_capture(self):
        self.after={};self.assertIsNone(self.merge())
    def test_not_array_fails(self):
        self.rows={};self.fail('OBSERVER_PROTOCOL_INVALID',self.merge)


class ProtocolBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.binding={'TEST_ONLY':'CAPABILITY'}
        self.q={'op':'SNAPSHOT','phase':'launch','deadline':time.monotonic()+2,'sequence':1,'binding':self.binding}
    def error(self,code,fn):
        with self.assertRaises(Edge61Error) as e:fn()
        self.assertEqual(e.exception.code,code)
    def rpc(self):return validate_rpc(self.q,self.binding,1,time.monotonic()+90)
    def test_valid_launch(self):self.assertEqual(self.rpc()[0],'launch')
    def test_cleanup_cap(self):
        self.q.update(phase='cleanup',deadline=time.monotonic()+20)
        start=time.monotonic();self.assertLessEqual(self.rpc()[1]-start,1.501)
    def test_stale_sequence(self):
        self.q['sequence']=0;self.error('OBSERVER_BINDING_INVALID',self.rpc)
    def test_wrong_binding(self):
        self.q['binding']={};self.error('OBSERVER_BINDING_INVALID',self.rpc)
    def test_arbitrary_pids_rejected(self):
        self.q['pids']=[1];self.error('OBSERVER_BINDING_INVALID',self.rpc)
    def test_arbitrary_script_rejected(self):
        self.q['script']='x';self.error('OBSERVER_BINDING_INVALID',self.rpc)
    def test_unknown_operation(self):
        self.q['op']='TERMINATE';self.error('OBSERVER_BINDING_INVALID',self.rpc)
    def test_nan_deadline(self):
        self.q['deadline']=math.nan;self.error('OBSERVER_PROTOCOL_INVALID',self.rpc)
    def test_unknown_phase(self):
        self.q['phase']='retry';self.error('OBSERVER_PROTOCOL_INVALID',self.rpc)
    def test_observation_binding_valid(self):self.assertEqual(validate_observation(observation(harmless_request()))['identity'],IDENTITY)
    def test_observation_budget_cannot_increase(self):
        v=observation(harmless_request());v['policy']['ready_seconds']=6
        self.error('OBSERVER_POLICY_INVALID',lambda:validate_observation(v))
    def test_observation_manifest_missing(self):
        v=observation(harmless_request());v['manifest_sha256']=''
        self.error('OBSERVER_BINDING_INVALID',lambda:validate_observation(v))


@unittest.skipUnless(os.name=='nt','Native anonymous pipes require Windows')
class PipeBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.k=_kernel();r,w=W.HANDLE(),W.HANDLE();sa=_SA(C.sizeof(_SA),None,False)
        if not self.k.CreatePipe(C.byref(r),C.byref(w),C.byref(sa),0):raise OSError('Test pipe creation failed')
        self.pipe=Pipe(r.value,w.value);self.addCleanup(lambda:self.pipe.close(time.monotonic()+1))
    def test_round_trip(self):
        self.pipe.write({'x':'中文'},time.monotonic()+1);self.assertEqual(self.pipe.read(time.monotonic()+1),{'x':'中文'})
    def test_read_timeout_is_bounded(self):
        start=time.monotonic()
        with self.assertRaises(Edge61Error):self.pipe.read(start+.05)
        self.assertLess(time.monotonic()-start,.25)
    def test_zero_frame_rejected(self):
        data=C.create_string_buffer(b'\0'*4);got=W.DWORD()
        self.k.WriteFile.argtypes=[W.HANDLE,C.c_void_p,W.DWORD,C.POINTER(W.DWORD),C.c_void_p];self.k.WriteFile.restype=W.BOOL
        self.k.WriteFile(self.pipe.w,data,4,C.byref(got),None)
        with self.assertRaises(Edge61Error) as e:self.pipe.read(time.monotonic()+1)
        self.assertEqual(e.exception.code,'OBSERVER_FRAME_LIMIT')
    def test_oversize_frame_not_written(self):
        with self.assertRaises(Edge61Error) as e:self.pipe.write({'x':'x'*MAX_FRAME},time.monotonic()+1)
        self.assertEqual(e.exception.code,'OBSERVER_FRAME_LIMIT')
    def test_backpressure_cancellation_evidence(self):
        start=time.monotonic()
        with self.assertRaises(Edge61Error):self.pipe.write({'x':'x'*200000},start+.05)
        errors=self.pipe.close(time.monotonic()+1)
        self.assertFalse(errors);self.assertLess(time.monotonic()-start,1.5)
