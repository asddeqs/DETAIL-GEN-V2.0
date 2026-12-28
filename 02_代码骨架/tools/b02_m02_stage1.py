"""B02 three-slot preparation; STOP downstream when the real TaskPlan blocks.

Uses pinned originals and B01.5 inputs. No native PRE/POST implementation,
state rewriting, approval application, model calls or fabricated outputs.
"""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import xml.etree.ElementTree as ET

MODULE = 'M02_T01'
CHECKS = ('facts', 'reference_roles', 'copy_separation', 'image_geometry')
OBJECTS = ('scene-photo-1', 'scene-photo-2', 'scene-photo-3')


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p): return json.loads(Path(p).read_text('utf-8-sig'))
def raw(v): return (json.dumps(v, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode('utf8')
def need(ok, why):
    if not ok: raise ValueError(why)
def save(p,v):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('xb') as f:f.write(raw(v))
def module(name,p):
    s=importlib.util.spec_from_file_location(name,p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m


def review(runtime, inputs, guard, identity):
    """Four independent, bounded machine criteria for synthetic/no-asset data.

    All source pins accompany EACH result. Revalidation recomputes them before
    reuse. This is not real-product semantic authority or production approval.
    """
    source={k:read(runtime/v) for k,v in inputs.items() if v.endswith('.json')}
    task, product, selector=source['task'],source['product'],source['selector']
    slots=guard.prompt_slots(source['scene_input']['base_prompt'])
    nodes={n.get('id'):n for n in ET.fromstring((runtime/inputs['template']).read_bytes()).iter() if n.get('id')}
    projection=source['projection'];obj=identity['photo_object_id']
    tests={
      'facts': product['is_mock'] is True and task['is_mock'] is True and task['product_visible'] is False
        and all(task.get(k)==v for k,v in identity.items())
        and product['product_id']==selector['product_id']==task['product_id']==projection['product_id']
        and product.get('sku_id')==selector.get('sku_id')==task.get('sku_id')
        and slots['PRODUCT']==product['product_id'],
      'reference_roles': task['actual_references']==[] and projection['reference_roles']==[]
        and source['request']['referenced_image_paths']==[],
      'copy_separation': all('TEST_ONLY' in slots[k] for k in ('COPY','TEXT','FINAL'))
        and source['slots']==slots and source['task_data']['test_copy'].startswith('GENERATED_TEST_ONLY'),
      'image_geometry': projection['photo_object_id']==obj and nodes[obj].tag.endswith('image')
        and projection['image_box']==[float(nodes[obj].get(k)) for k in ('x','y','width','height')],
    }
    pins=[dict(role=k,path=v,sha256=sha(runtime/v)) for k,v in inputs.items()]
    return {k:dict(check=k,task_identity=identity,machine_test=True,
        scope='GENERATED_TEST_ONLY_NO_REFERENCES_NONVISIBLE_PRODUCT',production_authorized=False,
        criterion_version='B02_MACHINE_SYNTHETIC_R01',inputs=pins,
        result='PASS' if tests[k] else 'BLOCKED') for k in CHECKS}


def revalidate(runtime, records, guard):
    first=records['facts'];inputs={x['role']:x['path'] for x in first['inputs']}
    for record in records.values():
        need(record['inputs']==first['inputs'],'EVIDENCE_SOURCE_SET_MISMATCH')
        for pin in record['inputs']:
            need(sha(runtime/pin['path'])==pin['sha256'],'STALE_EVIDENCE_INPUT_SHA')
    fresh=review(runtime,inputs,guard,first['task_identity'])
    need(fresh==records,'EVIDENCE_RECOMPUTATION_MISMATCH')
    need(all(x['result']=='PASS' for x in records.values()),'INDEPENDENT_REVIEW_BLOCKED')


def run(project,out):
    project,out=Path(project).resolve(),Path(out).resolve()
    need(out.is_relative_to(project) and not out.exists(),'NEW_LOCAL_BATCH_DIRECTORY_REQUIRED')
    out.mkdir(parents=True);runtime=out/'local/runtime_v1';runtime.mkdir(parents=True)
    old=project/'03_交付产物/B01_5_M02/generated_test_only/R02';manifest=read(old/'dataset_manifest.json')
    # Only the declared 22 inputs and 26 dependencies: no historical search.
    for row in manifest['files']:
        need(sha(old/row['path'])==row['sha256'],'B015_R02_SHA_MISMATCH')
    for row in manifest['external_dependencies']:
        source=project/row['source'];need(sha(source)==row['sha256'],'ORIGINAL_DEPENDENCY_SHA_MISMATCH')
        p=runtime/row['path'];p.parent.mkdir(parents=True,exist_ok=True)
        with p.open('xb') as f:f.write(source.read_bytes())
    sys.path.insert(0,str(project/'02_代码骨架/src'))
    from ecommerce_visual.adapters.legacy.detail.native_read_bridge import NativeReadBridge
    from ecommerce_visual.adapters.legacy.detail.adapter import DetailAdapter
    from ecommerce_visual.production.detail.runtime_profile import load_runtime_profile,build_task_plan,RuntimeProfileError
    bridge=NativeReadBridge(runtime/'engine')
    bridge_report=bridge.preflight();need(not bridge_report['blockers'],'NATIVE_READ_BRIDGE_BLOCKED')
    bridge.read_native(old/'fixtures/task.json')
    guard=module('b02_pinned_guard',runtime/'engine/m02_m04_prepare.py')
    scene=module('b02_pinned_scene',runtime/'engine/scene_gate.py')
    b015=module('b02_b015_helpers',project/'02_代码骨架/tools/b015_m02_r02_prepare.py')
    # Original R02 references may target external dependencies. Verify against
    # the new environment without creating or rewriting historical originals.
    for row in manifest['files']:
        p=runtime/row['path'];p.parent.mkdir(parents=True,exist_ok=True)
        with p.open('xb') as f:f.write((old/row['path']).read_bytes())
    old_edges=b015.check_graph(runtime,{r['path']:None for r in manifest['files']})
    need(len(old_edges)==29,'B015_29_REFERENCE_GRAPH_CHANGED')
    # Work in a NEW version. Keep the verified R02 input copy intact.
    base=out/'local/three_slot';root=base/'runtime_v1'
    shutil.copytree(runtime,root)
    (root/'work').mkdir(exist_ok=False)
    blobs={};values={}
    def ref(n):return dict(path=str(root/n),sha256=hashlib.sha256(blobs[n]).hexdigest() if n in blobs else sha(root/n))
    def add(n,v):values[n]=v;blobs[n]=raw(v);return ref(n)
    prefix='fixtures/b02'
    product=read(old/'fixtures/product_master.json');selector=read(old/'fixtures/selector.json')
    add(prefix+'/product.json',product);add(prefix+'/selector.json',selector)
    template=ref('templates/M02_T01_TEST_TEMPLATE.svg')
    nodes={n.get('id'):n for n in ET.fromstring((root/template['path']).read_bytes()).iter() if n.get('id')}
    need(all(x in nodes for x in OBJECTS),'THREE_TEMPLATE_OBJECTS_MISSING')
    data=read(old/'fixtures/task_data.json');data['photo_tasks']=[]
    tasks=[]
    for i,obj in enumerate(OBJECTS,1):
        t=read(old/'fixtures/task.json');t.update(task_id=f'GENERATED_TEST_ONLY_B02_SLOT_{i}',run_id='B02_R01',group_id='B02_GROUP',photo_object_id=obj)
        tasks.append(t);add(f'{prefix}/tasks/{i}.json',t)
        photo=read(old/'fixtures/task_data.json')['photo_tasks'][0]
        photo['binding'].update(photo_object_id=obj,template_ref=template)
        data['photo_tasks'].append(photo)
    add(prefix+'/task_data.json',data)
    mapping=read(old/'fixtures/text_mapping.json')
    for row in mapping['business_objects']:
        row['source']=dict(**ref(prefix+'/task_data.json'),json_pointer='/test_copy');row['template_ref']['file']=template
    add(prefix+'/text_mapping.json',mapping)
    bundles={};all_records={};audit_inputs={}
    # Write only new paths; evidence is computed from real on-disk test inputs.
    def flush():
        for n,b in blobs.items():
            p=root/n
            if not p.exists():p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
    flush()
    for i,(obj,t) in enumerate(zip(OBJECTS,tasks),1):
        sub=f'{prefix}/slots/{i}';slots=read(old/'fixtures/requests/slots.json')
        add(sub+'/slots.json',slots)
        payload=read(old/'fixtures/requests/scene_input.json');payload['task_id']=t['task_id']
        snapshot=scene.expand(root,payload);scene.verify(root,payload,snapshot)
        request=dict(prompt=snapshot['prompt'],referenced_image_paths=[])
        add(sub+'/scene_input.json',payload);add(sub+'/scene_snapshot.json',snapshot);add(sub+'/request.json',request)
        projection=read(old/'fixtures/requests/projection.json')
        projection.update(photo_object_id=obj,image_box=[float(nodes[obj].get(k)) for k in ('x','y','width','height')],
            full_slots_ref=ref(sub+'/slots.json'),task_data_ref=ref(prefix+'/task_data.json'),text_mapping_ref=ref(prefix+'/text_mapping.json'))
        add(sub+'/projection.json',projection);flush()
        inputs=dict(task=f'{prefix}/tasks/{i}.json',product=prefix+'/product.json',selector=prefix+'/selector.json',
            slots=sub+'/slots.json',scene_input=sub+'/scene_input.json',snapshot=sub+'/scene_snapshot.json',
            request=sub+'/request.json',projection=sub+'/projection.json',task_data=prefix+'/task_data.json',
            text_mapping=prefix+'/text_mapping.json',template='templates/M02_T01_TEST_TEMPLATE.svg')
        identity={k:t[k] for k in ('product_id','sku_id','group_id','task_id','run_id','module_id','photo_object_id')}
        records=review(root,inputs,guard,identity);revalidate(root,records,guard)
        for check,record in records.items():add(sub+'/evidence/'+check+'.json',record)
        evidence=[dict(check=k,**ref(sub+'/evidence/'+k+'.json')) for k in CHECKS]
        add(sub+'/review.json',dict(product_source=ref(prefix+'/product.json'),selector_source=ref(prefix+'/selector.json'),
            reviewer='B02_DETERMINISTIC_MACHINE_TEST_ONLY',evidence=evidence,projection_ref=ref(sub+'/projection.json'),
            checks={k:records[k]['result'] for k in CHECKS}))
        bundles[obj]={k:ref(sub+'/'+n+'.json') for k,n in dict(slots='slots',projection='projection',scene_input='scene_input',scene_snapshot='scene_snapshot',request='request',semantic_review='review').items()}
        all_records[obj]=records;audit_inputs[obj]=inputs
    binding=read(old/'fixtures/binding.json')
    binding.update(project_root=str(root),scene_root=str(root),product_master=ref(prefix+'/product.json'),selector=ref(prefix+'/selector.json'),
        registry=ref('registry/test_registry.v1.json'),scene_gate=ref('engine/scene_gate.py'),
        source_refs=[ref('sources/test_source_refs.B015.json')],task_refs={MODULE:{obj:ref(f'{prefix}/tasks/{i}.json') for i,obj in enumerate(OBJECTS,1)}},request_refs={MODULE:bundles})
    add(prefix+'/binding.json',binding)
    add(prefix+'/manifest.json',dict(binding_ref=ref(prefix+'/binding.json'),templates={MODULE:dict(**template,version='R04')},
        task_data=ref(prefix+'/task_data.json'),text_mapping=ref(prefix+'/text_mapping.json')))
    inputs=[]
    for i,(obj,t) in enumerate(zip(OBJECTS,tasks),1):
        n=f'{prefix}/inputs/{i}.json';inputs.append(n)
        add(n,dict(task=t,manifest_path=str(root/(prefix+'/manifest.json')),request=values[f'{prefix}/slots/{i}/request.json'],photos={},approval_instructions=[]))
    flush()
    # Real Profile/Plan: metadata is fresh; original core bytes and state persist.
    cfg=read(project/'03_交付产物/B01_5_M02/local/attempt_R05/local/run_R02/device.company.B015.json')
    route=read(project/'03_交付产物/B01_5_M02/local/attempt_R05/local/run_R02/routing.json')
    route['production_routing']['modules'][MODULE]['photo_objects']=list(OBJECTS)
    save(base/'routing.json',route)
    fixture_files={p.relative_to(root).as_posix():sha(p) for p in root.rglob('*.json') if p.relative_to(root).as_posix() not in cfg['core_files']}
    save(base/'fixture_evidence.json',dict(status='TEST_ONLY',fixture_model=dict(mode='MOCK_TEST'),files=[dict(path=n,sha256=s) for n,s in fixture_files.items()]))
    cfg.update(fixture_files=fixture_files,routing=dict(path='routing.json',sha256=sha(base/'routing.json')),
        fixture_evidence=dict(path='fixture_evidence.json',sha256=sha(base/'fixture_evidence.json')),python_executable=sys.executable)
    save(base/'device.json',cfg)
    profile=load_runtime_profile(base/'device.json',sha256=sha(base/'device.json'),preparation_root=base,routing_root=base)
    adapter=DetailAdapter({'B02_RUNTIME':root});inspections=[]
    for n in inputs: inspections.append(adapter.inspect_task(module=MODULE,logical_root='B02_RUNTIME',relative_path=n,sha256=sha(root/n))['job']['task']['photo_object_id'])
    plan=build_task_plan(profile,inputs)
    need([s.task['photo_object_id'] for s in plan.steps]==list(OBJECTS),'TASKPLAN_SLOT_ORDER_MISMATCH')
    # No down-stream PRE/POST call may occur while the actual Plan is BLOCKED.
    stages=dict(A='PASS',B='PASS',C='PASS' if plan.status!='BLOCKED' else 'BLOCKED',D='NOT_EXECUTED',E='NOT_EXECUTED',F='NOT_EXECUTED',G='NOT_EXECUTED',H='PASS_SYNTHETIC_SCOPE_ONLY',I='PARTIAL_ONLY_DOWNSTREAM_NOT_EXECUTED')
    negative=[]
    for check,key,mutate in [
      ('facts','product',lambda v:v.update(product_id='OTHER_TEST_ID')),
      ('reference_roles','task',lambda v:v.update(actual_references=[{'role':'UNAUTHORIZED_TEST'}])),
      ('copy_separation','scene_input',lambda v:v.update(base_prompt=v['base_prompt'].replace('TEST_ONLY layout metadata','UNAPPROVED commercial text'))),
      ('image_geometry','projection',lambda v:v['image_box'].__setitem__(0,v['image_box'][0]+1))]:
        dest=out/'local/negative'/check;shutil.copytree(root,dest)
        p=dest/audit_inputs[OBJECTS[0]][key];v=read(p);mutate(v);p.write_bytes(raw(v))
        rejected=False
        try:revalidate(dest,all_records[OBJECTS[0]],guard)
        except ValueError as exc:rejected=str(exc)=='STALE_EVIDENCE_INPUT_SHA'
        fresh=review(dest,audit_inputs[OBJECTS[0]],guard,all_records[OBJECTS[0]]['facts']['task_identity'])
        negative.append(dict(check=check,stale_rejected=rejected,recheck_result=fresh[check]['result']))
    need(all(x['stale_rejected'] and x['recheck_result']=='BLOCKED' for x in negative),'INVALIDATION_TEST_FAILED')
    # Export evidence only with controlled runtime aliases; native originals stay local.
    def portable(v):
        if isinstance(v,str):return v.replace(str(root),'@B02_RUNTIME').replace(str(project),'<WORKSPACE>')
        if isinstance(v,list):return [portable(x) for x in v]
        if isinstance(v,dict):return {k:portable(x) for k,x in v.items()}
        return v
    save(out/'integrity.json',dict(B015_files=len(manifest['files']),external_dependencies=len(manifest['external_dependencies']),reference_edges=len(old_edges),all_pins_valid=True))
    save(out/'taskplan.json',portable(dict(status=plan.status,structure_valid=plan.structure_valid,steps=inspections,plan_sha256=plan.plan_sha256,
        approval_status=plan.approval_status,production_authorized=plan.production_authorized,blockers=[vars(x) for x in plan.blockers])))
    save(out/'stage_results.json',dict(stages=stages,PRE_calls=0,POST_calls=0,SVG=None,PNG=None,production_authorized=False,model_calls=0,stop_reason='ACTUAL_TASKPLAN_BLOCKED'))
    save(out/'negative_evidence_tests.json',negative)
    save(out/'bridge.json',portable(bridge_report))
    save(out/'reviews.json',portable(all_records))
    save(out/'packet_index.json',dict(version='B02_THREE_SLOT_R01',runtime_config='local/three_slot/device.json',
        files=[dict(path=n,sha256=sha(root/n),bytes=(root/n).stat().st_size) for n in blobs],
        config_sha256=sha(base/'device.json'),template_sha256=template['sha256']))
    for row in manifest['files']:need(sha(old/row['path'])==row['sha256'],'HISTORICAL_R02_CHANGED')
    for row in manifest['external_dependencies']:need(sha(project/row['source'])==row['sha256'],'ORIGINAL_DEPENDENCY_CHANGED')
    return stages


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--project',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    print(json.dumps(run(a.project,a.output)))
