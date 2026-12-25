"""Offline, synthetic composition of the existing MAIN resource readers."""

from ecommerce_visual.adapters.resources.library_refs import get_asset_ref
from ecommerce_visual.adapters.resources.template_refs import TemplateAdapter, TemplateError
from ecommerce_visual.entrypoints.main_style_reference_trial import probe_main_style_handoff
from ecommerce_visual.repositories.asset.reader import ReaderFactory
from ecommerce_visual.repositories.asset.registry import RepositoryError
from ecommerce_visual.repositories.product.sku_source import ProductReadError
from ecommerce_visual.services.asset_registry_intake import open_asset_registry
from ecommerce_visual.services.asset_registry_preflight import RegistryPreflightError


def check_main_resources(*, task, run_id, products, product_snapshot_id,
                         template, canvas_ratio, product_photo, style, search_options,
                         approval_file, expected_approval_sha256, now):
    """Verify a MAIN-01 input bundle and exercise the existing M03 style handoff."""
    result = {"status": "BLOCKED", "mode": "SYNTHETIC_TEST_ONLY",
              "production_authorized": False, "main_reference_calls": 0}

    def block(stage, code, **detail):
        return result | {"diagnostic": {"stage": stage, "code": code, **detail}}

    if (not isinstance(task, dict)
            or set(task) != {"task_id", "product_id", "production_line", "image_slot_id"}
            or not all(isinstance(value, str) and value.strip() for value in task.values())
            or not task["task_id"].startswith("SYN-")
            or not isinstance(run_id, str) or not run_id.startswith("SYN-")
            or task["production_line"] != "MAIN" or task["image_slot_id"] != "MAIN-01"):
        return block("task", "SYNTHETIC_MAIN_TASK_REQUIRED")
    required_search = {"product_id", "brief", "registry_file", "registry_ref", "device_config",
                       "expected_config_sha256", "expected_device_id", "evidence_file",
                       "expected_evidence_sha256"}
    if not isinstance(search_options, dict) or not required_search <= search_options.keys():
        return block("registry", "RESOURCE_SEARCH_CONTEXT_REQUIRED")
    if not isinstance(style, dict) or not {"asset", "uses"} <= style.keys():
        return block("style", "STYLE_SELECTION_REQUIRED")
    if search_options.get("product_id") != task["product_id"]:
        return block("task", "STYLE_SEARCH_PRODUCT_MISMATCH")

    try:
        product = products.get(task["product_id"], expected_snapshot_id=product_snapshot_id,
                               task_scope={"task_id": task["task_id"], "run_id": run_id})
    except ProductReadError as exc:
        return block("product", exc.code, location=exc.location)
    if product["status"] != "OK":
        return block("product", product["status"])

    if (not isinstance(product_photo, dict)
            or set(product_photo) != {"library_id", "asset_id", "version", "sha256", "slot_id"}
            or product_photo["library_id"] != "PRODUCT_ASSET"):
        return block("photo", "PRODUCT_PHOTO_REQUIRED")
    pin = search_options.get("expected_registry_sha256")
    if not pin:
        return block("registry", "REGISTRY_PIN_REQUIRED")
    reader_options = {key: search_options[key] for key in (
        "registry_ref", "device_config", "expected_config_sha256", "expected_device_id",
    )}
    try:
        intake = open_asset_registry(source_path=search_options["registry_file"],
                                     expected_source_sha256=pin, **reader_options)
        reader = ReaderFactory.create(**reader_options)
    except (RegistryPreflightError, RepositoryError) as exc:
        return block("registry", exc.code)

    try:
        selected_photo = get_asset_ref(
            repository=intake.repository, library_id="PRODUCT_ASSET", asset_id=product_photo["asset_id"],
            expected_product_id=task["product_id"], expected_version=product_photo["version"],
            expected_sha256=product_photo["sha256"],
        )
    except RepositoryError as exc:
        return block("photo", exc.code, location=exc.location)
    if selected_photo["status"] != "OK":
        return block("photo", selected_photo["status"], upstream=selected_photo["diagnostics"])
    photo = selected_photo["items"][0]["record"]
    if photo["usage_permission"] == "DENY":
        return block("photo", "PERMISSION_DENIED")
    if photo["asset_type"] != "REAL_PRODUCT_PHOTO" or "PRODUCT_REFERENCE" not in photo["usage_scope"]:
        return block("photo", "PRODUCT_REFERENCE_BINDING_REQUIRED")

    try:
        adapter = TemplateAdapter(reader=reader, device_config=reader.device_config,
                                  registry_ref=reader_options["registry_ref"], descriptors=[template])
        inspected = adapter.inspect_template(
            template["template_id"], template["version"],
            context={"production_line": task["production_line"], "module_scope": task["image_slot_id"],
                     "product_id": task["product_id"], "canvas_ratio": canvas_ratio},
            # Exercise the adapter's stricter declared-approval checks on synthetic files.
            production=True, image_bindings=[product_photo],
        )
    except (TemplateError, RepositoryError) as exc:
        return block("template_and_photo", exc.code, location=exc.location)
    descriptor = inspected["descriptor"]
    photo_slot = next(slot for slot in descriptor["image_slots"] if slot["slot_id"] == product_photo["slot_id"])
    if photo_slot["role"] != "PRODUCT":
        return block("photo", "PRODUCT_REFERENCE_BINDING_REQUIRED")

    style_result = probe_main_style_handoff(
        task=task, selected_asset=style["asset"], allowed_uses=style["uses"],
        search_options=search_options, approval_file=approval_file,
        expected_approval_sha256=expected_approval_sha256, now=now,
    )
    result["main_reference_calls"] = style_result["main_reference_calls"]
    if style_result["status"] != "MAIN_REFERENCE_ACCEPTED_TEST_ONLY":
        return block("style", style_result["diagnostics"][0]["code"],
                     upstream=style_result["diagnostics"])

    return result | {
        "status": "MAIN_RESOURCES_VERIFIED_TEST_ONLY",
        "task": dict(task), "run_id": run_id, "registry_sha256": pin,
        "product": {"snapshot_id": product["snapshot_id"],
                    "master_ref": product["product"]["master_ref"]},
        "product_photo": dict(product_photo),
        "template": {"template_id": descriptor["template_id"], "version": descriptor["version"],
                     "sha256": inspected["actual_sha256"]},
        "style": {"asset": style_result["asset"], "reference": style_result["main_reference"],
                  "approval_sha256": style_result["approval_sha256"]},
    }
