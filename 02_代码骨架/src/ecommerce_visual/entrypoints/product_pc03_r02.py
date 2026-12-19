"""PC03 step 1: verify live product identity and explicit work-order specification."""
from dataclasses import dataclass
from ecommerce_visual.product_constraints.legacy_review_compat import LegacyReviewBinding

from ecommerce_visual.entrypoints.product_pc03 import ProductConstraintHandoff as PriorHandoff
from ecommerce_visual.repositories.product.reader import SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical


VERSION = "product-pc03/2-identity-candidate"
_CONTEXT = {"product_id", "sku_id", "production_line", "image_slot_id", "task_id", "run_id"}
_PRODUCT_CONTEXT = _CONTEXT - {"image_slot_id"}
_SPEC_FIELDS = {"size_or_spec", "pieces_per_sales_unit"}
_LINES = {"MAIN", "CAROUSEL", "SKU", "DETAIL"}


class PC03IdentityError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(f"{code}: {detail}")


def _require(condition, code, detail):
    if not condition:
        raise PC03IdentityError(code, detail)


def _text(value):
    return type(value) is str and bool(value) and value == value.strip()


def _validated_context(value):
    _require(type(value) is dict and set(value) == _CONTEXT, "PC03_ORDER_INVALID", "Exact work-order fields required")
    _require(all(_text(value[key]) for key in _CONTEXT - {"sku_id"}) and
             (value["sku_id"] is None or _text(value["sku_id"])) and value["production_line"] in _LINES,
             "PC03_ORDER_INVALID", "Invalid work-order identity")
    _require(value["production_line"] != "SKU" or value["sku_id"] is not None,
             "PC03_SKU_REQUIRED", "SKU work order requires a registered specification")
    return strict_json(canonical(value))


def _validated_specification(specification, sku_id):
    if sku_id is None:
        _require(specification is None, "PC03_SPEC_WITHOUT_SKU", "Product-level order cannot claim an unbound SKU")
        return None
    _require(type(specification) is dict and set(specification) == _SPEC_FIELDS
             and _text(specification["size_or_spec"]) and type(specification["pieces_per_sales_unit"]) is int
             and specification["pieces_per_sales_unit"] > 0,
             "PC03_EXPECTED_SPEC_REQUIRED", "Exact size and package count from the work order required")
    return strict_json(canonical(specification))


def _identity_reasons(upstream, order, specification, expected_source_digest):
    """Compare actual independently read identities and original facts to the work order."""
    pc01, pc02 = upstream["pc01"], upstream["pc02"]
    context = {key: order[key] for key in _PRODUCT_CONTEXT}
    scope = {key: order[key] for key in ("task_id", "run_id")}
    reasons = []
    if pc01["status"] != "PC01_IDENTITY_MATCH" or pc01["task_context"] != context:
        reasons.append("PC03_PC01_IDENTITY_MISMATCH")
    if (pc02["product_id"] != order["product_id"] or pc02["sku_id"] != order["sku_id"]
            or pc02["line"] != order["production_line"] or pc02["task_scope"] != scope
            or not any(row["lock_id"] == "LOCK-01" and row["decision"] == "LOCK_REQUIREMENTS_MET"
                       for row in pc02["lock_results"])):
        reasons.append("PC03_PC02_IDENTITY_MISMATCH")
    if not expected_source_digest or pc01["source_digest"] != expected_source_digest or pc02["source_digest"] != expected_source_digest:
        reasons.append("PC03_SOURCE_BINDING_MISMATCH")
    if pc01["pc01_repository_snapshot"] != pc02["repository_snapshot_id"]:
        reasons.append("PC03_SNAPSHOT_MISMATCH")
    fields = {fact["attribute"]: fact["authoritative_value"] for fact in pc01["facts"]}
    if fields.get("product_id") != order["product_id"]:
        reasons.append("PC03_PRODUCT_MISMATCH")
    if specification is not None:
        if fields.get("sku_id") != order["sku_id"]:
            reasons.append("PC03_SKU_MISMATCH")
        if fields.get("size") != specification["size_or_spec"]:
            reasons.append("PC03_SIZE_MISMATCH")
        pieces = fields.get("pieces")
        if type(pieces) is not int or pieces != specification["pieces_per_sales_unit"]:
            reasons.append("PC03_PACK_QUANTITY_MISMATCH")
    return reasons


@dataclass(frozen=True)
class ProductIdentityCheck:
    """Step-one candidate. Preserve the existing PC03 constraint and submission decisions."""
    review_pins: frozenset[SourceRef] = frozenset()
    legacy_review_sources: frozenset[LegacyReviewBinding] = frozenset()

    def __post_init__(self):
        PriorHandoff(self.review_pins, self.legacy_review_sources)

    def evaluate(self, *, config_path, config_sha256, work_order, task_context, expected_specification,
                 task_type, review_ref, proposal, expected_source_digest, expected_proposal_digest,
                 variations=None, expected_content_binding=None):
        order = _validated_context(work_order)
        context = _validated_context(task_context)
        _require(order == context, "PC03_WORK_ORDER_MISMATCH", "Prepared task differs from the independent work order")
        specification = _validated_specification(expected_specification, order["sku_id"])
        result = PriorHandoff(self.review_pins, self.legacy_review_sources).evaluate(config_path=config_path, config_sha256=config_sha256,
            product_id=order["product_id"], sku_id=order["sku_id"],
            task_context={key: context[key] for key in _PRODUCT_CONTEXT}, task_type=task_type,
            review_ref=review_ref, proposal=proposal, expected_source_digest=expected_source_digest,
            expected_proposal_digest=expected_proposal_digest, variations=variations, expected_content_binding=expected_content_binding)
        local_digest = result["source_digest"] if expected_content_binding is not None else expected_source_digest
        reasons = _identity_reasons(result["upstream"], order, specification, local_digest)
        return dict(result, version=VERSION, identity_ready=not reasons, identity_block_reasons=reasons,
                    checked_work_order=order, expected_specification=specification,
                    pc02_handoff_ready=result["pc02_handoff_ready"] and not reasons,
                    handoff_block_reasons=list(dict.fromkeys(result["handoff_block_reasons"] + reasons)))


