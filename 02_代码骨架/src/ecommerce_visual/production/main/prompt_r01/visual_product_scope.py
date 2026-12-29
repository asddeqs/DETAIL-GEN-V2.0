"""Bind MAIN review facts and references to the existing visual ledger."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from .mapping import DELIVERY
from .registry import check, digest
from ecommerce_visual.entrypoints.main_product_facts import _valid_value
from ecommerce_visual.product_constraints.evidence import na


def snapshot(context, product, request, style, tick):
    """Build a synthetic review snapshot without granting production access."""
    check(context["production_line"] == "MAIN", "MAIN_ONLY")
    scope = {key: context[key] for key in ("product_id", "task_id", "production_line", "image_slot_id")}
    identity = dict(scope, run_id=context["run_id"])
    check(all(product.get(key) == value for key, value in identity.items()), "PRODUCT_SCOPE")
    check(product["snapshot_sha256"] == digest({
        key: value for key, value in product.items() if key != "snapshot_sha256"
    }), "PRODUCT_DRIFT")
    check(product["validation_status"] == "VERIFIED_SYNTHETIC"
          and product["production_status"] == "BLOCKED"
          and not product["unresolved_fields"], "PRODUCT_SCOPE")

    facts = product["verified_facts"]
    sku = context["sku"]
    check(_valid_value("sku_spec", facts.get("sku_spec"), sku), "SKU_EVIDENCE")
    for field in ("structure", "materials", "color", "function"):
        check(field in facts and product["fact_states"].get(field) == "VERIFIED"
              and facts[field] not in ("", None, [], {}), "MISSING_FACT " + field)

    inapplicable = {"status": "NOT_APPLICABLE",
                    "basis": "MAIN product-level work order has no selected sales SKU"}
    check(na(inapplicable), "FACT_BINDING")
    ledger_facts = dict(scope=scope, source_ref=product["snapshot_sha256"], status="SYNTHETIC_VERIFIED",
                        structure=facts["structure"], material=facts["materials"], color=facts["color"],
                        function=facts["function"])
    for field in ("size", "sku_spec", "package_quantity"):
        if sku is None and facts.get(field) is None:
            ledger_facts[field] = dict(inapplicable)
        else:
            check(product["fact_states"].get(field) == "VERIFIED"
                  and facts.get(field) not in ("", None, [], {}), "UNVERIFIED")
            ledger_facts[field] = deepcopy(facts[field])

    check(all(request.get(key) == value for key, value in identity.items())
          and request.get("decision") == "SIM_CONFIRMED", "VISUAL_SCOPE")
    check(request.get("requested_visual_changes") == {}, "VISUAL_CHANGES_REQUIRE_REVIEW")
    try:
        import binding_rules
    except ImportError:
        check(False, "MAIN_VISUAL_RULES_REQUIRED")
    rules = DELIVERY / "VISUAL_SPECIFICATION_SYSTEM_R01_1_FINAL_CONVERGENCE_R03_1/source"
    check(Path(binding_rules.__file__).resolve() == (rules / "binding_rules.py").resolve(),
          "MAIN_VISUAL_RULES_SOURCE_MISMATCH")
    profile = binding_rules.profile("MAIN")
    check(request.get("selected_profile") == profile["profile_id"]
          and request.get("profile_sha256") == digest(profile), "VISUAL_PROFILE_CHANGED")

    refs = request["reference_refs"]
    check(type(refs) is list and len(refs) == 1 and type(style) is bytes and bool(style), "LIGHT_REFERENCE")
    ref = refs[0]
    pin = sha256(style).hexdigest()
    check(ref.get("role") == "STYLE_LIGHT" and ref.get("status") == "SYNTHETIC_ACTIVE"
          and ref.get("task_id") == scope["task_id"] and ref.get("sha256") == pin
          and type(tick) is int and type(ref.get("start")) is int and type(ref.get("end")) is int
          and ref["start"] <= tick <= ref["end"], "LIGHT_REFERENCE")
    ledger = binding_rules.Ledger(scope, request["initial"], facts=ledger_facts, policy=request["policy"],
                                  reference_assets={ref["id"]: style})
    row = ledger.read()
    values = {key: [entry["parameter_value"], entry["parameter_unit"]]
              for key, entry in row["parameters"].items()}
    snapshot = dict(identity, product_snapshot_sha256=product["snapshot_sha256"], production_status="BLOCKED",
                    reference_image_sha256={ref["id"]: pin}, parameter_values=values)
    return dict(snapshot, snapshot_sha256=digest(snapshot)), ledger
