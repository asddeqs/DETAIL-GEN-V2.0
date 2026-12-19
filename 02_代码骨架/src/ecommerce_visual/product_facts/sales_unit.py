"""Exact conversion of approved single/pair display labels into sales-unit kinds."""
from types import MappingProxyType


COUNTS = MappingProxyType({"SINGLE": 1, "PAIR": 2})
DISPLAY_KINDS = MappingProxyType({
    "单只装": "SINGLE",
    "一对装": "PAIR",
    "一对装（2只）": "PAIR",
})


def sales_unit_kind(label, size_or_spec):
    """Keep raw text intact; accept only the fixed labels and the bound size prefix."""
    if type(label) is not str:
        return None
    if label in COUNTS:
        return label
    prefix, separator, display = label.partition("｜")
    if separator and (type(size_or_spec) is not str or not size_or_spec or prefix != size_or_spec + "码"):
        return None
    return DISPLAY_KINDS.get(display if separator else label)


def declared_sales_unit_count(label, size_or_spec):
    """Recognize explicit contradictory labels using the legacy English comparison too."""
    if type(label) is not str:
        return None
    return COUNTS.get(label.strip().upper(), COUNTS.get(sales_unit_kind(label, size_or_spec)))
