"""Choose the content and ordering of a four-slot carousel before selecting assets."""

from ecommerce_visual.production.candidates.carousel_batch import CAROUSEL_SLOTS
from ecommerce_visual.production.candidates.mcs_identity import TaskError


_RECIPES = {
    "default": (
        ("core_selling_point", "呈现首要核心卖点及其对买家的好处"),
        ("core_selling_point", "用可核验的画面呈现第二个核心卖点及其对买家的好处"),
        ("secondary_wearing", "在佩戴或使用画面中呈现一个二级卖点"),
        ("detail", "看清商品有证据的纹理、结构或做工细节"),
    ),
    "scene": (
        ("core_selling_point", "在日常使用场景中呈现首要核心卖点及买家好处"),
        ("core_selling_point", "在相关场景中呈现第二个核心卖点及买家好处"),
        ("secondary_wearing", "通过佩戴或使用画面呈现一个二级卖点"),
        ("detail", "看清商品在该场景中值得关注的纹理、结构或做工"),
    ),
    "material": (
        ("core_selling_point", "从已确认的材质或可见纹理讲清首要核心卖点及买家好处"),
        ("core_selling_point", "从可核验的结构或做工讲清第二个核心卖点及买家好处"),
        ("secondary_wearing", "通过佩戴或使用画面呈现一个二级卖点"),
        ("detail", "近拍有实拍支持的材质纹理、收口或做工"),
    ),
}


def plan_carousel_content(*, product_id, order=None, priority=None, product_plan=None):
    """Return ordered slot briefs. A screen's content type is independent of its slot."""
    if type(product_id) is not str or not product_id.strip():
        raise TaskError("CAROUSEL_PRODUCT_REQUIRED", "Choose a product before planning a carousel")
    if order is not None:
        source = "request_order"
    elif priority is not None:
        if type(priority) is not str or priority not in _RECIPES or priority == "default":
            raise TaskError("CAROUSEL_PRIORITY_UNKNOWN", "Provide a supported priority or an explicit order")
        source = "request_priority"
        order = [{"type": kind, "focus": focus} for kind, focus in _RECIPES[priority]]
    elif product_plan is not None:
        if type(product_plan) is not dict or product_plan.get("product_id") != product_id:
            raise TaskError("CAROUSEL_PRODUCT_PLAN_MISMATCH", "Saved carousel plan belongs to another product")
        source = "product_plan"
        order = product_plan.get("order")
    else:
        source = "default"
        order = [{"type": kind, "focus": focus} for kind, focus in _RECIPES["default"]]

    if type(order) not in (list, tuple) or len(order) != len(CAROUSEL_SLOTS):
        raise TaskError("CAROUSEL_CONTENT_COVERAGE", "Supply four ordered content briefs")
    inputs = {}
    for slot, item in zip(CAROUSEL_SLOTS, order, strict=True):
        if (type(item) is not dict or set(item) != {"type", "focus"}
                or not all(type(value) is str and value.strip() for value in item.values())):
            raise TaskError("CAROUSEL_CONTENT_INVALID", f"{slot} needs a content type and a clear focus")
        inputs[slot] = {key: value.strip() for key, value in item.items()}
    return {"product_id": product_id, "source": source, "inputs_by_slot": inputs}
