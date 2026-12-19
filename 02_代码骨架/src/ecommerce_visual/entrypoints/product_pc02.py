"""Connect the shared product lookup to version-aligned PC02 review decisions."""
from dataclasses import dataclass

from ecommerce_visual.entrypoints.product_pc01 import open_product_pc01
from ecommerce_visual.product_constraints.engine_r02 import ProductConstraintEngine
from ecommerce_visual.repositories.product.reader import SourceRef, strict_json


VERSION = "product-pc02/1-candidate"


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

    def __post_init__(self):
        ProductConstraintEngine(self.review_pins)

    def evaluate(self, *, config_path, config_sha256, product_id, sku_id=None,
                 task_context, task_type, review_ref, proposal, variations=None):
        view, receipt = open_product_pc01(config_path=config_path, config_sha256=config_sha256,
            product_id=product_id, sku_id=sku_id, task_context=task_context)
        context = receipt["task_context"]
        identity = view.identity_lock.to_dict()
        engine = ProductConstraintEngine(self.review_pins).for_line(context["production_line"])
        report = engine.evaluate(view, product_id=context["product_id"], sku_id=context["sku_id"],
            master_ref=SourceRef(**identity["master_ref"]),
            task_scope={key: context[key] for key in ("task_id", "run_id")},
            task_type=task_type, review_ref=review_ref, proposal=proposal, variations=variations)
        questions = source_questions(view)
        if receipt["sku_status"] == "SOURCE_SKU_IDS_MISSING":
            questions.append({"field": "sku_id", "message": "如需 SKU 生图，请先登记正式规格编号。"})
        return dict(version=VERSION, pc01=receipt, pc02=report, source_questions=questions,
                    generation_authorized=False, production_ready=False)
