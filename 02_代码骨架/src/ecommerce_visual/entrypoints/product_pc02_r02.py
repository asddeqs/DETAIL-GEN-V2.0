"""Connect the shared product lookup to version-aligned PC02 review decisions."""
from dataclasses import dataclass
from pathlib import Path

from ecommerce_visual.entrypoints.product_pc01 import open_product_pc01
from ecommerce_visual.entrypoints.product_query import _read_config
from ecommerce_visual.product_constraints.legacy_review_compat import LegacyReviewBinding, validate_legacy_bindings, project_legacy_review, verify_original_review_current, project_registered_fact_review, verify_registered_fact_current
from ecommerce_visual.repositories.product.sku_source import ProductReadError
from ecommerce_visual.repositories.product.reader import SourceReadError
from ecommerce_visual.product_facts.content_binding import verify_content_binding
from ecommerce_visual.product_constraints.engine_r03 import ProductConstraintEngine
from ecommerce_visual.product_constraints.carousel_wearing_facts import PHOTO_TASKS, evaluate_wearing_facts
from ecommerce_visual.repositories.product.reader import SourceRef, strict_json


VERSION = "product-pc02/2-candidate"


def source_questions(view):
    """Expose missing source fields without treating a user prompt as evidence."""
    master = strict_json(view.source.original_bytes())
    fields = {
        "structure": "请补充商品结构及各部件登记资料。",
        "materials": "请补充商品材质，未确认前不要在图片中宣传具体成分。",
        "color": "请确认商品颜色并补充正式颜色字段。",
        "component_colors": "请补充商品各部件的颜色资料。",
        "measurements": "如需制作尺寸对比图，请补充实测尺寸。",
    }
    questions = [{"field": key, "message": message} for key, message in fields.items()
                 if not master.get(key)]
    return questions


@dataclass(frozen=True)
class ProductConstraintConnection:
    """Fixed review scope supplied by the review host, independent of the work order."""
    review_pins: frozenset[SourceRef] = frozenset()
    legacy_review_sources: frozenset[LegacyReviewBinding] = frozenset()

    def __post_init__(self):
        ProductConstraintEngine(self.review_pins)
        validate_legacy_bindings(self.legacy_review_sources, self.review_pins)

    def evaluate(self, *, config_path, config_sha256, product_id, sku_id=None,
                 task_context, task_type, review_ref, proposal, variations=None, expected_content_binding=None):
        view, receipt = open_product_pc01(config_path=config_path, config_sha256=config_sha256,
            product_id=product_id, sku_id=sku_id, task_context=task_context, expected_content_binding=expected_content_binding)
        context = receipt["task_context"]
        if task_type in PHOTO_TASKS:
            report = evaluate_wearing_facts(view, receipt, proposal=proposal, review_ref=review_ref,
                                            variations=variations, task_type=task_type)
            report["content_binding"] = receipt["content_binding"]
            return dict(version=VERSION, pc01=receipt, pc02=report, source_questions=[],
                        generation_authorized=False, production_ready=False)
        identity = view.identity_lock.to_dict()
        migration = None
        registered = None
        pins = self.review_pins
        selected = next((item for item in self.legacy_review_sources if item.review_ref == review_ref), None)
        if selected is not None:
            _, device = _read_config(Path(config_path).resolve(), config_sha256)
            review_ref, migration = project_legacy_review(view=view, pc01_receipt=receipt, device_binding=device,
                binding=selected, task_type=task_type, expected_content_binding=expected_content_binding)
            pins = pins | frozenset([review_ref])
        elif review_ref is None:
            config, device = _read_config(Path(config_path).resolve(), config_sha256)
            confirmation = config.get("registered_fact_confirmations", {}).get(product_id)
            if confirmation is not None:
                try:
                    review_ref, registered = project_registered_fact_review(view=view, pc01_receipt=receipt,
                        device_binding=device, confirmation_ref=SourceRef(**confirmation), task_type=task_type,
                        proposal=proposal)
                    if review_ref is not None:
                        pins = pins | frozenset([review_ref])
                except (ProductReadError, SourceReadError, KeyError, TypeError, ValueError, OSError) as error:
                    registered = dict(status="REVIEW_REQUIRED", reason=getattr(error, "code", "LEGACY_REVIEW_INVALID"),
                                      authorization_inherited=False, production_ready=False)
        engine = ProductConstraintEngine(pins).for_line(context["production_line"])
        report = engine.evaluate(view, product_id=context["product_id"], sku_id=context["sku_id"],
            master_ref=SourceRef(**identity["master_ref"]),
            task_scope={key: context[key] for key in ("task_id", "run_id")},
            task_type=task_type, review_ref=review_ref, proposal=proposal, variations=variations)
        report["content_binding"] = receipt["content_binding"]
        if migration is not None:
            verify_original_review_current(device, migration)
            report["legacy_review_compatibility"] = migration
        if registered is not None:
            if registered["status"] != "REVIEW_REQUIRED":
                try:
                    verify_registered_fact_current(device, registered)
                except (ProductReadError, SourceReadError, ValueError, OSError) as error:
                    report["overall_decision"] = "BLOCKED"
                    report["block_reasons"].append("REVIEW_CHANGED")
                    registered = dict(registered, status="REVIEW_REQUIRED",
                                      reason=getattr(error, "code", "REVIEW_CHANGED"))
            report["registered_fact_reuse"] = registered
        if expected_content_binding is not None:
            verify_content_binding(expected_content_binding, report["content_binding"])
        questions = source_questions(view)
        if receipt["sku_status"] == "SOURCE_SKU_IDS_MISSING":
            questions.append({"field": "sku_id", "message": "如需 SKU 生图，请先登记正式规格编号。"})
        return dict(version=VERSION, pc01=receipt, pc02=report, source_questions=questions,
                    generation_authorized=False, production_ready=False)



