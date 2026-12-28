"""Actual B02 data + pinned verifiers, isolated path overlays, no PRE/POST."""
import argparse
import copy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def raw(v): return (json.dumps(v,ensure_ascii=False,indent=2)+'\n').encode('utf8')
def read(p): return json.loads(Path(p).read_text('utf-8-sig'))
def save(p,v):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('xb') as f:f.write(raw(v))


def overlay(source_base, dest):
    """Rebind paths and cascading SHA only; no new semantic fixture design."""
    old=source_base/'runtime_v1';root=dest/'runtime_v1';cfg=read(source_base/'device.json')
    fixture=set(cfg['fixture_files']);cache={};active=set()
    def materialize(name):
        if name in cache:return cache[name]
        if name in active:raise ValueError('CYCLIC_OVERLAY_REFERENCE')
        active.add(name);data=(old/name).read_bytes()
        if name in fixture and name.endswith('.json'):
            def transform(v):
                if isinstance(v,str):return v.replace(str(old),str(root))
                if isinstance(v,list):return [transform(x) for x in v]
                if isinstance(v,dict):
                    v={k:transform(x) for k,x in v.items()}
                    if 'path' in v and 'sha256' in v:
                        p=Path(v['path']);p=p if p.is_absolute() else root/p
                        if not p.is_relative_to(root):raise ValueError('OVERLAY_PATH_ESCAPE')
                        n=p.relative_to(root).as_posix()
                        v['sha256']=hashlib.sha256(materialize(n)).hexdigest()
                    return v
                return v
            data=raw(transform(read(old/name)))
        cache[name]=data;active.remove(name);return data
    for n in set(cfg['core_files'])|fixture:
        data=materialize(n);p=root/n;p.parent.mkdir(parents=True,exist_ok=True)
        with p.open('xb') as f:f.write(data)
    (root/'work').mkdir(exist_ok=False)
    cfg['fixture_files']={n:sha(root/n) for n in cfg['fixture_files']}
    save(dest/'fixture_evidence.json',dict(status='TEST_ONLY',fixture_model=dict(mode='MOCK_TEST'),
        files=[dict(path=n,sha256=s) for n,s in cfg['fixture_files'].items()]))
    routing=read(source_base/'routing.json');save(dest/'routing.json',routing)
    cfg['routing']['sha256']=sha(dest/'routing.json');cfg['fixture_evidence']['sha256']=sha(dest/'fixture_evidence.json')
    cfg['python_executable']=sys.executable;save(dest/'device.json',cfg)
    return cfg


def run(project,out,powershell):
    project,out=Path(project).resolve(),Path(out).resolve()
    if out.exists() or not out.is_relative_to(project):raise ValueError('NEW_OUTPUT_REQUIRED')
    out.mkdir(parents=True);local=out/'local';local.mkdir()
    source=project/'03_交付产物/B02_M02/local/run_R02/local/three_slot'
    oldpins={p.as_posix():sha(p) for p in source.rglob('*') if p.is_file()}
    base=local/'positive';overlay(source,base)
    sys.path.insert(0,str(project/'02_代码骨架/src'))
    from ecommerce_visual.production.detail.runtime_profile import load_runtime_profile,build_task_plan,_freeze
    from ecommerce_visual.production.detail.receipt_integration_r01 import (
        ReceiptSession,LiveReceipt,integrate_m02_receipts,require_m02_test_execution,digest)
    from ecommerce_visual.adapters.legacy.detail.adapter import DetailAdapter
    inputs=[f'fixtures/b02/inputs/{i}.json' for i in (1,2,3)]
    def load(b):
        p=load_runtime_profile(b/'device.json',sha256=sha(b/'device.json'),preparation_root=b,routing_root=b)
        return p,build_task_plan(p,inputs)
    profile,plan=load(base)
    adapter=DetailAdapter({'B021':profile.runtime_root})
    for n in inputs:adapter.inspect_task(module='M02_T01',logical_root='B021',relative_path=n,sha256=sha(profile.runtime_root/n))
    options=dict(powershell=powershell,b02_auditor=project/'02_代码骨架/tools/b02_m02_stage1.py')
    session=ReceiptSession(profile,plan,**options)
    receipts=[session.issue(k) for k in ('prdprefill','scene','registry','output','task_contract')]
    results=[]
    def test(name,fn):
        try:
            observed=fn();results.append(dict(test=name,passed=True,observation=observed))
        except Exception as exc:results.append(dict(test=name,passed=False,error=str(exc)))
    def rejected(fn):
        try:fn()
        except (ValueError,TypeError) as exc:return dict(exception_type=type(exc).__name__,reason=str(exc))
        raise AssertionError('UNEXPECTED_ACCEPTANCE')
    for receipt in receipts:
        test('accept_live_'+receipt.document['kind'],lambda r=receipt:session.accept(r,profile,plan))
    view=integrate_m02_receipts(session,profile,plan,receipts)
    def ensure(ok):
        if not ok:raise AssertionError('CHECK_FAILED')
    test('native_results_not_fabricated',lambda:ensure({r.document['kind']:r.document['native_result'] for r in receipts}==
        dict(prdprefill='BLOCKED',scene='PASS',registry='PASS',output='PASS',task_contract='BLOCKED')))
    receipt=receipts[1]
    test('manual_JSON_PASS_rejected',lambda:rejected(lambda:session.accept(dict(native_result='PASS'),profile,plan)))
    forged=receipt.export();forged['verifier']['sha256']='0'*64
    test('wrong_source_SHA_recomputed_document_rejected',lambda:rejected(lambda:session.accept(
        LiveReceipt(receipt.receipt_id,_freeze(forged),digest(forged)),profile,plan)))
    test('wrong_receipt_digest_rejected',lambda:rejected(lambda:session.accept(replace(receipt,document_sha256='0'*64),profile,plan)))
    step=plan.steps[0]
    def changed_task(**changes):
        t=dict(step.task);t.update(changes)
        return replace(plan,steps=(replace(step,task=_freeze(t)),*plan.steps[1:]))
    test('cross_task_rejected',lambda:rejected(lambda:session.accept(receipt,profile,changed_task(task_id='OTHER_TEST_TASK'))))
    test('cross_module_rejected',lambda:rejected(lambda:session.accept(receipt,profile,changed_task(module_id='M03_T01'))))
    test('cross_template_version_rejected',lambda:rejected(lambda:session.accept(receipt,profile,
        replace(plan,steps=(replace(step,template_version='WRONG_TEST_VERSION'),*plan.steps[1:])))))
    test('cross_profile_rejected',lambda:rejected(lambda:session.accept(receipt,replace(profile,profile_sha256='0'*64),plan)))
    changed_manifest=read(step.input_data['manifest_path']);changed_manifest['binding_ref']['sha256']='0'*64
    test('binding_SHA_context_changed_rejected',lambda:rejected(lambda:session.accept(receipt,profile,
        replace(plan,steps=(replace(step,manifest=_freeze(changed_manifest)),*plan.steps[1:])))))
    test('removed_base_blockers_rejected',lambda:rejected(lambda:integrate_m02_receipts(session,profile,replace(plan,blockers=()),receipts)))
    test('duplicate_receipt_rejected',lambda:rejected(lambda:integrate_m02_receipts(session,profile,plan,[receipt,receipt])))
    test('missing_contract_stays_blocked',lambda:ensure(not view.execution_ready and
        'TASKPLAN_NATIVE_CONTRACT_UNVERIFIED' in [i.code for i in view.profile.unresolved]))
    test('missing_receipts_cannot_authorize',lambda:ensure(not integrate_m02_receipts(session,profile,plan,[]).execution_ready))
    test('execution_gate_rejects_missing_contract',lambda:rejected(lambda:require_m02_test_execution(session,profile,plan,receipts)))
    test('production_stays_unauthorized',lambda:ensure(not view.production_authorized and not view.profile.production_authorized
        and view.approval_status=='NOT_AUTHORIZED' and plan.status=='BLOCKED'))
    test('cannot_set_production_flag',lambda:rejected(lambda:replace(view,production_authorized=True)))
    short=ReceiptSession(profile,plan,ttl_seconds=.01,**options);expired=short.issue('output');time.sleep(.03)
    test('expired_live_evidence_rejected',lambda:rejected(lambda:short.accept(expired,profile,plan)))
    test('execution_gate_rechecks_expiry',lambda:rejected(lambda:require_m02_test_execution(short,profile,plan,[expired])))
    other=ReceiptSession(profile,plan,**options)
    test('cross_session_receipt_rejected',lambda:rejected(lambda:other.accept(receipt,profile,plan)))
    # Real byte change in a separate overlay; B02 and positive inputs stay intact.
    negative=local/'input_changed';overlay(source,negative);np,nplan=load(negative)
    ns=ReceiptSession(np,nplan,**options);nr=ns.issue('output')
    p=np.runtime_root/inputs[0];v=read(p);v['task']['task_id']='CHANGED_TEST_ID';p.write_bytes(raw(v))
    test('actual_input_byte_change_invalidates',lambda:rejected(lambda:ns.accept(nr,np,nplan)))
    source_negative=local/'source_changed';overlay(source,source_negative);sp,splan=load(source_negative)
    ss=ReceiptSession(sp,splan,**options);sr=ss.issue('output')
    (sp.runtime_root/'engine/scene_gate.py').write_bytes(b'# INTENTIONALLY INVALID GENERATED_TEST_ONLY SOURCE\n')
    test('actual_validator_source_SHA_change_rejected',lambda:rejected(lambda:ss.accept(sr,sp,splan)))
    probe=Path(nr.document['details']['probe_path']);probe.write_bytes(b'CHANGED_TEST_OUTPUT_MARKER')
    # Independent session: use a fresh valid-context marker receipt, then tamper it.
    marker=other.issue('output');Path(marker.document['details']['probe_path']).write_bytes(b'CHANGED_MARKER')
    test('probe_bytes_tamper_rejected',lambda:rejected(lambda:other.accept(marker,profile,plan)))
    for p,s in oldpins.items():ensure(sha(p)==s)
    # Audit exports use aliases; raw live receipt documents remain in ignored local.
    def clean(v):
        if isinstance(v,str):return v.replace(str(project),'<WORKSPACE>')
        if isinstance(v,list):return [clean(x) for x in v]
        if isinstance(v,dict):return {k:clean(x) for k,x in v.items()}
        return v
    for r in receipts:
        save(local/(r.document['kind']+'.raw.json'),r.export())
        save(out/'receipts'/(r.document['kind']+'.audit.json'),dict(audit_only=True,not_importable=True,
            raw_document_sha256=r.document_sha256,document=clean(r.export())))
    save(out/'tests.json',clean(dict(cases=results,passed=sum(r['passed'] for r in results),total=len(results),native_results_mocked=False)))
    save(out/'integration.json',dict(version='R01_CANDIDATE',base_status=plan.status,status=view.status,
        execution_ready=view.execution_ready,production_authorized=view.production_authorized,approval_status=view.approval_status,
        profile_acceptance={k:dict(v) for k,v in view.profile.observations.items()},
        original_blockers=[i.code for i in view.profile.original_issues],unresolved=[i.code for i in view.profile.unresolved],
        steps=len(plan.steps),PRE_calls=0,POST_calls=0,SVG=None,PNG=None))
    save(out/'protection.json',dict(B02_original_files_checked=len(oldpins),all_original_bytes_unchanged=True,
        overlay='Paths and reference SHA remapped only; same B02 semantics, no replacement fixtures',plan_sha256=plan.plan_sha256))
    if not all(x['passed'] for x in results):raise ValueError('TEST_FAILURE')
    return dict(tests=len(results),status=view.status,unresolved=[i.code for i in view.profile.unresolved])


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--project',required=True);p.add_argument('--output',required=True);p.add_argument('--powershell',required=True);a=p.parse_args()
    print(json.dumps(run(a.project,a.output,a.powershell)))
