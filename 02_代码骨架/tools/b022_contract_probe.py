"""M02 remaining-contract evidence, without PRE/POST or contract invention."""
import argparse
import ast
import csv
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
import zipfile


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text('utf-8-sig'))
def save(p,v):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('xb') as f:f.write((json.dumps(v,ensure_ascii=False,indent=2)+'\n').encode('utf8'))
def module(name,p):
    s=importlib.util.spec_from_file_location(name,p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m


def run(project,out,powershell):
    project,out=Path(project).resolve(),Path(out).resolve()
    if out.exists() or not out.is_relative_to(project):raise ValueError('NEW_OUTPUT_REQUIRED')
    out.mkdir(parents=True);local=out/'local';local.mkdir()
    archive=Path.home()/'Desktop/08_迁移包_R01.zip'
    names=['assets/V1_DATA/05-Prompt引擎/阶段A候选/prefill-config.json',
        'assets/V1_DATA/05-Prompt引擎/阶段A候选/prompt-engine/template-version.json',
        'portable_review/V1_DATA/05-Prompt引擎/阶段A候选/PRD_FRAMEWORK_V1.0_current.md',
        'assets/V1_DATA/05-Prompt引擎/阶段A候选/docs/PRD_FRAMEWORK_V1.0.md']
    ledger=[]
    with zipfile.ZipFile(archive) as z:
        rows=list(csv.DictReader(io.StringIO(z.read('manifests/07_完整SHA清单_R01.csv').decode('utf-8-sig'))))
        for i,n in enumerate(names):
            r=next(r for r in rows if r['package_relative_path'].replace('\\','/')==n)
            data=z.read(n);actual=hashlib.sha256(data).hexdigest()
            if actual.lower()!=r['package_sha256'].lower():raise ValueError('PACKAGE_MEMBER_SHA_MISMATCH')
            p=local/'prd_sources'/str(i)/Path(n).name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
            ledger.append(dict(member=n,original_sha256=r['sha256'],actual_package_sha256=actual,copy_status=r['copy_status'],
                bytes=len(data),local_copy=p.relative_to(out).as_posix()))
        config=read(local/'prd_sources/0/prefill-config.json');version=read(local/'prd_sources/1/template-version.json')
    common=project/'03_交付产物/B01_4_M02/local/sources_R01/3/PrdPrefill.Common.ps1'
    reader=project/'03_交付产物/B01_4_M02/local/sources_R01/2/prd_field_reader.ps1'
    for p,expected in [(common,'e2d9c30c6538bb4f09a58347a9242537d5a90ab5b2029fefbc7b69b613d2ef06'),
        (reader,'54dcd15e6f06bc6cc784a6fcb01575fe6cc3374ef0ee15449e5f802d3852cdf9')]:
        if sha(p)!=expected:raise ValueError('PRD_ORIGINAL_SHA_MISMATCH')
    priority=Path.home()/'Desktop/08_DETAIL_TMT优先准备集_R01.zip'
    with zipfile.ZipFile(priority) as z:
        priority_matches=[n for n in z.namelist() if n.endswith('PRD_FRAMEWORK_V1.0_current.md')]
        priority_results=[dict(member=n,sha256=hashlib.sha256(z.read(n)).hexdigest()) for n in priority_matches]
    save(out/'prd_identity.json',dict(common_sha256=sha(common),reader_sha256=sha(reader),sources=ledger,
        expected_current_template_sha256=config['template_sha256'].lower(),version_record_sha256=version['current_sha256'].lower(),
        mother_original_bytes_verified=any(r['actual_package_sha256']==config['template_sha256'].lower() for r in ledger)
            or any(r['sha256']==config['template_sha256'].lower() for r in priority_results),
        mechanism_review_status=config['mechanism_review_status'],gate0_definition=config['gate0_definition'],
        version_registration_status=version['status'],priority_package_exact_filename_matches=priority_results,
        old_docs_mother_is_not_configured_current=ledger[3]['actual_package_sha256']!=config['template_sha256'].lower()))
    engine=project/'03_交付产物/B01_1_M02/local/runtime_R01/runtime_v1/engine'
    observations=[]
    for n in ['compile_task.py','m02_m04_prepare.py','approval_store.py','product_field_approval.py','m01_data_R02.py']:
        p=engine/n;tree=ast.parse(p.read_text('utf-8-sig'))
        observations.append(dict(file=p.relative_to(project).as_posix(),sha256=sha(p),functions={x.name:[x.lineno,x.end_lineno] for x in ast.walk(tree)
            if isinstance(x,ast.FunctionDef) and x.name in ['compile_task','prepare','check_request','check_task_prerequisites','task_context',
            'check_commercial_photos','apply','validate_grant','check_grant','prd_source','read']}))
    save(out/'code_sources.json',observations)
    sys.path.insert(0,str(project/'02_代码骨架/src'))
    from ecommerce_visual.production.detail.runtime_profile import load_runtime_profile,build_task_plan
    from ecommerce_visual.production.detail.receipt_integration_r01 import ReceiptSession,integrate_m02_receipts,require_m02_test_execution
    from ecommerce_visual.adapters.legacy.detail.native_read_bridge import NativeReadBridge
    from ecommerce_visual.adapters.legacy.detail.adapter import DetailAdapter
    old=project/'03_交付产物/B02_M02/local/run_R02/local/three_slot'
    before={p.as_posix():sha(p) for p in old.rglob('*') if p.is_file()}
    # Reuse the tested overlay builder, not a new fixture generator.
    trial=module('b022_reused_trial',project/'02_代码骨架/tools/b021_receipt_trial.py')
    base=local/'runtime_overlay';trial.overlay(old,base);root=base/'runtime_v1'
    # Bind the newly inspected authority materials too, without treating the
    # sanitized mother as an original or making it executable PRD input.
    cfg=read(base/'device.json')
    for i,row in enumerate(ledger):
        name=Path(row['member']).name
        if row['copy_status']=='SANITIZED_DERIVATIVE':name='SANITIZED_REVIEW_ONLY_'+name
        relative=f'contract_evidence/{i}/{name}'
        p=root/relative;p.parent.mkdir(parents=True,exist_ok=True)
        with p.open('xb') as f:f.write((out/row['local_copy']).read_bytes())
        cfg['core_files'][relative]=sha(p)
    save(base/'device.B022.json',cfg)
    profile=load_runtime_profile(base/'device.B022.json',sha256=sha(base/'device.B022.json'),preparation_root=base,routing_root=base)
    paths=[f'fixtures/b02/inputs/{i}.json' for i in (1,2,3)]
    plan=build_task_plan(profile,paths)
    bridge=NativeReadBridge(profile.engine_root)
    adapter=DetailAdapter({'B022':root})
    bridge.read_native(root/paths[0]);guard=module('b022_pinned_native_guard',root/'engine/m02_m04_prepare.py')
    cases=[]
    for step,path in zip(plan.steps,paths):
        inspected=adapter.inspect_task(module='M02_T01',logical_root='B022',relative_path=path,sha256=sha(root/path))
        job=bridge.read_native(root/path);manifest=bridge.read_native(job['manifest_path'])
        ctx=guard.task_context(manifest,True)
        data=bridge.read_native(manifest['task_data']['path'])
        template=manifest['templates']['M02_T01']
        nodes={n.get('id'):n for n in ET.fromstring(Path(template['path']).read_bytes()).iter() if n.get('id')}
        guard.check_task_prerequisites('M02_T01',job['request'],job['task'],ctx,nodes,manifest,data['photo_tasks'],True)
        result=guard.check_request('M02_T01',job['request'],job['task'],ctx,nodes,manifest)
        cases.append(dict(photo_object_id=job['task']['photo_object_id'],input_sha256=sha(root/path),task_context='RETURNED',
            native_prerequisites='RETURNED',native_request_relation='RETURNED',request_sent=result['sent'],
            template_sha256=template['sha256'],POST_photo_scope_count=len(ctx['binding']['photo_uses']['M02_T01'])))
    session=ReceiptSession(profile,plan,powershell=powershell,b02_auditor=project/'02_代码骨架/tools/b02_m02_stage1.py')
    receipts=[session.issue(k) for k in ('prdprefill','scene','registry','output','task_contract')]
    view=integrate_m02_receipts(session,profile,plan,receipts)
    rejected=False
    try:require_m02_test_execution(session,profile,plan,receipts)
    except ValueError as e:rejected=str(e)=='TEST_ONLY_EXECUTION_BLOCKED'
    if not rejected or view.execution_ready:raise ValueError('UNEXPECTED_GATE_RELEASE')
    def clean(v):
        if isinstance(v,str):return v.replace(str(project),'<WORKSPACE>')
        if isinstance(v,list):return [clean(x) for x in v]
        if isinstance(v,dict):return {k:clean(x) for k,x in v.items()}
        return v
    for r in receipts:
        save(local/'raw_receipts'/(r.document['kind']+'.json'),r.export())
        save(out/'receipts'/(r.document['kind']+'.audit.json'),dict(audit_only=True,canonical_raw_document_sha256=r.document_sha256,
            raw_file_sha256=sha(local/'raw_receipts'/(r.document['kind']+'.json')),document=clean(r.export())))
    save(out/'three_slot_checks.json',cases)
    save(out/'receipt_integration.json',dict(profile_sha256=profile.profile_sha256,plan_sha256=plan.plan_sha256,status=view.status,
        execution_ready=view.execution_ready,approval_status=view.approval_status,production_authorized=view.production_authorized,
        observations={k:dict(v) for k,v in view.profile.observations.items()},unresolved=[i.code for i in view.profile.unresolved],
        execution_gate_rejected=rejected,PRE_calls=0,POST_calls=0,SVG=None,PNG=None,model_calls=0,
        complete_native_contract_verified=False))
    for p,s in before.items():
        if sha(p)!=s:raise ValueError('ORIGINAL_B02_CHANGED')
    save(out/'tests.json',dict(source_package_hashes_verified=len(ledger),common_reader_sha_verified=True,
        three_slot_native_relationship_checks=cases,receipt_consumer_bound_to_current_context=True,
        four_independent_reviews_per_slot='REVALIDATED_BY_UNCHANGED_R01_SCENE_HANDLER',gate_correctly_blocks=True,
        original_B02_files_unchanged=len(before),complete_contract='NOT_AVAILABLE_BLOCKED',
        complete_PRE_POST='NOT_EXECUTED',R01_negative_suite='REUSED_NO_UNRELATED_RERUN'))
    return dict(status=view.status,three_slots_checked=len(cases),remaining=[i.code for i in view.profile.unresolved])


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--project',required=True);p.add_argument('--output',required=True);p.add_argument('--powershell',required=True);a=p.parse_args()
    print(json.dumps(run(a.project,a.output,a.powershell)))
