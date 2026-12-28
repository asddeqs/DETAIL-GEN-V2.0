"""P01 subprocess adapter; never implements the existing image engine."""
import base64
import hashlib
import json
from pathlib import Path
import subprocess

from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from .runtime_binding import BindingError, FILES, sha

class BridgeError(RuntimeError):
    def __init__(self, code, reason, evidence=None):
        self.code, self.evidence = code, evidence
        super().__init__(f"{code}: {reason}")

# Isolated interpreter owns api/functions/modules; no imports into the V2 process.
WORKER = r"""
import sys,json,base64,hashlib,traceback,contextlib,io
from pathlib import Path
request=json.load(sys.stdin)
root=Path(sys.argv[1]).resolve()
try:
    for name,digest in request['pins'].items():
        path=(root/name).resolve()
        if not path.is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise ValueError('SOURCE_CHANGED_BEFORE_IMPORT: '+name)
    sys.path.insert(0,str(root))
    import api,functions
    if any(Path(m.__file__).resolve()!=root/(m.__name__+'.py') for m in (api,functions)):
        raise ImportError('ENGINE_IMPORT_ORIGIN_MISMATCH')
    config=request['config']
    identity=lambda d: api.TemplateIdentity(**d)
    fonts={}
    for row in config['font_bindings']:
        b=dict(row['binding'])
        b['font_source_ref']=api.FontSourceRef(**b['font_source_ref'])
        b['trusted_source']=api.FontBindingSource(**b['trusted_source'])
        fonts[identity(row['identity'])]=api.FontBinding(**b)
    with contextlib.redirect_stdout(sys.stderr):
        pipeline=functions.create_png_pipeline(root_bindings=config['root_bindings'],
            registered_identities=tuple(identity(d) for d in config['registered_identities']),
            font_bindings=fonts,
            approved_text_by_identity={identity(r['identity']):r['text'] for r in config['approved_text_by_identity']},
            profile=api.RenderProfile(**request['profile']),output_root=Path(config['output_root']))
        saved=pipeline(identity(request['photo_identity']),image_bytes=base64.b64decode(request['image']),
            image_sha256=request['image_sha256'],
            text_by_identity={identity(r['identity']):r['text'] for r in request['texts']},filename=request['filename'])
    for name,module in tuple(sys.modules.items()):
        if name=='modules' or name.startswith('modules.'):
            location=getattr(module,'__file__',None)
            if location and not Path(location).resolve().is_relative_to(root):
                raise ImportError('ENGINE_MODULE_ORIGIN_MISMATCH: '+name)
    data=Path(saved.target_path).read_bytes()
    from PIL import Image
    with Image.open(io.BytesIO(data)) as im:
        if im.format!='PNG': raise ValueError('OUTPUT_NOT_PNG')
        im.verify()
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        if im.size!=(saved.width,saved.height): raise ValueError('OUTPUT_DIMENSION_MISMATCH')
    result=dict(ok=True,identity=request['identity'],target_path=str(saved.target_path),
        width=saved.width,height=saved.height,byte_count=saved.byte_count,
        disk_sha256=saved.disk_sha256,memory_sha256=saved.memory_sha256,
        png_sha256=saved.render_result.png_sha256,
        output_sha256=hashlib.sha256(data).hexdigest(),png_decode_verified=True)
except Exception as exc:
    result=dict(ok=False,error_type=type(exc).__module__+'.'+type(exc).__name__,
        message=str(exc),traceback=traceback.format_exc(),stage=getattr(exc,'stage',None),
        code=getattr(exc,'code',None),failure_evidence=repr(getattr(exc,'evidence',None)),
        cleanup_errors=repr(getattr(exc,'cleanup_errors',None)))
print(json.dumps(result,ensure_ascii=True))
"""

def process(binding, *, identity, expected_product_id, pipeline_config,
            photo_identity, image_bytes, image_sha256, texts, filename, timeout=180):
    if not isinstance(identity, TaskIdentity) or identity.module != "MAIN" or identity.slot != "MAIN-01":
        raise BridgeError("TASK_SLOT_INVALID", "MAIN MAIN-01 identity required")
    if not expected_product_id or identity.product_id != expected_product_id:
        raise BridgeError("PRODUCT_MISMATCH", "Task differs from trusted product binding")
    if type(image_bytes) is not bytes or hashlib.sha256(image_bytes).hexdigest() != image_sha256:
        raise BridgeError("IMAGE_SHA_MISMATCH", "Image bytes differ")
    if photo_identity.get("relative_path") != "templates/main/MAIN-01.svg":
        raise BridgeError("TEMPLATE_SLOT_MISMATCH", "Expected MAIN template")
    if not filename or Path(filename).name != filename or any(c in filename for c in ('/', '\\', ':')):
        raise BridgeError("OUTPUT_NAME_INVALID", filename)
    config = json.loads(json.dumps(pipeline_config, allow_nan=False))
    target = Path(config['output_root']) / filename
    if not target.parent.is_absolute() or not target.parent.is_dir():
        raise BridgeError("OUTPUT_ROOT_INVALID", str(target.parent))
    if target.exists() or target.is_symlink():
        raise BridgeError("OUTPUT_EXISTS", str(target))
    for field in ('registered_identities','font_bindings','approved_text_by_identity'):
        rows=config[field]
        keys=[json.dumps(r if field=='registered_identities' else r['identity'],sort_keys=True) for r in rows]
        if len(keys)!=len(set(keys)):
            raise BridgeError("DUPLICATE_BINDING", field)
    keys=[json.dumps(r['identity'],sort_keys=True) for r in texts]
    if len(keys)!=len(set(keys)):
        raise BridgeError("DUPLICATE_BINDING", "texts")
    verified = binding.verify()
    request=dict(identity=identity.to_dict(),config=config,photo_identity=photo_identity,
        image=base64.b64encode(image_bytes).decode('ascii'),image_sha256=image_sha256,
        texts=texts,filename=filename,pins=dict(binding.source_pins),profile=verified['profile'])
    try:
        completed=subprocess.run([binding.python,'-I','-B','-c',WORKER,binding.root],
            input=json.dumps(request,allow_nan=False),capture_output=True,text=True,
            encoding='utf-8',cwd=binding.root,timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise BridgeError('WORKER_TIMEOUT','Child killed and reaped; inspect output before retry',
                          {'stdout':repr(exc.stdout),'stderr':repr(exc.stderr)}) from exc
    except OSError as exc:
        raise BridgeError('WORKER_START_FAILED',str(exc)) from exc
    if completed.returncode:
        raise BridgeError('WORKER_EXIT',str(completed.returncode),{'stderr':completed.stderr,'stdout':completed.stdout})
    try:
        result=json.loads(completed.stdout)
    except ValueError as exc:
        raise BridgeError('WORKER_PROTOCOL_INVALID',str(exc),{'stdout':completed.stdout,'stderr':completed.stderr}) from exc
    if not result.get('ok'):
        raise BridgeError('ENGINE_FAILURE',result.get('message'),dict(result,stderr=completed.stderr))
    if result.get('identity')!=identity.to_dict():
        raise BridgeError('RETURN_IDENTITY_MISMATCH','Worker identity differs',result)
    if Path(result['target_path']).resolve()!=target.resolve():
        raise BridgeError('RETURN_PATH_MISMATCH','Worker target differs',result)
    if not target.is_file() or target.is_symlink():
        raise BridgeError('OUTPUT_MISSING','Expected regular output file',result)
    data=target.read_bytes()
    digest=hashlib.sha256(data).hexdigest()
    if any(result.get(k)!=digest for k in ('disk_sha256','memory_sha256','png_sha256','output_sha256')):
        raise BridgeError('OUTPUT_SHA_MISMATCH','Disk and engine evidence differ',result)
    import struct,zlib
    offset=8; dimensions=None; ended=False
    if not data.startswith(b'\x89PNG\r\n\x1a\n'):
        raise BridgeError('PNG_INVALID','PNG signature differs',result)
    while offset+12<=len(data):
        size=int.from_bytes(data[offset:offset+4],'big'); kind=data[offset+4:offset+8]
        chunk=data[offset+8:offset+8+size]; end=offset+12+size
        if end>len(data) or zlib.crc32(kind+chunk)!=int.from_bytes(data[end-4:end],'big'):
            raise BridgeError('PNG_INVALID','Truncated chunk or CRC mismatch',result)
        if kind==b'IHDR': dimensions=struct.unpack('>II',chunk[:8])
        offset=end
        if kind==b'IEND': ended=True; break
    profile=verified['profile']
    if (not ended or offset!=len(data) or dimensions!=(profile['width'],profile['height'])
            or dimensions!=(result.get('width'),result.get('height'))
            or len(data)!=result.get('byte_count') or result.get('png_decode_verified') is not True):
        raise BridgeError('PNG_DIMENSION_OR_INTEGRITY_MISMATCH','Output evidence differs',result)
    return dict(result,binding=verified,production_status='NOT_ASSESSED',visual_approved=False)
