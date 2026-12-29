"""Portable product-content binding for a single work order, separate from reader ownership."""
import re

from ecommerce_visual.repositories.product.content_fingerprint import VERSION as FINGERPRINT_VERSION
from ecommerce_visual.repositories.product.sku_source import digest, require

VERSION = "product-work-order-content/1-candidate"
_CONTEXT = {"product_id", "sku_id", "production_line", "task_id", "run_id"}


def _sha(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def make_content_binding(context, fingerprints):
    require(type(context) is dict and set(context)==_CONTEXT
            and all(type(context[k]) is str and bool(context[k].strip()) for k in _CONTEXT-{"sku_id"})
            and (context["sku_id"] is None or type(context["sku_id"]) is str and bool(context["sku_id"].strip())),
            "PRODUCT_CONTENT_CONTEXT_INVALID", "content", "Exact work-order context required")
    require(type(fingerprints) is dict and fingerprints.get("version")==FINGERPRINT_VERSION
            and _sha(fingerprints.get("product_sha256"))
            and (fingerprints.get("sku_sha256") is None if context["sku_id"] is None
                 else _sha(fingerprints.get("sku_sha256"))),
            "PRODUCT_CONTENT_FINGERPRINT_INVALID", "content", "Versioned product and selected SKU digests required")
    body = dict(version=VERSION, task_context=dict(context), fingerprint_version=FINGERPRINT_VERSION,
                product_sha256=fingerprints["product_sha256"], sku_sha256=fingerprints.get("sku_sha256"))
    return dict(body, binding_sha256=digest(body))


def verify_content_binding(expected, actual):
    """Compare independently retained content identity against a live binding."""
    for value in (expected, actual):
        require(type(value) is dict, "PRODUCT_CONTENT_BINDING_REQUIRED", "content", "Explicit binding required")
        rebuilt = make_content_binding(value.get("task_context"),
            dict(version=value.get("fingerprint_version"), product_sha256=value.get("product_sha256"),
                 sku_sha256=value.get("sku_sha256")))
        require(rebuilt==value, "PRODUCT_CONTENT_BINDING_INVALID", "content", "Binding fields or digest differ")
    require(expected==actual, "PRODUCT_CONTENT_BINDING_MISMATCH", "content",
            "Product, specification, content or work order changed")
    return actual
