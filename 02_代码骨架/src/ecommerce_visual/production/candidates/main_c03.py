"""C03 single entry: original MAIN pipeline, no observer or new service.

Owner-approved four-path implementation. Runtime remains denied until a new
SHA-pinned one-use technical grant and independent review are supplied.
"""
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat

from ecommerce_visual.adapters.legacy.main.runtime_binding import RuntimeBinding, FILES
from ecommerce_visual.adapters.legacy.main.source_pins import SOURCE_PINS
from .mcs_identity import TaskIdentity
from .main_edge61_state import RunStateStore
from .main_edge61_supervisor import run_worker
from .main_edge61_contract import Edge61Error, require, pinned_json, read_file, source_profile, sha
from .main_edge61_bridge import (canonical, validate_request, verify_technical_assets,
    check_render_evidence, verify_png, read_worker_reply, _with_run_gate, _with_job_evidence)

ENGINE_ID = 'MAIN-GEN-C03'
ASSURANCE = 'NOT_PERFORMED_C03_OWNER_APPROVED'
ORIGINAL_PINS = {p.relative_path:p.expected_sha256 for p in SOURCE_PINS if p.root_kind=='source'}
RENDERER = Path(__file__).resolve().parents[2]/'adapters/legacy/main/c03_browser_render.py'
CODE_ROOT = Path(__file__).resolve().parents[4]


def profile_values():
    """Inspection only. These source literals never constitute runtime approval."""
    return source_profile(read_file(RENDERER))


def _local(path):
    p=Path(path)
    require(p.is_absolute() and '..' not in p.parts and not str(p).startswith('\\\\') and
            not any(x.rstrip(' .').casefold() in ('user data','portable_review') for x in p.parts),
            'C03_PATH_INVALID','Absolute independent local path required')
    for part in (p,*p.parents):
        if part.exists() or part.is_symlink():
            info=part.lstat()
            require(not (stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400),
                    'PATH_ESCAPE','Reparse path forbidden')
    return p


def _separate(path,*protected):
    for root in protected:
        root=Path(root)
        require(not (path==root or path.is_relative_to(root) or root.is_relative_to(path)),
                'C03_PATH_OVERLAP','Source/state/output paths must not overlap')


def source_pins(renderer_sha256):
    require(type(renderer_sha256) is str and len(renderer_sha256)==64 and sha(RENDERER)==renderer_sha256,
            'C03_RENDERER_CHANGED','Approved renderer SHA required')
    return dict(ORIGINAL_PINS,**{'modules/browser_render.py':renderer_sha256})


def verify_runtime(root,pins):
    root=_local(root)
    require(root.is_dir() and set(pins)==set(FILES),'C03_RUNTIME_INVALID','Complete eight-file runtime required')
    entries=list(root.rglob('*'))
    require(all(not p.is_symlink() and not (getattr(p.lstat(),'st_file_attributes',0)&0x400) for p in entries),
            'PATH_ESCAPE','Runtime reparse entry forbidden')
    require({p.relative_to(root).as_posix() for p in entries if p.is_file()}==set(FILES),
            'SOURCE_SET_INVALID','Exactly eight source files, no import shadows')
    for name,pin in pins.items():require(sha(root/name)==pin,'SOURCE_SHA_MISMATCH',name)
    return root


def prepare_runtime(original_root,runtime_root,*,renderer_sha256):
    """Copy approved bytes to ONE root; never overwrite source or partial roots."""
    original=_local(original_root);root=_local(runtime_root)
    _separate(root,original,CODE_ROOT)
    require(original.is_dir(),'C03_RUNTIME_INVALID','Original source directory required')
    # The received original tree also contains historical support files. Read
    # only the eight approved paths; never import/copy other files from that tree.
    for name,pin in ORIGINAL_PINS.items():
        require(sha(original/name)==pin,'SOURCE_SHA_MISMATCH',name)
    pins=source_pins(renderer_sha256)
    if root.exists():return verify_runtime(root,pins),pins
    require(root.parent.is_dir(),'C03_RUNTIME_INVALID','Existing staging parent required')
    root.mkdir(mode=0o700);(root/'modules').mkdir(mode=0o700)
    # A partial directory is retained on failure. It is never silently repaired.
    for name in FILES:
        payload=read_file(RENDERER if name=='modules/browser_render.py' else original/name)
        require(hashlib.sha256(payload).hexdigest()==pins[name],'SOURCE_SHA_MISMATCH',name)
        with (root/name).open('xb') as f:f.write(payload);f.flush();os.fsync(f.fileno())
    return verify_runtime(root,pins),pins


def request_digest(*,identity,expected_product_id,pipeline_config,photo_identity,image_bytes,
                   image_sha256,texts,filename,original_root,runtime_root,temp_root,python,dependency_lock_path):
    config,target=validate_request(identity=identity,expected_product_id=expected_product_id,
        pipeline_config=pipeline_config,photo_identity=photo_identity,image_bytes=image_bytes,
        image_sha256=image_sha256,texts=texts,filename=filename)
    payload={'identity':identity.to_dict(),'expected_product_id':expected_product_id,'config':config,
        'photo_identity':photo_identity,'image_sha256':image_sha256,'texts':texts,'filename':filename,
        'original_root':str(original_root),'runtime_root':str(runtime_root),'temp_root':str(temp_root),
        'python':str(python),'dependency_lock_path':str(dependency_lock_path),'engine_id':ENGINE_ID,
        'runner_sha256':sha(Path(__file__).resolve()),'renderer_sha256':sha(RENDERER),
        'profile_sha256':hashlib.sha256(canonical(profile_values())).hexdigest()}
    return hashlib.sha256(canonical(payload)).hexdigest(),config,target


def _authorize(path,pin,identity):
    require(path is not None and pin is not None,'INTEGRATION_NOT_AUTHORIZED','New C03 runtime grant required')
    require(type(identity) is TaskIdentity and identity.module=='MAIN' and identity.slot=='MAIN-01',
            'TASK_SLOT_INVALID','Reuse MAIN-01 TaskIdentity')
    grant=pinned_json(path,pin)
    expected={'schema':'main-c03-technical-run/1','engine_id':ENGINE_ID,'scope':'ONE_MAIN01_TECHNICAL_POSTPROCESS',
        'approved':True,'allow_browser':True,'allow_real_engine':True,'allow_png':True,'allow_production':False,
        'max_runs':1,'max_retries':0,'identity':identity.to_dict(),'command_line_sandbox_audit':ASSURANCE}
    require(type(grant) is dict and all(type(grant.get(k)) is type(v) and grant[k]==v for k,v in expected.items()),
            'INTEGRATION_NOT_AUTHORIZED','Exact new technical grant, identity and scope required')
    try:
        start=datetime.fromisoformat(grant['not_before']);end=datetime.fromisoformat(grant['expires_at'])
        now=datetime.now(timezone.utc)
        require(start.tzinfo is not None and end.tzinfo is not None and start<=now<end and
                0<(end-start).total_seconds()<=1800,'INTEGRATION_NOT_AUTHORIZED','Valid single window <=30min required')
    except (KeyError,TypeError,ValueError) as exc:raise Edge61Error('INTEGRATION_NOT_AUTHORIZED','Invalid grant times') from exc
    require(grant.get('runner_sha256')==sha(Path(__file__).resolve()),'C03_RUNNER_CHANGED','Runner differs from grant')
    commit=grant.get('code_commit')
    require(type(commit) is str and len(commit)==40 and all(c in '0123456789abcdef' for c in commit),
            'INTEGRATION_NOT_AUTHORIZED','Fixed C03 Commit required')
    for key in ('interpreter_sha256','dependency_lock_sha256','request_sha256'):
        value=grant.get(key)
        require(type(value) is str and len(value)==64 and all(c in '0123456789abcdef' for c in value),
                'INTEGRATION_NOT_AUTHORIZED','Missing fixed '+key)
    assets=grant.get('technical_asset_approval',{})
    require(type(assets) is dict and type(assets.get('ref')) is str and bool(assets['ref']) and
            type(assets.get('sha256')) is str and len(assets['sha256'])==64,
            'INTEGRATION_NOT_AUTHORIZED','Existing technical asset approval reference required')
    pins=source_pins(grant.get('renderer_sha256'))
    require(grant.get('source_pins')==pins,'SOURCE_SHA_MISMATCH','Approved eight-file map differs')
    profile=profile_values()
    require(grant.get('profile')==profile and all(type(grant['profile'][k]) is type(v) for k,v in profile.items()) and
            grant.get('profile_sha256')==hashlib.sha256(canonical(profile)).hexdigest(),
            'PROFILE_MISMATCH','Owner-approved actual 36-field values required')
    review=grant.get('independent_review',{})
    require(type(review) is dict and set(review)=={'path','sha256'} and type(review.get('path')) is str and bool(review['path']) and
            type(review.get('sha256')) is str and len(review['sha256'])==64,
            'INDEPENDENT_REVIEW_REQUIRED','Pinned C03 review required')
    reviewed=pinned_json(review['path'],review['sha256'])
    require(reviewed.get('decision')=='REVIEW_PASS' and reviewed.get('engine_id')==ENGINE_ID and
            reviewed.get('code_commit')==commit and reviewed.get('runner_sha256')==grant['runner_sha256'] and reviewed.get('renderer_sha256')==grant['renderer_sha256'],
            'INDEPENDENT_REVIEW_REQUIRED','Review must bind this C03 implementation')
    return grant,profile,pins


WORKER = r'''
import sys,os,json
from pathlib import Path
request=json.load(sys.stdin)
cancel=Path(request.pop('cancel_file'))
temp=Path(request['temp_root'])
if not temp.is_absolute() or not temp.is_dir() or temp.is_symlink():raise ValueError('C03_TEMP_INVALID')
os.environ['TEMP']=str(temp);os.environ['TMP']=str(temp);os.environ['MAIN_C03_TEMP_ROOT']=str(temp)
import hashlib,base64,traceback,contextlib,threading,_thread,importlib.util
from dataclasses import asdict,is_dataclass
from importlib.metadata import version
from io import BytesIO
stop=threading.Event()
def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode('utf-8')
def watch():
 while not stop.wait(.05):
  if cancel.exists():_thread.interrupt_main();return
result=None
try:
 if hashlib.sha256(canonical({k:v for k,v in request.items() if k!='request_sha256'})).hexdigest()!=request['request_sha256']:
  raise ValueError('REQUEST_CHANGED')
 root=Path(sys.argv[1]).resolve()
 def sources():
  entries=list(root.rglob('*'))
  if {p.relative_to(root).as_posix() for p in entries if p.is_file()}!=set(request['pins']):raise ValueError('SOURCE_SET_CHANGED')
  if any(p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&0x400 for p in entries):raise ValueError('SOURCE_REPARSE')
  for name,pin in request['pins'].items():
   p=root/name
   if p.is_symlink() or not p.resolve().is_relative_to(root) or hashlib.sha256(p.read_bytes()).hexdigest()!=pin:raise ValueError('SOURCE_CHANGED: '+name)
 sources();sys.path.insert(0,str(root))
 spec=importlib.util.find_spec('modules')
 if not spec or spec.origin is not None or not spec.submodule_search_locations or any(Path(x).resolve()!=root/'modules' for x in spec.submodule_search_locations):raise ImportError('MODULE_ORIGIN_MISMATCH')
 for name in request['pins']:
  spec=importlib.util.find_spec(name[:-3].replace('/','.'))
  if not spec or Path(spec.origin).resolve()!=root/name:raise ImportError('ENGINE_ORIGIN_MISMATCH')
 import api,functions,PIL,playwright
 from PIL import Image,features
 env={'python':'.'.join(map(str,sys.version_info[:3])),'pillow':PIL.__version__,'freetype':features.version_module('freetype2'),'raqm':features.check_feature('raqm')}
 if env!=request['environment'] or version('playwright')!=request['profile']['driver_version']:raise ValueError('ENVIRONMENT_MISMATCH')
 if any(not Path(m.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()) for m in (PIL,playwright)):raise ImportError('DEPENDENCY_ORIGIN_MISMATCH')
 carousel=request['identity']['module']=='CAROUSEL'
 if carousel:
  # Application sources are distinct from the eight-file runtime. The host
  # passes the approved application digest out of band in the worker command.
  app=Path(sys.argv[2]).resolve(strict=True)
  pins=request['application_pins']
  if hashlib.sha256(canonical(pins)).hexdigest()!=sys.argv[3]:raise ValueError('APPLICATION_PIN_MISMATCH')
  for rel,pin in pins.items():
   path=(app/rel).resolve(strict=True)
   if not path.is_relative_to(app) or hashlib.sha256(path.read_bytes()).hexdigest()!=pin:raise ValueError('APPLICATION_SOURCE_CHANGED')
  sys.path.append(str(app))
  from ecommerce_visual.production.carousel.services import p03_offline
  if Path(p03_offline.__file__).resolve()!=app/'ecommerce_visual/production/carousel/services/p03_offline.py':raise ImportError('APPLICATION_ORIGIN_MISMATCH')
 else:
  config=request['config'];ident=lambda x:api.TemplateIdentity(**x);fonts={}
  for row in config['font_bindings']:
   b=dict(row['binding']);b['font_source_ref']=api.FontSourceRef(**b['font_source_ref']);b['trusted_source']=api.FontBindingSource(**b['trusted_source'])
   fonts[ident(row['identity'])]=api.FontBinding(**b)
 threading.Thread(target=watch,daemon=True).start()
 with contextlib.redirect_stdout(sys.stderr):
  if carousel:
   saved,ownership=p03_offline._worker_carousel(request)
  else:
   pipeline=functions.create_png_pipeline(root_bindings=config['root_bindings'],registered_identities=tuple(ident(x) for x in config['registered_identities']),
    font_bindings=fonts,approved_text_by_identity={ident(x['identity']):x['text'] for x in config['approved_text_by_identity']},
    profile=api.RenderProfile(**request['profile']),output_root=Path(config['output_root']))
   saved=pipeline(ident(request['photo_identity']),image_bytes=base64.b64decode(request['image'],validate=True),image_sha256=request['image_sha256'],
    text_by_identity={ident(x['identity']):x['text'] for x in request['texts']},filename=request['filename'])
 sources()
 for name,m in tuple(sys.modules.items()):
  if name in ('api','functions') or name.startswith('modules.'):
   p=getattr(m,'__file__',None)
   if not p or not Path(p).resolve().is_relative_to(root):raise ImportError('ENGINE_ORIGIN_MISMATCH')
 data=Path(saved.target_path).read_bytes()
 with Image.open(BytesIO(data)) as im:im.verify()
 with Image.open(BytesIO(data)) as im:im.load();dimensions=list(im.size);fmt=im.format
 r=saved.render_result
 evidence={k:getattr(r,k) for k in ('profile_sha256','png_sha256','width','height','browser_version_observed','browser_sha256_observed','driver_version_observed',
  'protocol_version','os_version','font_resource_sha256s','font_license_sha256','render_checks_verified','visual_approved')}
 evidence.update(profile=asdict(r.profile),stable_frames=[asdict(x) for x in r.stable_frames],post_frame=asdict(r.post_frame),composition_svg_sha256=r.composition.svg_sha256)
 result={'ok':True,'identity':request['identity'],'request_sha256':request['request_sha256'],'target_path':str(saved.target_path),
  'byte_count':saved.byte_count,'width':saved.width,'height':saved.height,'disk_sha256':saved.disk_sha256,'memory_sha256':saved.memory_sha256,
  'output_sha256':hashlib.sha256(data).hexdigest(),'png_decode_verified':fmt=='PNG' and dimensions==[800,800],
  'source_pins':request['pins'],'render_evidence':evidence,'environment':env}
 if carousel:result['carousel']=ownership
except BaseException as exc:
 failure=getattr(exc,'evidence',None)
 result={'ok':False,'message':str(exc),'error_type':type(exc).__name__,'code':getattr(exc,'code',None),'traceback':traceback.format_exc(),
  'failure_evidence':asdict(failure) if is_dataclass(failure) else repr(failure),'cleanup_errors':[repr(x) for x in getattr(exc,'cleanup_errors',())]}
finally:stop.set()
print(json.dumps(result,ensure_ascii=True,allow_nan=False))
'''


def _remove_owned_temp(root,identity):
    root=_local(root)
    info=root.lstat()
    require(stat.S_ISDIR(info.st_mode) and (info.st_dev,info.st_ino)==identity,
            'C03_TEMP_CHANGED','Owned temporary directory replaced')
    for p in root.rglob('*'):
        require(not p.is_symlink() and not (getattr(p.lstat(),'st_file_attributes',0)&0x400),
                'PATH_ESCAPE','Temporary reparse entry retained for audit')
    final=root.lstat()
    require((final.st_dev,final.st_ino)==identity,'C03_TEMP_CHANGED','Directory changed before removal')
    shutil.rmtree(root)
    require(not root.exists(),'C03_TEMP_CLEANUP_FAILED','Owned directory retained')


def run_c03(*,original_root,runtime_root,python,dependency_lock_path,technical_approval_path,
            temp_root,state_store,approval_path=None,approval_sha256=None,**inputs):
    """One explicitly authorized technical run. Never enrolls/resets a store."""
    identity=inputs.get('identity')
    grant,profile,pins=_authorize(approval_path,approval_sha256,identity)
    require(type(state_store) is RunStateStore,'STATE_STORE_REQUIRED','Existing protected RunStateStore required')
    state_store.bind_runtime_grant(grant);state_store.check_available(identity)
    frozen,config,target=request_digest(original_root=original_root,runtime_root=runtime_root,temp_root=temp_root,
        python=python,dependency_lock_path=dependency_lock_path,**inputs)
    require(grant.get('request_sha256')==frozen,'REQUEST_CHANGED','Approved request differs')
    verify_technical_assets({'technical_asset_approval':grant['technical_asset_approval']},technical_approval_path,
        config,inputs['photo_identity'],inputs['texts'],inputs['image_sha256'])
    _separate(_local(runtime_root),state_store.path.parent,state_store.anchor_path.parent,Path(config['output_root']))
    root,pins=prepare_runtime(original_root,runtime_root,renderer_sha256=grant['renderer_sha256'])
    require(sha(dependency_lock_path)==grant.get('dependency_lock_sha256'),'DEPENDENCY_LOCK_MISMATCH','Lock differs')
    binding=RuntimeBinding(str(root),str(python),tuple(pins.items()),grant['interpreter_sha256'],
        profile['browser_executable'],profile['browser_sha256'],json.dumps(profile),str(approval_path),'C03-minimal')
    environment=binding.verify()['environment']
    temp=_local(temp_root)
    _separate(temp,root,Path(original_root),CODE_ROOT,Path(config['output_root']),state_store.path.parent,state_store.anchor_path.parent)
    require(temp.parent.is_dir() and not temp.exists() and temp.name.startswith('main-c03-'),
            'C03_TEMP_INVALID','New dedicated main-c03-* directory required')
    request={'identity':identity.to_dict(),'config':config,'photo_identity':inputs['photo_identity'],'texts':inputs['texts'],
        'filename':inputs['filename'],'image':base64.b64encode(inputs['image_bytes']).decode('ascii'),
        'image_sha256':inputs['image_sha256'],'pins':pins,'profile':profile,'environment':environment,'temp_root':str(temp)}
    def operation(ticket):
        # Admission and file pins are checked again at the actual launch boundary.
        _authorize(approval_path,approval_sha256,identity);verify_runtime(root,pins)
        temp.mkdir(mode=0o700);info=temp.stat();owned=(info.st_dev,info.st_ino)
        require(all(owned),'C03_TEMP_ID_UNAVAILABLE','Reliable directory identity required')
        request['state_attempt_id']=ticket['attempt'];request['request_sha256']=hashlib.sha256(canonical(request)).hexdigest()
        execution=run_worker([str(python),'-I','-B','-c',WORKER,str(root)],request,cwd=root,
            timeout=90,cleanup_timeout=5,observation=None,audit_sink=lambda a:state_store.record_job_audit(ticket,a))
        def validate(audit):
            result=read_worker_reply(execution.stdout,identity=identity,request_sha256=request['request_sha256'])
            require(Path(result.get('target_path','')).resolve()==target.resolve(),'RETURN_PATH_MISMATCH','Unexpected target')
            require(result.get('source_pins')==pins and result.get('environment')==environment,'SOURCE_SHA_MISMATCH','Worker identity differs')
            check_render_evidence(result,profile);digest=verify_png(target,result,profile)
            _authorize(approval_path,approval_sha256,identity);verify_runtime(root,pins)
            require(sha(python)==grant['interpreter_sha256'] and sha(dependency_lock_path)==grant['dependency_lock_sha256'] and
                    sha(profile['browser_executable'])==profile['browser_sha256'],'C03_ENVIRONMENT_CHANGED','Interpreter/lock/Edge drift')
            # _with_job_evidence permits this callback only after verified Job exit.
            _remove_owned_temp(temp,owned)
            return dict(result,engine_id=ENGINE_ID,supervision=audit,verified_png_sha256=digest,
                code_commit=grant['code_commit'],runtime_approval_sha256=approval_sha256,runner_sha256=grant['runner_sha256'],
                renderer_sha256=grant['renderer_sha256'],dependency_lock_sha256=grant['dependency_lock_sha256'],
                command_line_sandbox_audit=ASSURANCE,temp_disposition='REMOVED_AFTER_VERIFIED_JOB_EXIT',
                production_status='NOT_ASSESSED',visual_approved=False)
        return _with_job_evidence(execution,target,validate)
    return _with_run_gate(state_store,identity,frozen,target,operation)
