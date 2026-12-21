"""Run PC01 before the daily MAIN-01 Codex ImageGen handoff."""

import json
from hashlib import sha256
from pathlib import Path

from ecommerce_visual.entrypoints.main_imagegen_handoff import (
    _encode, _publish_once, main_imagegen_review_binding, prepare_main_imagegen, FULL_SCENE_TEMPLATE_ID,
)
from ecommerce_visual.entrypoints.main_pc01_assembly import read_with_local_assembly
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity


HOST_VERSION = "main-imagegen-pc01-host/1-candidate"
PRODUCT_HOST_VERSION = "main-imagegen-pc01-host/2-product-only-candidate"


def _product_only_context(identity):
    if (identity.module, identity.slot) != ("MAIN", "MAIN-01"):
        raise TaskError("MAIN_IMAGEGEN_SLOT_INVALID", "Expected MAIN-01")
    return dict(product_id=identity.product_id, sku_id=None, production_line="MAIN",
                task_id=identity.task_id, run_id=identity.run_id)


def _read_product_only_pc01(identity, catalog, expected_content_binding=None):
    from ecommerce_visual.entrypoints.product_pc01 import open_product_pc01

    context = _product_only_context(identity)
    try:
        view, receipt = open_product_pc01(config_path=Path(catalog["path"]),
            config_sha256=catalog["sha256"], product_id=identity.product_id,
            sku_id=None, task_context=context, expected_content_binding=expected_content_binding)
    except ValueError as error:
        raise TaskError(getattr(error, "code", "MAIN_PC01_SOURCE_INVALID"), str(error)) from error
    facts = {fact["attribute"]: fact["authoritative_value"] for fact in receipt["facts"]}
    return dict(source_digest=receipt["source_digest"], repository_snapshot_id=receipt["pc01_repository_snapshot"],
                source_authority=receipt["source_mode"], facts=facts,
                content_binding=receipt["content_binding"],
                master_ref=view.identity_lock.to_dict()["master_ref"])


def bind_product_only_main_order(*, config_path, config_sha256, identity, host_path):
    """Persist an independently reread product-level MAIN host; no approval is issued."""
    catalog = dict(path=str(Path(config_path).resolve()), sha256=config_sha256)
    source = _read_product_only_pc01(identity, catalog)
    host = dict(version=PRODUCT_HOST_VERSION, product_catalog=catalog,
                expected_content_binding=source["content_binding"],
                order=dict(identity=identity.to_dict(), sales_sku_id=None, master_ref=source["master_ref"]))
    raw = _encode(host)
    _publish_once(Path(host_path), raw)
    return dict(source, host_sha256=sha256(raw).hexdigest(), identity=identity.to_dict(),
                production_authorized=False)


def check_daily_main_pc01(*, request, host_path, host_sha256, photo_catalog_path=None, photo_catalog_sha256=None):
    """Check the requested product and SKU against the trusted order and live PC01 view."""
    raw_host = Path(host_path).read_bytes()
    if sha256(raw_host).hexdigest() != host_sha256:
        raise TaskError("MAIN_PC01_HOST_CHANGED", "The trusted PC01 configuration changed")
    host = json.loads(raw_host)
    product_only = (type(host) is dict and host.get("version") == PRODUCT_HOST_VERSION
                    and set(host) == {"version", "product_catalog", "expected_content_binding", "order"})
    legacy = (type(host) is dict and host.keys() - {"pc01_assembly"} == {
            "version", "device_binding", "descriptor_ref", "sku_source_ref", "sku_authority_ref",
            "sku_master_binding_ref", "order",
    } and host["version"] == HOST_VERSION)
    if not (product_only or legacy):
        raise TaskError("MAIN_PC01_HOST_INVALID", "Expected the pinned MAIN PC01 configuration")

    identity = TaskIdentity(**request["identity"])
    compiled_task = request["compiled"]["task"]
    approved_order = host["order"]
    approved_identity = approved_order["identity"]
    approved_sku = approved_order["sales_sku_id"]
    if identity.product_id != approved_identity["product_id"] or compiled_task["product_id"] != identity.product_id:
        raise TaskError("MAIN_PC01_PRODUCT_MISMATCH", "The product differs from the trusted MAIN order")
    if compiled_task.get("sku_id") != approved_sku:
        raise TaskError("MAIN_PC01_SKU_MISMATCH", "The sales SKU differs from the trusted MAIN order")
    if identity.to_dict() != approved_identity:
        raise TaskError("MAIN_PC01_TASK_MISMATCH", "The Task and Run must match the trusted MAIN order")
    binding = main_imagegen_review_binding(identity, request["compiled"])
    if product_only:
        if (approved_sku is not None or type(host["product_catalog"]) is not dict
                or set(host["product_catalog"]) != {"path", "sha256"}
                or type(host["expected_content_binding"]) is not dict):
            raise TaskError("MAIN_PC01_HOST_INVALID", "Expected pinned product-only identity and catalog")
        catalog = dict(host["product_catalog"])
        catalog["path"] = str((Path(host_path).resolve().parent / catalog["path"]).resolve())
        source = _read_product_only_pc01(identity, catalog, host["expected_content_binding"])
        if source["master_ref"] != approved_order["master_ref"]:
            raise TaskError("MAIN_PC03_MASTER_REF_MISMATCH", "Product master differs from the pinned MAIN order")
    else:
        source = read_with_local_assembly(host) if "pc01_assembly" in host else _read_pc01(host)
    checked = dict(source, status="PC01_IDENTITY_MATCH", identity=identity.to_dict(), sales_sku_id=approved_sku,
                   host_sha256=host_sha256, prompt_sha256=binding["prompt_sha256"], production_authorized=False)
    if (photo_catalog_path is None) != (photo_catalog_sha256 is None):
        raise TaskError("PHOTO_CATALOG_REQUIRED", "Supply both the product asset catalog and its SHA256")
    if photo_catalog_path is not None:
        if product_only:
            from ecommerce_visual.entrypoints.product_asset_query import query_product_assets

            refs = [ref for ref in binding["references"] if ref["role"] == "product"]
            if len(refs) != 1:
                raise TaskError("MAIN_PRODUCT_PHOTO_MISMATCH", "Expected one selected product reference")
            ref = refs[0]
            context = dict(_product_only_context(identity), image_slot_id=identity.slot)
            try:
                result = query_product_assets(catalog_path=photo_catalog_path, catalog_sha256=photo_catalog_sha256,
                    product_id=identity.product_id, sku_id=None, task_context=context,
                    asset_id=ref["asset_id"], require_material=True)
            except ValueError as error:
                raise TaskError(getattr(error, "code", "MAIN_PRODUCT_PHOTO_MISMATCH"), str(error)) from error
            candidates = result["candidates"]
            if len(candidates) != 1 or candidates[0]["sha256"] != ref["sha256"]:
                raise TaskError("MAIN_PRODUCT_PHOTO_MISMATCH", "Compiled product photo differs from the catalog selection")
            checked["product_photo"] = dict(result, reference=ref,
                files={ref["asset_id"]: candidates[0]["file_path"]})
            return checked
        from ecommerce_visual.entrypoints.main_product_photo import query_configured_main_photo
        from ecommerce_visual.repositories.asset.registry import RepositoryError
        try:
            photo = query_configured_main_photo(order=approved_order, catalog_path=photo_catalog_path,
                                                catalog_sha256=photo_catalog_sha256)
        except RepositoryError as error:
            raise TaskError(error.code, str(error)) from error
        refs = [ref for ref in binding["references"] if ref["role"] == "product"]
        selected = photo["reference"]
        if len(refs) != 1 or any(refs[0][key] != selected[key] for key in ("asset_id", "sha256")):
            raise TaskError("MAIN_PRODUCT_PHOTO_MISMATCH", "Compiled product photo differs from the catalog selection")
        checked["product_photo"] = photo
    return checked


def _read_pc01(host, *, _fact_core=None):
    approved_order = host["order"]
    identity = TaskIdentity(**approved_order["identity"])
    approved_sku = approved_order["sales_sku_id"]

    # Current hosts use the reviewed repository/reader pairing. The private
    # worker may supply its isolated historical reader; host JSON cannot.
    if _fact_core is None:
        from ecommerce_visual.product_facts import core_r09_5 as _fact_core
    FactField, ProductFactReader = _fact_core.FactField, _fact_core.ProductFactReader
    from ecommerce_visual.repositories.product.reader import SourceRef
    from ecommerce_visual.repositories.product.repository import ProductRepository
    from ecommerce_visual.repositories.product.sku_source import JsonSKUAuthoritySource

    try:
        device = host["device_binding"]
        sku_source = JsonSKUAuthoritySource.open(device_binding=device, source_ref=SourceRef(**host["sku_source_ref"]),
                                                 authority_ref=SourceRef(**host["sku_authority_ref"]))
        repo = ProductRepository.open(descriptor_ref=SourceRef(**host["descriptor_ref"]), device_binding=device,
                                     sku_source=sku_source,
                                     sku_master_binding_ref=SourceRef(**host["sku_master_binding_ref"]))
        reader = ProductFactReader.open(repository=repo, device_binding=device)
        scope = dict(task_id=identity.task_id, run_id=identity.run_id)
        order = dict(product_id=identity.product_id, sku_id=approved_sku,
                     master_ref=SourceRef(**approved_order["master_ref"]), task_scope=scope)
        fields = (
            FactField("product_id", "/product_id"),
            FactField("sku_id", "/sku_id", origin="SKU"),
            FactField("size", "/size_or_spec", origin="SKU"),
            FactField("pieces", "/packaging/pieces_per_sales_unit", "INTEGER", "SKU"),
        )
        view = reader.read(fields=fields, expected_snapshot_id=repo.snapshot_id, **order)
        view.identity_lock.verify(**order)
        view.verify_current()
    except ValueError as error:
        raise TaskError(getattr(error, "code", "MAIN_PC01_SOURCE_INVALID"), str(error)) from error

    values = {fact.to_dict()["attribute"]: fact.to_dict()["authoritative_value"] for fact in view.facts}
    return dict(source_digest=view.source.digest, repository_snapshot_id=repo.snapshot_id, facts=values,
                source_authority=view.source.to_dict()["mode"])


def check_daily_main_execution(*, request, host_path, host_sha256, pc03_host_path,
                               pc03_host_sha256, manifest_dir,
                               photo_catalog_path=None, photo_catalog_sha256=None):
    """Run the full PC03 preflight before any daily MAIN execution reservation."""
    from ecommerce_visual.entrypoints.main_imagegen_pc03 import check_daily_main_pc03
    from ecommerce_visual.product_constraints.work_order_manifest import WorkOrderConstraintManifest

    if pc03_host_path is None or pc03_host_sha256 is None:
        raise TaskError("MAIN_DAILY_PC03_REQUIRED", "A pinned PC03 host is required for daily execution")
    if manifest_dir is None or not Path(manifest_dir).is_absolute():
        raise TaskError("MAIN_DAILY_MANIFEST_DIRECTORY_REQUIRED", "An absolute manifest directory is required")
    if "dispatcher_style" in request["compiled"]:
        from ecommerce_visual.entrypoints.codex_daily_assets import load_daily_dispatcher
        dispatcher, selection = load_daily_dispatcher(pc03_host_path=pc03_host_path, pc03_host_sha256=pc03_host_sha256)
        receipt = request["compiled"]["dispatcher_style"]
        distributed = dispatcher.distribute(selection,consumer="MAIN-DAILY",roles=["STYLE"])
        if (receipt.get("work_order") != dispatcher.work_order or
                receipt.get("selection_sha256") != selection.sha256 or
                receipt.get("binding_sha256") != dispatcher.binding_sha256 or
                receipt.get("reference") != distributed["roles"]["STYLE"]["reference"]):
            raise TaskError("MAIN_DAILY_DISPATCHER_MISMATCH", "Compiled reference differs from the original saved selection")
    checked = check_daily_main_pc03(
        request=request, host_path=host_path, host_sha256=host_sha256,
        pc03_host_path=pc03_host_path, pc03_host_sha256=pc03_host_sha256,
        photo_catalog_path=photo_catalog_path, photo_catalog_sha256=photo_catalog_sha256,
        manifest_dir=manifest_dir)
    record = checked["pc03"]["constraint_manifest"]
    if record["status"] != "CREATED":
        if checked["constraint_handoff_ready"]:
            raise TaskError("MAIN_DAILY_MANIFEST_REQUIRED", "PC03 must persist the original manifest")
        return checked
    reference = record["reference"]
    manifest = WorkOrderConstraintManifest(Path(record["path"]).read_bytes(), reference["sha256"])
    body = manifest.read()
    if (manifest.reference() != reference or body != record["manifest"]
            or body["work_order"] != checked["identity"]
            or body["content_binding"] != checked["content_binding"]):
        raise TaskError("MAIN_DAILY_MANIFEST_MISMATCH", "Saved PC03 evidence differs from the daily order")
    if checked["constraint_handoff_ready"] and not body["evidence"]["admission"]["constraint_handoff_ready"]:
        raise TaskError("MAIN_DAILY_MANIFEST_NOT_READY", "PC03 manifest has not cleared")
    return checked


def prepare_daily_main_imagegen(*, request, host_path, host_sha256, approval_path, approval_sha256, work_root,
                               photo_catalog_path=None, photo_catalog_sha256=None,
                               pc03_host_path=None, pc03_host_sha256=None, manifest_dir=None):
    """Require the PC03 check before the existing approval and native handoff."""
    root = Path(work_root)
    if not root.is_absolute() or not root.is_dir():
        raise TaskError("MAIN_IMAGEGEN_WORK_ROOT_INVALID", "Configure an existing absolute host work directory")
    checked = check_daily_main_execution(
        request=request, host_path=host_path, host_sha256=host_sha256,
        photo_catalog_path=photo_catalog_path, photo_catalog_sha256=photo_catalog_sha256,
        pc03_host_path=pc03_host_path, pc03_host_sha256=pc03_host_sha256,
        manifest_dir=root / "constraint-manifests" if manifest_dir is None else manifest_dir)
    if checked["status"] != "READY_FOR_HOST_HANDOFF" or not checked["constraint_handoff_ready"]:
        return checked
    if checked["pc03"].get("dispatcher_style_check", {}).get("status") != "PASS":
        raise TaskError("MAIN_DAILY_DISPATCHER_REQUIRED", "Daily preparation requires the new dispatcher evidence")
    pc01 = checked["pc01"]
    files = request["files"]
    if "product_photo" in pc01:
        files = dict(files, **pc01["product_photo"]["files"])
    scene_template = None
    upstream = checked["pc03"].get("upstream")
    visual = upstream["prior"]["visual"] if upstream is not None else None
    template = visual["roles"].get("TEMPLATE") if visual is not None else None
    if template is not None and template["reference"]["asset_id"] == FULL_SCENE_TEMPLATE_ID:
        from ecommerce_visual.entrypoints.main_imagegen_pc03 import _host
        _, catalogs = _host(pc03_host_path, pc03_host_sha256)
        path, pin = catalogs["template"]
        scene_template = dict(catalog_path=path,catalog_sha256=pin,template_ref=template["reference"])
    handoff = prepare_main_imagegen(identity=TaskIdentity(**request["identity"]),
        compiled=request["compiled"], files=files, approval_path=approval_path,
        approval_sha256=approval_sha256, work_root=work_root, checked_pc03=checked, scene_template=scene_template)
    receipt = dict(pc01, frozen_sha256=handoff["receipt_identity"]["frozen_sha256"])
    _publish_once(Path(handoff["run_directory"]) / "pc01-preflight.json", _encode(receipt))
    return dict(handoff, pc01=receipt, pc03=checked)

