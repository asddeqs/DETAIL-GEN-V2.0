"""PC04 DETAIL archive identity adapter for the native batch/child contract.

Supports the existing offline synthetic DETAIL archive. Real native render
receipts need their own approved adapter; historical delivery is evidence only.
"""
from dataclasses import dataclass
from pathlib import Path
import re

from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.quality.engine_r01.core import canonical, sha, _snapshot
from ecommerce_visual.quality.engine_r01.profiles import DETAIL_QA_PROFILE
from ecommerce_visual.repositories.product.reader import strict_json

VERSION = "pc04-detail-identity/1-candidate"
SCOPE = "SYNTHETIC_TEST_ONLY"
LIMIT = 32 * 1024 * 1024


@dataclass(frozen=True)
class DetailChildIdentity:
    slot: str
    task_id: str
    run_id: str


@dataclass(frozen=True)
class DetailOutputIdentity:
    product_id: str
    batch_id: str
    slot: str
    children: tuple[DetailChildIdentity, ...]


def _object(pin, label):
    return strict_json(_pinned_bytes(pin, LIMIT, label))


def _array(pin, label):
    raw = _pinned_bytes(pin, LIMIT, label).removeprefix(b"\xef\xbb\xbf")
    rows = strict_json(b'{"rows":' + raw + b"}")["rows"]
    _require(type(rows) is list and all(type(r) is dict for r in rows),
             "PC04_DETAIL_ARTIFACTS_INVALID", label)
    return rows


def _single(rows, slot):
    selected = [row for row in rows if row.get("slot_id") == slot]
    _require(len(selected) == 1, "PC04_DETAIL_SLOT_MISMATCH", slot)
    return selected[0]


def verify_detail_output_identity(*, expected_identity, artifacts_pin, receipt_pin, handoff_pins,
                                  image_path, expected_output_sha256):
    """Verify original batch identity, ordered child handoffs, receipt and PNG."""
    _require(type(expected_identity) is DetailOutputIdentity,
             "PC04_DETAIL_IDENTITY_REQUIRED", "Native DETAIL batch and child identity required")
    identity = expected_identity
    _require(all(type(x) is str and bool(x.strip()) for x in (identity.product_id, identity.batch_id, identity.slot))
             and (identity.slot == "LONG" or re.fullmatch(r"M[0-9]{2}", identity.slot) is not None)
             and type(identity.children) is tuple and bool(identity.children)
             and all(type(c) is DetailChildIdentity and all(type(x) is str and x.strip()
                     for x in (c.slot,c.task_id,c.run_id)) for c in identity.children),
             "PC04_DETAIL_IDENTITY_INVALID", "Invalid batch or child identity")
    rows = _array(artifacts_pin, "DETAIL artifacts")
    item = _single(rows, identity.slot)
    receipt = _object(receipt_pin, "DETAIL historical receipt")
    _require(receipt.get("report_sha256") == sha(canonical({k:v for k,v in receipt.items() if k!="report_sha256"})),
             "PC04_DETAIL_RECEIPT_DIGEST_MISMATCH", "Historical receipt body changed")
    _require(receipt.get("delivery_status") == "COMMITTED" and receipt.get("publication_authorized") is False
             and isinstance(receipt.get("authorization"),dict) and receipt["authorization"].get("approved_by")==SCOPE,
             "PC04_DETAIL_RECEIPT_SCOPE_INVALID", "Existing synthetic receipt required")
    for source in (item,receipt):
        _require(source.get("product_id")==identity.product_id and source.get("task_id")==identity.batch_id
                 and source.get("production_line")=="DETAIL",
                 "PC04_DETAIL_BATCH_MISMATCH", "Wrong product, batch or production line")
    _require(item.get("sku_id") is None and receipt.get("sku_id")==[],
             "PC04_DETAIL_SKU_MISMATCH", "Native DETAIL batch has no sales SKU")
    _require(item.get("scope")==SCOPE and item.get("origin")=="SYNTHETIC_FILE_NO_HOST" and item.get("role")=="IMAGE",
             "PC04_DETAIL_SCOPE_INVALID", "Only existing synthetic archive supported")
    member = _single(receipt["asset_list"], identity.slot)
    _require(all(item.get(k)==member.get(k) for k in ("asset_id","slot_id","sequence","role","sku_id"))
             and item.get("output_sha256")==member.get("sha256")==expected_output_sha256,
             "PC04_DETAIL_OUTPUT_MISMATCH", "Artifact and historical receipt differ")
    links = item["handoffs"]
    children = identity.children
    _require(len(links)==len(children)==len(handoff_pins)==len(item["child_tasks"])==len(item["input_hashes"])
             and len({c.task_id for c in children})==len(children)
             and len({c.run_id for c in children})==len(children),
             "PC04_DETAIL_CHILDREN_MISMATCH", "Child counts or identities differ")
    slots = [c.slot for c in children]
    if identity.slot == "LONG":
        pages = sorted((row for row in rows if row.get("slot_id")!="LONG"), key=lambda row:row["sequence"])
        _require(slots==[f"M{i:02d}" for i in range(1,len(pages)+1)]
                 and slots==[row["slot_id"] for row in pages]
                 and all(page["product_id"]==identity.product_id and page["task_id"]==identity.batch_id
                         and page["handoffs"]==[links[i]] and page["child_tasks"]==[children[i].task_id]
                         and page["input_hashes"]==[item["input_hashes"][i]] for i,page in enumerate(pages)),
                 "PC04_DETAIL_LONG_ORDER_MISMATCH", "Long image lineage must cover every original page in order")
    else:
        _require(slots==[identity.slot], "PC04_DETAIL_CHILD_SLOT_MISMATCH", "Page must refer to its own child")

    child_records = []
    dimensions = []
    for index,(child,link,pin) in enumerate(zip(children,links,handoff_pins)):
        handoff = _object(pin, "DETAIL child handoff")
        _require(pin.sha256==link["sha256"], "PC04_DETAIL_HANDOFF_MISMATCH", child.slot)
        ctx = handoff["context"]
        _require(handoff.get("scope")==ctx.get("scope")==SCOPE and handoff.get("production_authorized") is False
                 and ctx.get("production_authorized") is False and handoff.get("compiled_prompt") is None
                 and handoff.get("host_status")=="IMAGEGEN_NOT_RELEASED",
                 "PC04_DETAIL_HANDOFF_SCOPE_INVALID", child.slot)
        _require(ctx.get("batch_id")==identity.batch_id and ctx.get("product_id")==identity.product_id
                 and ctx.get("production_line")=="DETAIL" and ctx.get("sku_id") is None
                 and ctx.get("slot_id")==child.slot and ctx.get("run_id")==child.run_id
                 and ctx.get("task_id")==child.task_id==item["child_tasks"][index]
                 and ctx.get("expected_order")==int(child.slot[1:]),
                 "PC04_DETAIL_CHILD_IDENTITY_MISMATCH", child.slot)
        digest = sha(canonical({k:v for k,v in ctx.items() if k!="input_sha256"}))
        _require(digest==ctx["input_sha256"]==item["input_hashes"][index],
                 "PC04_DETAIL_INPUT_MISMATCH", child.slot)
        size = ctx["output_spec"]["dimensions"]
        _require(ctx["output_spec"]["format"]=="PNG" and type(size) is list and len(size)==2
                 and all(type(v) is int and v>0 for v in size),
                 "PC04_DETAIL_DIMENSIONS_INVALID", child.slot)
        dimensions.append(size)
        child_records.append(dict(slot=child.slot,task_id=child.task_id,run_id=child.run_id,
                                  input_sha256=digest,handoff_sha256=pin.sha256))
    _require(len({size[0] for size in dimensions})==1,
             "PC04_DETAIL_DIMENSIONS_INVALID", "Child widths differ")
    expected_size = [dimensions[0][0],sum(size[1] for size in dimensions)]
    path = Path(image_path)
    _require(path.is_absolute(), "PC04_IMAGE_PATH_INVALID", "Explicit local image path required")
    asset = dict(asset_id=item["asset_id"],slot_id=identity.slot,product_id=identity.product_id,
                 sku_id=None,image_path=str(path))
    snapshot = _snapshot(asset, DETAIL_QA_PROFILE)
    _require(snapshot["raw"] is not None, "PC04_IMAGE_UNAVAILABLE", str(snapshot["read_error"]))
    _require(snapshot["input_sha256"]==expected_output_sha256, "PC04_IMAGE_SHA_MISMATCH", "Wrong PNG")
    _require(snapshot["integrity"] and snapshot["format"]=="PNG" and snapshot["size"]==expected_size,
             "PC04_DETAIL_IMAGE_INVALID", "PNG decode or frozen dimensions differ")
    # The long image has ordered child runs, with no separate historical Run ID.
    projected = dict(product_id=identity.product_id,task_id=identity.batch_id,module="DETAIL",slot=identity.slot,
                     sku_id=None,run_id=children[0].run_id if identity.slot!="LONG" else None)
    return dict(version=VERSION,status="IDENTITY_MATCH",identity=projected,children=child_records,
                output_sha256=expected_output_sha256,artifacts_sha256=artifacts_pin.sha256,
                receipt_sha256=receipt_pin.sha256,asset_id=item["asset_id"],image_size=expected_size,
                scope=SCOPE,host_authenticated=False,product_facts_verified=False,qa_passed=False,
                delivery_authorized=False,production_ready=False)

