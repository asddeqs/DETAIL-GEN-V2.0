"""G2-06-A-R02 internal renderer. No external SVG admission or PNG publishing.

Only the trusted host may pass a result obtained immediately from create_composer.
Structural validation here cannot authenticate a caller-constructed result.
"""

import asyncio
import base64
from dataclasses import asdict, fields, is_dataclass
import hashlib
from io import BytesIO
import json
import math
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from xml.dom import minidom, Node
from importlib.metadata import version

from PIL import Image
from playwright.async_api import async_playwright

from api import (BrowserFrameEvidence, BrowserTextEvidence, CompositionResult,
                 PlatformFontUsage, RenderedPngResult, RenderExecutionError, RenderProfile)
from modules.text_fill import FONT_FILES, LICENSE_SHA


_PROFILE = dict(
    profile_id="G2-06-A-EDGE61-C01", driver_name="playwright-python", driver_version="1.65.3",
    browser_channel="msedge", browser_executable=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    browser_version="158.0.4370.61",
    browser_sha256="a650903e4105d1524e5e71aa19a38879699a803e9393bb60be5a5238c5ed85bd",
    width=800, height=800, device_scale_factor=1, zoom=1, locale="zh-CN",
    timezone_id="Asia/Shanghai", color_scheme="light", reduced_motion="reduce",
    headless=True, sandbox=True, network_policy="DENY_EXTERNAL",
    resource_policy="EMBEDDED_APPROVED_ONLY", background_policy="PRESERVE_ALPHA",
    pixel_format="PNG", boundary_policy="G2_03_T_EXACT_CONTAINMENT",
    collision_policy="POSITIVE_AREA_OVERLAP", uncertainty_policy="FAIL_CLOSED",
    stable_epsilon_svg=0.0, stable_consecutive_frames=2, pre_post_epsilon_svg=0.0,
    launch_timeout_ms=15000, document_timeout_ms=10000, resource_timeout_ms=15000,
    stability_timeout_ms=5000, screenshot_timeout_ms=10000, postcheck_timeout_ms=5000,
    total_timeout_ms=60000, cleanup_timeout_ms=5000, retry_count=0,
)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _digest(value):
    return _sha(json.dumps(value, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False, allow_nan=False).encode("utf-8"))


def _require(ok, code):
    if not ok:
        raise ValueError(code)


def _immutable(value):
    if type(value) in (str, bytes, int, bool, type(None)):
        return
    if type(value) is float:
        _require(math.isfinite(value), "GEOMETRY_UNCERTAIN")
        return
    if type(value) is tuple:
        for item in value:
            _immutable(item)
        return
    if is_dataclass(value) and value.__dataclass_params__.frozen:
        for field in fields(value):
            _immutable(getattr(value, field.name))
        return
    raise TypeError("Render records must be deeply immutable")


def _box(box):
    _require(len(box) == 4 and all(type(v) in (int, float) and math.isfinite(v) for v in box)
             and box[2] > box[0] and box[3] > box[1], "GEOMETRY_UNCERTAIN")


def _overlap(a, b):
    _box(a)
    _box(b)
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _geometry(box, advance, allowed, protected, previous):
    _box(box)
    _box(allowed)
    _require(type(advance) in (int, float) and math.isfinite(advance) and advance > 0,
             "GEOMETRY_UNCERTAIN")
    for bounds in (allowed, (0, 0, 800, 800)):
        _require(box[0] >= bounds[0] and box[1] >= bounds[1]
                 and box[2] <= bounds[2] and box[3] <= bounds[3], "TEXT_OVERFLOW")
    _require(advance <= 752 and box[2] - box[0] <= 752, "TEXT_OVERFLOW")
    _require(not any(_overlap(box, area) for area in protected), "PROTECTED_REGION_OVERLAP")
    _require(not any(_overlap(box, area) for area in previous), "TEXT_COLLISION")


def _svg_structure(payload):
    """Deterministic semantic XML: expanded names, sorted attributes, ordered children.

    Only attribute order is normalized; namespace declarations remain attributes.
    Adjacent Text/CDATA nodes are coalesced; every character (including whitespace),
    comment and PI remains. XML-declaration/encoding is outside the root element.
    There is no browser-added attribute/node whitelist: any such change fails.
    """
    def signature(node):
        if node.nodeType == Node.ELEMENT_NODE:
            attrs = sorted((a.namespaceURI or "", a.localName, a.value)
                           for a in node.attributes.values())
            children = []
            for child in node.childNodes:
                value = signature(child)
                if value[0] == "text" and children and children[-1][0] == "text":
                    children[-1][1] += value[1]
                else:
                    children.append(value)
            return ["element", node.namespaceURI or "", node.localName,
                    [list(a) for a in attrs], children]
        if node.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE):
            return ["text", node.data]
        if node.nodeType == Node.COMMENT_NODE:
            return ["comment", node.data]
        if node.nodeType == Node.PROCESSING_INSTRUCTION_NODE:
            return ["pi", node.target, node.data]
        raise ValueError("DOM_MISMATCH: unsupported XML node")

    with minidom.parseString(payload) as document:
        return signature(document.documentElement)


_INSTALL = r"""([source, expected])=>{
 const d=new DOMParser().parseFromString(source,'image/svg+xml');
 if(d.querySelector('parsererror'))throw Error('COMPOSITION_MISMATCH');
 window.__svgSignature=function signature(n){
   if(n.nodeType===1){const attrs=[...n.attributes]
     .map(a=>[a.namespaceURI||'',a.localName,a.value]).sort((a,b)=>a[0]<b[0]?-1:a[0]>b[0]?1:a[1]<b[1]?-1:a[1]>b[1]?1:0);
     const children=[];for(const c of n.childNodes){const s=signature(c);
       if(s[0]==='text' && children.length && children.at(-1)[0]==='text')children.at(-1)[1]+=s[1];else children.push(s);}
     return ['element',n.namespaceURI||'',n.localName,attrs,children];}
   if(n.nodeType===3||n.nodeType===4)return ['text',n.data];
   if(n.nodeType===8)return ['comment',n.data];
   if(n.nodeType===7)return ['pi',n.target,n.data];
   throw Error('DOM_MISMATCH');
 };
 const root=document.importNode(d.documentElement,true);
 if(JSON.stringify(window.__svgSignature(root))!==JSON.stringify(expected))throw Error('DOM_MISMATCH');
 window.__mutations=0;window.__renderEvents=[];
 window.__observer=new MutationObserver(ms=>window.__mutations+=ms.length);
 window.__observer.observe(root,{subtree:true,attributes:true,childList:true,characterData:true});
 document.fonts.addEventListener('loadingerror',()=>window.__renderEvents.push('font-error'));
 document.body.append(root);
}"""


async def _verify_dom(page, composition, expected):
    actual = await page.evaluate("""ids=>({structure:window.__svgSignature(document.querySelector('svg')),
      texts:ids.map(id=>{const n=document.getElementById(id);return [id,n?n.textContent:null];})})""",
      [i.object_id for i in composition.text_identities])
    _require(len(actual["texts"]) == len(composition.text_sha256_by_identity), "DOM_MISMATCH")
    for (identity, digest), (object_id, text) in zip(composition.text_sha256_by_identity, actual["texts"]):
        _require(object_id == identity.object_id and type(text) is str
                 and _sha(text.encode("utf-8")) == digest, "TEXT_SHA_MISMATCH")
    _require(actual["structure"] == expected, "DOM_MISMATCH")
    return _digest(actual["structure"])


def _inputs(composition, profile):
    if type(composition) is not CompositionResult or type(profile) is not RenderProfile:
        raise TypeError("Expected CompositionResult and RenderProfile")
    _immutable(composition)
    _immutable(profile)
    values = asdict(profile)
    _require(values == _PROFILE, "PROFILE_MISMATCH")
    for key, value in values.items():
        expected = _PROFILE[key]
        _require(type(value) is type(expected) or (type(expected) is int and type(value) is float
                 and key in {"device_scale_factor", "zoom"}), "PROFILE_MISMATCH")
    _require(composition.render_verified is False and type(composition.svg_bytes) is bytes
             and _sha(composition.svg_bytes) == composition.svg_sha256, "COMPOSITION_MISMATCH")
    _require(not os.environ.get("PLAYWRIGHT_NODEJS_PATH"), "PROFILE_MISMATCH")
    _require(version("playwright") == profile.driver_version, "PROFILE_MISMATCH")
    _require(_sha(Path(profile.browser_executable).read_bytes()) == profile.browser_sha256,
             "PROFILE_MISMATCH")
    raw = composition.svg_bytes.decode("utf-8")
    _require("<!DOCTYPE" not in raw.upper(), "COMPOSITION_MISMATCH")
    root = ET.fromstring(raw)
    _require(root.tag == "{http://www.w3.org/2000/svg}svg" and root.get("width") == "800"
             and root.get("height") == "800" and root.get("viewBox") == "0 0 800 800",
             "COMPOSITION_MISMATCH")
    nodes = {}
    for n in root.iter():
        tag = n.tag.rsplit("}", 1)[-1]
        _require(tag not in {"script", "foreignObject", "set"} and not tag.startswith("animate"),
                 "COMPOSITION_MISMATCH")
        _require(not any(k.rsplit("}", 1)[-1].lower().startswith("on") for k in n.attrib), "COMPOSITION_MISMATCH")
        if n.get("id"):
            _require(n.get("id") not in nodes, "COMPOSITION_MISMATCH")
            nodes[n.get("id")] = n
    _require(not re.search(r"@import|\blocal\s*\(|animation\s*:|transition\s*:", raw, re.I),
             "COMPOSITION_MISMATCH")
    allowed_resources = set()
    for uri in re.findall(r"(?:href|src)=[\"']([^\"']+)|url\(([^)]+)\)", raw):
        resource = (uri[0] or uri[1]).strip("\"' ")
        if resource.startswith("#"):
            continue
        _require(resource.startswith(("data:image/png;base64,", "data:image/jpeg;base64,",
                                      "data:font/ttf;base64,")), "COMPOSITION_MISMATCH")
        allowed_resources.add(_sha(base64.b64decode(resource.split(",", 1)[1], validate=True)))
    bindings, measurements = dict(composition.font_bindings), {m.template_identity: m for m in composition.measurements}
    _require(set(bindings) == set(measurements) == set(composition.text_identities)
             and tuple(i for i, _ in composition.text_sha256_by_identity) == composition.text_identities,
             "COMPOSITION_MISMATCH")
    for identity, text_sha in composition.text_sha256_by_identity:
        n = nodes[identity.object_id]
        b = bindings[identity]
        _require(_sha((n.text or "").encode()) == text_sha and b.font_sha256 in allowed_resources
                 and b.weight in FONT_FILES and b.font_sha256 == FONT_FILES[b.weight][3]
                 and n.get("font-family") == "MGFont_" + b.font_sha256
                 and n.get("font-weight") == str(b.weight), "FONT_NOT_VERIFIED")
    styles = "\n".join(n.text or "" for n in root.iter() if n.tag.endswith("}style"))
    licenses = re.findall(r"/\* HarmonyOS Sans Fonts used\.\n(.*?)\n\*/", styles, re.S)
    # Existing text_fill normalizes the verified source license's line endings.
    # This is its embedded-text digest; LICENSE_SHA remains the original file digest.
    _require(bool(licenses) and all(_sha(s.encode()) ==
             "b3fb1f7c5d03e49874e07e9367f1d02d207ca13e9ee4a827f9ed354e081378b4" for s in licenses), "FONT_NOT_VERIFIED")
    photo = nodes[composition.photo_identity.object_id]
    href = next(v for k, v in photo.attrib.items() if k.rsplit("}", 1)[-1] == "href")
    _require(_sha(base64.b64decode(href.split(",", 1)[1])) == composition.image_sha256,
             "COMPOSITION_MISMATCH")
    metadata = json.loads(next(n.text for n in root if n.tag.endswith("}metadata")))
    x, y, w, h = metadata["subject_safe_box"]
    protected = ((x, y, x + w, y + h), (18, 21, 225, 114))
    return raw, allowed_resources, protected


_SAMPLE = r"""ids => {
 const root=document.querySelector('svg'), m=root.getScreenCTM();
 if(!m || m.a!==1 || m.b!==0 || m.c!==0 || m.d!==1 ||
    ![m.a,m.b,m.c,m.d,m.e,m.f].every(Number.isFinite)) throw Error('GEOMETRY_UNCERTAIN');
 const inverse=m.inverse();
 const box=n=>{const b=n.getBBox(), t=n.getScreenCTM(); if(!t) throw Error('GEOMETRY_UNCERTAIN');
   const matrix=inverse.multiply(t), ps=[[b.x,b.y],[b.x+b.width,b.y],[b.x,b.y+b.height],[b.x+b.width,b.y+b.height]]
    .map(p=>new DOMPoint(...p).matrixTransform(matrix));
   return [Math.min(...ps.map(p=>p.x)),Math.min(...ps.map(p=>p.y)),Math.max(...ps.map(p=>p.x)),Math.max(...ps.map(p=>p.y))];};
 const texts=ids.map(id=>{const n=document.getElementById(id),s=getComputedStyle(n), b=box(n),r=n.getBoundingClientRect();
   if(r.left!==b[0]+m.e || r.top!==b[1]+m.f || r.right!==b[2]+m.e || r.bottom!==b[3]+m.f)
     throw Error('GEOMETRY_UNCERTAIN');
   return {id,text:n.textContent,bbox:b,advance:n.getComputedTextLength(),family:s.fontFamily,
    weight:s.fontWeight,synthesis:s.fontSynthesis,visible:s.display!=='none'&&s.visibility==='visible'&&+s.opacity>0};});
 const photo=document.querySelector('[data-role="photography"]'), uri=photo.href.baseVal;
 const img=window.__decodedImages.get(uri);if(!img)throw Error('COMPOSITION_MISMATCH');
 return {dom:window.__svgSignature(root),texts,photoBox:box(photo),size:[img.naturalWidth,img.naturalHeight],uri,
  matrix:[m.a,m.b,m.c,m.d,m.e,m.f],fonts:[...document.fonts].map(f=>[f.family,f.weight,f.status]),
  fontStatus:document.fonts.status,events:window.__renderEvents.slice(),viewport:[innerWidth,innerHeight,devicePixelRatio]};
}"""


async def _take_samples(page, identities):
    return await page.evaluate("""async ids=>{const sample=(""" + _SAMPLE + """);
      await new Promise(r=>requestAnimationFrame(r));const first=sample(ids);
      await new Promise(r=>requestAnimationFrame(r));return [first,sample(ids)];}""", identities)


async def _frame(page, cdp, composition, protected, sample=None, expected=None):
    if sample is None:
        await page.evaluate("()=>new Promise(r=>requestAnimationFrame(r))")
        sample = await page.evaluate(_SAMPLE, [i.object_id for i in composition.text_identities])
    _require(sample["viewport"] == [800, 800, 1], "GEOMETRY_UNCERTAIN")
    _require(sample["fontStatus"] == "loaded" and not sample["events"], "FONT_NOT_VERIFIED")
    bindings, measurements = dict(composition.font_bindings), {m.template_identity: m for m in composition.measurements}
    doc = (await cdp.send("DOM.getDocument"))["root"]["nodeId"]
    evidence, boxes = [], []
    _require(len(sample["texts"]) == len(composition.text_identities), "DOM_MISMATCH")
    for identity, row in zip(composition.text_identities, sample["texts"]):
        _require(row["id"] == identity.object_id and _sha(row["text"].encode("utf-8"))
                 == dict(composition.text_sha256_by_identity)[identity], "TEXT_SHA_MISMATCH")
        binding = bindings[identity]
        node = (await cdp.send("DOM.querySelector", {"nodeId": doc, "selector": '[id="' + identity.object_id + '"]'}))["nodeId"]
        fonts = (await cdp.send("CSS.getPlatformFontsForNode", {"nodeId": node}))["fonts"]
        used = tuple(PlatformFontUsage(f["familyName"], f["postScriptName"], f["isCustomFont"], f["glyphCount"]) for f in fonts if f["glyphCount"] > 0)
        _require(bool(used) and all(f.is_custom_font and f.family_name == binding.family
                 and f.postscript_name == binding.font_object_id for f in used)
                 and row["family"].strip('"') == "MGFont_" + binding.font_sha256
                 and row["weight"] == str(binding.weight) and row["synthesis"] == "none"
                 and row["visible"], "FONT_NOT_VERIFIED")
        bbox = tuple(row["bbox"])
        allowed = measurements[identity].allowed_box
        _geometry(bbox, row["advance"], allowed, protected, boxes)
        boxes.append(bbox)
        evidence.append(BrowserTextEvidence(identity, _sha(row["text"].encode()), binding.font_sha256,
                        row["family"], binding.weight, bbox, row["advance"], allowed, used))
    photo_sha = _sha(base64.b64decode(sample["uri"].split(",", 1)[1], validate=True))
    _require(photo_sha == composition.image_sha256, "COMPOSITION_MISMATCH")
    _box(sample["photoBox"])
    _require(sample["dom"] == (expected if expected is not None else _svg_structure(composition.svg_bytes)), "DOM_MISMATCH")
    frame = BrowserFrameEvidence(_digest(sample["dom"]), tuple(evidence), photo_sha,
             tuple(sample["photoBox"]), tuple(sample["size"]), tuple(sample["matrix"]),
             _digest([sample["fonts"], sample["fontStatus"], sample["events"]]),
             _digest([photo_sha, sample["size"], sample["photoBox"]]))
    _immutable(frame)
    return frame


# C02_OBSERVER_CLIENT_BEGIN
import ctypes as C
from ctypes import wintypes as W
import threading

MAX_FRAME=8*1024*1024
class Edge61Error(RuntimeError):
    def __init__(self,code,reason):
        self.code=code
        super().__init__(code+': '+str(reason))

def require(ok,code,reason):
    if not ok:raise Edge61Error(code,reason)

def _observer_pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('Duplicate JSON key')
        result[key]=value
    return result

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
            value=json.loads(raw.lstrip(b'\xef\xbb\xbf'),object_pairs_hook=_observer_pairs,parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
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


class ProcessObserver:
    """Restricted parent pipe client. No global query and no fallback backend."""
    __slots__ = ('_pipe','_binding','_sequence','_deadline','_failed','evidence')

    def __init__(self,transport,expected_binding):
        require(type(transport) is dict and set(transport)=={'schema','read_handle','write_handle','binding','outer_deadline'} and
                transport['schema']=='main-job-observer-transport/1','OBSERVER_BINDING_INVALID','Transport required')
        b=transport['binding']
        require(type(b) is dict and set(b)=={'identity','attempt','request_sha256','manifest_sha256','job_id','worker_pid','worker_create_time','nonce','epoch'},
                'OBSERVER_BINDING_INVALID','Exact transport binding required')
        require(type(expected_binding) is dict and set(expected_binding)=={'identity','attempt','request_sha256','manifest_sha256'} and
                all(b.get(k)==v for k,v in expected_binding.items()),'OBSERVER_BINDING_INVALID','Business binding mismatch')
        require(b['worker_pid']==os.getpid() and type(b['worker_create_time']) is int and b['worker_create_time']>0,
                'OBSERVER_BINDING_INVALID','Worker process mismatch')
        for name in ('nonce','epoch'):
            require(type(b[name]) is str and len(b[name])==32 and all(x in '0123456789abcdef' for x in b[name]),
                    'OBSERVER_BINDING_INVALID','Invalid channel capability')
        for name in ('read_handle','write_handle'):
            require(type(transport[name]) is int and transport[name]>0,'OBSERVER_BINDING_INVALID','Inherited pipe required')
        deadline=transport['outer_deadline']
        require(type(deadline) in (int,float) and math.isfinite(deadline) and time.monotonic()<deadline<=time.monotonic()+90,
                'OBSERVER_BINDING_INVALID','Expired or unbounded outer deadline')
        k=C.WinDLL('kernel32',use_last_error=True)
        k.GetCurrentProcess.restype=W.HANDLE
        k.GetProcessTimes.argtypes=[W.HANDLE,C.POINTER(W.FILETIME),C.POINTER(W.FILETIME),C.POINTER(W.FILETIME),C.POINTER(W.FILETIME)]
        k.GetProcessTimes.restype=W.BOOL
        a,c,d,e=W.FILETIME(),W.FILETIME(),W.FILETIME(),W.FILETIME()
        require(k.GetProcessTimes(k.GetCurrentProcess(),C.byref(a),C.byref(c),C.byref(d),C.byref(e)) and
                (a.dwHighDateTime<<32|a.dwLowDateTime)==b['worker_create_time'],'OBSERVER_BINDING_INVALID','Worker creation identity mismatch')
        self._binding=json.loads(canonical(b));self._deadline=deadline;self._sequence=0;self._failed=False;self.evidence=[]
        self._pipe=Pipe(transport['read_handle'],transport['write_handle'])

    def snapshot(self,*,timeout=2,phase='launch'):
        require(not self._failed,'OBSERVER_UNAVAILABLE','Previous observation failed; no retry')
        require(phase in ('launch','cleanup'),'OBSERVER_PROTOCOL_INVALID','Unknown phase')
        limit=1.5 if phase=='cleanup' else 2
        require(type(timeout) in (int,float) and math.isfinite(timeout) and 0<timeout<=limit,
                'OBSERVER_DEADLINE','Query exceeds fixed budget')
        start=time.monotonic();deadline=min(start+timeout,self._deadline);self._sequence+=1
        sample={'phase':phase,'sequence':self._sequence,'timeout':timeout}
        try:
            self._pipe.write({'op':'SNAPSHOT','phase':phase,'deadline':deadline,'sequence':self._sequence,'binding':self._binding},deadline)
            reply=self._pipe.read(deadline)
            require(reply.get('binding')==self._binding and reply.get('sequence')==self._sequence,
                    'OBSERVER_BINDING_INVALID','Stale or unbound observation reply')
            require(reply.get('ok') is True,reply.get('code','OBSERVER_FAILED'),reply.get('message','Observation failed'))
            rows=reply.get('rows')
            require(type(rows) is list and 0<len(rows)<=128,'OBSERVER_EMPTY_UNVERIFIED','Empty/invalid Job snapshot')
            seen=set()
            for row in rows:
                require(type(row) is dict and type(row.get('pid')) is int and row['pid']>0 and row['pid'] not in seen and
                        type(row.get('created')) is int and row['created']>0 and type(row.get('parent')) is int and
                        row.get('in_job') is True and row.get('alive') is True and type(row.get('command')) is str and bool(row['command']) and
                        type(row.get('image_path')) is str and Path(row['image_path']).is_absolute(),
                        'OBSERVER_METADATA_MISSING','Incomplete native-bound command line')
                seen.add(row['pid'])
            require(time.monotonic()<deadline,'OBSERVER_DEADLINE','Reply validation deadline')
            sample.update(ok=True,member_count=len(rows),command_sha256s=[hashlib.sha256(row['command'].encode('utf-8')).hexdigest() for row in rows])
            require(time.monotonic()<deadline,'OBSERVER_DEADLINE','Reply evidence deadline')
            return rows
        except BaseException:
            self._failed=True;sample['ok']=False;raise
        finally:
            sample['rpc_client_seconds']=time.monotonic()-start;self.evidence.append(sample)

    def close(self):
        errors=self._pipe.close(min(time.monotonic()+1,self._deadline))
        self._failed=True
        return errors


def _processes(process_observer,timeout=2,phase='launch'):
    require(type(process_observer) is ProcessObserver,'OBSERVER_BINDING_INVALID','Trusted process observer required')
    # Empty Edge/node subset is legitimate before launch ONLY after a successful,
    # nonempty native Job snapshot. A query failure can never become an empty list.
    return [row for row in process_observer.snapshot(timeout=timeout,phase=phase)
            if Path(row['image_path']).name.lower() in ('msedge.exe','node.exe')]

# C02_OBSERVER_CLIENT_END

def _sandbox(rows):
    main = [p for p in rows if "--type=" not in (p["command"] or "")]
    renderer = [p for p in rows if "--type=renderer" in (p["command"] or "")]
    _require(bool(main) and bool(renderer), "PROFILE_MISMATCH")
    denied = {"--no-sandbox", "--disable-sandbox", "--disable-setuid-sandbox",
              "--disable-gpu-sandbox", "--disable-seccomp-filter-sandbox",
              "--disable-namespace-sandbox", "--single-process", "--in-process-gpu",
              "--disable-web-security", "--allow-file-access-from-files",
              "--disable-site-isolation-trials"}
    for p in rows:
        switches = re.findall(r'--[^\s"]+', (p["command"] or "").lower())
        _require(not any(s.split("=")[0] in denied for s in switches), "PROFILE_MISMATCH")
        _require(not any(s.startswith("--disable-") and any(w in s for w in
                 ("sandbox", "appcontainer", "winsbox", "win32k", "isolateorigins", "site-per-process"))
                 for s in switches), "PROFILE_MISMATCH")


async def _cleanup(context, runtime, profile_path, owned, process_observer):
    """Five-second split budget, no outer cancellation that skips later steps.

    Context/driver each get 1s. Query and deletion each get 1.5s in separate OS
    processes. subprocess.run kills/waits for its direct child on timeout; it is
    not an asyncio wrapper around a blocking filesystem call. OS process creation
    and termination themselves are not preemptible Python operations; a timeout
    means completion is unknown, never that deletion or process closure succeeded.
    """
    errors, steps = [], []
    for label, action in (("context", context.close if context else None),
                          ("driver", runtime.stop if runtime else None)):
        if action:
            try:
                await asyncio.wait_for(action(), timeout=1)
                steps.append((label, "completed"))
            except Exception as exc:
                errors.append(f"{label}: {exc!r}")
                steps.append((label, repr(exc)))
        else:
            steps.append((label, "not_created"))
    remaining = None
    profile_removed = False
    try:
        remaining = [p for p in _processes(process_observer,timeout=1.5,phase="cleanup") if str(profile_path) in (p["command"] or "")
                     or (p["pid"], p["created"]) in owned]
        steps.append(("process_query", "completed"))
        if remaining:
            errors.append("Owned processes remain: " + repr(remaining))
            steps.append(("profile_delete", "skipped_live_processes"))
        else:
            # Validation and recursive deletion both occur inside the bounded child.
            script = ("import pathlib,sys,tempfile,shutil; p=pathlib.Path(sys.argv[1]).resolve(); "
                      "assert p.parent==pathlib.Path(tempfile.gettempdir()).resolve() "
                      "and p.name.startswith('main-gen-render-'); shutil.rmtree(p); "
                      "assert not p.exists(); print('PROFILE_REMOVED')")
            result = subprocess.run([sys.executable, "-I", "-B", "-c", script, str(profile_path)],
                         capture_output=True, timeout=1.5, creationflags=subprocess.CREATE_NO_WINDOW)
            _require(result.returncode == 0 and result.stdout.strip() == b"PROFILE_REMOVED",
                     "PROFILE_DELETE_FAILED: " + result.stderr.decode("utf-8", "replace"))
            steps.append(("profile_delete", "completed"))
            profile_removed = True
    except Exception as exc:
        errors.append(f"profile/process cleanup: {exc!r}")
        steps.append(("process_query" if remaining is None else "profile_delete", repr(exc)))
    if not profile_removed:
        errors.append("Unverified profile path: " + str(profile_path))
    if remaining is None:
        errors.append("Process state unknown; known identities: " + repr(sorted(owned)))
        steps.append(("profile_delete", "skipped_process_state_unknown"))
    print("CLEANUP_EVIDENCE=" + json.dumps({"steps": steps, "errors": errors,
          "remaining_processes": remaining, "known_owned": sorted(owned),
          "profile": str(profile_path), "profile_removed": profile_removed}, ensure_ascii=True), flush=True)
    return tuple(errors)


async def _load_resources(page):
    await page.evaluate("""async()=>{
      for(const n of document.querySelectorAll('text')){const s=getComputedStyle(n);
        const faces=await document.fonts.load(`${s.fontWeight} ${s.fontSize} ${s.fontFamily}`,n.textContent);
        if(!faces.length || faces.some(f=>f.status!=='loaded'))throw Error('FONT_NOT_VERIFIED');}
      await document.fonts.ready;
      window.__decodedImages=new Map();
      for(const n of document.querySelectorAll('svg image')){const i=new Image();i.src=n.href.baseVal;await i.decode();window.__decodedImages.set(n.href.baseVal,i);}
      if(window.__renderEvents.length)throw Error('FONT_NOT_VERIFIED');
    }""")


async def _render(composition, profile, raw, resources, protected, process_observer):
    context = runtime = None
    profile_path = Path(tempfile.mkdtemp(prefix="main-gen-render-"))
    owned = set()
    deadline = time.monotonic() + profile.total_timeout_ms / 1000
    stage = "launch"
    primary = None
    result = None
    expected_dom = _svg_structure(composition.svg_bytes)
    budget_stage = None
    stage_deadline = deadline

    async def budget(awaitable, limit):
        nonlocal budget_stage, stage_deadline
        if budget_stage != stage:
            budget_stage = stage
            stage_deadline = min(deadline, time.monotonic() + limit / 1000)
        remaining = min(stage_deadline, deadline) - time.monotonic()
        return await asyncio.wait_for(awaitable, timeout=max(0, remaining))

    try:
        runtime = await budget(async_playwright().start(), profile.launch_timeout_ms)
        owned.update((p["pid"], p["created"]) for p in _processes(process_observer,timeout=min(2,max(0,min(deadline,stage_deadline)-time.monotonic())))
                     if p["parent"] == os.getpid() and "playwright" in (p["command"] or "").lower())
        context = await budget(runtime.chromium.launch_persistent_context(
            str(profile_path), executable_path=profile.browser_executable, chromium_sandbox=True,
            headless=True, viewport={"width": 800, "height": 800}, device_scale_factor=1,
            locale=profile.locale, timezone_id=profile.timezone_id, color_scheme=profile.color_scheme,
            reduced_motion=profile.reduced_motion, offline=True, service_workers="block",
            accept_downloads=False, timeout=profile.launch_timeout_ms), profile.launch_timeout_ms)
        rows = _processes(process_observer,timeout=min(2,max(0,min(deadline,stage_deadline)-time.monotonic())))
        ids = {p["pid"] for p in rows if str(profile_path) in (p["command"] or "")}
        for _ in rows:
            ids.update(p["pid"] for p in rows if p["parent"] in ids)
        owned.update((p["pid"], p["created"]) for p in rows if p["pid"] in ids)
        _sandbox([p for p in rows if p["pid"] in ids])
        browser_cdp = await budget(context.browser.new_browser_cdp_session(), profile.launch_timeout_ms)
        browser_info = await budget(browser_cdp.send("Browser.getVersion"), profile.launch_timeout_ms)
        _require(context.browser.version == profile.browser_version, "PROFILE_MISMATCH")

        async def guard(route):
            uri = route.request.url
            allowed = False
            if uri.startswith(("data:font/ttf;base64,", "data:image/png;base64,", "data:image/jpeg;base64,")):
                allowed = _sha(base64.b64decode(uri.split(",", 1)[1], validate=True)) in resources
            await (route.continue_() if allowed else route.abort("blockedbyclient"))

        await budget(context.route("**/*", guard), profile.launch_timeout_ms)
        page = context.pages[0]
        stage = "document"
        csp = "default-src 'none'; font-src data:; img-src data:; style-src 'unsafe-inline'; connect-src 'none'; script-src 'none'; frame-src 'none'; worker-src 'none'; object-src 'none'; media-src 'none'; base-uri 'none'; form-action 'none'"
        svg = re.sub(r"^\s*<\?xml[^>]*\?>", "", raw)
        await budget(page.set_content('<!doctype html><meta http-equiv="Content-Security-Policy" content="'
                     + csp + '"><style>html,body{margin:0;padding:0}</style>',
                     wait_until="load", timeout=profile.document_timeout_ms), profile.document_timeout_ms)
        # XMLParser keeps namespace-prefixed ElementTree output as real SVG.
        # HTML string insertion would misinterpret ns0:svg as an HTML element.
        await budget(page.evaluate(_INSTALL, [svg, expected_dom]), profile.document_timeout_ms)
        await budget(_verify_dom(page, composition, expected_dom), profile.document_timeout_ms)
        stage = "resources"
        await budget(_load_resources(page), profile.resource_timeout_ms)
        await budget(_verify_dom(page, composition, expected_dom), profile.resource_timeout_ms)
        cdp = await budget(context.new_cdp_session(page), profile.resource_timeout_ms)
        await budget(cdp.send("DOM.enable"), profile.resource_timeout_ms)
        await budget(cdp.send("CSS.enable"), profile.resource_timeout_ms)
        stage = "stability"
        async def pair():
            samples = await _take_samples(page, [i.object_id for i in composition.text_identities])
            return (await _frame(page, cdp, composition, protected, samples[0], expected_dom),
                    await _frame(page, cdp, composition, protected, samples[1], expected_dom))
        frames = await budget(pair(), profile.stability_timeout_ms)
        _require(frames[0] == frames[1], "LAYOUT_UNSTABLE")
        stage = "screenshot"
        await budget(_verify_dom(page, composition, expected_dom), profile.screenshot_timeout_ms)
        _require(await budget(page.evaluate("window.__mutations"), profile.screenshot_timeout_ms) == 0,
                 "STATE_CHANGED_DURING_CAPTURE")
        png = await budget(page.screenshot(type="png", scale="css", omit_background=True,
                           animations="allow", clip={"x": 0, "y": 0, "width": 800, "height": 800},
                           timeout=profile.screenshot_timeout_ms), profile.screenshot_timeout_ms)
        stage = "postcheck"
        post = await budget(_frame(page, cdp, composition, protected, expected=expected_dom), profile.postcheck_timeout_ms)
        await budget(_verify_dom(page, composition, expected_dom), profile.postcheck_timeout_ms)
        _require(post == frames[1] and await budget(page.evaluate("window.__mutations"), profile.postcheck_timeout_ms) == 0,
                 "STATE_CHANGED_DURING_CAPTURE")
        _require(png.startswith(b"\x89PNG\r\n\x1a\n") and png.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"), "PNG_INVALID")
        with Image.open(BytesIO(png)) as image:
            image.load()
            _require(image.format == "PNG" and image.size == (800, 800) and "A" in image.getbands(), "PNG_INVALID")
        result = (png, frames, post, browser_info)
    except TimeoutError as exc:
        primary = RenderExecutionError(stage, "EXECUTION_TIMEOUT", ())
        primary.__cause__ = exc
    except (TypeError, ValueError, OSError) as exc:
        primary = exc
    except Exception as exc:
        code = next((c for c in ("GEOMETRY_UNCERTAIN", "FONT_NOT_VERIFIED", "COMPOSITION_MISMATCH", "DOM_MISMATCH")
                     if "Error: " + c in str(exc)), None)
        primary = (ValueError(code) if code else RenderExecutionError(stage,
                   "EXECUTION_TIMEOUT" if isinstance(exc, TimeoutError) else "BROWSER_ERROR", ()))
        primary.__cause__ = exc
    finally:
        try:
            cleanup_errors = await _cleanup(context, runtime, profile_path, owned, process_observer)
        except Exception as exc:
            cleanup_errors = (repr(exc),)
        if primary is not None:
            if isinstance(primary, RenderExecutionError):
                primary.cleanup_errors = cleanup_errors
            elif cleanup_errors:
                primary.add_note("cleanup_errors=" + repr(cleanup_errors))
        elif cleanup_errors:
            primary = RenderExecutionError("cleanup", "CLEANUP_FAILED", cleanup_errors)
    if primary is not None:
        raise primary
    png, frames, post, info = result
    return RenderedPngResult(composition, profile, _digest(asdict(profile)), png, _sha(png), 800, 800,
             profile.browser_version, profile.browser_sha256, version("playwright"), info["protocolVersion"],
             platform.platform(), tuple(sorted({b.font_sha256 for _, b in composition.font_bindings})),
             LICENSE_SHA, frames, post)


def render_composition(composition: CompositionResult, *, profile: RenderProfile, process_observer: ProcessObserver) -> RenderedPngResult:
    """Internal trusted-result boundary, not an external SVG/result admission API."""
    require(type(process_observer) is ProcessObserver,"OBSERVER_BINDING_INVALID","Parent-bound observer required")
    raw, resources, protected = _inputs(composition, profile)
    return asyncio.run(_render(composition, profile, raw, resources, protected, process_observer))
