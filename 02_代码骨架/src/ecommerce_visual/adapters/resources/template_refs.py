"""Independent template descriptions and inspection, not a second SVG engine.

Inputs are trusted-host descriptions, not a persistent Registry. Byte access is
delegated to the existing factory-issued Reader. No rendering or permission grant.
"""
from copy import deepcopy
import base64
import hashlib
import json
import math
import posixpath
import re
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET

from ecommerce_visual.repositories.asset.reader import validate_binding
from ecommerce_visual.repositories.asset.registry import JsonAssetRepository, RepositoryError
from ecommerce_visual.adapters.resources import library_refs

VERSION = "v2.template-descriptor/0.1.0"
RESULT_VERSION = "v2.template-read-adapter/0.1.0"
LINES = ("MAIN", "CAROUSEL", "SKU", "DETAIL")
STATES = ("APPROVED", "CANDIDATE", "TEST_ONLY", "DRAFT", "REJECTED", "RETIRED")
CORE_FIELDS = ("template_id", "version", "sha256", "production_line", "module_scope", "canvas_ratio",
               "image_slots", "text_slots", "font_dependencies", "fill_rules", "compatibility")
SVG = "http://www.w3.org/2000/svg"


class TemplateError(ValueError):
    def __init__(self, code, stage, location, message, upstream=None):
        self.code, self.stage, self.location, self.message = code, stage, location, message
        self.upstream = deepcopy(upstream)
        super().__init__(f"{code} [{stage}] {location}: {message}")

    def to_dict(self):
        return dict(result_version=RESULT_VERSION, code=self.code, stage=self.stage,
                    location=self.location, message=self.message, upstream=deepcopy(self.upstream))


def _need(ok, code, stage, location, message):
    if not ok:
        raise TemplateError(code, stage, location, message)


def _text(value):return type(value) is str and bool(value.strip())
def _digest(value):return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None
def _number(value):return type(value) in (int, float) and math.isfinite(value)


def _ref(ref, location):
    _need(type(ref) is dict and set(ref) == {"root", "relative_path", "sha256"}
          and ref["root"] == "TEMPLATE_ROOT" and _text(ref["relative_path"]) and _digest(ref["sha256"]),
          "DESCRIPTOR_INVALID", "descriptor", location, "Pinned TEMPLATE_ROOT logical file reference required")


def _canvas(canvas, location):
    _need(type(canvas) is dict and set(canvas) == {"width", "height", "view_box"}
          and _number(canvas["width"]) and canvas["width"] > 0
          and _number(canvas["height"]) and canvas["height"] > 0
          and type(canvas["view_box"]) is list and len(canvas["view_box"]) == 4
          and all(_number(n) for n in canvas["view_box"])
          and canvas["view_box"][2] > 0 and canvas["view_box"][3] > 0,
          "DESCRIPTOR_INVALID", "descriptor", location, "Explicit finite pixel dimensions and viewBox required")


def validate_descriptor(value):
    """Validate this independent DTO only. Never fill missing legacy fields."""
    _need(type(value) is dict, "DESCRIPTOR_INVALID", "descriptor", "", "Description object required")
    missing = [k for k in CORE_FIELDS if k not in value or value[k] is None]
    _need(not missing, "DESCRIPTOR_INCOMPLETE", "descriptor", ",".join(missing), "Missing core fields")
    required = set(CORE_FIELDS) | {"descriptor_version", "source_ref", "status", "artifact_role", "permissions", "dependency_refs"}
    _need(required <= set(value) <= required | {"native_identity", "approval_refs", "provenance", "resource_kind"},
          "DESCRIPTOR_INVALID", "descriptor", "", "Exact description contract required; no product facts or validation flags")
    _need(value["descriptor_version"] == VERSION and all(_text(value[k]) for k in ["template_id", "version"])
          and _digest(value["sha256"]) and value["production_line"] in LINES and value["status"] in STATES,
          "DESCRIPTOR_INVALID", "descriptor", "identity", "Explicit version, identity, line, state and SHA required")
    _ref(value["source_ref"], "source_ref")
    _need(value["source_ref"]["sha256"] == value["sha256"], "DESCRIPTOR_INVALID", "descriptor", "sha256", "Source and identity digests differ")
    _need(value["artifact_role"] in ("MASTER", "TEST_FIXTURE", "FILLED_OUTPUT", "DRAFT_REFERENCE"),
          "DESCRIPTOR_INVALID", "descriptor", "artifact_role", "Explicit original artifact role required")
    scope = value["module_scope"]
    _need(type(scope) is list and bool(scope) and all(_text(x) for x in scope) and len(scope) == len(set(scope)),
          "DESCRIPTOR_INVALID", "descriptor", "module_scope", "Unique explicit module names required")
    if value["production_line"] == "DETAIL":
        _need(all(re.fullmatch(r"M(?:0[1-9]|10)(?:_[A-Za-z0-9-]+)?", x) for x in scope),
              "DESCRIPTOR_INVALID", "descriptor", "module_scope", "Explicit M01-M10 module scope required")
    _canvas(value["canvas_ratio"], "canvas_ratio")
    slot_ids, object_ids = set(), set()
    runtime_font_slots = []
    for field, extra in [("image_slots", {"width", "height", "fill_mode"}), ("text_slots", {"font_dependency_id"})]:
        _need(type(value[field]) is list, "DESCRIPTOR_INVALID", "descriptor", field, "Explicit slot list required")
        for slot in value[field]:
            keys = {"slot_id", "object_id", "x", "y", "role", "transform_chain"} | extra
            optional = {"document_order", "font_binding_mode"} if field == "text_slots" else {"document_order"}
            _need(type(slot) is dict and keys <= set(slot) <= keys | optional,
                  "DESCRIPTOR_INVALID", "descriptor", field, "Explicit slot geometry/role/transform required")
            _need(all(_text(slot[k]) for k in ["slot_id", "object_id", "role"])
                  and _number(slot["x"]) and _number(slot["y"])
                  and type(slot["transform_chain"]) is list and all(_text(x) for x in slot["transform_chain"]),
                  "DESCRIPTOR_INVALID", "descriptor", field, "Invalid slot identity or geometry")
            _need(slot["slot_id"] not in slot_ids and slot["object_id"] not in object_ids,
                  "DESCRIPTOR_INVALID", "descriptor", field, "Duplicate fill slot/object identity")
            slot_ids.add(slot["slot_id"]);object_ids.add(slot["object_id"])
            if field == "image_slots":
                _need(all(_number(slot[k]) and slot[k] > 0 for k in ["width", "height"])
                      and slot["fill_mode"] == "FIT_NO_CROP" and slot["role"] in {"PRODUCT","REFERENCE","SCENE","BRAND_LOGO"}, "DESCRIPTOR_INVALID", "descriptor", field,
                      "Only explicitly declared non-cropping image fills supported in this batch")
            else:
                _need(_text(slot["font_dependency_id"]), "DESCRIPTOR_INVALID", "descriptor", field, "Bound font dependency required")
                if "font_binding_mode" in slot:
                    _need(slot["font_binding_mode"] in ("MAIN_C03_RUNTIME", "CAROUSEL_LOCAL_REVIEW_RUNTIME")
                          and slot["role"] == "COPY",
                          "DESCRIPTOR_INVALID", "descriptor", field, "Explicit runtime copy binding required")
                    runtime_font_slots.append(slot)
    fonts = value["font_dependencies"]
    _need(type(fonts) is list, "DESCRIPTOR_INVALID", "descriptor", "font_dependencies", "Explicit font dependencies required")
    font_ids = set()
    for font in fonts:
        _need(type(font) is dict and set(font) == {"dependency_id", "family", "file_ref", "license_ref", "license_status"}
              and _text(font["dependency_id"]) and _text(font["family"]) and _text(font["license_status"])
              and font["dependency_id"] not in font_ids,
              "DESCRIPTOR_INVALID", "descriptor", "font_dependencies", "Unique font identity and explicit license state required")
        font_ids.add(font["dependency_id"])
        _ref(font["file_ref"], "font_dependencies.file_ref");_ref(font["license_ref"], "font_dependencies.license_ref")
    _need(all(s["font_dependency_id"] in font_ids for s in value["text_slots"]),
          "DESCRIPTOR_INCOMPLETE", "descriptor", "text_slots.font_dependency_id", "Missing declared font dependency")
    rules = value["fill_rules"]
    _need(type(rules) is dict and set(rules) == {"preserve_product_facts", "preserve_native_logo", "allow_product_crop", "object_whitelist"}
          and rules["preserve_product_facts"] is True and rules["preserve_native_logo"] is True
          and rules["allow_product_crop"] is False and type(rules["object_whitelist"]) is list
          and all(_text(x) for x in rules["object_whitelist"])
          and len(rules["object_whitelist"]) == len(set(rules["object_whitelist"]))
          and set(rules["object_whitelist"]) == object_ids,
          "DESCRIPTOR_INVALID", "descriptor", "fill_rules", "Explicit non-mutating fact/logo and object rules required")
    compat = value["compatibility"]
    _need(type(compat) is dict and set(compat) == {"production_lines", "module_scope", "native_engine_version", "native_sku"}
          and type(compat["production_lines"]) is list and compat["production_lines"] == [value["production_line"]]
          and compat["module_scope"] == scope and _text(compat["native_engine_version"])
          and type(compat["native_sku"]) is bool,
          "DESCRIPTOR_INVALID", "descriptor", "compatibility", "Explicit line/module/native engine contract required")
    if runtime_font_slots:
        families_by_id = {font["dependency_id"]: font["family"] for font in fonts}
        modes = {slot["font_binding_mode"] for slot in runtime_font_slots}
        main_runtime = (modes == {"MAIN_C03_RUNTIME"} and value["production_line"] == "MAIN"
                        and scope == ["MAIN-01"] and compat["native_engine_version"] == "MAIN-GEN-C03")
        carousel_runtime = (modes == {"CAROUSEL_LOCAL_REVIEW_RUNTIME"}
                            and value["production_line"] == "CAROUSEL" and len(scope) == 1
                            and scope[0] in ("CAR-01", "CAR-02", "CAR-03", "CAR-04")
                            and value["status"] in ("CANDIDATE", "TEST_ONLY")
                            and compat["native_engine_version"] == "HX57_CAROUSEL_LOCAL_RENDER_R01")
        _need((main_runtime or carousel_runtime) and
              all(families_by_id[slot["font_dependency_id"]] == "HarmonyOS Sans SC"
                  for slot in runtime_font_slots),
              "DESCRIPTOR_INVALID", "descriptor", "font_binding_mode",
              "Runtime font binding must match the declared line, slot and review engine")
    _need(type(value["permissions"]) is dict and set(value["permissions"]) == {"template_use", "commercial_use", "embedded_content"}
          and all(_text(x) for x in value["permissions"].values()),
          "DESCRIPTOR_INVALID", "descriptor", "permissions", "Separate declared permission states required")
    _need(type(value["dependency_refs"]) is list, "DESCRIPTOR_INVALID", "descriptor", "dependency_refs", "Explicit URI dependency bindings required")
    uris = set()
    for dep in value["dependency_refs"]:
        _need(type(dep) is dict and set(dep) == {"uri", "file_ref", "permission_status"}
              and _text(dep["uri"]) and dep["uri"] not in uris and _text(dep["permission_status"]),
              "DESCRIPTOR_INVALID", "descriptor", "dependency_refs", "Unique URI and permission state required")
        uris.add(dep["uri"]);_ref(dep["file_ref"], "dependency_refs.file_ref")
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError) as exc:
        raise TemplateError("DESCRIPTOR_INVALID", "descriptor", "", "JSON-compatible explicit description required") from exc


class _NoDTD(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("DOCTYPE is not permitted")


def _pixel(value):
    _need(type(value) is str and re.fullmatch(r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:px)?", value) is not None,
          "SVG_CANVAS_INVALID", "svg", "canvas", "Explicit numeric/px dimensions required")
    result = float(value.removesuffix("px"))
    _need(math.isfinite(result) and result >= 0, "SVG_CANVAS_INVALID", "svg", "canvas", "Finite dimensions required")
    return result


def _svg_info(raw):
    try:
        root = ET.fromstring(raw, parser=ET.XMLParser(target=_NoDTD()))
    except (ET.ParseError, ValueError) as exc:
        raise TemplateError("SVG_INVALID", "svg", "", str(exc)) from exc
    _need(root.tag == "{" + SVG + "}svg", "SVG_INVALID", "svg", "root", "SVG root/namespace required")
    width, height = _pixel(root.get("width")), _pixel(root.get("height"))
    try:box = [float(n) for n in root.get("viewBox", "").replace(",", " ").split()]
    except ValueError as exc:raise TemplateError("SVG_CANVAS_INVALID", "svg", "viewBox", str(exc)) from exc
    _canvas(dict(width=width, height=height, view_box=box), "svg.viewBox")
    nodes, refs, families, styles = {}, [], set(), []
    ordinal = [0]
    def walk(e, ancestors, transforms, inherited_font=None, inherited_clips=()):
        ordinal[0] += 1;kind = e.tag.split("}")[-1]
        _need(kind not in {"script", "foreignObject"} and not any(k.lower().startswith("on") for k in e.attrib),
              "SVG_UNSAFE", "svg", kind, "Executable SVG content is not accepted")
        chain = transforms + ([e.get("transform")] if e.get("transform") else [])
        own_font=e.get("font-family")
        if not own_font:
            inline_font=re.search(r"font-family\s*:\s*([^;}]+)",e.get("style",""))
            own_font=inline_font[1].strip().strip("\"'") if inline_font else None
        effective_font=own_font or inherited_font
        clips=list(inherited_clips)+([e.get("clip-path")] if e.get("clip-path") else [])
        identity = e.get("id")
        if identity:
            _need(identity not in nodes, "SVG_DUPLICATE_OBJECT", "svg", identity, "Ambiguous object ID")
            nodes[identity] = dict(kind=kind, element=e, ancestors=list(ancestors), transform_chain=chain, document_order=ordinal[0],font_family=effective_font,clip_path_chain=clips)
        href=e.get("href",e.get("{http://www.w3.org/1999/xlink}href"))
        if href:refs.append(href)
        if e.get("font-family"):families.add(e.get("font-family"))
        if e.get("style"):styles.append(e.get("style"))
        for key,value in e.attrib.items():
            if key!="style" and "url(" in value:styles.append(value)
        if kind == "style":styles.append("".join(e.itertext()))
        for child in e:walk(child, ancestors + ([identity] if identity else []), chain,effective_font,clips)
    walk(root, [], [])
    for style in styles:
        _need("@import" not in style.lower(),"SVG_UNSAFE","svg","style","CSS imports are not registered dependencies")
        families.update(s.strip().strip("\"'") for s in re.findall(r"font-family\s*:\s*([^;}]+)",style))
        refs.extend(s.strip() for s in re.findall(r"url\(\s*['\"]?([^)'\"]+)['\"]?\s*\)",style))
    return root, nodes, list(dict.fromkeys(refs)), families, dict(width=width,height=height,view_box=box)


class TemplateAdapter:
    """A thin view over explicit descriptions and the SAME issued Reader.

    Repository is assembled here from that binding so assets and templates
    cannot accidentally use independently injected A/B device contexts.
    """
    def __init__(self, *, reader, device_config, registry_ref, descriptors=(),
                 max_template_bytes=32*1024*1024, max_dependency_bytes=32*1024*1024):
        validate_binding(reader,device_config,registry_ref)
        self.__reader,self.__config,self.__registry_ref=reader,device_config,deepcopy(registry_ref)
        self.__repository=JsonAssetRepository.open(registry_ref,device_config=device_config,reader=reader)
        _need(type(descriptors) in (list,tuple),"DESCRIPTOR_INVALID","descriptor","descriptors","Explicit sequence required")
        for name,budget in [("max_template_bytes",max_template_bytes),("max_dependency_bytes",max_dependency_bytes)]:
            _need(type(budget) is int and 1 <= budget <= 128*1024*1024,"LIMIT_INVALID","request",name,"Explicit bounded byte budget required")
        self.__template_budget,self.__dependency_budget=max_template_bytes,max_dependency_bytes
        values=[];seen={}
        for value in descriptors:
            descriptor=validate_descriptor(value);key=(descriptor["template_id"],descriptor["version"])
            if key in seen:
                code="VERSION_CONFLICT" if seen[key]!=descriptor["sha256"] else "DUPLICATE_TEMPLATE_ID"
                raise TemplateError(code,"descriptor","template_id/version","Duplicate identity/version; never replace")
            seen[key]=descriptor["sha256"];values.append(descriptor)
        self.__descriptors=tuple(values)

    def _current(self):validate_binding(self.__reader,self.__config,self.__registry_ref)

    def inspect_style_reference(self, *, asset_id, version, sha256):
        """Inspect a style pin using the same Reader and Registry as this adapter."""
        self._current()
        return library_refs.inspect_asset_ref(
            repository=self.__repository, library_id="STYLE", asset_id=asset_id,
            expected_version=version, expected_sha256=sha256, verify_sha=True,
        )

    def query_templates(self, *, production_line=None, module_scope=None, version=None):
        self._current()
        if production_line is not None:
            _need(production_line in LINES,"REQUEST_INVALID","request","production_line","Known exact line required")
        for name,value in [("module_scope",module_scope),("version",version)]:
            _need(value is None or _text(value),"REQUEST_INVALID","request",name,"Nonempty exact filter required")
        matches=[deepcopy(d) for d in self.__descriptors if (production_line is None or d["production_line"]==production_line)
                 and (module_scope is None or module_scope in d["module_scope"]) and (version is None or d["version"]==version)]
        matches.sort(key=lambda d:(d["template_id"],d["version"]))
        return dict(result_version=RESULT_VERSION,status="OK" if matches else "NO_MATCH" if self.__descriptors else "EMPTY_TEMPLATE_LIBRARY",
                    descriptors=matches,production_authorized=False)

    def get_template(self, template_id, version):
        self._current()
        _need(_text(template_id) and _text(version),"REQUEST_INVALID","request","identity","Exact ID/version required")
        found=[d for d in self.__descriptors if d["template_id"]==template_id and d["version"]==version]
        if not found:raise TemplateError("TEMPLATE_NOT_FOUND","select","template_id/version","No exact template; no fallback")
        return deepcopy(found[0])

    def _read(self, ref, *, dependency=False):
        return self.__reader.read_template_bytes(dict(root=ref["root"],relative_path=ref["relative_path"]),
            expected_sha256=ref["sha256"],max_bytes=self.__dependency_budget if dependency else self.__template_budget)

    def _dependency(self, ref):
        try:return self._read(ref,dependency=True)
        except RepositoryError as exc:
            code="DEPENDENCY_MISSING" if exc.code=="TEMPLATE_MISSING" else "DEPENDENCY_READ_FAILED"
            raise TemplateError(code,"dependency",ref["relative_path"],str(exc),exc.to_dict()) from exc

    def inspect_template(self, template_id, version, *, context, production=False, image_bindings=()):
        _need(type(production) is bool,"REQUEST_INVALID","request","production","Boolean required")
        d=self.get_template(template_id,version)
        _need(type(context) is dict and {"production_line","module_scope","canvas_ratio"} <= set(context),
              "REQUEST_INVALID","request","context","Explicit line/module/canvas context required")
        ctx=deepcopy(context);_canvas(ctx["canvas_ratio"],"context.canvas_ratio")
        _need(ctx["production_line"]==d["production_line"] and ctx["module_scope"] in d["module_scope"]
              and ctx["canvas_ratio"]==d["canvas_ratio"],"INCOMPATIBLE","compatibility","context","No line/module/canvas fallback")
        if production:
            _need(d["status"]=="APPROVED","TEMPLATE_USE_BLOCKED","permission","status","Only explicitly approved descriptors eligible for use review")
            _need(d["artifact_role"]=="MASTER","NOT_TEMPLATE_MASTER","permission","artifact_role","Filled outputs/tests are not reusable masters")
            _need(all(x=="APPROVED" for x in d["permissions"].values()),"PERMISSION_DENIED","permission","permissions","Separate explicit template/commercial/embedded declarations required")
            _need(all(x["license_status"]=="APPROVED" for x in d["font_dependencies"]),"PERMISSION_DENIED","permission","font_dependencies","Font licensing is separate")
            _need(all(x["permission_status"]=="APPROVED" for x in d["dependency_refs"]),"PERMISSION_DENIED","permission","dependency_refs","Referenced images/fonts retain their own permissions")
        payload=self._read(d["source_ref"])
        root,nodes,refs,families,canvas=_svg_info(payload["bytes"])
        _need(canvas==d["canvas_ratio"],"INCOMPATIBLE","svg","canvas_ratio","Actual SVG dimensions/viewBox differ")
        if d["production_line"]=="SKU":
            _need(d["compatibility"]["native_sku"] and root.get("data-production-line")=="SKU",
                  "SKU_NATIVE_TEMPLATE_REQUIRED","compatibility","production_line","MAIN or unnamed layouts cannot stand in for native SKU")
            if production:
                ready=ctx.get("product_ready")
                _need(type(ready) is dict and _text(ready.get("product_id")) and _text(ready.get("sku_id"))
                      and _digest(ready.get("fact_sha256")) and ready["product_id"]==ctx.get("product_id")
                      and ready["sku_id"]==ctx.get("sku_id"),"PRODUCT_READY_REQUIRED","context","product_ready","Explicit matching SKU facts required; no quantities inferred")
        observations=[]
        for field,kind in [("image_slots","image"),("text_slots","text")]:
            for slot in d[field]:
                node=nodes.get(slot["object_id"])
                _need(node is not None and node["kind"]==kind,"SLOT_INCOMPATIBLE","svg",slot["object_id"],"Missing or wrong type of fill object")
                element=node["element"]
                _need(node["transform_chain"]==slot["transform_chain"],"SLOT_INCOMPATIBLE","svg",slot["object_id"],"Transform hierarchy differs")
                for key in (["x","y","width","height"] if kind=="image" else ["x","y"]):
                    _need(_pixel(element.get(key))==slot[key],"SLOT_INCOMPATIBLE","svg",slot["object_id"]+"."+key,"Actual local geometry differs")
                if "document_order" in slot:
                    _need(node["document_order"]==slot["document_order"],"SLOT_INCOMPATIBLE","svg",slot["object_id"],"Document layer differs")
                if kind=="image":
                    _need(re.fullmatch(r"x(?:Min|Mid|Max)Y(?:Min|Mid|Max)(?: meet)?",element.get("preserveAspectRatio","xMidYMid meet")) is not None,
                          "INCOMPATIBLE","svg",slot["object_id"],"Cropping/distorting mode conflicts with non-crop rules")
                    if production and slot["role"]=="PRODUCT":
                        _need(not node["clip_path_chain"] and not node["transform_chain"],"INCOMPATIBLE","svg",slot["object_id"],
                              "Protected product transform/clip needs native render evidence beyond this inspection contract")
                    if not node["transform_chain"]:
                        x,y,w,h=canvas["view_box"]
                        _need(slot["x"]>=x and slot["y"]>=y and slot["x"]+slot["width"]<=x+w
                              and slot["y"]+slot["height"]<=y+h,"INCOMPATIBLE","svg",slot["object_id"],"Untransformed image exceeds actual canvas")
                else:
                    family=next(f["family"] for f in d["font_dependencies"] if f["dependency_id"]==slot["font_dependency_id"])
                    if slot.get("font_binding_mode") in ("MAIN_C03_RUNTIME", "CAROUSEL_LOCAL_REVIEW_RUNTIME"):
                        _need(not production, "TEMPLATE_USE_BLOCKED", "permission", slot["object_id"],
                              "Runtime font placeholder is limited to technical inspection")
                        _need(element.get("font-family") == "sans-serif" and not len(element)
                              and not (element.text or "").strip(),
                              "FONT_REFERENCE_UNBOUND", "svg", slot["object_id"],
                              "Runtime binding requires an empty text node with an explicit sans-serif placeholder")
                    else:
                        _need(family in families and node["font_family"]==family,"FONT_REFERENCE_UNBOUND","svg",slot["object_id"],"Per-object attribute/inherited font binding not proven; no CSS cascade guessed")
                observations.append(dict(slot_id=slot["slot_id"],object_id=slot["object_id"],kind=kind,
                    ancestor_ids=node["ancestors"],transform_chain=node["transform_chain"],document_order=node["document_order"],
                    clip_path=element.get("clip-path"),clip_path_chain=node["clip_path_chain"],geometry_verification="LOCAL_ATTRIBUTES_ONLY"))
        dependencies=[]
        for font in d["font_dependencies"]:
            file=self._dependency(font["file_ref"]);license_file=self._dependency(font["license_ref"])
            dependencies.append(dict(kind="FONT",dependency_id=font["dependency_id"],sha256=file["sha256"],license_sha256=license_file["sha256"],
                license_status=font["license_status"],font_render_validation="NOT_EVALUATED"))
        bindings={dep["uri"]:dep for dep in d["dependency_refs"]}
        for uri in refs:
            if uri.startswith("#"):
                _need(uri[1:] in nodes,"DEPENDENCY_MISSING","dependency",uri,"Missing internal SVG component")
                dependencies.append(dict(kind="INTERNAL",uri=uri));continue
            if uri.startswith("data:"):
                try:
                    header,encoded=uri.split(",",1)
                    _need(header.endswith(";base64"),"DEPENDENCY_INVALID","dependency","data_uri","Only explicit base64 data supported")
                    raw=base64.b64decode(re.sub(r"\s+","",encoded),validate=True)
                except (ValueError,TypeError) as exc:
                    raise TemplateError("DEPENDENCY_INVALID","dependency","data_uri",str(exc)) from exc
                _need(header[5:].split(";",1)[0].lower() in {
                    "image/png","image/jpeg","image/webp","font/ttf","font/otf","font/woff","font/woff2",
                    "application/x-font-ttf","application/font-woff","application/vnd.ms-opentype"},
                    "DEPENDENCY_UNSUPPORTED","dependency","data_uri","Nested SVG/HTML or unknown active data is not accepted")
                _need(len(raw)<=self.__dependency_budget,"DEPENDENCY_TOO_LARGE","dependency","data_uri","Embedded dependency budget exceeded")
                dependencies.append(dict(kind="EMBEDDED",sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw),permission_status=d["permissions"]["embedded_content"]));continue
            parts=urlsplit(uri)
            _need(not parts.scheme and not parts.netloc and not parts.query and not parts.fragment,
                  "DEPENDENCY_UNSUPPORTED","dependency",uri,"No network/machine URI reads")
            dep=bindings.get(uri)
            _need(dep is not None,"DEPENDENCY_MISSING","dependency",uri,"Undeclared relative dependency")
            logical=posixpath.normpath(posixpath.join(posixpath.dirname(d["source_ref"]["relative_path"]),unquote(parts.path)))
            _need(dep["file_ref"]["relative_path"]==logical,"DEPENDENCY_BINDING_MISMATCH","dependency",uri,"Binding must refer to original relative URI, not a replacement file")
            observed=self._dependency(dep["file_ref"])
            dependencies.append(dict(kind="RELATIVE",uri=uri,sha256=observed["sha256"],permission_status=dep["permission_status"]))
        _need(type(image_bindings) in (list,tuple),"REQUEST_INVALID","request","image_bindings","Explicit asset binding sequence required")
        assets=[];bound=set()
        for binding in image_bindings:
            _need(type(binding) is dict and set(binding)=={"slot_id","library_id","asset_id","version","sha256"},
                  "REQUEST_INVALID","request","image_bindings","Asset references are not template IDs")
            slot=next((s for s in d["image_slots"] if s["slot_id"]==binding["slot_id"]),None)
            _need(slot is not None and binding["slot_id"] not in bound,"INCOMPATIBLE","context","image_bindings","Unique declared image slot required")
            bound.add(binding["slot_id"])
            kwargs={}
            if slot["role"] in {"PRODUCT","BRAND_LOGO"}:
                _need(binding["library_id"]=="PRODUCT_ASSET" and _text(ctx.get("product_id")),"PRODUCT_CONTEXT_REQUIRED","context","product_id","Product slot requires exact product asset context")
                kwargs=dict(expected_product_id=ctx["product_id"],expected_sku_id=ctx.get("sku_id"))
            asset=library_refs.inspect_asset_ref(repository=self.__repository,library_id=binding["library_id"],asset_id=binding["asset_id"],
                expected_version=binding["version"],expected_sha256=binding["sha256"],verify_sha=True,**kwargs)
            _need(asset["status"]=="OK","ASSET_BINDING_BLOCKED","context",binding["asset_id"],"Original library inspection did not pass")
            if production:
                record=asset["items"][0]["record"]
                _need(record["usage_permission"] in {"APPROVED","APPROVED_REFERENCE_USE","USER_DESIGNATED_REFERENCE","ALLOW_SCOPE"}
                      and bool(record["usage_scope"]),"PERMISSION_DENIED","permission",binding["asset_id"],"Asset approval/scope remains independent")
            assets.append(asset)
        if production:
            _need(all(s["slot_id"] in bound for s in d["image_slots"] if s["role"] in {"PRODUCT","BRAND_LOGO"}),
                  "PRODUCT_ASSET_BINDING_REQUIRED","context","image_bindings","No product image inferred from template contents")
        self._current()
        return dict(result_version=RESULT_VERSION,status="OK",descriptor=deepcopy(d),template_bytes=payload["bytes"],
                    actual_sha256=payload["sha256"],integrity="MATCH",canvas=canvas,slots=observations,dependencies=dependencies,asset_results=assets,
                    device_id=payload["device_id"],config_sha256=payload["config_sha256"],product_context=ctx,
                    product_fact_verification="NOT_EVALUATED",render_validation="NOT_EXECUTED",
                    authorization="DECLARED_APPROVALS_ONLY" if production else "NOT_EVALUATED",production_authorized=False)
