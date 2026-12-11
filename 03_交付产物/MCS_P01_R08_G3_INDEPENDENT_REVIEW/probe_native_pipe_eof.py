"""G3 TEST_ONLY: exercise unchanged _serve with native private anonymous pipes.

No Job, CIM, process creation, browser, pipeline or PNG. The complete-frame
control stubs only snapshot metadata production, and proves protocol behavior.
"""
import ctypes as C
from ctypes import wintypes as W
import json
from pathlib import Path
import sys
import threading
import time

repo=Path(sys.argv[1]);out=Path(sys.argv[2])
sys.path.insert(0,str(repo/'02_代码骨架/src'))
from ecommerce_visual.production.candidates.main_edge61_supervisor import _kernel,_SA
from ecommerce_visual.production.candidates.main_edge61_job_observer import Pipe,JobObserver

def make_pipe(k):
    r,w=W.HANDLE(),W.HANDLE();sa=_SA(C.sizeof(_SA),None,False)
    if not k.CreatePipe(C.byref(r),C.byref(w),C.byref(sa),0):raise OSError('TEST_PIPE_CREATE_FAILED')
    return r.value,w.value

def probe(kind):
    k=_kernel();incoming_r,client_w=make_pipe(k);client_r,outgoing_w=make_pipe(k)
    parent=JobObserver.__new__(JobObserver)
    parent.channel=Pipe(incoming_r,outgoing_w)
    parent.binding={'TEST_ONLY':'G3_PRIVATE_PIPE'}
    parent.outer_deadline=time.monotonic()+2
    parent.audit={'observer':{'state':'READY'}}
    parent.failed=parent.fatal_error=None
    parent.snapshots=[]
    parent.checkpoint=lambda _:None
    def snapshot(deadline,phase):
        parent.snapshots.append({'TEST_ONLY_STUB':True})
        return [{'TEST_ONLY_STUB':True}]
    parent.snapshot=snapshot
    client=Pipe(client_r,client_w)
    t=threading.Thread(target=parent._serve,daemon=True);t.start()
    reply_ok=None
    if kind=='complete_frame_then_eof':
        client.write({'op':'SNAPSHOT','phase':'launch','deadline':parent.outer_deadline,
                      'sequence':1,'binding':parent.binding},parent.outer_deadline)
        reply_ok=client.read(parent.outer_deadline)['ok']
    elif kind=='truncated_frame_then_eof':
        raw=(100).to_bytes(4,'big')+b'{';buf=C.create_string_buffer(raw);n=W.DWORD()
        k.WriteFile.argtypes=[W.HANDLE,C.c_void_p,W.DWORD,C.POINTER(W.DWORD),C.c_void_p]
        k.WriteFile.restype=W.BOOL
        if not k.WriteFile(client_w,buf,len(raw),C.byref(n),None) or n.value!=len(raw):raise OSError('TEST_WRITE_FAILED')
    client_errors=client.close(parent.outer_deadline)
    t.join(3)
    result={'case':kind,'thread_exited':not t.is_alive(),'peer_closed':parent.audit['observer'].get('peer_closed'),
            'failed':parent.failed,'fatal_error':parent.fatal_error,'observer_state':parent.audit['observer']['state'],
            'buffer_bytes':len(parent.channel.buffer),'complete_reply_ok':reply_ok,'client_close_errors':client_errors}
    result['server_close_errors']=parent.channel.close(time.monotonic()+1)
    return result

data={'scope':'TEST_ONLY_COMPONENT_NATIVE_PRIVATE_PIPES_NO_JOB_NO_CIM_NO_PROCESS_NO_BROWSER_NO_ENGINE_NO_PNG',
      'optimize':sys.flags.optimize,'cases':[probe(k) for k in (
          'empty_eof','complete_frame_then_eof','truncated_frame_then_eof')]}
out.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(data,ensure_ascii=True))
