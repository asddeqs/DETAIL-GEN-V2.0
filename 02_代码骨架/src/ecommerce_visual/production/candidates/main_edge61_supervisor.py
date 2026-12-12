"""Windows Job supervisor for OWNED candidate workers only (no browser on import).

Uses suspended CreateProcess + restricted inherited handles, assigns a kill-on-close
Job before resume. Never enumerates/kills unrelated Edge or WebView2 processes.
"""
import ctypes as C
from ctypes import wintypes as W
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
import json
import base64
from datetime import datetime, timezone
import traceback
import uuid
import math
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from .main_edge61_contract import Edge61Error, require


@dataclass(frozen=True)
class WorkerResult:
    stdout: str
    stderr: str
    returncode: int
    reason: str
    job_empty_verified: bool
    owned_processes: tuple
    forced_cleanup: bool
    elapsed_seconds: float
    supervision: dict = field(default_factory=dict)


class _SA(C.Structure):
    _fields_ = [('nLength', W.DWORD), ('lpSecurityDescriptor', C.c_void_p), ('bInheritHandle', W.BOOL)]


class _SI(C.Structure):
    _fields_ = [('cb', W.DWORD), ('lpReserved', W.LPWSTR), ('lpDesktop', W.LPWSTR),
                ('lpTitle', W.LPWSTR), ('dwX', W.DWORD), ('dwY', W.DWORD),
                ('dwXSize', W.DWORD), ('dwYSize', W.DWORD), ('dwXCountChars', W.DWORD),
                ('dwYCountChars', W.DWORD), ('dwFillAttribute', W.DWORD),
                ('dwFlags', W.DWORD), ('wShowWindow', W.WORD), ('cbReserved2', W.WORD),
                ('lpReserved2', C.c_void_p), ('hStdInput', W.HANDLE),
                ('hStdOutput', W.HANDLE), ('hStdError', W.HANDLE)]


class _SIX(C.Structure):
    _fields_ = [('StartupInfo', _SI), ('lpAttributeList', C.c_void_p)]


class _PI(C.Structure):
    _fields_ = [('hProcess', W.HANDLE), ('hThread', W.HANDLE),
                ('dwProcessId', W.DWORD), ('dwThreadId', W.DWORD)]


class _BASIC(C.Structure):
    _fields_ = [('PerProcessUserTimeLimit', C.c_int64), ('PerJobUserTimeLimit', C.c_int64),
                ('LimitFlags', W.DWORD), ('MinimumWorkingSetSize', C.c_size_t),
                ('MaximumWorkingSetSize', C.c_size_t), ('ActiveProcessLimit', W.DWORD),
                ('Affinity', C.c_size_t), ('PriorityClass', W.DWORD), ('SchedulingClass', W.DWORD)]


class _IO(C.Structure):
    _fields_ = [(n, C.c_uint64) for n in ('ReadOperationCount', 'WriteOperationCount',
                'OtherOperationCount', 'ReadTransferCount', 'WriteTransferCount', 'OtherTransferCount')]


class _EXTENDED(C.Structure):
    _fields_ = [('BasicLimitInformation', _BASIC), ('IoInfo', _IO),
                ('ProcessMemoryLimit', C.c_size_t), ('JobMemoryLimit', C.c_size_t),
                ('PeakProcessMemoryUsed', C.c_size_t), ('PeakJobMemoryUsed', C.c_size_t)]


def _kernel():
    require(os.name == 'nt', 'JOB_PLATFORM_UNSUPPORTED', 'Windows Job required')
    k = C.WinDLL('kernel32', use_last_error=True)
    signatures = {
        'CreateJobObjectW': ([C.c_void_p, W.LPCWSTR], W.HANDLE),
        'SetInformationJobObject': ([W.HANDLE, C.c_int, C.c_void_p, W.DWORD], W.BOOL),
        'QueryInformationJobObject': ([W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.c_void_p], W.BOOL),
        'AssignProcessToJobObject': ([W.HANDLE, W.HANDLE], W.BOOL),
        'TerminateJobObject': ([W.HANDLE, W.UINT], W.BOOL),
        'CreatePipe': ([C.POINTER(W.HANDLE), C.POINTER(W.HANDLE), C.POINTER(_SA), W.DWORD], W.BOOL),
        'SetHandleInformation': ([W.HANDLE, W.DWORD, W.DWORD], W.BOOL),
        'CloseHandle': ([W.HANDLE], W.BOOL),
        'InitializeProcThreadAttributeList': ([C.c_void_p, W.DWORD, W.DWORD, C.POINTER(C.c_size_t)], W.BOOL),
        'UpdateProcThreadAttribute': ([C.c_void_p, W.DWORD, C.c_size_t, C.c_void_p,
                                       C.c_size_t, C.c_void_p, C.c_void_p], W.BOOL),
        'DeleteProcThreadAttributeList': ([C.c_void_p], None),
        'CreateProcessW': ([W.LPCWSTR, W.LPWSTR, C.c_void_p, C.c_void_p, W.BOOL,
                            W.DWORD, C.c_void_p, W.LPCWSTR, C.c_void_p, C.POINTER(_PI)], W.BOOL),
        'ResumeThread': ([W.HANDLE], W.DWORD),
        'WaitForSingleObject': ([W.HANDLE, W.DWORD], W.DWORD),
        'GetExitCodeProcess': ([W.HANDLE, C.POINTER(W.DWORD)], W.BOOL),
        'TerminateProcess': ([W.HANDLE, W.UINT], W.BOOL),
        'OpenProcess': ([W.DWORD, W.BOOL, W.DWORD], W.HANDLE),
        'GetProcessTimes': ([W.HANDLE, C.POINTER(W.FILETIME), C.POINTER(W.FILETIME),
                             C.POINTER(W.FILETIME), C.POINTER(W.FILETIME)], W.BOOL),
        'IsProcessInJob': ([W.HANDLE, W.HANDLE, C.POINTER(W.BOOL)], W.BOOL),
        'QueryFullProcessImageNameW': ([W.HANDLE,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD)],W.BOOL),
        'GetSystemDirectoryW': ([W.LPWSTR,W.UINT],W.UINT),
    }
    for name, (args, ret) in signatures.items():
        fn = getattr(k, name); fn.argtypes = args; fn.restype = ret
    return k


def _check(ok, label):
    if not ok:
        raise Edge61Error('JOB_OPERATION_FAILED', f'{label}: {C.WinError(C.get_last_error())}')


def _job_ids(k, job):
    capacity = 64
    while capacity <= 65536:
        buf = C.create_string_buffer(8 + capacity * C.sizeof(C.c_size_t))
        if k.QueryInformationJobObject(job, 3, buf, len(buf), None):
            total, count = C.cast(buf, C.POINTER(W.DWORD))[:2]
            if total > capacity:
                capacity = total + 64; continue
            array = (C.c_size_t * count).from_buffer(buf, 8)
            return list(array)
        if C.get_last_error() != 234:
            _check(False, 'QueryInformationJobObject')
        capacity *= 2
    raise Edge61Error('JOB_QUERY_LIMIT', 'Unable to enumerate owned processes')


def _created(k, handle):
    a, b, c, d = W.FILETIME(), W.FILETIME(), W.FILETIME(), W.FILETIME()
    return ((a.dwHighDateTime << 32) | a.dwLowDateTime) if k.GetProcessTimes(
        handle, C.byref(a), C.byref(b), C.byref(c), C.byref(d)) else None


@contextmanager
def _control_directory(audit, cleanup_timeout):
    directory = tempfile.TemporaryDirectory(prefix='main-edge61-control-')
    path = directory.__enter__()
    failure = (None, None, None)
    try:
        yield path
    except BaseException as primary:
        # Keep the original exception in flight, including cancellation.
        failure = (type(primary), primary, primary.__traceback__)
        raise
    finally:
        # Exceptional unwind can precede both Worker exit and the outer finally.
        # Reuse any earlier signal deadline, never start a second cleanup window.
        _begin_cleanup(audit, cleanup_timeout)
        try:
            directory.__exit__(*failure)
        except BaseException as error:
            # The final supervision gate rejects every cleanup error independently.
            audit['cleanup_errors'].append({'step': 'control_directory_exit',
                                            'error': str(error), **_error_record(error)})
        finally:
            _cleanup_expired(audit, 'control_directory_exit')


def _run_worker_impl(command, request, *, cwd, timeout=90, cleanup_timeout=5, output_limit=16*1024*1024, _kernel_instance=None, _audit=None, observation=None):
    """Run a worker in an owned Job; timeout never retries or deletes published output.

    Generic boundary tests may use harmless Python workers. The real engine bridge
    separately requires independent-review and owner runtime grants before calling.
    """
    require(type(command) is list and command and all(type(x) is str for x in command)
            and Path(command[0]).is_absolute(), 'WORKER_COMMAND_INVALID', 'Absolute executable required')
    require(type(request) is dict and not ({'cancel_file','process_observer_transport'} & set(request)),
            'WORKER_REQUEST_INVALID', 'Supervisor owns cancellation token')
    require(all(type(x) in (int, float) and math.isfinite(x) and x > 0
                for x in (timeout, cleanup_timeout)), 'WORKER_TIMEOUT_INVALID', 'Positive finite deadlines required')
    require(timeout<=90 and cleanup_timeout<=5,'WORKER_TIMEOUT_INVALID','Budgets cannot exceed 90/5 seconds')
    require(type(output_limit) is int and output_limit > 0, 'OUTPUT_LIMIT_INVALID', 'Positive bound required')
    k = _kernel_instance; handles = set(); attrs = None; process = None; thread = None
    observer = None; observer_stopped = False
    job = None; threads = []; io_errors = []; buffers = [bytearray(), bytearray()]
    overflow = threading.Event(); seen = {}; resumed = False
    started = _audit['_worker_started']
    worker_deadline = started + timeout
    _audit['worker_budget_seconds'] = timeout

    def check_bootstrap():
        if time.monotonic() >= worker_deadline:
            _audit['exit_status']['worker_timed_out'] = True
            raise Edge61Error('WORKER_TIMEOUT_INVALID', 'Bootstrap exhausted outer deadline')

    _audit['_seen'] = seen; _audit['_buffers'] = buffers
    def close(h):
        if h and h in handles:
            k.CloseHandle(h); handles.discard(h)
    def own(h):
        if h: handles.add(h)
        return h
    def pipe():
        r, w = W.HANDLE(), W.HANDLE(); sa = _SA(C.sizeof(_SA), None, True)
        _check(k.CreatePipe(C.byref(r), C.byref(w), C.byref(sa), 0), 'CreatePipe')
        return own(r.value), own(w.value)
    def record():
        # Job PID accounting can briefly retain exited processes. A PID alone is
        # neither liveness proof nor authority to terminate a process.
        active = []
        for pid in _job_ids(k, job):
            h = k.OpenProcess(0x1000 | 0x100000, False, pid)
            if not h:
                if C.get_last_error() == 87:  # Process already gone.
                    continue
                _check(False, 'Open owned process for liveness')
            try:
                member = W.BOOL()
                _check(k.IsProcessInJob(h, job, C.byref(member)), 'Recheck owned membership')
                if not member.value:  # PID reuse race: never touch the new process.
                    continue
                state = k.WaitForSingleObject(h, 0)
                require(state in (0, 258), 'JOB_QUERY_UNVERIFIED', 'Cannot prove owned process state')
                stamp = _created(k, h)
                if pid in seen:
                    require(seen[pid] == stamp, 'JOB_QUERY_UNVERIFIED', 'PID creation identity changed')
                else:
                    require(stamp is not None, 'JOB_QUERY_UNVERIFIED', 'Creation identity unavailable')
                    seen[pid] = stamp
                if state == 258: active.append(pid)
            finally:
                k.CloseHandle(h)
        _audit['job_members'] = list(active)
        current=tuple(sorted(seen))
        if current!=_audit.get('_last_checkpoint_members'):
            _audit['_last_checkpoint_members']=current;_checkpoint(_audit)
        if '_cleanup_deadline' in _audit:
            _cleanup_expired(_audit, 'record_job_members')
        return active
    try:
        check_bootstrap()
        job = own(k.CreateJobObjectW(None, None)); _check(job, 'CreateJobObjectW')
        _checkpoint(_audit)
        check_bootstrap()
        limits = _EXTENDED(); limits.BasicLimitInformation.LimitFlags = 0x2000
        _check(k.SetInformationJobObject(job, 9, C.byref(limits), C.sizeof(limits)), 'Kill-on-close Job')
        if observation is not None:
            from .main_edge61_job_observer import JobObserver
            observer=JobObserver(k.k,job,_audit,observation,worker_deadline,_checkpoint)
            observer.start()
        extra_handles=observer.prepare_worker_handles() if observer else ()
        child_in, parent_in = pipe(); parent_out, child_out = pipe(); parent_err, child_err = pipe()
        for h in (parent_in, parent_out, parent_err):
            _check(k.SetHandleInformation(h, 1, 0), 'Noninherited parent pipe')
        size = C.c_size_t()
        k.InitializeProcThreadAttributeList(None, 1, 0, C.byref(size))
        storage = C.create_string_buffer(size.value); candidate_attrs = C.cast(storage, C.c_void_p)
        _check(k.InitializeProcThreadAttributeList(candidate_attrs, 1, 0, C.byref(size)), 'Initialize handle list')
        attrs = candidate_attrs
        inherited = (W.HANDLE * (3+len(extra_handles)))(child_in, child_out, child_err,*extra_handles)
        _check(k.UpdateProcThreadAttribute(attrs, 0, 0x20002, C.cast(inherited, C.c_void_p),
                                           C.sizeof(inherited), None, None), 'Restrict inherited handles')
        si = _SIX(); si.StartupInfo.cb = C.sizeof(si); si.StartupInfo.dwFlags = 0x100
        si.StartupInfo.hStdInput = child_in; si.StartupInfo.hStdOutput = child_out
        si.StartupInfo.hStdError = child_err; si.lpAttributeList = attrs
        pi = _PI(); cmdline = C.create_unicode_buffer(subprocess.list2cmdline(command))
        check_bootstrap()
        _check(k.CreateProcessW(command[0], cmdline, None, None, True,
                               0x80000 | 4 | 0x8000000, None, str(Path(cwd)),
                               C.byref(si), C.byref(pi)), 'Create suspended worker')
        process = own(pi.hProcess); thread = own(pi.hThread)
        _checkpoint(_audit)
        check_bootstrap()
        _check(k.AssignProcessToJobObject(job, process), 'Assign before resume')
        member = W.BOOL()
        _check(k.IsProcessInJob(process, job, C.byref(member)) and member.value, 'Verify Job membership')
        stamp = _created(k, process)
        require(stamp is not None, 'JOB_QUERY_UNVERIFIED', 'Worker creation identity unavailable')
        seen[pi.dwProcessId] = stamp
        _audit['worker_create_time'] = stamp; _audit['worker_pid'] = pi.dwProcessId
        _checkpoint(_audit)
        check_bootstrap()
        close(child_in); close(child_out); close(child_err)
        with _control_directory(_audit, cleanup_timeout) as control:
            cancel = Path(control) / 'cancel'
            payload_request=dict(request,cancel_file=str(cancel))
            if observer:payload_request['process_observer_transport']=observer.bind_worker(pi.dwProcessId,stamp)
            payload = json.dumps(payload_request, allow_nan=False).encode('utf-8')
            import msvcrt
            def read_pipe(h, index):
                try:
                    with os.fdopen(msvcrt.open_osfhandle(h, os.O_RDONLY | os.O_BINARY), 'rb') as f:
                        while True:
                            data = f.read(65536)
                            if not data: break
                            if len(buffers[index]) + len(data) <= output_limit:
                                buffers[index].extend(data)
                            else:
                                overflow.set()
                except Exception as exc: io_errors.append(repr(exc))
            def write_pipe(h):
                try:
                    with os.fdopen(msvcrt.open_osfhandle(h, os.O_WRONLY | os.O_BINARY), 'wb') as f:
                        f.write(payload)
                except BrokenPipeError: pass
                except Exception as exc: io_errors.append(repr(exc))
            for h, fn, args in ((parent_out, read_pipe, (0,)), (parent_err, read_pipe, (1,)),
                                (parent_in, write_pipe, ())):
                t = threading.Thread(target=fn, args=(h, *args), daemon=True)
                t.start(); handles.discard(h); threads.append(t)
            check_bootstrap()
            _checkpoint(_audit)
            check_bootstrap()  # A synchronous checkpoint can consume the last millisecond.
            require(k.ResumeThread(thread) != 0xFFFFFFFF, 'JOB_RESUME_FAILED', 'Cannot resume assigned worker')
            resumed = True; close(thread)
            reason = 'NORMAL'; forced = False; soft_at = None
            while True:
                record()
                if observer and observer.fatal_error:
                    raise Edge61Error(observer.fatal_error['code'],observer.fatal_error['message'])
                # record() can block on a checkpoint. Bound the kernel wait by
                # the time still available, then timestamp its actual return.
                limit = worker_deadline if soft_at is None else _reap_deadline(_audit, cleanup_timeout)
                now = time.monotonic()
                state = None
                if now < limit:
                    state = k.WaitForSingleObject(process, min(25, int((limit - now) * 1000)))
                    now = time.monotonic()
                    require(state in (0, 258), 'JOB_WAIT_FAILED', 'Unexpected wait result')
                if soft_at is None and (now >= worker_deadline or overflow.is_set()):
                    reason = 'TIMEOUT' if now >= worker_deadline else 'OUTPUT_LIMIT'
                    _audit['exit_status']['worker_timed_out'] = now >= worker_deadline
                    soft_at = now
                    _begin_cleanup(_audit, cleanup_timeout, observed_at=now)
                    if state != 0 and now < _reap_deadline(_audit, cleanup_timeout):
                        cancel.touch(exist_ok=False)
                        _cleanup_expired(_audit, 'cancel_worker')
                if state == 0:
                    _audit['exit_status']['signal_elapsed_seconds'] = now - started
                    break
                if soft_at is not None and time.monotonic() >= _reap_deadline(_audit,cleanup_timeout):
                    _check(k.TerminateJobObject(job, 124), 'Terminate owned Job only'); forced = True; break
            # Windows-owned console/runtime helpers can outlive the worker's
            # signaled handle briefly. Give OWNED descendants a bounded natural
            # cleanup interval; never equate a returned worker with an empty Job.
            natural_deadline = _begin_cleanup(_audit, cleanup_timeout, observed_at=now)
            if observer:
                observer.stop(_reap_deadline(_audit,cleanup_timeout));observer_stopped=True
                _cleanup_expired(_audit, 'observer_stop')
            while record() and time.monotonic() < _reap_deadline(_audit,cleanup_timeout):
                time.sleep(0.02)
            remaining = record()
            if remaining:
                if reason == 'NORMAL': reason = 'ORPHANED_DESCENDANTS'
                _check(k.TerminateJobObject(job, 125), 'Reap owned descendants'); forced = True
            deadline = natural_deadline
            while record() and time.monotonic() < deadline: time.sleep(0.02)
            require(not record(), 'JOB_CLEANUP_UNVERIFIED', 'Owned Job still active')
            for t in threads:
                t.join(max(0,natural_deadline-time.monotonic()))
                _cleanup_expired(_audit, 'join_worker_io')
            require(not any(t.is_alive() for t in threads) and not io_errors,
                    'WORKER_IO_FAILED', repr(io_errors))
            code = W.DWORD(); _check(k.GetExitCodeProcess(process, C.byref(code)), 'Read worker exit')
            if overflow.is_set() and reason == 'NORMAL': reason = 'OUTPUT_LIMIT'
            return WorkerResult(bytes(buffers[0]).decode('utf-8', errors='strict'),
                                bytes(buffers[1]).decode('utf-8', errors='replace'),
                                code.value, reason, True,
                                tuple({'pid': pid, 'created_filetime': stamp} for pid, stamp in sorted(seen.items())),
                                forced, time.monotonic() - started)
    finally:
        cleanup_deadline=_begin_cleanup(_audit,cleanup_timeout)
        if observer and not observer_stopped:
            try:observer.stop(cleanup_deadline)
            except BaseException as error:_audit['cleanup_errors'].append({'step':'observer_finally','error':str(error)})
            finally:_cleanup_expired(_audit, 'observer_finally')
        # Even assignment failure cannot leave a suspended process behind.
        if process and not resumed:
            k.TerminateProcess(process, 126)
            k.WaitForSingleObject(process, int(max(0,cleanup_deadline-time.monotonic())*1000))
            _cleanup_expired(_audit, 'suspended_worker_wait')
        if job:
            k.TerminateJobObject(job, 127)  # This handle owns only our candidate Job.
        if attrs: k.DeleteProcThreadAttributeList(attrs)
        for h in list(handles): close(h)


def _utc():
    return datetime.now(timezone.utc).isoformat()


def _error_record(exc):
    return {'type':type(exc).__name__,'code':getattr(exc,'code',None),
            'message':str(exc),'traceback':''.join(traceback.format_exception(type(exc),exc,exc.__traceback__))}


class _AuditedKernel:
    """Native API observer; never changes ownership or falls back to global PIDs."""
    def __init__(self,k,audit,cleanup_timeout):
        self.k=k;self.audit=audit;self.cleanup_timeout=cleanup_timeout
        self.job=None;self.process=None

    def _cleanup_error(self,step,error):
        self.audit['cleanup_errors'].append({'step':step,'error':str(error)})

    def _verify_job_empty(self):
        deadline=_begin_cleanup(self.audit,self.cleanup_timeout)
        while True:
            active=[]
            for pid in _job_ids(self.k,self.job):
                h=self.k.OpenProcess(0x1000|0x100000,False,pid)
                if not h:
                    if C.get_last_error()==87:continue
                    raise C.WinError(C.get_last_error())
                try:
                    member=W.BOOL()
                    _check(self.k.IsProcessInJob(h,self.job,C.byref(member)),'Audit owned membership')
                    if not member.value:continue
                    state=self.k.WaitForSingleObject(h,0)
                    require(state in (0,258),'JOB_QUERY_UNVERIFIED','Audit wait failed')
                    stamp=_created(self.k,h)
                    require(stamp is not None,'JOB_QUERY_UNVERIFIED','Audit creation identity unavailable')
                    prior=self.audit['_seen'].get(pid,stamp)
                    require(prior==stamp,'JOB_QUERY_UNVERIFIED','Audit PID identity changed')
                    self.audit['_seen'].setdefault(pid,stamp)
                    if state==258:active.append(pid)
                finally:
                    if not self.k.CloseHandle(h):self._cleanup_error('close_audit_member_handle',C.WinError(C.get_last_error()))
            self.audit['job_members']=active
            if not active:
                self.audit['job_empty_verified'] = True
                _cleanup_expired(self.audit, 'verify_job_empty')
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                # The last successful enumeration proved these members active.
                # Reserve job_members=None for an inconclusive query.
                self._cleanup_error('verify_job_empty_before_close', 'Owned Job still active')
                return
            time.sleep(min(.02, remaining))

    def __getattr__(self,name):
        fn=getattr(self.k,name)
        def invoke(*args):
            # All finally calls are nonthrowing observers; preserve a prior primary error.
            cleanup=name in ('CloseHandle','TerminateJobObject','TerminateProcess','DeleteProcThreadAttributeList')
            if name=='CloseHandle' and args[0]==self.job:
                try:self._verify_job_empty()
                except BaseException as exc:
                    self.audit['job_members']=None;self._cleanup_error('verify_job_empty_before_close',exc)
                finally:_cleanup_expired(self.audit, 'verify_job_empty')
            if name=='CloseHandle' and args[0]==self.process:
                try:
                    state=self.k.WaitForSingleObject(self.process,int(max(0,_begin_cleanup(self.audit,self.cleanup_timeout)-time.monotonic())*1000))
                    if state!=0:self._cleanup_error('worker_exit_wait',state)
                    else:self.audit['worker_exit_verified']=True
                    code=W.DWORD()
                    if self.k.GetExitCodeProcess(self.process,C.byref(code)):
                        self.audit['exit_status']['worker_returncode']=code.value
                except BaseException as exc:self._cleanup_error('worker_exit_query',exc)
                finally:_cleanup_expired(self.audit, 'worker_exit_query')
            try:result=fn(*args)
            except BaseException as exc:
                self.audit['api_errors'].append({'step':name,**_error_record(exc)})
                if cleanup:self._cleanup_error(name,exc)
                return 0xFFFFFFFF if name in ('WaitForSingleObject','ResumeThread') else 0
            finally:
                if cleanup and '_cleanup_deadline' in self.audit:
                    _cleanup_expired(self.audit, name)
            if name=='CreateJobObjectW' and result:
                self.job=result;self.audit['job_created']=True
            elif name=='CreateProcessW' and result:
                pi=C.cast(args[-1],C.POINTER(_PI)).contents
                self.process=pi.hProcess;self.audit['worker_pid']=pi.dwProcessId
                try:self.audit['worker_create_time']=_created(self.k,self.process)
                except BaseException as exc:self.audit['api_errors'].append({'step':'created_worker_identity',**_error_record(exc)})
            elif name=='AssignProcessToJobObject':
                self.audit['job_assigned']=bool(result)
            elif name=='ResumeThread' and result!=0xFFFFFFFF:
                self.audit['worker_resumed']=True
            elif name=='GetExitCodeProcess' and result:
                self.audit['exit_status']['worker_returncode']=C.cast(args[1],C.POINTER(W.DWORD)).contents.value
            if cleanup:
                success=(result is None) if name=='DeleteProcThreadAttributeList' else bool(result)
                self.audit['cleanup_calls'].append({'operation':name,'success':success,
                    'error':None if success else str(C.WinError(C.get_last_error()))})
                if not success:self._cleanup_error(name,C.WinError(C.get_last_error()))
            return result
        return invoke


def _run_supervised(command,request,*,cwd,timeout=90,cleanup_timeout=5,
                    output_limit=16*1024*1024,kernel_factory=_kernel,audit_sink=None,observation=None):
    """Private explicit backend seam for targeted fault tests; no module monkey patch."""
    audit={'job_id':str(uuid.uuid4()),'worker_pid':None,'worker_create_time':None,
        'descendant_processes':[],'job_members':None,'exit_status':{'state':'NOT_STARTED','worker_returncode':None},
        'cleanup_started_at':None,'cleanup_finished_at':None,'cleanup_result':'UNVERIFIED',
        'cleanup_errors':[],'manual_reconciliation_required':True,'job_created':False,
        'job_assigned':False,'worker_resumed':False,'worker_exit_verified':False,
        'job_empty_verified':False,'cleanup_timed_out':False,'_worker_started':time.monotonic(),
        'api_errors':[],'cleanup_calls':[],'_seen':{},'_buffers':[bytearray(),bytearray()], '_sink':audit_sink}
    result=None;primary=None
    try:
        _checkpoint(audit)
        native=kernel_factory()
        result=_run_worker_impl(command,request,cwd=cwd,timeout=timeout,cleanup_timeout=cleanup_timeout,
            output_limit=output_limit,_kernel_instance=_AuditedKernel(native,audit,cleanup_timeout),_audit=audit,observation=observation)
    except BaseException as exc:primary=exc
    finally:
        # An initial checkpoint or kernel factory can fail before the Job exists.
        if audit['cleanup_started_at'] is None:
            if type(cleanup_timeout) in (int, float) and 0 < cleanup_timeout <= 5:
                _begin_cleanup(audit, cleanup_timeout)
            else:
                audit['cleanup_started_at'] = _utc()
        audit['cleanup_finished_at']=_utc()
        audit['descendant_processes']=[{'pid':pid,'create_time':stamp} for pid,stamp in sorted(audit['_seen'].items()) if pid!=audit['worker_pid']]
        audit['observed_job_members']=[{'pid':pid,'create_time':stamp} for pid,stamp in sorted(audit.pop('_seen').items())]
        raw=audit.pop('_buffers');audit['stdout_base64']=base64.b64encode(bytes(raw[0])).decode('ascii')
        audit['stderr_base64']=base64.b64encode(bytes(raw[1])).decode('ascii')
        if not audit['job_created'] and audit['worker_pid'] is None:
            audit['job_members']=[];audit['cleanup_result']='NOT_STARTED'
        elif (not audit['job_empty_verified'] or audit['cleanup_errors'] or
              (audit['worker_pid'] is not None and not audit['worker_exit_verified'])):
            audit['cleanup_result']='FAILED_OR_UNVERIFIED'
        audit['primary_error']=_error_record(primary) if primary else None
        reason=result.reason if result is not None else getattr(primary,'code',type(primary).__name__)
        audit['exit_status']['state']=reason
        # The RUNNING checkpoint is provisional. Never persist VERIFIED_EMPTY
        # before measuring the sink itself. The gate persists the final receipt.
        audit['manual_reconciliation_required'] = True
    try:
        if not _cleanup_expired(audit, 'cleanup_before_audit'):
            _checkpoint(audit)
    except BaseException as sink_error:
        audit['cleanup_errors'].append({'step':'persist_final_job_audit','error':str(sink_error)})
        audit['cleanup_result']='FAILED_OR_UNVERIFIED'
        audit['manual_reconciliation_required']=True
        if primary is None:
            primary=sink_error;audit['primary_error']=_error_record(sink_error)
    audit['cleanup_finished_at'] = _utc()
    _cleanup_expired(audit, 'persist_final_job_audit')
    if audit['cleanup_result'] == 'UNVERIFIED':
        audit['cleanup_result'] = 'VERIFIED_EMPTY'
        audit['manual_reconciliation_required'] = bool(
            primary or result is None or result.reason != 'NORMAL' or result.returncode)
    for key in list(audit):
        if key.startswith('_'):audit.pop(key,None)
    if primary is not None:
        code=getattr(primary,'code',None) or ('WORKER_PROTOCOL_INVALID' if isinstance(primary,UnicodeError) else 'JOB_SUPERVISION_FAILED')
        raise Edge61Error(code,str(primary),{'supervision':audit,'original_error':audit['primary_error'],
            'original_evidence':getattr(primary,'evidence',None)}) from primary
    if audit['cleanup_errors'] or audit['cleanup_result']!='VERIFIED_EMPTY':
        raise Edge61Error('JOB_CLEANUP_UNVERIFIED','Cleanup cannot be certified',{'supervision':audit})
    return replace(result,supervision=audit)


def run_worker(command,request,*,cwd,timeout=90,cleanup_timeout=5,output_limit=16*1024*1024,audit_sink=None,observation=None):
    """Production entry always uses native Job APIs, not an injected backend."""
    return _run_supervised(command,request,cwd=cwd,timeout=timeout,
        cleanup_timeout=cleanup_timeout,output_limit=output_limit,kernel_factory=_kernel,audit_sink=audit_sink,observation=observation)


def _checkpoint(audit):
    sink=audit.get('_sink')
    if sink is None:return
    snapshot={k:v for k,v in audit.items() if not k.startswith('_')}
    seen=audit.get('_seen')
    if seen is not None:
        snapshot['descendant_processes']=[{'pid':pid,'create_time':stamp} for pid,stamp in sorted(seen.items()) if pid!=audit['worker_pid']]
    sink(json.loads(json.dumps(snapshot,allow_nan=False)))


def _begin_cleanup(audit, timeout, *, observed_at=None):
    if '_cleanup_deadline' not in audit:
        # Anchor to the signal/overflow observation. A late wakeup or a blocked
        # checkpoint must never grant another five seconds after Worker expiry.
        start = time.monotonic() if observed_at is None else observed_at
        if 'worker_budget_seconds' in audit:
            start = min(start, audit['_worker_started'] + audit['worker_budget_seconds'])
        audit['_cleanup_deadline'] = start + timeout
        audit['cleanup_started_at']=_utc()
        audit['cleanup_budget_seconds']=timeout
        audit['cleanup_verify_reserve_seconds']=min(.5,timeout/2)
    return audit['_cleanup_deadline']


def _cleanup_expired(audit, step):
    # Empty membership proves ownership cleanup, not timely completion.
    deadline = audit.get('_cleanup_deadline')
    if deadline is None:
        return False
    now = time.monotonic()
    audit['cleanup_elapsed_seconds'] = audit['cleanup_budget_seconds'] + (now - deadline)
    if now >= deadline and not audit['cleanup_timed_out']:
        audit['cleanup_timed_out'] = True
        audit['cleanup_errors'].append({'step':step, 'error':'CLEANUP_TIMEOUT'})
        if audit['cleanup_result'] != 'NOT_STARTED':
            audit['cleanup_result'] = 'FAILED_OR_UNVERIFIED'
        audit['manual_reconciliation_required'] = True
    return audit['cleanup_timed_out']


def _reap_deadline(audit,timeout):
    return _begin_cleanup(audit,timeout)-min(.5,timeout/2)
