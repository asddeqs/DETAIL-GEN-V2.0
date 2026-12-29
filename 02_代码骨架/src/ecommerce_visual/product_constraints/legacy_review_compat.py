"""Opt-in migration of independently pinned, synthetic PC02 reviews.

The original review and captured source packet stay immutable. Only native
reader-binding fields in a new local projection change; all claim data is
preserved. The existing evaluator repeats every lock on the current view.
"""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path

from ecommerce_visual.entrypoints.local_product_catalog import _write
from ecommerce_visual.product_constraints.evaluator_r03 import PROFILE, TASKS, MODE, requested_projections
from ecommerce_visual.product_constraints.structure_r02 import PROFILE as STRUCTURE_PROFILE
from ecommerce_visual.product_facts.task_facts_r03 import REVIEW as SKU_PROFILE
from ecommerce_visual.repositories.product.content_fingerprint import calculate_product_fingerprint
from ecommerce_visual.product_facts.content_binding import make_content_binding, verify_content_binding
from ecommerce_visual.repositories.product.reader import ProductSourceReader, ReadEvidence, SourceRef, SourceReadError, strict_json
from ecommerce_visual.repositories.product.sku_source import ProductReadError, canonical, digest, require

VERSION = "pc02-legacy-review-compatibility/1-candidate"
ARCHIVE_VERSION = "pc02-legacy-source-evidence/1-candidate"
REGISTERED_FACT_VERSION = "registered-product-facts/1-candidate"


def issue_registered_fact_confirmation(*, device_binding, registration_ref, master_ref, sku_source_ref, supplement_ref=None):
    """Persist reusable candidate evidence for the exact user-confirmed registration."""
    reader = ProductSourceReader(roots=device_binding["roots"])
    _, registration = _read(reader, registration_ref, "sku-registration/1-candidate")
    master = reader.read_verified(master_ref, expected_version=master_ref.version)
    sku_source = reader.read_verified(sku_source_ref, expected_version=sku_source_ref.version)
    old_master = SourceRef(**registration["base_master_ref"])
    _, original = _read(reader, old_master, old_master.version)
    current = strict_json(master.raw)
    product_id = registration["product_id"]
    color = original.get("sales_color", original.get("color"))
    require(registration.get("decision") == "REGISTER_SKU_IDENTIFIERS"
            and registration.get("formal_release") is False
            and type(registration.get("owner_authorization")) is dict
            and original["product_id"] == current["product_id"] == product_id
            and type(color) is str and color == current.get("color")
            and bool(registration.get("skus")),
            "LEGACY_REVIEW_SOURCE_MISMATCH", "registration", "Confirmed registration and current master required")
    product = calculate_product_fingerprint(product_id=product_id, master_evidence=master)
    sku_facts = {}
    for row in registration["skus"]:
        sku_id = row["sku_id"]
        selected = calculate_product_fingerprint(product_id=product_id, master_evidence=master,
            sku_id=sku_id, sku_evidence=sku_source)
        spec = selected["identity"]["sku"]["specification"]
        require(sku_id not in sku_facts and spec["task_scope"] is None
                and (spec["size_or_spec"], spec["color"], spec["packaging"]["pieces_per_sales_unit"],
                     spec["packaging"]["sales_unit_label"]) ==
                    (row["size"], row["color"], row["piece_count"], row["display_name"])
                and row["color"] == color,
                "LEGACY_REVIEW_SOURCE_MISMATCH", "registration", "Registered SKU facts changed")
        sku_facts[sku_id] = dict(fingerprint=selected["fingerprint"], specification=spec)
    body = dict(version=REGISTERED_FACT_VERSION, mode=MODE, product_id=product_id,
        registration_ref=asdict(registration_ref), master_ref=asdict(master_ref),
        product_fingerprint=product["fingerprint"], facts={"color": color},
        skus=sku_facts, production_authorized=False)
    if supplement_ref is not None:
        _, supplement = _read(reader, supplement_ref, "registered-product-supplement/1-candidate")
        require(supplement["product_id"] == product_id and supplement["master_ref"] == asdict(master_ref)
                and supplement["production_authorized"] is False
                and set(supplement["facts"]) == {"structure", "materials", "component_colors"}
                and all(current.get(key) == supplement["facts"][key]
                        for key in ("structure", "materials", "component_colors")),
                "LEGACY_REVIEW_SOURCE_MISMATCH", "supplement", "Supplement must match current master")
        body["supplement_ref"] = asdict(supplement_ref)
        body["facts"].update(supplement["facts"])
    root = Path(device_binding["roots"]["PRODUCT_ROOT"]).resolve()
    directory = "商品事实确认候选/" + digest(body)
    return _project(reader, root, directory, "registration-facts", REGISTERED_FACT_VERSION, canonical(body))


def project_registered_fact_review(*, view, pc01_receipt, device_binding, confirmation_ref,
                                   task_type, proposal=None):
    """Use independently pinned registered facts without inheriting a prior Run approval."""
    reader = ProductSourceReader(roots=device_binding["roots"])
    raw, confirmed = _read(reader, confirmation_ref, REGISTERED_FACT_VERSION)
    view.verify_current()
    packet = view.source.to_dict()
    context = packet["context"]
    work_order = pc01_receipt["task_context"]
    require(confirmed.get("mode") == MODE and confirmed.get("production_authorized") is False
            and confirmed.get("product_id") == context["product_id"] == work_order["product_id"]
            and pc01_receipt["source_digest"] == view.source.digest
            and context["sku_id"] == work_order["sku_id"]
            and context["task_scope"] == {key: work_order[key] for key in ("task_id", "run_id")},
            "LEGACY_REVIEW_WORK_ORDER_MISMATCH", "registration", "Exact current work order required")
    registration_ref = SourceRef(**confirmed["registration_ref"])
    reader.read_verified(registration_ref, expected_version=registration_ref.version)
    master = _source_evidence(packet, "MASTER")
    fingerprint = calculate_product_fingerprint(product_id=context["product_id"], master_evidence=master)
    require(fingerprint["fingerprint"] == confirmed["product_fingerprint"]
            and confirmed["master_ref"] == context["master_ref"],
            "LEGACY_REVIEW_SOURCE_MISMATCH", "registration", "Product changed; review required")
    facts = dict(confirmed["facts"])
    require(strict_json(master.raw).get("color") == facts["color"],
            "LEGACY_REVIEW_SOURCE_MISMATCH", "registration", "Confirmed color changed")
    sku_id = context["sku_id"]
    if sku_id is not None:
        saved = confirmed["skus"].get(sku_id)
        sku_data = _source_evidence(packet, "SKU")
        selected = calculate_product_fingerprint(product_id=context["product_id"], master_evidence=master,
            sku_id=sku_id, sku_evidence=sku_data, task_scope=context["task_scope"])
        require(saved is not None and saved["fingerprint"] == selected["fingerprint"]
                and saved["specification"] == selected["identity"]["sku"]["specification"],
                "LEGACY_REVIEW_SOURCE_MISMATCH", "registration", "SKU changed or was not confirmed")
        spec = saved["specification"]
        facts.update(sku_id=sku_id, size_or_spec=spec["size_or_spec"],
            color=spec["color"], pieces_per_sales_unit=spec["packaging"]["pieces_per_sales_unit"],
            sales_spec=spec["packaging"]["sales_unit_label"])
    supplement_ref = confirmed.get("supplement_ref")
    if supplement_ref is not None:
        _, supplement = _read(reader, SourceRef(**supplement_ref), "registered-product-supplement/1-candidate")
        require(supplement["master_ref"] == context["master_ref"]
                and supplement["product_id"] == context["product_id"]
                and supplement["production_authorized"] is False
                and set(supplement["facts"]) == {"structure", "materials", "component_colors"}
                and all(facts[key] == supplement["facts"][key] == strict_json(master.raw).get(key)
                        for key in ("structure", "materials", "component_colors")),
                "LEGACY_REVIEW_SOURCE_MISMATCH", "supplement", "Supplement changed")
    available = {"colors"}
    if supplement_ref is not None:
        available.update(("structure", "materials"))
    if sku_id is not None and task_type in ("SKU_SINGLE", "SKU_PAIR"):
        available.add("specification")
    projections = requested_projections(task_type, proposal) or TASKS.get(task_type, ())
    missing = sorted(set(projections) - available)
    evidence = dict(status="PARTIAL_CONFIRMED_FACTS" if missing else "PROJECTED_FOR_LOCAL_REEVALUATION",
        confirmation_ref=asdict(confirmation_ref), registration_ref=asdict(registration_ref), work_order=work_order,
        confirmed_facts=facts, missing_projections=missing,
        authorization_inherited=False, production_ready=False)
    require(reader.read_verified(confirmation_ref, expected_version=REGISTERED_FACT_VERSION).raw == raw,
            "LEGACY_REVIEW_CHANGED", "registration", "Confirmation changed")
    if supplement_ref is not None:
        evidence["supplement_ref"] = supplement_ref
    if missing:
        return None, evidence
    root = Path(device_binding["roots"]["PRODUCT_ROOT"]).resolve()
    directory = "PC02审阅兼容候选/" + digest(dict(confirmation=asdict(confirmation_ref),
        work_order=work_order, source_digest=view.source.digest, task_type=task_type,
        **({"projections": projections} if projections != TASKS.get(task_type, ()) else {})))
    plan = dict(version=PROFILE, mode=MODE, context=context, task_type=task_type, source_digest=view.source.digest)
    if "structure" in projections:
        nested_structure = dict(version=STRUCTURE_PROFILE, mode=MODE, context=context,
            source_digest=view.source.digest, structure=facts["structure"],
            criticality={key: True for key in facts["structure"]["components"]})
        plan["structure_ref"] = asdict(_project(reader, root, directory, "structure-review",
            STRUCTURE_PROFILE, canonical(nested_structure)))
    if "materials" in projections:
        plan["materials"] = facts["materials"]
    if "colors" in projections:
        plan["colors"] = {"base": facts["color"]}
        if supplement_ref is not None:
            plan["colors"]["zones"] = facts["component_colors"]
        if sku_id is not None:
            plan["colors"]["sku"] = facts["color"]
    if "specification" in projections:
        values = {key: facts[key] for key in ("sku_id", "size_or_spec", "color", "pieces_per_sales_unit", "sales_spec")}
        values["product_id"] = context["product_id"]
        attributes = {key: dict(attribute=key, value=value, applicable=True, method="DOCUMENT_REVIEW",
            source_ref=context["master_ref"] if key == "product_id" else packet["sku"]["source"])
            for key, value in values.items()}
        nested = dict(version=SKU_PROFILE, mode=MODE, task=task_type, product_id=context["product_id"],
            sku_id=sku_id, task_scope=context["task_scope"], source_digest=view.source.digest, attributes=attributes)
        plan["sku_review_ref"] = asdict(_project(reader, root, directory, "sku-review", SKU_PROFILE, canonical(nested)))
    ref = _project(reader, root, directory, "review", PROFILE, canonical(plan))
    view.verify_current()
    return ref, evidence | {"projected_review": asdict(ref)}


def verify_registered_fact_current(device_binding, evidence):
    """Recheck the independent confirmation and registration after evaluation."""
    reader = ProductSourceReader(roots=device_binding["roots"])
    keys = ("confirmation_ref", "registration_ref", "supplement_ref") if "supplement_ref" in evidence else ("confirmation_ref", "registration_ref")
    for key in keys:
        ref = SourceRef(**evidence[key])
        reader.read_verified(ref, expected_version=ref.version)


@dataclass(frozen=True)
class LegacyReviewBinding:
    review_ref: SourceRef
    source_ref: SourceRef


def validate_legacy_bindings(bindings, review_pins):
    require(type(bindings) is frozenset and all(type(item) is LegacyReviewBinding
            and type(item.review_ref) is SourceRef and item.review_ref in review_pins
            and item.review_ref.version==PROFILE and type(item.source_ref) is SourceRef
            and item.source_ref.version==ARCHIVE_VERSION for item in bindings),
            "LEGACY_REVIEW_PINS_INVALID", "legacy", "Review host must independently pin review and source archive")
    require(len({item.review_ref for item in bindings})==len(bindings),
            "LEGACY_REVIEW_PINS_INVALID", "legacy", "One source archive per original review")


def _read(reader, ref, version):
    raw=reader.read_verified(ref,expected_version=version).raw
    obj=strict_json(raw,ref.relative_path)
    require(obj.get("version")==version, "LEGACY_REVIEW_VERSION_MISMATCH", ref.relative_path, "Wrong source version")
    return raw,obj


def _source_evidence(packet, name):
    record=packet["originals"][name]
    ref=SourceRef(**record["source_ref"])
    raw=bytes.fromhex(record["raw_hex"])
    require(sha256(raw).hexdigest()==ref.sha256, "LEGACY_SOURCE_BYTES_CHANGED", name, "Archived raw bytes differ")
    return ReadEvidence(ref,raw,ref.sha256)


def _top_level_patch(raw, replacements):
    """Rewrite JSON binding values while preserving untouched number lexemes."""
    strict_json(raw)
    text=raw.decode("utf-8-sig")
    decoder=json.JSONDecoder()
    index=0
    def skip():
        nonlocal index
        while index<len(text) and text[index] in " \t\r\n":
            index+=1
    skip()
    require(text[index]=="{", "LEGACY_REVIEW_INVALID", "review", "Object required")
    index+=1
    edits=[]
    skip()
    while text[index]!="}":
        key,index=decoder.raw_decode(text,index)
        skip()
        require(text[index]==":", "LEGACY_REVIEW_INVALID", "review", "Invalid field")
        index+=1
        skip()
        start=index
        _,index=decoder.raw_decode(text,index)
        if key in replacements:
            edits.append((start,index,canonical(replacements[key]).decode("utf-8"),key))
        skip()
        if text[index]=="}":
            break
        index+=1
        skip()
    require({x[3] for x in edits}==set(replacements), "LEGACY_REVIEW_FIELDS_MISSING", "review", "Binding fields must already exist")
    for start,end,value,_ in reversed(edits):
        text=text[:start]+value+text[end:]
    return text.encode("utf-8")


def _project(reader, root, directory, name, version, raw):
    relative=f"{directory}/{name}.json"
    path=root/relative
    require(path.resolve().is_relative_to(root), "LEGACY_REVIEW_PATH_INVALID", relative, "Projection outside product root")
    ref=SourceRef("PRODUCT_ROOT",relative,_write(path,raw),version)
    require(reader.read_verified(ref,expected_version=version).raw==raw,
            "LEGACY_REVIEW_PROJECTION_CHANGED", relative, "Projection readback differs")
    return ref


def _project_legacy_review(*, view, pc01_receipt, device_binding, binding, task_type, expected_content_binding):
    """Return a projected native reference and an immutable provenance record."""
    require(expected_content_binding is not None, "LEGACY_CONTENT_BINDING_REQUIRED", "legacy",
            "Independent portable work-order content binding required")
    verify_content_binding(expected_content_binding,pc01_receipt["content_binding"])
    require(type(binding) is LegacyReviewBinding, "LEGACY_REVIEW_PINS_INVALID", "legacy", "Explicit host pin required")
    require(task_type in TASKS, "LEGACY_REVIEW_TASK_MISMATCH", "legacy", "Supported task profile required")
    view.verify_current()
    current=view.source.to_dict()
    current_context=current["context"]
    require(current["mode"]==MODE and current["device_binding_sha256"]==digest(device_binding),
            "LEGACY_REVIEW_SCOPE_INVALID", "legacy", "Current isolated read binding required")
    reader=ProductSourceReader(roots=device_binding["roots"])
    archive_raw, old_archive=_read(reader,binding.source_ref,ARCHIVE_VERSION)
    review_raw, old_review=_read(reader,binding.review_ref,PROFILE)
    require(set(old_archive)=={"version","review_ref","task_context","source_packet"}
            and old_archive["review_ref"]==asdict(binding.review_ref)
            and old_archive["task_context"]==pc01_receipt["task_context"],
            "LEGACY_REVIEW_WORK_ORDER_MISMATCH", "legacy", "Archive must match the independently pinned review and work order")
    old=old_archive["source_packet"]
    old_context=old["context"]
    old_digest=digest(old)
    require(old.get("mode")==MODE and old_review.get("mode")==MODE
            and old_review.get("source_digest")==old_digest and old_review.get("context")==old_context
            and old_review.get("task_type")==task_type,
            "LEGACY_REVIEW_SOURCE_MISMATCH", "legacy", "Original review does not bind archived source")
    require(all(old_context.get(k)==current_context.get(k) for k in ("product_id","sku_id","task_scope")),
            "LEGACY_REVIEW_WORK_ORDER_MISMATCH", "legacy", "Original product, SKU or task changed")
    old_master=_source_evidence(old,"MASTER")
    old_sku=_source_evidence(old,"SKU") if old_context["sku_id"] is not None else None
    require(asdict(old_master.source)==old_context["master_ref"]
            and (old_sku is None or asdict(old_sku.source)==old["sku"]["source"]),
            "LEGACY_REVIEW_SOURCE_MISMATCH", "legacy", "Old source references do not match the captured originals")
    require(strict_json(old_master.raw)==old["product"]["source_payload"],
            "LEGACY_REVIEW_SOURCE_MISMATCH", "master", "Captured master payload differs from original bytes")
    old_product=calculate_product_fingerprint(product_id=old_context["product_id"],master_evidence=old_master)
    old_selected=calculate_product_fingerprint(product_id=old_context["product_id"],master_evidence=old_master,
        sku_id=old_context["sku_id"],sku_evidence=old_sku,task_scope=old_context["task_scope"]) if old_sku else None
    if old_selected is not None:
        selected = old_selected["identity"]["sku"]["specification"]
        require(all(old["sku"].get(key)==value for key,value in selected.items()),
                "LEGACY_REVIEW_SOURCE_MISMATCH", "sku", "Captured SKU differs from original selected row")
    old_binding=make_content_binding(old_archive["task_context"],dict(version=old_product["version"],
        product_sha256=old_product["fingerprint"],sku_sha256=old_selected["fingerprint"] if old_selected else None))
    verify_content_binding(expected_content_binding,old_binding)

    # Parent and nested original records must be checked before writing any projection.
    projections=[]
    replacements=dict(source_digest=view.source.digest,context=current_context)
    for projection in TASKS[task_type]:
        if projection not in ("structure","specification"):
            continue
        key,version=("structure_ref",STRUCTURE_PROFILE) if projection=="structure" else ("sku_review_ref",SKU_PROFILE)
        ref=SourceRef(**old_review[key])
        raw,nested=_read(reader,ref,version)
        require(nested.get("mode")==MODE and nested.get("source_digest")==old_digest,
                "LEGACY_NESTED_REVIEW_MISMATCH", key, "Nested review belongs to another source")
        update=dict(source_digest=view.source.digest)
        if projection=="structure":
            require(nested.get("context")==old_context, "LEGACY_NESTED_REVIEW_MISMATCH", key, "Wrong structure context")
            update["context"]=current_context
        else:
            require(nested.get("task")==task_type and nested.get("product_id")==old_context["product_id"]
                    and nested.get("sku_id")==old_context["sku_id"] and nested.get("task_scope")==old_context["task_scope"]
                    and type(nested.get("attributes")) is dict and nested.get("partial_sku_ref") is None,
                    "LEGACY_NESTED_REVIEW_MISMATCH", key, "Wrong or unsupported SKU review")
            # The shared SKU file may have changed only for unrelated SKU rows.
            # Rebind only exact old MASTER/SKU source references after the content match.
            attrs=nested["attributes"]
            updated={}
            for name,proof in attrs.items():
                require(type(proof) is dict,"LEGACY_NESTED_REVIEW_MISMATCH",name,"Attribute proof must be an object")
                item=dict(proof)
                if proof.get("source_ref")==asdict(old_master.source):
                    item["source_ref"]=current_context["master_ref"]
                elif old_sku is not None and proof.get("source_ref")==asdict(old_sku.source):
                    item["source_ref"]=current["sku"]["source"]
                updated[name]=item
            if updated!=attrs:
                update["attributes"]=updated
        projections.append((key,ref,raw,version,_top_level_patch(raw,update)))

    # Recheck original pins and live source before publishing derived read bindings.
    require(reader.read_verified(binding.source_ref,expected_version=ARCHIVE_VERSION).raw==archive_raw
            and reader.read_verified(binding.review_ref,expected_version=PROFILE).raw==review_raw,
            "LEGACY_REVIEW_CHANGED", "legacy", "Original evidence changed")
    for _,ref,raw,version,_ in projections:
        require(reader.read_verified(ref,expected_version=version).raw==raw,
                "LEGACY_REVIEW_CHANGED", ref.relative_path, "Original nested evidence changed")
    view.verify_current()
    root=Path(device_binding["roots"]["PRODUCT_ROOT"]).resolve()
    directory="PC02审阅兼容候选/"+digest(dict(version=VERSION,review=asdict(binding.review_ref),
        archive=asdict(binding.source_ref),current_source=view.source.digest,content=expected_content_binding))
    details=[]
    for key,ref,_,version,raw in projections:
        projected=_project(reader,root,directory,key,version,raw)
        replacements[key]=asdict(projected)
        details.append(dict(original=asdict(ref),projected=asdict(projected)))
    ref=_project(reader,root,directory,"review",PROFILE,_top_level_patch(review_raw,replacements))
    return ref,dict(version=VERSION,status="PROJECTED_FOR_LOCAL_REEVALUATION",
        original_review=asdict(binding.review_ref),source_archive=asdict(binding.source_ref),
        projected_review=asdict(ref),nested=details,original_source_digest=old_digest,
        current_source_digest=view.source.digest,content_binding=expected_content_binding,
        authorization_inherited=False,production_ready=False)


def project_legacy_review(**arguments):
    """Fail closed on malformed archive or review input at the public boundary."""
    try:
        return _project_legacy_review(**arguments)
    except (ProductReadError, SourceReadError):
        raise
    except (KeyError, TypeError, ValueError, OSError, IndexError) as error:
        raise ProductReadError(getattr(error, "code", "LEGACY_REVIEW_INVALID"), "legacy",
                               "Malformed or unavailable legacy evidence", {"detail": str(error)}) from error


def verify_original_review_current(device_binding, migration):
    """Recheck the original pins after native evaluation of the projection."""
    reader = ProductSourceReader(roots=device_binding["roots"])
    refs = [migration["original_review"], migration["source_archive"]]
    refs.extend(row["original"] for row in migration["nested"])
    for value in refs:
        ref = SourceRef(**value)
        reader.read_verified(ref, expected_version=ref.version)


def capture_legacy_review_archive(*, view, pc01_receipt, review_ref, review_pins, device_binding):
    """Capture an old review's original live source before relocating it.

    The returned document still needs an independently retained host pin.
    A current view on a different device cannot manufacture the old source.
    """
    require(type(review_pins) is frozenset and review_ref in review_pins
            and type(review_ref) is SourceRef and review_ref.version==PROFILE,
            "LEGACY_REVIEW_PINS_INVALID", "legacy", "Original review must be independently pinned")
    view.verify_current()
    packet=view.source.to_dict()
    context=pc01_receipt["task_context"]
    require(packet["device_binding_sha256"]==digest(device_binding) and packet["mode"]==MODE
            and pc01_receipt["source_digest"]==view.source.digest
            and context["product_id"]==packet["context"]["product_id"]
            and context["sku_id"]==packet["context"]["sku_id"]
            and {key:context[key] for key in ("task_id","run_id")}==packet["context"]["task_scope"],
            "LEGACY_REVIEW_SOURCE_MISMATCH", "legacy", "Original live work-order evidence required")
    reader=ProductSourceReader(roots=device_binding["roots"])
    _,review=_read(reader,review_ref,PROFILE)
    require(review.get("mode")==MODE and review.get("source_digest")==view.source.digest
            and review.get("context")==packet["context"],
            "LEGACY_REVIEW_SOURCE_MISMATCH", "legacy", "Current source is not the source originally reviewed")
    view.verify_current()
    return dict(version=ARCHIVE_VERSION,review_ref=asdict(review_ref),task_context=context,source_packet=packet)
