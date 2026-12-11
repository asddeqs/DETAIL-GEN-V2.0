"""C02 owned-Job observation. No process is started on import.

Only the supervisor owns the Job. CIM enriches native-held process identities;
it never grants ownership and cannot select a process for termination.
"""
import base64
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import threading
import time
import uuid

from .main_edge61_contract import Edge61Error, require

MAX_FRAME = 8 * 1024 * 1024
MAX_MEMBERS = 128
POLICY_ID = 'MAIN-JOB-OBSERVER-R01'

# Fixed program, never caller-provided PowerShell. Only integer PIDs from the
# native Job are accepted. No process creation, Stop-Process or global scan.
BROKER_SCRIPT = r'''
$ErrorActionPreference='Stop'
[Console]::InputEncoding=[System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false)
$boot=[Diagnostics.Stopwatch]::StartNew()
try {
 Import-Module (Join-Path $PSHOME 'Modules\CimCmdlets\CimCmdlets.psd1') -ErrorAction Stop
 $warm=[Diagnostics.Stopwatch]::StartNew()
 $self=Get-CimInstance Win32_Process -Filter ('ProcessId='+$PID)
 if($null -eq $self -or [string]::IsNullOrEmpty($self.CommandLine)){throw 'WARMUP_METADATA_MISSING'}
 $warm.Stop()
 [Console]::Out.WriteLine((@{ok=$true;kind='READY';pid=$PID;cim_ms=$warm.Elapsed.TotalMilliseconds;bootstrap_ms=$boot.Elapsed.TotalMilliseconds}|ConvertTo-Json -Compress -Depth 8))
 while($null -ne ($line=[Console]::In.ReadLine())) {
  try {
   if($line.Length -gt 65536){throw 'REQUEST_TOO_LARGE'}
   $q=ConvertFrom-Json -InputObject $line
   if($q.op -eq 'STOP'){[Console]::Out.WriteLine('{"ok":true,"kind":"STOPPED"}');break}
   if($q.op -ne 'SNAPSHOT'){throw 'OPERATION_INVALID'}
   $ids=@($q.pids)
   if($ids.Count -lt 1 -or $ids.Count -gt 128){throw 'PID_SET_INVALID'}
   foreach($id in $ids){if($id -isnot [int] -and $id -isnot [long]){throw 'PID_TYPE_INVALID'};if($id -le 0 -or $id -gt 4294967295){throw 'PID_INVALID'}}
   $filter=(@($ids|ForEach-Object {'ProcessId='+[long]$_}) -join ' OR ')
   $clock=[Diagnostics.Stopwatch]::StartNew()
   $rows=@(Get-CimInstance Win32_Process -Filter $filter | ForEach-Object {
    if($null -eq $_.CreationDate){throw 'CREATION_METADATA_MISSING'}
    @{pid=[long]$_.ProcessId;parent=[long]$_.ParentProcessId;command=$_.CommandLine;cim_created=$_.CreationDate.ToUniversalTime().ToFileTimeUtc()}
   })
   $clock.Stop()
   [Console]::Out.WriteLine((@{ok=$true;kind='SNAPSHOT';sequence=$q.sequence;rows=$rows;cim_ms=$clock.Elapsed.TotalMilliseconds}|ConvertTo-Json -Compress -Depth 8))
  } catch {
   [Console]::Out.WriteLine((@{ok=$false;kind='ERROR';message=$_.Exception.Message}|ConvertTo-Json -Compress -Depth 8))
  }
 }
} catch {
 [Console]::Out.WriteLine((@{ok=$false;kind='ERROR';message=$_.Exception.Message}|ConvertTo-Json -Compress -Depth 8))
 exit 1
}
'''


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')


def policy():
    return {'policy_id': POLICY_ID, 'ready_seconds': 5, 'query_seconds': 2,
            'cleanup_query_seconds': 1.5, 'worker_seconds': 90, 'cleanup_seconds': 5,
            'max_frame': MAX_FRAME, 'max_members': MAX_MEMBERS,
            'broker_script_sha256': hashlib.sha256(BROKER_SCRIPT.encode('utf-8')).hexdigest(),
            'powershell_sha256': '95ce2acbc6cd9d7f4a22759d39a8d40fc2a53ceeecf068ef856849f0d2076961'}


def io_kernel():
    require(os.name == 'nt', 'OBSERVER_PLATFORM_UNSUPPORTED', 'Windows required')
    k = C.WinDLL('kernel32', use_last_error=True)
    signatures = {
        'ReadFile': ([W.HANDLE,C.c_void_p,W.DWORD,C.POINTER(W.DWORD),C.c_void_p],W.BOOL),
        'WriteFile': ([W.HANDLE,C.c_void_p,W.DWORD,C.POINTER(W.DWORD),C.c_void_p],W.BOOL),
        'PeekNamedPipe': ([W.HANDLE,C.c_void_p,W.DWORD,C.c_void_p,C.POINTER(W.DWORD),C.c_void_p],W.BOOL),
        'OpenThread': ([W.DWORD,W.BOOL,W.DWORD],W.HANDLE),
        'CancelSynchronousIo': ([W.HANDLE],W.BOOL),
        'CloseHandle': ([W.HANDLE],W.BOOL),
    }
    for name,(args,ret) in signatures.items():
        fn=getattr(k,name);fn.argtypes=args;fn.restype=ret
    return k


class Pipe:
    """Single-reader anonymous pipe; bounded writes on an owned I/O thread.

    Cancellation is requested, never reported as completed until thread exit.
    Parent Job cleanup remains authoritative if a peer stops consuming data.
    """
    def __init__(self, read_handle, write_handle):
        self.k=io_kernel();self.r=read_handle;self.w=write_handle
        self.stop=threading.Event();self.writers=[];self.buffer=bytearray()

    def _remaining(self,deadline):
        if self.stop.is_set() or time.monotonic()>=deadline:
            raise Edge61Error('OBSERVER_DEADLINE','IPC deadline or cancellation')

    def _read_some(self,deadline):
        while True:
            self._remaining(deadline)
            available=W.DWORD()
            if not self.k.PeekNamedPipe(self.r,None,0,None,C.byref(available),None):
                raise Edge61Error('OBSERVER_PIPE_BROKEN',str(C.WinError(C.get_last_error())))
            if available.value:
                n=min(available.value,65536);buf=C.create_string_buffer(n);got=W.DWORD()
                if not self.k.ReadFile(self.r,buf,n,C.byref(got),None) or not got.value:
                    raise Edge61Error('OBSERVER_PIPE_BROKEN','Read failed')
                self._remaining(deadline)
                return buf.raw[:got.value]
            time.sleep(min(.002,max(0,deadline-time.monotonic())))

    def read(self,deadline,*,line=False):
        while True:
            self._remaining(deadline)
            if line:
                pos=self.buffer.find(b'\n')
                if pos>=0:
                    raw=bytes(self.buffer[:pos]);del self.buffer[:pos+1];break
            elif len(self.buffer)>=4:
                size=int.from_bytes(self.buffer[:4],'big')
                require(0<size<=MAX_FRAME,'OBSERVER_FRAME_LIMIT','Invalid frame size')
                if len(self.buffer)>=4+size:
                    raw=bytes(self.buffer[4:4+size]);del self.buffer[:4+size];break
            require(len(self.buffer)<=MAX_FRAME+4,'OBSERVER_FRAME_LIMIT','Reply too large')
            self.buffer.extend(self._read_some(deadline))
        require(0<len(raw)<=MAX_FRAME,'OBSERVER_FRAME_LIMIT','Invalid frame size')
        try:
            from .main_edge61_contract import decode
            value=decode(raw.lstrip(b'\xef\xbb\xbf'))
        except Exception as exc:
            raise Edge61Error('OBSERVER_PROTOCOL_INVALID','Invalid JSON') from exc
        require(type(value) is dict,'OBSERVER_PROTOCOL_INVALID','Object required')
        return value

    def write(self,value,deadline,*,line=False):
        self._remaining(deadline)
        raw=canonical(value)
        require(0<len(raw)<=MAX_FRAME,'OBSERVER_FRAME_LIMIT','Frame too large')
        data=raw+b'\n' if line else len(raw).to_bytes(4,'big')+raw
        errors=[]
        def send():
            try:
                sent=0
                while sent<len(data):
                    if self.stop.is_set():raise OSError('IPC cancelled')
                    chunk=data[sent:sent+65536];buf=C.create_string_buffer(chunk);n=W.DWORD()
                    if not self.k.WriteFile(self.w,buf,len(chunk),C.byref(n),None) or not n.value:
                        raise OSError(str(C.WinError(C.get_last_error())))
                    sent+=n.value
            except BaseException as exc:errors.append(str(exc))
        t=threading.Thread(target=send,daemon=True);self.writers.append(t);t.start()
        t.join(max(0,deadline-time.monotonic()))
        if t.is_alive():
            self.stop.set();self._cancel(t)
            raise Edge61Error('OBSERVER_DEADLINE','IPC write completion unknown')
        self.writers.remove(t)
        require(not errors,'OBSERVER_PIPE_BROKEN','; '.join(errors))
        self._remaining(deadline)

    def _cancel(self,t):
        h=self.k.OpenThread(1,False,t.native_id)
        if h:
            try:self.k.CancelSynchronousIo(h)
            finally:self.k.CloseHandle(h)

    def close(self,deadline):
        self.stop.set();errors=[]
        for t in self.writers:
            self._cancel(t);t.join(max(0,deadline-time.monotonic()))
            if t.is_alive():errors.append('IPC_WRITER_EXIT_UNVERIFIED')
        for h in (self.r,self.w):
            if h and not self.k.CloseHandle(h):errors.append('IPC_HANDLE_CLOSE_FAILED')
        self.r=self.w=None
        return errors


def validate_observation(value):
    from .mcs_identity import TaskIdentity
    require(type(value) is dict and set(value)=={'identity','attempt','request_sha256','manifest_sha256','policy'},
            'OBSERVER_BINDING_INVALID','Exact parent observation binding required')
    require(type(value['identity']) is dict,'OBSERVER_BINDING_INVALID','Identity required')
    identity=TaskIdentity(**value['identity'])
    require(identity.module=='MAIN' and identity.slot=='MAIN-01','OBSERVER_BINDING_INVALID','MAIN identity required')
    require(type(value['attempt']) is str and bool(value['attempt']), 'OBSERVER_BINDING_INVALID','Attempt required')
    for key in ('request_sha256','manifest_sha256'):
        v=value[key]
        require(type(v) is str and len(v)==64 and all(c in '0123456789abcdef' for c in v),
                'OBSERVER_BINDING_INVALID',key)
    require(value['policy']==policy(),'OBSERVER_POLICY_INVALID','Exact approved observation policy required')
    return value


def validate_snapshot_rows(before,after,data,ledger):
    """Pure metadata boundary; ownership must already be established natively."""
    require(type(data) is list,'OBSERVER_PROTOCOL_INVALID','CIM array required')
    mapped={}
    for row in data:
        require(type(row) is dict and type(row.get('pid')) is int and row['pid'] in before and row['pid'] not in mapped,
                'OBSERVER_PROTOCOL_INVALID','Unexpected/duplicate PID')
        mapped[row['pid']]=row
    if set(before)!=set(after):return None
    result=[]
    for pid,native in before.items():
        require(after[pid]['created']==native['created'],'OBSERVER_IDENTITY_CHANGED','Process identity changed')
        row=mapped.get(pid)
        require(row is not None and type(row.get('command')) is str and bool(row['command']) and
                type(row.get('parent')) is int and type(row.get('cim_created')) is int,
                'OBSERVER_METADATA_MISSING','Live member metadata missing')
        require(abs(row['cim_created']-native['created'])<=10,'OBSERVER_IDENTITY_CHANGED','CIM creation metadata differs')
        role=next((x['role'] for x in ledger if x['pid']==pid and x['created']==native['created']),'DESCENDANT')
        result.append({k:native[k] for k in ('pid','created','image_path')}|{'parent':row['parent'],'command':row['command'],
            'cim_created':row['cim_created'],'in_job':True,'alive':True,'role':role})
    return result


def validate_rpc(q,binding,seq,outer_deadline):
    require(type(q) is dict and set(q)=={'op','phase','deadline','sequence','binding'} and
            q['binding']==binding and type(q['sequence']) is int and q['sequence']==seq and q['op']=='SNAPSHOT',
            'OBSERVER_BINDING_INVALID','Request binding/sequence mismatch')
    phase=q['phase'];deadline=q['deadline']
    require(phase in ('launch','cleanup') and type(deadline) in (int,float) and math.isfinite(deadline),
            'OBSERVER_PROTOCOL_INVALID','Deadline/phase invalid')
    return phase,min(deadline,outer_deadline,time.monotonic()+(1.5 if phase=='cleanup' else 2))


class JobObserver:
    """Parent-only owner of the broker and the worker snapshot RPC endpoint."""
    def __init__(self,k,job,audit,observation,outer_deadline,checkpoint):
        self.k=k;self.job=job;self.audit=audit;self.observation=validate_observation(observation)
        self.outer_deadline=outer_deadline;self.checkpoint=checkpoint;self.handles=set()
        self.service=None;self.channel=None;self.server=None;self.binding=None;self.sequence=0
        self.failed=None;self.fatal_error=None;self.broker=None;self.child_handles=();self.snapshots=[]
        self.audit['observer']={'policy_id':POLICY_ID,'state':'NOT_STARTED','snapshots':self.snapshots,
                                'role_ledger':[],'cleanup_errors':[],'timing':{}}
        self._configure_native()

    def _configure_native(self):
        self.k.QueryFullProcessImageNameW.argtypes=[W.HANDLE,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD)]
        self.k.QueryFullProcessImageNameW.restype=W.BOOL
        self.k.GetSystemDirectoryW.argtypes=[W.LPWSTR,W.UINT];self.k.GetSystemDirectoryW.restype=W.UINT

    def _check(self,ok,reason):
        require(bool(ok),'OBSERVER_NATIVE_FAILED',reason+': '+str(C.WinError(C.get_last_error())))

    def _pipe(self):
        from .main_edge61_supervisor import _SA
        a,b=W.HANDLE(),W.HANDLE();sa=_SA(C.sizeof(_SA),None,True)
        self._check(self.k.CreatePipe(C.byref(a),C.byref(b),C.byref(sa),0),'Create observer pipe')
        self.handles.update((a.value,b.value));return a.value,b.value

    def _close(self,h):
        if h in self.handles:
            self._check(self.k.CloseHandle(h),'Close observer handle');self.handles.remove(h)

    def _spawn(self,command,cwd):
        from .main_edge61_supervisor import _SIX,_SI,_PI,_created
        child_in,parent_in=self._pipe();parent_out,child_out=self._pipe();parent_err,child_err=self._pipe()
        for h in (parent_in,parent_out,parent_err):self._check(self.k.SetHandleInformation(h,1,0),'Restrict parent handle')
        size=C.c_size_t();attrs=None;process=thread=None;assigned=resumed=False
        try:
            self.k.InitializeProcThreadAttributeList(None,1,0,C.byref(size))
            storage=C.create_string_buffer(size.value);attrs=C.cast(storage,C.c_void_p)
            self._check(self.k.InitializeProcThreadAttributeList(attrs,1,0,C.byref(size)),'Init broker attributes')
            inherited=(W.HANDLE*3)(child_in,child_out,child_err)
            self._check(self.k.UpdateProcThreadAttribute(attrs,0,0x20002,C.cast(inherited,C.c_void_p),C.sizeof(inherited),None,None),'Broker handle allowlist')
            si=_SIX();si.StartupInfo.cb=C.sizeof(si);si.StartupInfo.dwFlags=0x100
            si.StartupInfo.hStdInput=child_in;si.StartupInfo.hStdOutput=child_out;si.StartupInfo.hStdError=child_err;si.lpAttributeList=attrs
            pi=_PI();line=C.create_unicode_buffer(subprocess.list2cmdline(command))
            self._check(self.k.CreateProcessW(command[0],line,None,None,True,0x80000|4|0x8000000,None,str(cwd),C.byref(si),C.byref(pi)),'Create suspended broker')
            process=pi.hProcess;thread=pi.hThread;self.handles.update((process,thread))
            self.service=(process,pi.dwProcessId,_created(self.k,process))
            self.audit['observer']['role_ledger'].append({'role':'BROKER','pid':pi.dwProcessId,'created':self.service[2]})
            self._check(self.k.AssignProcessToJobObject(self.job,process),'Assign broker before resume');assigned=True
            member=W.BOOL();self._check(self.k.IsProcessInJob(process,self.job,C.byref(member)) and member.value,'Broker membership')
            self._check(self.service[2] is not None,'Broker creation time')
            self.checkpoint(self.audit)
            self._check(self.k.ResumeThread(thread)!=0xFFFFFFFF,'Resume broker');resumed=True
            return parent_out,parent_in,parent_err
        finally:
            if process and not resumed:
                if not self.k.TerminateProcess(process,126):self.audit['observer']['cleanup_errors'].append('BROKER_SUSPENDED_TERMINATION_FAILED')
            if attrs:self.k.DeleteProcThreadAttributeList(attrs)
            if thread:self._close(thread)
            for h in (child_in,child_out,child_err):self._close(h)

    def start(self):
        started=time.monotonic()
        try:self._start()
        except BaseException as exc:
            self.failed=getattr(exc,'code',type(exc).__name__)
            self.audit['observer']['state']='BOOTSTRAP_FAILED'
            self.audit['observer']['bootstrap_error']=str(exc)
            raise
        finally:
            self.audit['observer']['timing']['ready_attempt_seconds']=time.monotonic()-started
            self.audit['observer']['timing']['bootstrap_attempts']=1

    def _start(self):
        started=time.monotonic();deadline=min(self.outer_deadline,started+5)
        timing=self.audit['observer']['timing']
        buf=C.create_unicode_buffer(32768);length=self.k.GetSystemDirectoryW(buf,len(buf))
        self._check(0<length<len(buf),'Native PowerShell directory')
        home=Path(buf.value)/'WindowsPowerShell/v1.0';exe=home/'powershell.exe'
        # No environment mutation: module imports are rooted inside the fixed program.
        require(hashlib.sha256(exe.read_bytes()).hexdigest()==policy()['powershell_sha256'],
                'OBSERVER_EXECUTABLE_CHANGED','Native PowerShell identity differs')
        timing['directory_and_hash_seconds']=time.monotonic()-started
        script="$env:PSModulePath='"+str(home/'Modules').replace("'","''")+"';"+BROKER_SCRIPT
        command=[str(exe),'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',base64.b64encode(script.encode('utf-16-le')).decode('ascii')]
        clock=time.monotonic();r,w,err=self._spawn(command,home)
        timing['spawn_seconds']=time.monotonic()-clock
        self.broker=Pipe(r,w);self.handles.difference_update((r,w))
        self.stderr_handle=err
        clock=time.monotonic();response=self.broker.read(deadline,line=True)
        timing['ready_ipc_wait_seconds']=time.monotonic()-clock;clock=time.monotonic()
        require(response.get('ok') is True and response.get('kind')=='READY' and response.get('pid')==self.service[1],
                'OBSERVER_READY_FAILED',str(response))
        self.audit['observer']['timing'].update(ready_seconds=time.monotonic()-started,
            bootstrap_ms=response['bootstrap_ms'],warmup_cim_ms=response['cim_ms'])
        timing['ready_validation_seconds']=time.monotonic()-clock
        self.audit['observer']['state']='READY';self.checkpoint(self.audit)

    def prepare_worker_handles(self):
        server_in,child_out=self._pipe();child_in,server_out=self._pipe()
        for h in (server_in,server_out):self._check(self.k.SetHandleInformation(h,1,0),'Restrict RPC parent')
        self.channel=Pipe(server_in,server_out);self.handles.difference_update((server_in,server_out))
        self.child_handles=(child_in,child_out)
        return self.child_handles

    def bind_worker(self,pid,created):
        self.binding={k:self.observation[k] for k in ('identity','attempt','request_sha256','manifest_sha256')}
        self.binding.update(job_id=self.audit['job_id'],worker_pid=pid,worker_create_time=created,
                            nonce=uuid.uuid4().hex,epoch=uuid.uuid4().hex)
        self.audit['observer']['role_ledger'].append({'role':'WORKER','pid':pid,'created':created})
        for h in self.child_handles:self._close(h)
        self.server=threading.Thread(target=self._serve,daemon=True);self.server.start()
        return {'schema':'main-job-observer-transport/1','read_handle':self.child_handles[0],
                'write_handle':self.child_handles[1],'binding':self.binding,'outer_deadline':self.outer_deadline}

    def _capture(self):
        from .main_edge61_supervisor import _job_ids,_created
        rows={}
        try:
            ids=_job_ids(self.k,self.job)
            require(len(ids)<=MAX_MEMBERS,'OBSERVER_MEMBER_LIMIT','Job member cap')
            for pid in ids:
                h=self.k.OpenProcess(0x1000|0x100000,False,pid)
                if not h:
                    if C.get_last_error()==87:continue
                    self._check(False,'Open member')
                keep=False
                try:
                    member=W.BOOL();self._check(self.k.IsProcessInJob(h,self.job,C.byref(member)),'Verify membership')
                    require(member.value,'OBSERVER_IDENTITY_CHANGED','Job PID no longer belongs')
                    status=self.k.WaitForSingleObject(h,0)
                    require(status in (0,258),'OBSERVER_IDENTITY_CHANGED','Unknown liveness')
                    stamp=_created(self.k,h);require(stamp is not None,'OBSERVER_IDENTITY_CHANGED','Creation time missing')
                    prior=self.audit['_seen'].get(pid,stamp)
                    require(prior==stamp,'OBSERVER_IDENTITY_CHANGED','PID reused')
                    self.audit['_seen'][pid]=stamp
                    if status==0:continue
                    buf=C.create_unicode_buffer(32768);size=W.DWORD(len(buf))
                    self._check(self.k.QueryFullProcessImageNameW(h,0,buf,C.byref(size)),'Member image path')
                    rows[pid]={'pid':pid,'created':stamp,'image_path':buf.value,'handle':h};keep=True
                finally:
                    if not keep:self.k.CloseHandle(h)
            return rows
        except BaseException:
            self._release(rows);raise

    def _release(self,rows):
        for row in rows.values():
            if not self.k.CloseHandle(row['handle']):self.audit['observer']['cleanup_errors'].append('MEMBER_HANDLE_CLOSE_FAILED')

    def snapshot(self,deadline,phase):
        start=time.monotonic();timing={'phase':phase,'started_monotonic':start,'native_seconds':0,'ipc_seconds':0,'cim_seconds':0,'validation_seconds':0}
        try:
            require(self.failed is None,'OBSERVER_UNAVAILABLE','Observer previously failed; no restart')
            for _ in range(3):
                require(time.monotonic()<deadline,'OBSERVER_DEADLINE','Snapshot deadline')
                before=after={}
                try:
                    clock=time.monotonic();before=self._capture();timing['native_seconds']+=time.monotonic()-clock
                    require(bool(before),'OBSERVER_EMPTY_UNVERIFIED','Active worker Job cannot be empty')
                    self.sequence+=1;clock=time.monotonic()
                    self.broker.write({'op':'SNAPSHOT','sequence':self.sequence,'pids':sorted(before)},deadline,line=True)
                    reply=self.broker.read(deadline,line=True);roundtrip=time.monotonic()-clock
                    timing['broker_roundtrip_seconds']=timing.get('broker_roundtrip_seconds',0)+roundtrip
                    require(reply.get('ok') is True and reply.get('kind')=='SNAPSHOT' and reply.get('sequence')==self.sequence,
                            'OBSERVER_CIM_FAILED',str(reply))
                    cim=reply.get('cim_ms');require(type(cim) in (int,float) and math.isfinite(cim) and cim>=0,'OBSERVER_PROTOCOL_INVALID','CIM timing')
                    timing['cim_seconds']+=cim/1000
                    timing['ipc_seconds']+=max(0,roundtrip-cim/1000)
                    clock=time.monotonic();after=self._capture();timing['native_seconds']+=time.monotonic()-clock
                    clock=time.monotonic()
                    result=validate_snapshot_rows(before,after,reply.get('rows'),self.audit['observer']['role_ledger'])
                    timing['validation_seconds']+=time.monotonic()-clock
                    if result is None:
                        timing.setdefault('membership_changes',[]).append({'before':[{k:r[k] for k in ('pid','created','image_path')} for r in before.values()],
                            'after':[{k:r[k] for k in ('pid','created','image_path')} for r in after.values()],
                            'exited_native_identities':[{k:before[p][k] for k in ('pid','created')} for p in set(before)-set(after)]})
                        continue
                    require(time.monotonic()<deadline,'OBSERVER_DEADLINE','Snapshot validation deadline')
                    timing.update(ok=True,sequence=self.sequence,member_count=len(result),finished_monotonic=time.monotonic())
                    # Raw commands and paths stay in the protected local audit.
                    # Public delivery redacts values while preserving their SHA.
                    timing['processes']=result
                    return result
                finally:self._release(before);self._release(after)
            raise Edge61Error('OBSERVATION_UNSTABLE','Job membership changed; no stable bounded snapshot')
        except BaseException as exc:
            self.failed=getattr(exc,'code',type(exc).__name__);timing.update(ok=False,error=self.failed)
            raise
        finally:
            timing['total_seconds']=time.monotonic()-start
            self.snapshots.append(timing)
            self.audit['observer']['state']='FAILED' if self.failed else 'READY'

    def _serve(self):
        seq=0
        try:
            while not self.channel.stop.is_set():
                q=self.channel.read(self.outer_deadline)
                seq+=1
                phase,deadline=validate_rpc(q,self.binding,seq,self.outer_deadline)
                start=time.monotonic()
                try:
                    rows=self.snapshot(deadline,phase)
                    reply={'ok':True,'binding':self.binding,'sequence':seq,'rows':rows}
                except Exception as exc:
                    reply={'ok':False,'binding':self.binding,'sequence':seq,'code':getattr(exc,'code','OBSERVER_FAILED'),'message':str(exc)}
                # A snapshot cannot authorize the next stage until its durable
                # audit callback has succeeded. A write failure never gets a
                # successful reply, even if the CIM query itself succeeded.
                self.checkpoint(self.audit)
                self.channel.write(reply,deadline)
                self.snapshots[-1]['rpc_parent_seconds']=time.monotonic()-start
        except BaseException as exc:
            if not self.channel.stop.is_set():
                if getattr(exc,'code',None)=='OBSERVER_PIPE_BROKEN':
                    self.audit['observer']['peer_closed']=True
                else:
                    self.failed=getattr(exc,'code',type(exc).__name__)
                    self.fatal_error={'code':self.failed,'message':str(exc)}
                    self.audit['observer']['state']='FAILED'
                    self.audit['observer']['server_error']=str(exc)

    def stop(self,deadline):
        start=time.monotonic();errors=self.audit['observer']['cleanup_errors']
        if self.channel:
            self.channel.stop.set()
            if self.server:self.server.join(max(0,deadline-time.monotonic()))
            if self.server and self.server.is_alive():errors.append('OBSERVER_SERVER_EXIT_UNVERIFIED')
            errors.extend(self.channel.close(deadline))
        if self.broker:
            try:
                if self.failed is None:
                    self.broker.write({'op':'STOP'},deadline,line=True)
                    reply=self.broker.read(deadline,line=True)
                    require(reply.get('ok') is True and reply.get('kind')=='STOPPED','OBSERVER_STOP_FAILED','Stop acknowledgement missing')
            except Exception as exc:errors.append(str(exc))
            errors.extend(self.broker.close(deadline))
        if self.service:
            h,pid,stamp=self.service
            state=self.k.WaitForSingleObject(h,int(max(0,deadline-time.monotonic())*1000))
            if state!=0:errors.append('BROKER_EXIT_UNVERIFIED')
            else:
                code=W.DWORD()
                if not self.k.GetExitCodeProcess(h,C.byref(code)) or code.value:errors.append('BROKER_EXIT_FAILED')
                self.audit['observer']['returncode']=code.value
        for h in list(self.handles):
            try:self._close(h)
            except Exception as exc:errors.append(str(exc))
        self.audit['observer']['timing']['cleanup_seconds']=time.monotonic()-start
        self.audit['observer']['state']='STOP_FAILED' if errors else 'STOPPED'
        for error in errors:self.audit['cleanup_errors'].append({'step':'observer_cleanup','error':error})
