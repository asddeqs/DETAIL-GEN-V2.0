"""Independent C02 bridge. Runtime authorization is DENIED by default.

Reuses the source engine's compose/render/save chain; never a substitute renderer.
Full typed evidence is returned without serializing private SVG/image payloads.
"""
import base64
import hashlib
import json
from pathlib import Path
import stat
import struct
import zlib

from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from .main_edge61_contract import (Edge61Error, require, pinned_json, digest,
    runtime_authorization, browser_identity, sha, decode)
from .main_edge61_supervisor import run_worker
from .main_edge61_state import RunStateStore


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False).encode('utf-8')


def validate_request(*, identity, expected_product_id, pipeline_config, photo_identity,
                     image_bytes, image_sha256, texts, filename):
    require(type(identity) is TaskIdentity and identity.module == 'MAIN' and identity.slot == 'MAIN-01',
            'TASK_SLOT_INVALID', 'MAIN MAIN-01 TaskIdentity required')
    require(type(expected_product_id) is str and expected_product_id and identity.product_id == expected_product_id,
            'PRODUCT_MISMATCH', 'Product binding differs')
    require(type(image_bytes) is bytes and digest(image_bytes) == image_sha256,
            'IMAGE_SHA_MISMATCH', 'Image bytes differ')
    require(type(photo_identity) is dict and photo_identity.get('relative_path') == 'templates/main/MAIN-01.svg',
            'TEMPLATE_SLOT_MISMATCH', 'Original MAIN-01 template required')
    require(type(filename) is str and filename and Path(filename).name == filename and
            not any(c in filename for c in ('/', '\\', ':')) and filename.lower().endswith('.png'),
            'OUTPUT_NAME_INVALID', str(filename))
    try: config = json.loads(canonical(pipeline_config))
    except (ValueError, TypeError) as exc: raise Edge61Error('PAYLOAD_INVALID', str(exc)) from exc
    required = {'root_bindings', 'registered_identities', 'font_bindings', 'approved_text_by_identity', 'output_root'}
    require(type(config) is dict and set(config) == required, 'PAYLOAD_INVALID', 'Exact pipeline fields required')
    require(type(config['root_bindings']) is dict and type(config['output_root']) is str,
            'PAYLOAD_INVALID', 'Root bindings and path types required')
    root = Path(config['output_root'])
    require(root.is_absolute() and root.is_dir() and all(x.casefold() != 'user data' for x in root.parts),
            'OUTPUT_ROOT_INVALID', 'Independent output directory required')
    for ancestor in (root, *root.parents):
        info = ancestor.lstat()
        require(not (stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400),
                'PATH_ESCAPE', str(ancestor))
    target = root / filename
    require(not target.exists() and not target.is_symlink(), 'OUTPUT_EXISTS', str(target))
    for field in ('registered_identities', 'font_bindings', 'approved_text_by_identity'):
        rows = config[field]
        require(type(rows) is list and all(type(row) is dict and
                (field == 'registered_identities' or type(row.get('identity')) is dict) for row in rows),
                'PAYLOAD_INVALID', field)
        keys = [canonical(row if field == 'registered_identities' else row['identity']) for row in rows]
        require(len(keys) == len(set(keys)), 'DUPLICATE_BINDING', field)
    require(type(texts) is list and all(type(r) is dict and type(r.get('identity')) is dict and
            type(r.get('text')) is str for r in texts), 'PAYLOAD_INVALID', 'Text records required')
    require(len({canonical(r['identity']) for r in texts}) == len(texts),
            'DUPLICATE_BINDING', 'texts')
    require(photo_identity in config['registered_identities'], 'TEMPLATE_BINDING_INVALID', 'Unregistered photo')
    return config, target


def verify_technical_assets(manifest, approval_path, config, photo_identity, texts, image_sha256):
    approval = pinned_json(approval_path, manifest['technical_asset_approval']['sha256'])
    require(approval.get('production_or_listing_authorized') is False,
            'TECHNICAL_SCOPE_REQUIRED', 'Only approved R07 technical inputs allowed')
    grants = approval['grants']
    require(config['registered_identities'] == grants['template_registration']['identities'] and
            config['approved_text_by_identity'] == grants['exact_texts']['records'] and
            texts == grants['exact_texts']['records'] and
            image_sha256 == grants['photo_input']['sha256'] and
            photo_identity.get('object_id') == 'mg-main-01-photo',
            'TECHNICAL_BINDING_MISMATCH', 'Original exact approved bindings required')
    expected = grants['template_font_objects']['records']
    actual = []
    for row in config['font_bindings']:
        b = row['binding']
        actual.append({'identity': row['identity'], 'weight': b['weight'], 'font_sha256': b['font_sha256']})
        require(b.get('trusted_source') == {
            'asset_basis_ref': str(Path(approval_path)) + '#/grants/font_assets',
            'object_binding_basis_ref': str(Path(approval_path)) + '#/grants/template_font_objects'},
            'FONT_SOURCE_UNAUTHORIZED', 'Original trusted-source approval references required')
    require(sorted(map(canonical, actual)) == sorted(map(canonical, expected)),
            'FONT_BINDING_MISMATCH', 'Exact Regular/Bold object binding required')
    require(all(v.get('approved') is True for v in grants.values()),
            'TECHNICAL_SCOPE_REQUIRED', 'Approval records incomplete')


WORKER = r'''
import sys,json,hashlib,base64,traceback,contextlib,threading,time,_thread,importlib.util
from pathlib import Path
from dataclasses import asdict,is_dataclass
from importlib.metadata import version
request=json.load(sys.stdin)
cancel=Path(request.pop('cancel_file'))
transport=request.pop('process_observer_transport',None)
observer=None
def canon(x):return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode('utf-8')
stop=threading.Event()
def watch():
    while not stop.wait(.05):
        if cancel.exists():_thread.interrupt_main();return
result=None
try:
    if hashlib.sha256(canon({k:v for k,v in request.items() if k!='request_sha256'})).hexdigest()!=request['request_sha256']:
        raise ValueError('REQUEST_CHANGED')
    root=Path(sys.argv[1]).resolve()
    def sources():
        for name,pin in request['pins'].items():
            path=(root/name).resolve()
            if not path.is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest()!=pin:
                raise ValueError('SOURCE_CHANGED_BEFORE_IMPORT: '+name)
    sources();sys.path.insert(0,str(root))
    spec=importlib.util.find_spec('modules')
    if not spec or not spec.submodule_search_locations or any(Path(x).resolve()!=root/'modules' for x in spec.submodule_search_locations):
        raise ImportError('ENGINE_MODULE_ORIGIN_MISMATCH')
    for name in request['pins']:
        mod=name[:-3].replace('/','.')
        s=importlib.util.find_spec(mod)
        if not s or Path(s.origin).resolve()!=root/name:raise ImportError('ENGINE_IMPORT_ORIGIN_MISMATCH: '+mod)
    import api,functions,PIL,greenlet,playwright
    from modules.browser_render import ProcessObserver
    observer=ProcessObserver(transport,{'identity':request['identity'],'attempt':request['state_attempt_id'],'request_sha256':request['request_sha256'],'manifest_sha256':request['manifest_sha256']})
    from PIL import features,Image
    from io import BytesIO
    env=dict(python='.'.join(map(str,sys.version_info[:3])),pillow=PIL.__version__,freetype=features.version_module('freetype2'),
             raqm=features.check_feature('raqm'),playwright=version('playwright'),greenlet=version('greenlet'))
    if env!={k:request['environment'][k] for k in env}:raise ValueError('ENVIRONMENT_MISMATCH')
    if any(not Path(m.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()) for m in (PIL,greenlet,playwright)):
        raise ImportError('DEPENDENCY_ORIGIN_MISMATCH')
    config=request['config'];ident=lambda d:api.TemplateIdentity(**d);fonts={}
    for row in config['font_bindings']:
        b=dict(row['binding']);b['font_source_ref']=api.FontSourceRef(**b['font_source_ref']);b['trusted_source']=api.FontBindingSource(**b['trusted_source'])
        fonts[ident(row['identity'])]=api.FontBinding(**b)
    threading.Thread(target=watch,daemon=True).start()
    with contextlib.redirect_stdout(sys.stderr):
        pipeline=functions.create_png_pipeline(root_bindings=config['root_bindings'],registered_identities=tuple(ident(x) for x in config['registered_identities']),
            font_bindings=fonts,approved_text_by_identity={ident(x['identity']):x['text'] for x in config['approved_text_by_identity']},
            profile=api.RenderProfile(**request['profile']),output_root=Path(config['output_root']),process_observer=observer)
        saved=pipeline(ident(request['photo_identity']),image_bytes=base64.b64decode(request['image'],validate=True),image_sha256=request['image_sha256'],
            text_by_identity={ident(x['identity']):x['text'] for x in request['texts']},filename=request['filename'])
    sources()
    for name,mod in tuple(sys.modules.items()):
        if name in ('api','functions') or name.startswith('modules.'):
            location=getattr(mod,'__file__',None)
            if not location or not Path(location).resolve().is_relative_to(root):raise ImportError('ENGINE_IMPORT_ORIGIN_MISMATCH')
    data=Path(saved.target_path).read_bytes()
    with Image.open(BytesIO(data)) as im:im.verify()
    with Image.open(BytesIO(data)) as im:im.load();dimensions=list(im.size);fmt=im.format
    r=saved.render_result
    evidence={key:getattr(r,key) for key in ('profile_sha256','png_sha256','width','height','browser_version_observed','browser_sha256_observed',
        'driver_version_observed','protocol_version','os_version','font_resource_sha256s','font_license_sha256','render_checks_verified','visual_approved')}
    evidence.update(profile=asdict(r.profile),stable_frames=[asdict(f) for f in r.stable_frames],post_frame=asdict(r.post_frame),
                    composition_svg_sha256=r.composition.svg_sha256)
    result=dict(ok=True,identity=request['identity'],request_sha256=request['request_sha256'],target_path=str(saved.target_path),
        byte_count=saved.byte_count,width=saved.width,height=saved.height,disk_sha256=saved.disk_sha256,memory_sha256=saved.memory_sha256,
        output_sha256=hashlib.sha256(data).hexdigest(),png_decode_verified=(fmt=='PNG' and dimensions==[saved.width,saved.height]),
        render_evidence=evidence,source_pins=request['pins'],environment=env,observer_evidence=observer.evidence)
except BaseException as exc:
    failure=getattr(exc,'evidence',None)
    result=dict(ok=False,error_type=type(exc).__module__+'.'+type(exc).__name__,message=str(exc),traceback=traceback.format_exc(),
        stage=getattr(exc,'stage',None),code=getattr(exc,'code',None),failure_evidence=asdict(failure) if is_dataclass(failure) else repr(failure),
        cleanup_errors=[repr(x) for x in getattr(exc,'cleanup_errors',())])
finally:
    stop.set()
    if observer is not None:
        errors=observer.close()
        if errors:
            result['ok']=False;result.setdefault('message','Observer cleanup failed');result.setdefault('cleanup_errors',[]).extend(errors)
print(json.dumps(result,ensure_ascii=True,allow_nan=False))
'''


def check_render_evidence(result, profile):
    e = result.get('render_evidence', {})
    require(e.get('profile') == profile and e.get('profile_sha256') == digest(canonical(profile)) and
            e.get('browser_version_observed') == profile['browser_version'] and
            e.get('browser_sha256_observed') == profile['browser_sha256'] and
            e.get('driver_version_observed') == profile['driver_version'] and
            e.get('render_checks_verified') is True and e.get('visual_approved') is False,
            'RENDER_EVIDENCE_MISMATCH', 'Actual browser/profile/driver evidence differs')
    frames = e.get('stable_frames', [])
    require(type(frames) is list and len(frames) == 2 and frames[0] == frames[1] and
            type(e.get('post_frame')) is dict and e['post_frame'] == frames[-1] and
            e.get('font_resource_sha256s') and e.get('font_license_sha256') and
            type(e.get('protocol_version')) is str and bool(e['protocol_version']),
            'RENDER_EVIDENCE_MISSING', 'Font/frame evidence incomplete or unstable')
    return e



def read_worker_reply(stdout, *, identity, request_sha256):
    try:
        result = decode(stdout)
    except Edge61Error as exc:
        raise Edge61Error('WORKER_PROTOCOL_INVALID', 'Possible output requires reconciliation',
                          {'stdout': stdout}) from exc
    require(type(result) is dict and type(result.get('ok')) is bool,
            'WORKER_PROTOCOL_INVALID', 'Object with boolean ok required')
    if result['ok'] is False:
        raise Edge61Error('ENGINE_FAILURE', result.get('message', 'Unknown engine failure'), result)
    require(result.get('identity') == identity.to_dict() and result.get('request_sha256') == request_sha256,
            'RETURN_IDENTITY_MISMATCH', 'Task/run/request correlation differs')
    return result


def verify_png(target, result, profile):
    require(target.is_file() and not target.is_symlink(), 'OUTPUT_MISSING', str(target))
    data = target.read_bytes(); h = digest(data)
    e = result['render_evidence']
    require(all(value == h for value in (result.get('disk_sha256'), result.get('memory_sha256'),
            result.get('output_sha256'), e.get('png_sha256'))) and result.get('byte_count') == len(data),
            'OUTPUT_SHA_MISMATCH', 'Memory/renderer/disk bytes differ')
    require(data.startswith(b'\x89PNG\r\n\x1a\n'), 'PNG_INVALID', 'Bad PNG signature')
    offset = 8; dimensions = None; ended = False
    while offset + 12 <= len(data):
        size = int.from_bytes(data[offset:offset+4], 'big'); kind = data[offset+4:offset+8]
        end = offset + 12 + size
        require(end <= len(data), 'PNG_INVALID', 'Truncated chunk')
        chunk = data[offset+8:offset+8+size]
        require(zlib.crc32(kind+chunk) == int.from_bytes(data[end-4:end], 'big'), 'PNG_INVALID', 'CRC differs')
        if kind == b'IHDR':
            require(dimensions is None and size == 13 and offset == 8, 'PNG_INVALID', 'Bad IHDR')
            dimensions = struct.unpack('>II', chunk[:8])
        offset = end
        if kind == b'IEND':
            require(size == 0, 'PNG_INVALID', 'Bad IEND'); ended = True; break
    require(ended and offset == len(data) and dimensions == (profile['width'], profile['height']) and
            dimensions == (result.get('width'), result.get('height')) and result.get('png_decode_verified') is True,
            'PNG_INVALID', 'Dimensions, completion or child decode failed')
    return h



def require_worker_success(execution,target):
    audit=dict(execution.supervision)
    if execution.reason!='NORMAL' or not execution.job_empty_verified or execution.returncode:
        audit['manual_reconciliation_required']=True
        raise Edge61Error('UNKNOWN_EXECUTION','Do not retry; persisted Run reconciliation required',
            {'supervision':audit,'stdout':execution.stdout,'stderr':execution.stderr,
             'target_path':str(target),'target_exists':target.exists()})
    return audit


def _with_job_evidence(execution,target,operation):
    """Retain owned-Job audit for every reply/postcondition failure."""
    audit=require_worker_success(execution,target)
    try:return operation(audit)
    except BaseException as primary:
        audit['manual_reconciliation_required']=True
        audit['postcondition_status']=getattr(primary,'code',type(primary).__name__)
        raise Edge61Error(getattr(primary,'code',None) or 'WORKER_REPLY_INVALID',str(primary),
            {'supervision':audit,'original_error_type':type(primary).__name__,
             'original_evidence':getattr(primary,'evidence',None),
             'target_path':str(target),'target_exists':target.exists()}) from primary


def _with_run_gate(store,identity,request_sha256,target,operation):
    """Shared execution transaction boundary. reserve commits BEFORE operation."""
    ticket=store.reserve(identity,request_sha256,target)
    try:
        result=operation(ticket)
    except BaseException as primary:
        original=getattr(primary,'evidence',None)
        receipt={'identity':identity.to_dict(),'request_sha256':request_sha256,'attempt':ticket['attempt'],
            'target_path':str(target),'original_error_type':type(primary).__name__,
            'original_error_code':getattr(primary,'code',None),'original_error_message':str(primary),
            'original_evidence':original,'manual_reconciliation_required':True}
        state_error=None
        try:store.finish(ticket,state='UNKNOWN_EXECUTION',receipt=receipt)
        except BaseException as failed_state:state_error={'type':type(failed_state).__name__,'code':getattr(failed_state,'code',None),'message':str(failed_state)}
        # If this write fails, the already committed RUNNING record still blocks.
        raise Edge61Error(getattr(primary,'code',None) or 'UNKNOWN_EXECUTION',str(primary),
            {'execution_state':'UNKNOWN_EXECUTION' if state_error is None else 'RUNNING_UNRESOLVED',
             'state_store_id':store.store_id,'ticket':ticket,'primary_error':receipt,
             'state_write_error':state_error,'supervision':original.get('supervision') if isinstance(original,dict) else None}) from primary
    receipt={'identity':identity.to_dict(),'request_sha256':request_sha256,'attempt':ticket['attempt'],
             'target_path':str(target),'result':result,'manual_reconciliation_required':False}
    try:store.finish(ticket,state='COMPLETED',receipt=receipt)
    except BaseException as storage:
        # Artifact may be published. Never return success or remove it if state cannot commit.
        raise Edge61Error('STATE_FINALIZATION_FAILED','Result exists but durable completion not committed',
            {'ticket':ticket,'state':'RUNNING_UNRESOLVED','result':result,'state_error':str(storage),
             'manual_reconciliation_required':True}) from storage
    return dict(result,execution_state='COMPLETED',execution_receipt={
        'identity':identity.to_dict(),'request_sha256':request_sha256,'attempt':ticket['attempt'],
        'state_store_id':store.store_id,'state_anchor_sha256':store.expected_anchor_sha256})


def process_edge61(contract, *, python, dependency_lock_path, technical_approval_path,
                   runtime_approval_path=None, runtime_approval_sha256=None, timeout=90,
                   cleanup_timeout=5, state_store=None, **inputs):
    """Fail closed without future runtime grant. NEVER authorizes production release."""
    identity = inputs.get('identity')
    require(type(identity) is TaskIdentity, 'TASK_SLOT_INVALID', 'TaskIdentity required')
    data = runtime_authorization(contract, runtime_approval_path, runtime_approval_sha256, identity)
    require(type(state_store) is RunStateStore, 'STATE_STORE_REQUIRED', 'Approved persistent RunStateStore required')
    grant = pinned_json(runtime_approval_path, runtime_approval_sha256)
    state_store.bind_runtime_grant(grant)
    state_store.check_available(identity)
    config, target = validate_request(**inputs)
    verify_technical_assets(data['manifest'], technical_approval_path, config,
                            inputs['photo_identity'], inputs['texts'], inputs['image_sha256'])
    binding, _, browser_before = contract.binding(python=python, dependency_lock_path=dependency_lock_path)
    profile = data['profile']
    require(type(timeout) in (int,float) and 0<timeout<=90 and type(cleanup_timeout) in (int,float) and 0<cleanup_timeout<=5,
            'WORKER_TIMEOUT_INVALID','Fixed worker/cleanup bounds 90/5 seconds')
    require(timeout >= profile['total_timeout_ms']/1000 + profile['cleanup_timeout_ms']/1000,
            'WORKER_TIMEOUT_INVALID', 'Outer deadline must allow engine cleanup')
    request = dict(identity=identity.to_dict(), config=config, photo_identity=inputs['photo_identity'],
                   texts=inputs['texts'], filename=inputs['filename'],
                   image=base64.b64encode(inputs['image_bytes']).decode('ascii'), image_sha256=inputs['image_sha256'],
                   pins=data['manifest']['source_pins'], profile=profile, environment=data['manifest']['environment'],manifest_sha256=contract.manifest_sha256)
    state_request_sha256=digest(canonical(request))
    def operation(ticket):
        request['state_attempt_id'] = ticket['attempt']
        request['request_sha256'] = digest(canonical(request))
        try:
            execution = run_worker([binding.python, '-I', '-B', '-c', WORKER, str(contract.root)], request,
                                   cwd=contract.root, timeout=timeout, cleanup_timeout=cleanup_timeout,
                                   audit_sink=lambda audit:state_store.record_job_audit(ticket,audit),
                                   observation={'identity':identity.to_dict(),'attempt':ticket['attempt'],'request_sha256':request['request_sha256'],
                                                'manifest_sha256':contract.manifest_sha256,'policy':data['manifest']['observation_policy']})
        except Exception as exc:
            raise Edge61Error('UNKNOWN_EXECUTION', 'Supervision failed; reconcile possible output before retry',
                              {'error_type': type(exc).__name__, 'code': getattr(exc, 'code', None),
                               'reason': str(exc), 'target_path': str(target), 'target_exists': target.exists(),
                               'supervision':getattr(exc,'evidence',{}).get('supervision') if isinstance(getattr(exc,'evidence',None),dict) else None,
                               'original_supervisor_evidence':getattr(exc,'evidence',None)}) from exc
        def validate_reply(audit):
            result = read_worker_reply(execution.stdout, identity=identity, request_sha256=request['request_sha256'])
            require(Path(result.get('target_path', '')).resolve() == target.resolve(),
                    'RETURN_PATH_MISMATCH', 'Publication target differs')
            require(result.get('source_pins') == data['manifest']['source_pins'],
                    'SOURCE_SHA_MISMATCH', 'Child source evidence differs')
            require(type(result.get('observer_evidence')) is list and len(result['observer_evidence'])>=3 and
                    all(row.get('ok') is True for row in result['observer_evidence']) and
                    result['observer_evidence'][-1].get('phase')=='cleanup',
                    'OBSERVER_EVIDENCE_MISSING','Same-run launch/cleanup snapshots required')
            evidence = check_render_evidence(result, profile)
            png_sha256 = verify_png(target, result, profile)
            contract.verify()  # Source, Profile, manifest and development approval unchanged.
            runtime_authorization(contract, runtime_approval_path, runtime_approval_sha256, identity)
            require(sha(python) == data['manifest']['environment']['interpreter_sha256'] and
                    sha(dependency_lock_path) == data['manifest']['dependency_lock']['sha256'],
                    'ENVIRONMENT_CHANGED', 'Interpreter/lock drift')
            browser_after = browser_identity(profile)
            require(browser_before == browser_after, 'BROWSER_CHANGED', 'Browser signature/file identity drift')
            return dict(result, supervision=audit, manifest_sha256=contract.manifest_sha256,
                        verified_png_sha256=png_sha256, render_evidence=evidence,
                        production_status='NOT_ASSESSED', visual_approved=False)
        return _with_job_evidence(execution,target,validate_reply)
    return _with_run_gate(state_store,identity,state_request_sha256,target,operation)
