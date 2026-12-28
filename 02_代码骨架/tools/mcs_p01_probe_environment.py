"""Probe MAIN dependencies, approved font text loading and driver; no browser/engine run."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import importlib.metadata as metadata
import importlib.util


def probe(config_path, output):
    import PIL
    from PIL import ImageFont, features
    import greenlet
    import playwright
    from playwright.sync_api import sync_playwright
    config=json.loads(config_path.read_text(encoding="utf-8"))
    approval=config["approval_ref"]
    if hashlib.sha256(Path(approval["path"]).read_bytes()).hexdigest()!=approval["sha256"]:
        raise ValueError("APPROVAL_RECORD_SHA_MISMATCH")
    grant=json.loads(Path(approval["path"]).read_text(encoding="utf-8"))
    if grant.get("production_or_listing_authorized") is not False:
        raise ValueError("TECH_SCOPE_REQUIRED")
    if grant["grants"]["exact_texts"]["records"]!=config["texts"]["values"]:
        raise ValueError("APPROVED_TEXT_MISMATCH")
    if grant["grants"]["template_registration"]["identities"]!=config["registered_identities"]["values"]:
        raise ValueError("APPROVED_TEMPLATE_IDENTITY_MISMATCH")
    allowed=grant["grants"]["template_font_objects"]["records"]
    for row in config["FontBinding"]:
        mapping={"identity":row["identity"],"weight":row["binding"]["weight"],"font_sha256":row["binding"]["font_sha256"]}
        if mapping not in allowed:raise ValueError("APPROVED_FONT_OBJECT_MISMATCH")
    photo=config["photography_input"]
    if hashlib.sha256(Path(photo["local_path"]).read_bytes()).hexdigest()!=grant["grants"]["photo_input"]["sha256"]:
        raise ValueError("APPROVED_IMAGE_SHA_MISMATCH")
    result={"python":".".join(map(str,sys.version_info[:3])),"pillow":PIL.__version__,
        "freetype":features.version_module("freetype2"),"raqm":features.check_feature("raqm"),
        "playwright":metadata.version("playwright"),"greenlet":metadata.version("greenlet"),
        "pyee_installed":importlib.util.find_spec("pyee") is not None,
        "prefix":sys.prefix,"isolated":bool(sys.flags.isolated),
        "module_files":{"PIL":PIL.__file__,"greenlet":greenlet.__file__,"playwright":playwright.__file__},
        "font_checks":[],"engine_called":False,"browser_launched":False}
    expected={"python":"3.14.7","pillow":"12.3.0","freetype":"2.14.3","raqm":False,
              "playwright":"1.65.3","greenlet":"3.5.6"}
    if any(result[k]!=v for k,v in expected.items()):
        raise ValueError("MAIN_VERSION_MISMATCH")
    if not all(Path(p).resolve().is_relative_to(Path(sys.prefix).resolve()) for p in result["module_files"].values()):
        raise ValueError("MODULE_ORIGIN_MISMATCH")
    text_by_id={r["identity"]["object_id"]:r["text"] for r in config["texts"]["values"]}
    for row in config["FontBinding"]:
        binding=row["binding"];ref=binding["font_source_ref"]
        base=Path(config["root_bindings"][ref["logical_root"]]).resolve()
        font=(base/ref["relative_path"]).resolve()
        if not font.is_relative_to(base) or hashlib.sha256(font.read_bytes()).hexdigest()!=binding["font_sha256"]:
            raise ValueError("FONT_SOURCE_MISMATCH")
        obj=row["identity"]["object_id"];text=text_by_id[obj]
        # Probe glyph loading only; this is not original engine BBox/render validation.
        face=ImageFont.truetype(str(font),24,layout_engine=ImageFont.Layout.BASIC)
        mask=face.getmask(text)
        if mask.getbbox() is None:raise ValueError("EMPTY_TEXT_MASK")
        result["font_checks"].append({"object_id":obj,"text":text,"font_sha256":binding["font_sha256"],
            "weight":binding["weight"],"name":face.getname(),"bbox_at_probe_size_24":face.getbbox(text)})
    result["greenlet_native_switch"]=greenlet.greenlet(lambda:"ok").switch()
    with sync_playwright() as driver:
        result["driver_connected"]=driver.chromium.name=="chromium"
    result["status"]="PASS_PYTHON_DEPENDENCIES_AND_FONT_LOADING_ONLY"
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args();print(json.dumps(probe(a.config,a.output),ensure_ascii=True))
