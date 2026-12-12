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
import zlib
from xml.dom import minidom, Node
from importlib.metadata import version

from PIL import Image, ImageFile
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError

from api import (BrowserFrameEvidence, BrowserTextEvidence, CompositionResult,
                 PlatformFontUsage, RenderedPngResult, RenderExecutionError, RenderProfile)
from modules.text_fill import FONT_FILES, LICENSE_SHA


_PROFILE = dict(
    profile_id="MAIN-C03-EDGE61", driver_name="playwright-python", driver_version="1.65.3",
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


# R03 diagnostics are local, bounded and content-free; never drive the page.
_INSTALL_PREFIX = "C03_INSTALL_MARKER="
_INSTALL_STEPS = frozenset(("start", "parse.begin", "parse.end", "import.begin", "import.end",
    "signature_compare.begin", "resource_sha.begin", "resource_sha.end", "signature_compare.end",
    "dom_init.begin", "dom_init.end",
    "append.begin", "append.end", "complete"))


def _diagnostic_error_code(text):
    # Only fixed categories leave the process; never arbitrary exception text.
    for code in ("COMPOSITION_MISMATCH", "DOM_MISMATCH", "FONT_NOT_VERIFIED", "EXECUTION_TIMEOUT"):
        if code in text:
            return code
    if "Content Security Policy" in text:
        return "CSP_REPORTED"
    if "Execution context was destroyed" in text:
        return "CONTEXT_DESTROYED_REPORTED"
    if "Target page, context or browser has been closed" in text:
        return "TARGET_CLOSED_REPORTED"
    return "UNCLASSIFIED"


def _diagnostic_json_summary(value):
    """Semantic compact UTF-8 JSON, NOT Playwright's wire serialization."""
    h = hashlib.sha256()
    size = 0
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True,
                               separators=(",", ":"), allow_nan=False)

    def chunks():
        if not (isinstance(value, list) and len(value) == 2 and isinstance(value[0], memoryview)):
            for piece in encoder.iterencode(value):
                yield piece.encode("utf-8")
            return

        # The view is the exact UTF-8 source hashed for INSTALL. Stream the
        # JSON string, escaping only control bytes, quote and backslash. The
        # Base64 alphabet cannot contain any of those bytes.
        source, expected = value
        yield b'["'
        start = 0
        for match in re.finditer(rb'data:(?:font/ttf|image/png|image/jpeg);base64,[A-Za-z0-9+/=]+|([\x00-\x1f"\\])', source):
            if match.lastindex is None:
                continue
            yield source[start:match.start()]
            yield encoder.encode(match[1].decode("ascii"))[1:-1].encode("ascii")
            start = match.end()
        yield source[start:]
        yield b'",'
        yield encoder.encode(expected).encode("utf-8")
        yield b']'

    for data in chunks():
        size += len(data)
        h.update(data)
    return {"semantic_json_utf8_bytes": size, "semantic_json_sha256": h.hexdigest(),
            "format": "SEMANTIC_JSON_NOT_WIRE_PAYLOAD"}


class _DocumentTrace:
    """Per-call diagnostic recorder only. No tasks, service, IPC or page calls."""
    def __init__(self, sink=None):
        self._sink = sink or self._print
        self.started = time.monotonic()
        self.emitted = 0
        self.dropped = 0
        self.sink_errors = 0
        self.last_ready_state = None
        self.first_js_at = None
        self.last_js_at = None
        self.last_step = None
        self.listeners = []

    @staticmethod
    def _print(row):
        print("C03_DOCUMENT_DIAG=" + json.dumps(row, ensure_ascii=True,
              allow_nan=False, separators=(",", ":")), file=sys.stderr, flush=True)

    def event(self, name, **fields):
        if self.emitted >= 128 and name not in ("diagnostics.end", "png.check", "png.retention"):
            self.dropped += 1
            return
        row = {"event": name, "elapsed_ms": (time.monotonic() - self.started) * 1000,
               "sequence": self.emitted, **fields}
        self.emitted += 1
        try:
            self._sink(row)
        except Exception:
            self.sink_errors += 1

    @staticmethod
    def error_summary(exc):
        chain, seen = [], set()
        while exc is not None and id(exc) not in seen and len(chain) < 8:
            seen.add(id(exc))
            message = str(exc).encode("utf-8", errors="replace")
            name = type(exc).__name__
            chain.append({"type": name if re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,63}", name) else "OTHER_EXCEPTION",
                          "message_utf8_bytes": len(message), "message_sha256": _sha(message),
                          "known_error": _diagnostic_error_code(message.decode("utf-8")),
                          "cancelled": isinstance(exc, asyncio.CancelledError),
                          "type_module": type(exc).__module__,
                          "timeout_source": ("PLAYWRIGHT" if isinstance(exc, PlaywrightTimeoutError)
                                             else "PYTHON_BUILTIN" if isinstance(exc, TimeoutError) else None),
                          "timeout": isinstance(exc, (TimeoutError, PlaywrightTimeoutError))})
            exc = exc.__cause__ or exc.__context__
        return chain

    def failure(self, label, exc):
        # Failure of diagnostics must never replace the original exception.
        try:
            self.event("exception", label=label, chain=self.error_summary(exc))
        except Exception:
            self.sink_errors += 1

    async def observe(self, awaitable, label, *, deadline):
        started = time.monotonic()
        self.event("await.begin", label=label)
        status = "FAILED"
        try:
            value = await asyncio.wait_for(awaitable, timeout=max(0, deadline - time.monotonic()))
            status = "RETURNED"
            return value
        except BaseException as exc:
            status = "CANCELLED" if isinstance(exc, asyncio.CancelledError) else "FAILED"
            self.failure(label, exc)
            raise
        finally:
            self.event("await.end", label=label, status=status,
                       duration_ms=(time.monotonic() - started) * 1000)

    def parameters(self, svg, expected, source_size, source_sha):
        started = time.monotonic()
        try:
            summary = _diagnostic_json_summary([svg, expected])
            self.event("parameters", **summary, source_utf8_bytes=source_size,
                       source_sha256=source_sha,
                       python_summary_ms=(time.monotonic() - started) * 1000,
                       protocol_transfer_ms=None, execution_context_wait_ms=None,
                       missing_timing_reason="PUBLIC_EVALUATE_DOES_NOT_SEPARATE_TRANSPORT_AND_CONTEXT")
        except Exception as exc:
            self.failure("parameter_summary_only", exc)

    def console(self, message):
        try:
            text = message.text
            data = text.encode("utf-8", errors="replace")
            # Arbitrary console text is always hashed, never printed verbatim.
            kind = message.type
            self.event("console", kind=kind if kind in ("debug", "log", "info", "warning", "error") else "other",
                       text_utf8_bytes=len(data), text_sha256=_sha(data), known_error=_diagnostic_error_code(text))
            if not text.startswith(_INSTALL_PREFIX) or len(text) > 512:
                return
            row = json.loads(text[len(_INSTALL_PREFIX):])
            if type(row) is not dict or set(row) != {"step", "at_ms", "ready_state", "body_present"}:
                return
            if (row["step"] not in _INSTALL_STEPS or row["ready_state"] not in ("loading", "interactive", "complete")
                    or type(row["body_present"]) is not bool or type(row["at_ms"]) not in (int, float)
                    or not math.isfinite(row["at_ms"]) or row["at_ms"] < 0):
                return
            if self.last_js_at is not None and row["at_ms"] < self.last_js_at:
                return
            delta = None if self.last_js_at is None else row["at_ms"] - self.last_js_at
            if self.first_js_at is None:
                self.first_js_at = row["at_ms"]
            self.last_js_at = row["at_ms"]
            self.last_ready_state = row["ready_state"]
            self.last_step = row["step"]
            self.event("install.marker", **row, browser_delta_ms=delta,
                       browser_since_first_marker_ms=row["at_ms"] - self.first_js_at)
        except Exception:
            self.sink_errors += 1

    def attach(self, page):
        handlers = (("console", self.console),
                    ("pageerror", lambda exc: self.failure("pageerror", exc)),
                    ("framenavigated", lambda frame: self.event("frame.navigation")),
                    ("close", lambda: self.event("page.close")),
                    ("crash", lambda: self.event("page.crash")))
        for name, handler in handlers:
            try:
                page.on(name, handler)
                self.listeners.append((page, name, handler))
            except Exception as exc:
                self.failure("event_listener_registration", exc)

    def finish(self):
        # Only remove listeners; never evaluate a timed-out/closed page.
        for page, name, handler in self.listeners:
            try:
                page.remove_listener(name, handler)
            except Exception:
                self.sink_errors += 1
        self.listeners.clear()
        self.event("diagnostics.end", last_install_step=self.last_step,
                   last_ready_state=self.last_ready_state, dropped_events=self.dropped,
                   sink_errors=self.sink_errors,
                   timing_scope="HOST_EVALUATE_AGGREGATE_AND_JS_MARKERS_NOT_TRANSPORT_CONTEXT_SPLIT")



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


def _compact_expected_dom(expected, composition, verified):
    """Keep the full Python signature intact for all post-install checks.

    Resource references occupy the original string positions. Keep MIME,
    separators, CSS, XML names and all non-resource characters verbatim.
    """
    fonts = list(dict.fromkeys(b.font_sha256 for _, b in composition.font_bindings))
    seen_fonts = []
    photos = []
    data_uri = re.compile(r"data:(font/ttf|image/png|image/jpeg);base64,([A-Za-z0-9+/]+={0,2})")

    def compact(value, photo=False):
        if isinstance(value, list):
            if len(value) == 5 and value[:1] == ["element"] and value[2] == "image":
                photo = any(a[1] == "id" and a[2] == composition.photo_identity.object_id
                            for a in value[3])
                attrs = [[ns, key, compact(text, photo and key == "href")]
                         for ns, key, text in value[3]]
                return [*value[:3], attrs, compact(value[4])]
            return [compact(item) for item in value]
        if "data:" not in value:
            return value
        parts, start = [], 0
        for match in data_uri.finditer(value):
            entry = verified.get(match[0])
            _require(entry is not None, "DOM_MISMATCH")
            raw, digest = entry
            if match[1] == "font/ttf":
                seen_fonts.append(digest)
            elif photo:
                photos.append(digest)
            # Static template images are bound by the trusted composition.
            parts.extend((value[start:match.start(2)], ["sha256", len(raw), digest]))
            start = match.end()
        return [*parts, value[start:]] if parts else value

    result = compact(expected)
    _require(seen_fonts == fonts, "FONT_NOT_VERIFIED")
    _require(photos == [composition.image_sha256], "COMPOSITION_MISMATCH")
    return result


async def _send_svg(page, svg):
    # Each large driver frame repeatedly copies its growing prefix. Keep one
    # array handle in this page's main world, never a global or a string handle.
    chars = 2 * 1024 * 1024
    parts = await page.evaluate_handle("s => [s]", svg[:chars])
    for count, offset in enumerate(range(chars, len(svg), chars), 2):
        size = await parts.evaluate("(parts, s) => parts.push(s)", svg[offset:offset + chars])
        _require(type(size) is int and size == count, "COMPOSITION_MISMATCH")
    return parts


_INSTALL = r"""([parts, expected, sourceSHA])=>{
 const mark=step=>{try{console.debug('C03_INSTALL_MARKER='+JSON.stringify({step,
   at_ms:performance.now(),ready_state:document.readyState,body_present:!!document.body}));}catch{}};
 mark('start');
 const source=parts.join('');
 if(resourceSHA(new TextEncoder().encode(source))!==sourceSHA)throw Error('COMPOSITION_MISMATCH');
 mark('parse.begin');
 const d=new DOMParser().parseFromString(source,'image/svg+xml');
 if(d.querySelector('parsererror'))throw Error('COMPOSITION_MISMATCH');
 mark('parse.end');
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
 mark('import.begin');
 const root=document.importNode(d.documentElement,true);
 mark('import.end');
 mark('signature_compare.begin');
 // Keep INSTALL synchronous on the initial document, where SubtleCrypto
 // is not guaranteed. SHA-256 (FIPS 180-4), over decoded resource bytes.
 function resourceSHA(bytes){
   const k=[
     0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
     0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
     0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
     0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
     0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
     0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
     0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
     0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2];
   const state=new Uint32Array([0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,
                               0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19]);
   const padded=new Uint8Array(Math.ceil((bytes.length+9)/64)*64);
   padded.set(bytes);
   padded[bytes.length]=128;
   const view=new DataView(padded.buffer);
   view.setBigUint64(padded.length-8,BigInt(bytes.length)*8n);
   const w=new Uint32Array(64);
   const rot=(x,n)=>(x>>>n)|(x<<(32-n));
   for(let offset=0;offset<padded.length;offset+=64){
     for(let i=0;i<16;i++)w[i]=view.getUint32(offset+4*i);
     for(let i=16;i<64;i++){
       const x=w[i-15],y=w[i-2];
       w[i]=w[i-16]+(rot(x,7)^rot(x,18)^(x>>>3))+w[i-7]+(rot(y,17)^rot(y,19)^(y>>>10));
     }
     let [a,b,c,d,e,f,g,h]=state;
     for(let i=0;i<64;i++){
       const t1=h+(rot(e,6)^rot(e,11)^rot(e,25))+((e&f)^(~e&g))+k[i]+w[i];
       const t2=(rot(a,2)^rot(a,13)^rot(a,22))+((a&b)^(a&c)^(b&c));
       h=g;g=f;f=e;e=(d+t1)>>>0;d=c;c=b;b=a;a=(t1+t2)>>>0;
     }
     const block=[a,b,c,d,e,f,g,h];
     for(let i=0;i<8;i++)state[i]+=block[i];
   }
   return Array.from(state,x=>x.toString(16).padStart(8,'0')).join('');
 }
 function compact(value){
   if(Array.isArray(value))return value.map(compact);
   if(!value.includes('data:'))return value;
   const parts=[];
   let start=0;
   for(const m of value.matchAll(/data:(font\/ttf|image\/png|image\/jpeg);base64,([A-Za-z0-9+/]+={0,2})/g)){
     const end=m.index+m[0].length;
     let bytes;
     try{bytes=Uint8Array.fromBase64(m[2],{lastChunkHandling:'strict'});}
     catch{throw Error('DOM_MISMATCH');}
     parts.push(value.slice(start,end-m[2].length),['sha256',bytes.length,resourceSHA(bytes)]);
     start=end;
   }
   return parts.length?[...parts,value.slice(start)]:value;
 }
 mark('resource_sha.begin');
 const actual=compact(window.__svgSignature(root));
 mark('resource_sha.end');
 if(JSON.stringify(actual)!==JSON.stringify(expected))throw Error('DOM_MISMATCH');
 mark('signature_compare.end');
 mark('dom_init.begin');
 window.__mutations=0;window.__renderEvents=[];
 window.__observer=new MutationObserver(ms=>window.__mutations+=ms.length);
 window.__observer.observe(root,{subtree:true,attributes:true,childList:true,characterData:true});
 document.fonts.addEventListener('loadingerror',()=>window.__renderEvents.push('font-error'));
 mark('dom_init.end');
 mark('append.begin');
 document.body.append(root);
 mark('append.end');
 mark('complete');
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


def _index_resources(raw):
    """Call-local content reuse, with exact MIME + payload membership for DOM lookups."""
    verified = {}
    by_payload = {}
    for match in re.finditer(r"(?:href|src)=[\"']([^\"']+)|url\(([^)]+)\)", raw):
        resource = (match[1] or match[2]).strip("\"' ")
        if resource.startswith("#") or resource in verified:
            continue
        _require(resource.startswith(("data:image/png;base64,", "data:image/jpeg;base64,",
                                      "data:font/ttf;base64,")), "COMPOSITION_MISMATCH")
        encoded = resource.split(",", 1)[1]
        if encoded not in by_payload:
            data = base64.b64decode(encoded, validate=True)
            _require(base64.b64encode(data).decode("ascii") == encoded, "DOM_MISMATCH")
            by_payload[encoded] = data, _sha(data)
        verified[resource] = by_payload[encoded]
    return verified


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
    verified = _index_resources(raw)
    allowed_resources = {digest for _, digest in verified.values()}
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
    _require(href in verified and verified[href][1] == composition.image_sha256,
             "COMPOSITION_MISMATCH")
    metadata = json.loads(next(n.text for n in root if n.tag.endswith("}metadata")))
    x, y, w, h = metadata["subject_safe_box"]
    protected = ((x, y, x + w, y + h), (18, 21, 225, 114))
    return raw, verified, protected


_SAMPLE = r"""(ids, signature = window.__svgSignature) => {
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
 return {dom:signature(root),texts,photoBox:box(photo),photoId:photo.id,size:[img.naturalWidth,img.naturalHeight],uri,
  matrix:[m.a,m.b,m.c,m.d,m.e,m.f],fonts:[...document.fonts].map(f=>[f.family,f.weight,f.status]),
  fontStatus:document.fonts.status,events:window.__renderEvents.slice(),viewport:[innerWidth,innerHeight,devicePixelRatio]};
}"""


# Reuse INSTALL's exact strict Base64 decoder and synchronous SHA-256. No
# WebCrypto/secure-context assumption, page-global cache or new resource pins.
_POST_READ = r"""([ids,frame])=>{
""" + _INSTALL[_INSTALL.index(" function resourceSHA(bytes){"):_INSTALL.index(" mark('resource_sha.begin')")] + r"""
 const photo=document.querySelector('[data-role="photography"]');
 if(!photo)throw Error('DOM_MISMATCH');
 const row=frame?(""" + _SAMPLE + r""")(ids):{
   dom:window.__svgSignature(document.querySelector('svg')),
   texts:ids.map(id=>{const n=document.getElementById(id);return [id,n?n.textContent:null];}),
   photoId:photo.id,uri:photo.href.baseVal
 };
 const start=performance.now();
 row.dom=compact(row.dom);
 row.uri=compact(row.uri);
 row.resourceMs=performance.now()-start;
 return row;
}"""


async def _read_post_dom(page, composition, expected, compact_expected, diagnostics, *, frame):
    """Take a new snapshot on each call. Only validated resource strings are interned."""
    if frame:
        await page.evaluate("()=>new Promise(r=>requestAnimationFrame(r))")
    ids = [i.object_id for i in composition.text_identities]
    row = await page.evaluate(_POST_READ, [ids, frame])
    returned_bytes = _diagnostic_json_summary(row)["semantic_json_utf8_bytes"]
    resource_ms = row.pop("resourceMs")
    started = time.monotonic()
    _require(row["dom"] == compact_expected, "DOM_MISMATCH")
    compared = time.monotonic()
    photo_id = composition.photo_identity.object_id
    _require(row["photoId"] == photo_id, "DOM_MISMATCH")
    photos = []

    def resolve(current, source):
        # The compact tree just matched the independent input at every position.
        # MIME, literal prefixes/suffixes, byte lengths and SHA all participate.
        if type(source) is str:
            return current if type(current) is str else source
        if len(current) == 5 and current[0] == "element" and ["", "id", photo_id] in current[3]:
            _require(current[1:3] == ["http://www.w3.org/2000/svg", "image"], "DOM_MISMATCH")
            hrefs = [(i, ns, val) for i, (ns, key, val) in enumerate(current[3]) if key == "href"]
            _require(len(hrefs) == 1 and hrefs[0][1] in ("", "http://www.w3.org/1999/xlink")
                     and hrefs[0][2] == row["uri"], "DOM_MISMATCH")
            photos.append(source[3][hrefs[0][0]][2])
        return [resolve(v, original) for v, original in zip(current, source, strict=True)]

    row["dom"] = resolve(row["dom"], expected)
    _require(len(photos) == 1, "DOM_MISMATCH")
    row["uri"] = photos[0]
    if not frame:
        # Same independent text checks as _verify_dom, without its unused full-tree digest.
        _require(row["dom"] == expected and len(row["texts"]) == len(composition.text_sha256_by_identity),
                 "DOM_MISMATCH")
        for (identity, digest), (object_id, text) in zip(composition.text_sha256_by_identity, row["texts"]):
            _require(object_id == identity.object_id and type(text) is str
                     and _sha(text.encode("utf-8")) == digest, "TEXT_SHA_MISMATCH")
    diagnostics.event("postcheck.sample", kind="frame" if frame else "verify_dom",
                      semantic_json_bytes=returned_bytes, resource_sha_ms=resource_ms,
                      dom_compare_ms=(compared - started) * 1000,
                      reference_ms=(time.monotonic() - compared) * 1000)
    return row


async def _take_samples(page, identities, approved, diagnostics, *, expected_dom, photo_id):
    def photo_href(dom):
        # Resolve the bound SVG image by identity, never by resource-table order.
        matches = []
        pending = [dom]
        while pending:
            node = pending.pop()
            if node[0] != "element":
                continue
            pending.extend(node[4])
            if ["", "id", photo_id] not in node[3]:
                continue
            _require(node[1:3] == ["http://www.w3.org/2000/svg", "image"], "DOM_MISMATCH")
            hrefs = [(ns, v) for ns, key, v in node[3] if key == "href"]
            _require(len(hrefs) == 1 and hrefs[0][0] in ("", "http://www.w3.org/1999/xlink"),
                     "DOM_MISMATCH")
            matches.append(hrefs[0])
        _require(len(matches) == 1, "DOM_MISMATCH")
        return matches[0]

    expected_photo = photo_href(expected_dom)
    # Both RAFs finish before packing. Share only byte-identical data URIs
    # within THIS result. Neither the DOM nor the layout is shared.
    started = time.monotonic()
    samples, pool = await page.evaluate(r"""async ids=>{const sample=(""" + _SAMPLE + r""");
      function read(){
        let domMs;
        const row=sample(ids, root=>{
          const start=performance.now(), dom=window.__svgSignature(root);
          domMs=performance.now()-start;
          return dom;
        });
        return {...row,domMs};
      }
      await new Promise(r=>requestAnimationFrame(r));const first=read();
      await new Promise(r=>requestAnimationFrame(r));const second=read();
      const pool=[], index=new Map();
      function pack(value){
        if(Array.isArray(value))return value.map(pack);
        if(!value.includes('data:'))return value;
        const parts=[];
        let start=0;
        for(const m of value.matchAll(/data:(?:font\/ttf|image\/png|image\/jpeg);base64,[A-Za-z0-9+/]+={0,2}/g)){
          const uri=m[0];
          if(!index.has(uri)){index.set(uri,pool.length);pool.push(uri);}
          parts.push(value.slice(start,m.index),index.get(uri));
          start=m.index+uri.length;
        }
        return parts.length?{parts:[...parts,value.slice(start)]}:value;
      }
      for(const row of [first,second]){row.dom=pack(row.dom);row.uri=pack(row.uri);}
      return [[first,second],pool];}""", identities)
    evaluate_ms = (time.monotonic() - started) * 1000
    _require(type(samples) is list and len(samples) == 2 and type(pool) is list and pool,
             "DOM_MISMATCH")
    # The input SHA set is bound before launch. A pool index is never an
    # authority. Restore exact strings for both original _frame checks.
    data_uri = re.compile(r"data:(?:font/ttf|image/png|image/jpeg);base64,[A-Za-z0-9+/]+={0,2}")
    sizes = []
    for uri in pool:
        _require(type(uri) is str and data_uri.fullmatch(uri), "DOM_MISMATCH")
        encoded = uri.split(",", 1)[1]
        _require(len(encoded) % 4 == 0 and _sha(base64.b64decode(encoded, validate=True)) in approved,
                 "COMPOSITION_MISMATCH")
        sizes.append(len(encoded))
    _require(len(set(pool)) == len(pool), "DOM_MISMATCH")

    def restore(value, refs):
        if type(value) is list:
            return [restore(item, refs) for item in value]
        if type(value) is str:
            _require(not data_uri.search(value), "DOM_MISMATCH")
            return value
        _require(type(value) is dict and set(value) == {"parts"}, "DOM_MISMATCH")
        parts = value["parts"]
        _require(type(parts) is list and len(parts) >= 3 and len(parts) % 2 == 1
                 and all(type(s) is str and not data_uri.search(s) for s in parts[::2]), "DOM_MISMATCH")
        for i in range(1, len(parts), 2):
            ref = parts[i]
            _require(type(ref) is int and 0 <= ref < len(pool), "DOM_MISMATCH")
            refs.append(ref)
            parts[i] = pool[ref]
        return "".join(parts)

    orders, frame_bytes, dom_ms = [], [], []
    for row in samples:
        _require(type(row) is dict and {"dom", "uri", "domMs"} <= row.keys(), "DOM_MISMATCH")
        _require(type(row["domMs"]) in (int, float) and math.isfinite(row["domMs"])
                 and row["domMs"] >= 0, "DOM_MISMATCH")
        frame_bytes.append(_diagnostic_json_summary(row)["semantic_json_utf8_bytes"])
        dom_ms.append(row.pop("domMs"))
        refs = []
        row["dom"] = restore(row["dom"], refs)
        photo = row["uri"]
        _require(type(photo) is dict and type(photo.get("parts")) is list
                 and len(photo["parts"]) == 3
                 and photo["parts"][::2] == ["", ""]
                 and photo["parts"][1] in refs, "DOM_MISMATCH")
        row["uri"] = restore(photo, refs)
        # Equal decoded bytes do not prove the node, MIME or resource role.
        _require(row.pop("photoId", None) == photo_id
                 and row["uri"] == expected_photo[1]
                 and photo_href(row["dom"]) == expected_photo, "DOM_MISMATCH")
        orders.append(refs)
    _require(orders[0] == orders[1] and list(dict.fromkeys(orders[0])) == list(range(len(pool))),
             "DOM_MISMATCH")
    # JSON byte counts exclude Playwright framing. The single host await
    # includes RAFs, JS and transport; public evaluate cannot isolate the wire.
    diagnostics.event("stability.samples", frame_json_bytes=frame_bytes,
                      pool_json_bytes=1 + sum(len(uri) + 3 for uri in pool),
                      shared_base64_bytes=sum(sizes),
                      duplicate_base64_bytes=sum(sizes[i] for refs in orders for i in refs) - sum(sizes),
                      dom_signature_ms=dom_ms, evaluate_ms=evaluate_ms, transport_only_ms=None)
    return samples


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


async def _cleanup(context, runtime, profile_path):
    """Close only this context/driver; outer owned Job proves process exit.

    Never enumerate processes or delete a possibly-live browser profile here.
    The parent removes its exclusive Run TEMP root only after verified Job exit.
    """
    errors,steps=[],[]
    deadline=time.monotonic()+5
    for label,action in (("context",context.close if context else None),
                         ("driver",runtime.stop if runtime else None)):
        if action is None:
            steps.append((label,"not_created"));continue
        try:
            await asyncio.wait_for(action(),timeout=max(0,min(1,deadline-time.monotonic())))
            steps.append((label,"completed"))
        except Exception as exc:
            errors.append(f"{label}: {exc!r}");steps.append((label,repr(exc)))
    print("C03_BROWSER_CLOSE="+json.dumps({"steps":steps,"errors":errors,
          "profile":str(profile_path),"profile_disposition":"RETAINED_FOR_PARENT_JOB_EXIT_CHECK"},ensure_ascii=True),flush=True)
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


def _photo_alpha(image, size, bit_depth):
    """Return an independent coverage plane. Never modify a color pixel."""
    image.load()
    bands = image.getbands()
    key = image.info.get("transparency")
    # Pillow exposes 16-bit PNG alpha through an 8-bit band. Do not mistake
    # a rounded 65534 for 65535 or silently truncate a 16-bit color key.
    if "A" in bands or key is not None:
        _require(bit_depth <= 8, "ALPHA_UNVERIFIED")
    if "A" in bands:
        alpha = image.getchannel("A")
    elif key is None:
        return b"\xff" * (size[0] * size[1])
    elif image.mode == "P" and isinstance(key, (bytes, int)):
        # PNG tRNS is a palette of opacity values, or one transparent index.
        lut = list(key) if isinstance(key, bytes) else [0 if i == key else 255 for i in range(256)]
        alpha = image.point(lut + [255] * (256 - len(lut)), "L")
    else:
        _require(image.mode in ("1", "L", "RGB"), "ALPHA_UNVERIFIED")
        if image.mode == "L" and bit_depth < 8:
            key = key * 255 // ((1 << bit_depth) - 1)
        alpha = Image.frombytes("L", image.size, bytes(
            0 if pixel == key else 255 for pixel in image.get_flattened_data()))
    # A non-uniform plane can lose a local feature even if another survives.
    # Only a constant source has a provably identical value at every scale.
    if alpha.size != size:
        low, high = alpha.getextrema()
        _require(low == high, "ALPHA_UNVERIFIED")
        return bytes((low,)) * (size[0] * size[1])
    return alpha.tobytes()


def _expected_alpha(composition, profile, dom, verified):
    """Use the independently SHA-bound, full-bleed MAIN-01 photo, never the screenshot."""
    identity = composition.photo_identity
    # This registered template has a transparent background, full-canvas photo
    # and hidden logo. Do not infer coverage for another layout from its filename.
    _require(identity.template_sha256 == "fba74134f4cc62cffe98116b6fbe5089c81d8c54ef0f4d1c8e7ae7b3df42b488"
             and identity.object_id == "mg-main-01-photo"
             and profile.background_policy == "PRESERVE_ALPHA"
             and (profile.width, profile.height, profile.device_scale_factor) == (800, 800, 1),
             "ALPHA_UNVERIFIED")
    photos = []
    for group in dom[4]:
        if group[0] != "element" or group[2] != "g":
            continue
        for node in group[4]:
            if node[0] == "element" and node[2] == "image":
                attrs = {k: v for _, k, v in node[3]}
                if attrs.get("id") == identity.object_id:
                    photos.append(attrs)
    _require(len(photos) == 1, "ALPHA_UNVERIFIED")
    photo = photos[0]
    _require([photo.get(k) for k in ("x", "y", "width", "height", "preserveAspectRatio")]
             == ["0", "0", "800", "800", "xMidYMid meet"], "ALPHA_UNVERIFIED")
    entry = verified.get(photo["href"])
    _require(entry is not None and entry[1] == composition.image_sha256, "IMAGE_SHA_MISMATCH")
    data = entry[0]
    with Image.open(BytesIO(data)) as source:
        _require(source.width == source.height and not ImageFile.LOAD_TRUNCATED_IMAGES,
                 "ALPHA_UNVERIFIED")
        depth = data[24] if source.format == "PNG" else 8
        return _photo_alpha(source, (profile.width, profile.height), depth)


def _png_structure(data, mode):
    """After the signature check, verify chunk CRCs and one bounded zlib stream."""
    pos, seen_idat, ended_idat, palette = 8, False, False, False
    view = memoryview(data)
    while pos + 12 <= len(data):
        length = int.from_bytes(data[pos:pos+4], "big")
        end = pos + 12 + length
        tag = data[pos+4:pos+8]
        if end > len(data) or zlib.crc32(view[pos+4:end-4]) != int.from_bytes(data[end-4:end], "big"):
            return False
        if not re.fullmatch(b"[A-Za-z]{2}[A-Z][A-Za-z]", tag):
            return False
        if pos == 8:
            if (tag != b"IHDR" or length != 13 or data[16:24] != (800).to_bytes(4, "big") * 2
                    or data[24] not in ((8, 16) if mode == "RGB" else (8,))
                    or data[25] != {"RGB": 2, "RGBA": 6}.get(mode)
                    or data[26:28] != b"\x00\x00" or data[28] not in (0, 1)):
                return False
            # IHDR is pinned to 800x800 above. Each nonempty scanline in each
            # Adam7 pass (or the single plain pass) has one leading filter byte.
            pixel_bytes = (3 if data[25] == 2 else 4) * (data[24] // 8)
            passes = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
                      (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)) if data[28] else ((0, 0, 1, 1),)
            rows = []
            for x, y, dx, dy in passes:
                stride = 1 + len(range(x, 800, dx)) * pixel_bytes
                rows.extend([stride] * len(range(y, 800, dy)))
            remaining = sum(rows)
            row = next_filter = 0
            stream = zlib.decompressobj()
        elif tag == b"IDAT":
            if ended_idat:
                return False
            seen_idat = True
            # Bound input slices as well as inflated bytes. One sentinel byte
            # detects overflow and prevents max_length=0 (unlimited in zlib).
            for start in range(pos+8, end-4, 65536):
                if stream.eof:
                    return False
                try:
                    raw = stream.decompress(view[start:min(start+65536, end-4)], remaining + 1)
                except zlib.error:
                    return False
                if len(raw) > remaining or stream.unused_data or stream.unconsumed_tail:
                    return False
                remaining -= len(raw)
                while next_filter < len(raw):
                    if raw[next_filter] > 4:
                        return False
                    next_filter += rows[row]
                    row += 1
                next_filter -= len(raw)
        elif tag == b"IEND":
            # zlib EOF requires a complete, valid Adler-32 trailer.
            return seen_idat and length == 0 and end == len(data) and stream.eof and remaining == 0
        else:
            if tag == b"PLTE":
                if palette or seen_idat or not 0 < length <= 768 or length % 3:
                    return False
                palette = True
            elif tag[:1].isupper() or tag in (b"tRNS", b"acTL", b"fcTL", b"fdAT"):
                return False
            ended_idat = seen_idat
        pos = end
    return False


def _check_screenshot(png, diagnostics, temp_root, *, expected_alpha, capture_sha256):
    """Inspect original bytes. Only rejected samples stay in this run's private TEMP."""
    header_ok = png.startswith(b"\x89PNG\r\n\x1a\n")
    iend_ok = png.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82")
    info = dict(screenshot_bytes=len(png), screenshot_sha256=_sha(png),
                header_ok=header_ok, iend_ok=iend_ok, decode_status="NOT_ATTEMPTED",
                format=None, size=None, mode=None, bands=None, bbox=None,
                format_ok=None, size_ok=None, alpha_ok=None, mode_ok=None,
                alpha_preserved=None, structure_ok=None, sha_ok=None)
    valid = False
    try:
        info["sha_ok"] = info["screenshot_sha256"] == capture_sha256
        _require(info["sha_ok"], "OUTPUT_SHA_MISMATCH")
        _require(header_ok and iend_ok and not ImageFile.LOAD_TRUNCATED_IMAGES, "PNG_INVALID")
        _require(type(expected_alpha) is bytes and len(expected_alpha) == 800 * 800,
                 "ALPHA_UNVERIFIED")
        opaque = b"\xff" * (800 * 800)
        info.update(alpha_required=expected_alpha != opaque, expected_alpha_sha256=_sha(expected_alpha))
        info["decode_status"] = "FAILED"
        with Image.open(BytesIO(png)) as image:
            image.load()
            fmt, size, bands = image.format, image.size, image.getbands()
            format_ok = fmt == "PNG"
            size_ok = size == (800, 800)
            alpha_ok = "A" in bands
            info.update(decode_status="LOADED", format=fmt, size=size, mode=image.mode,
                        bands=bands, format_ok=format_ok, size_ok=size_ok, alpha_ok=alpha_ok)
            try:
                info["bbox"] = image.getbbox()
            except Exception as exc:
                # A diagnostic-only read must never change admission.
                info["bbox_error"] = type(exc).__name__
            mode_ok = (image.mode, bands) in (("RGB", ("R", "G", "B")),
                                              ("RGBA", ("R", "G", "B", "A")))
            info.update(mode_ok=mode_ok, structure_ok=_png_structure(png, image.mode))
            if mode_ok and size_ok:
                # alpha_ok keeps its R08.3 meaning: physical A band present.
                if alpha_ok:
                    actual = image.getchannel("A").tobytes()
                    # Never exempt text boxes or ignore small changes to a transparent region.
                    info.update(alpha_preserved=actual == expected_alpha, actual_alpha_sha256=_sha(actual))
                else:
                    info["alpha_preserved"] = not info["alpha_required"]
            valid = all((format_ok, size_ok, mode_ok, info["structure_ok"], info["alpha_preserved"]))
    finally:
        diagnostics.event("png.check", **info)
        if not valid:
            # Never publish a rejected capture, overwrite evidence, or mask the failure.
            try:
                path = temp_root / "c03-rejected-screenshot.bin"
                if temp_root.is_symlink() or getattr(temp_root.lstat(), "st_file_attributes", 0) & 0x400:
                    raise OSError("C03_TEMP_INVALID")
                with path.open("x+b") as f:
                    f.write(png)
                    f.flush()
                    os.fsync(f.fileno())
                    f.seek(0)
                    retained = _sha(f.read()) == info["screenshot_sha256"]
                diagnostics.event("png.retention", verified=retained)
            except Exception as exc:
                diagnostics.event("png.retention", verified=False, error=type(exc).__name__)
    _require(valid, "PNG_INVALID")


async def _render(composition, profile, raw, verified, protected):
    context = runtime = None
    temp_root=Path(os.environ.get("MAIN_C03_TEMP_ROOT",""))
    _require(temp_root.is_absolute() and temp_root.is_dir() and not temp_root.is_symlink()
             and not (getattr(temp_root.lstat(),"st_file_attributes",0)&0x400),"C03_TEMP_INVALID")
    profile_path = Path(tempfile.mkdtemp(prefix="main-gen-render-",dir=temp_root))
    deadline = time.monotonic() + profile.total_timeout_ms / 1000
    stage = "launch"
    primary = None
    result = None
    diagnostics = _DocumentTrace()
    preparation_started = time.monotonic()
    expected_dom = _svg_structure(composition.svg_bytes)
    diagnostics.event("python.prepare", part="expected_dom",
                      duration_ms=(time.monotonic() - preparation_started) * 1000)
    budget_stage = None
    stage_deadline = deadline

    async def budget(awaitable, limit, *, label=None):
        nonlocal budget_stage, stage_deadline
        if budget_stage != stage:
            budget_stage = stage
            stage_deadline = min(deadline, time.monotonic() + limit / 1000)
        remaining = min(stage_deadline, deadline) - time.monotonic()
        if label is None:
            return await asyncio.wait_for(awaitable, timeout=max(0, remaining))
        diagnostics.event("budget", label=label, stage=stage,
                          limit_ms=limit, remaining_ms=max(0, remaining) * 1000)
        # Diagnostic preparation/logging consumes the SAME absolute deadline.
        # Observe directly awaits wait_for(original), so timeout=0 still closes
        # the original coroutine and cannot orphan an unawaited inner coroutine.
        return await diagnostics.observe(awaitable, label, deadline=min(stage_deadline, deadline))

    try:
        expected_alpha = _expected_alpha(composition, profile, expected_dom, verified)
        resources = {digest for _, digest in verified.values()}
        runtime = await budget(async_playwright().start(), profile.launch_timeout_ms)
        context = await budget(runtime.chromium.launch_persistent_context(
            str(profile_path), executable_path=profile.browser_executable, chromium_sandbox=True,
            headless=True, viewport={"width": 800, "height": 800}, device_scale_factor=1,
            locale=profile.locale, timezone_id=profile.timezone_id, color_scheme=profile.color_scheme,
            reduced_motion=profile.reduced_motion, offline=True, service_workers="block",
            accept_downloads=False, timeout=profile.launch_timeout_ms), profile.launch_timeout_ms)
        browser_cdp = await budget(context.browser.new_browser_cdp_session(), profile.launch_timeout_ms)
        browser_info = await budget(browser_cdp.send("Browser.getVersion"), profile.launch_timeout_ms)
        _require(context.browser.version == profile.browser_version, "PROFILE_MISMATCH")
        print("C03_BROWSER_RUNTIME="+json.dumps({"actual_version":context.browser.version,
              "cdp":browser_info,"executable":profile.browser_executable,"verified_exe_sha256":profile.browser_sha256,
              "chromium_sandbox_requested":True,"command_line_sandbox_audit":"NOT_PERFORMED_C03_OWNER_APPROVED"},ensure_ascii=True),flush=True)

        async def guard(route):
            uri = route.request.url
            allowed = False
            if uri.startswith(("data:font/ttf;base64,", "data:image/png;base64,", "data:image/jpeg;base64,")):
                allowed = _sha(base64.b64decode(uri.split(",", 1)[1], validate=True)) in resources
            await (route.continue_() if allowed else route.abort("blockedbyclient"))

        await budget(context.route("**/*", guard), profile.launch_timeout_ms)
        page = context.pages[0]
        diagnostics.attach(page)
        stage = "document"
        csp = "default-src 'none'; font-src data:; img-src data:; style-src 'unsafe-inline'; connect-src 'none'; script-src 'none'; frame-src 'none'; worker-src 'none'; object-src 'none'; media-src 'none'; base-uri 'none'; form-action 'none'"
        preparation_started = time.monotonic()
        svg = re.sub(r"^\s*<\?xml[^>]*\?>", "", raw)
        diagnostics.event("python.prepare", part="svg_parameter",
                          duration_ms=(time.monotonic() - preparation_started) * 1000)
        await budget(page.set_content('<!doctype html><meta http-equiv="Content-Security-Policy" content="'
                     + csp + '"><style>html,body{margin:0;padding:0}</style>',
                     wait_until="load", timeout=profile.document_timeout_ms), profile.document_timeout_ms, label="document.set_content")
        # XMLParser keeps namespace-prefixed ElementTree output as real SVG.
        # HTML string insertion would misinterpret ns0:svg as an HTML element.
        preparation_started = time.monotonic()
        compact_expected_dom = _compact_expected_dom(expected_dom, composition, verified)
        verified.clear()  # The independent browser checks need only the allowed SHA set.
        diagnostics.event("python.prepare", part="compact_expected_dom",
                          duration_ms=(time.monotonic() - preparation_started) * 1000)
        preparation_started = time.monotonic()
        # raw is strict UTF-8 from _inputs. Only a leading XML declaration
        # was removed. Never substitute the whole-file SHA for a suffix.
        source_bytes = memoryview(composition.svg_bytes)
        if len(svg) != len(raw):
            prefix = raw[:len(raw) - len(svg)]
            source_bytes = source_bytes[len(prefix.encode("utf-8")):]
            source_sha = _sha(source_bytes)
        else:
            source_sha = composition.svg_sha256
        source_size = len(source_bytes)
        diagnostics.event("python.prepare", part="svg_sha",
                          duration_ms=(time.monotonic() - preparation_started) * 1000)
        diagnostics.parameters(source_bytes, compact_expected_dom, source_size, source_sha)
        del source_bytes
        # Count transfer, INSTALL, disposal and the full DOM check against
        # the same deadline. Context teardown owns any handles on failure.
        parts = await budget(_send_svg(page, svg), profile.document_timeout_ms,
                             label="document.svg_transfer")
        await budget(page.evaluate(_INSTALL, [parts, compact_expected_dom, source_sha]),
                     profile.document_timeout_ms, label="document.install_evaluate")
        await budget(parts.dispose(), profile.document_timeout_ms, label="document.svg_release")
        await budget(_verify_dom(page, composition, expected_dom), profile.document_timeout_ms, label="document.verify_dom")
        stage = "resources"
        await budget(_load_resources(page), profile.resource_timeout_ms, label="resources.fonts_and_images")
        await budget(_verify_dom(page, composition, expected_dom), profile.resource_timeout_ms)
        cdp = await budget(context.new_cdp_session(page), profile.resource_timeout_ms)
        await budget(cdp.send("DOM.enable"), profile.resource_timeout_ms)
        await budget(cdp.send("CSS.enable"), profile.resource_timeout_ms)
        stage = "stability"
        async def pair():
            samples = await _take_samples(page, [i.object_id for i in composition.text_identities],
                                          resources, diagnostics, expected_dom=expected_dom,
                                          photo_id=composition.photo_identity.object_id)
            start = time.monotonic()
            first = await _frame(page, cdp, composition, protected, samples[0], expected_dom)
            middle = time.monotonic()
            second = await _frame(page, cdp, composition, protected, samples[1], expected_dom)
            end = time.monotonic()
            equal = first == second
            diagnostics.event("stability.compare", equal=equal,
                              frame_check_ms=[(middle - start) * 1000, (end - middle) * 1000],
                              comparison_ms=(time.monotonic() - end) * 1000)
            _require(equal, "LAYOUT_UNSTABLE")
            if time.monotonic() >= stage_deadline:
                raise TimeoutError
            return first, second
        frames = await budget(pair(), profile.stability_timeout_ms, label="stability.pair")
        stage = "screenshot"
        await budget(_verify_dom(page, composition, expected_dom), profile.screenshot_timeout_ms)
        _require(await budget(page.evaluate("window.__mutations"), profile.screenshot_timeout_ms) == 0,
                 "STATE_CHANGED_DURING_CAPTURE")
        png = await budget(page.screenshot(type="png", scale="css", omit_background=True,
                           animations="allow", clip={"x": 0, "y": 0, "width": 800, "height": 800},
                           timeout=profile.screenshot_timeout_ms), profile.screenshot_timeout_ms)
        capture_sha256 = _sha(png)
        stage = "postcheck"
        sample = await budget(_read_post_dom(page, composition, expected_dom, compact_expected_dom,
                                             diagnostics, frame=True),
                              profile.postcheck_timeout_ms, label="postcheck.sample_frame")
        post = await budget(_frame(page, cdp, composition, protected, sample, expected_dom),
                            profile.postcheck_timeout_ms, label="postcheck.frame")
        await budget(_read_post_dom(page, composition, expected_dom, compact_expected_dom,
                                    diagnostics, frame=False),
                     profile.postcheck_timeout_ms, label="postcheck.verify_dom")
        _require(post == frames[1], "STATE_CHANGED_DURING_CAPTURE")
        mutations = await budget(page.evaluate("window.__mutations"), profile.postcheck_timeout_ms,
                                 label="postcheck.mutations")
        remaining_ms = (stage_deadline - time.monotonic()) * 1000
        diagnostics.event("postcheck.result", remaining_ms=remaining_ms,
                          mutations=mutations if type(mutations) is int else None)
        if remaining_ms <= 0:
            raise TimeoutError
        _require(type(mutations) is int and mutations == 0, "STATE_CHANGED_DURING_CAPTURE")
        _check_screenshot(png, diagnostics, temp_root,
                          expected_alpha=expected_alpha, capture_sha256=capture_sha256)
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
        if primary is not None:
            diagnostics.failure("renderer.original", primary)
        try:
            cleanup_errors = await _cleanup(context, runtime, profile_path)
        except Exception as exc:
            cleanup_errors = (repr(exc),)
        if primary is not None:
            if isinstance(primary, RenderExecutionError):
                primary.cleanup_errors = cleanup_errors
            elif cleanup_errors:
                primary.add_note("cleanup_errors=" + repr(cleanup_errors))
        elif cleanup_errors:
            primary = RenderExecutionError("cleanup", "CLEANUP_FAILED", cleanup_errors)
        diagnostics.finish()
    if primary is not None:
        raise primary
    png, frames, post, info = result
    return RenderedPngResult(composition, profile, _digest(asdict(profile)), png, _sha(png), 800, 800,
             profile.browser_version, profile.browser_sha256, version("playwright"), info["protocolVersion"],
             platform.platform(), tuple(sorted({b.font_sha256 for _, b in composition.font_bindings})),
             LICENSE_SHA, frames, post)


def render_composition(composition: CompositionResult, *, profile: RenderProfile) -> RenderedPngResult:
    """Internal trusted-result boundary, not an external SVG/result admission API."""
    raw, resources, protected = _inputs(composition, profile)
    return asyncio.run(_render(composition, profile, raw, resources, protected))
