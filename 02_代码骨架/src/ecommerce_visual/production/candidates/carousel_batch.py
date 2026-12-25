"""Isolated four-slot CAROUSEL handoff using the existing MCS snapshots."""

from dataclasses import dataclass
import re

from .mcs_identity import FrozenTask, TaskError, TaskIdentity, freeze_candidate, validate_batch, verify_return_identity


CAROUSEL_SLOTS = ("CAR-01", "CAR-02", "CAR-03", "CAR-04")


@dataclass(frozen=True)
class CarouselBatch:
    product_id: str
    tasks: tuple[FrozenTask, ...]

    def verify_slot_return(self, slot, receipt):
        if slot not in CAROUSEL_SLOTS:
            raise TaskError("CAROUSEL_SLOT_INVALID", "Expected a CAROUSEL slot")
        return verify_return_identity(self.tasks[CAROUSEL_SLOTS.index(slot)], receipt)


def prepare_carousel_batch(*, product_id, identities, inputs_by_slot, style_reference, color_style=None):
    """Freeze one Task and Run per slot with one shared style reference."""
    identities = tuple(identities)
    if type(product_id) is not str or not product_id.strip() or any(
        type(item) is not TaskIdentity or (item.module, item.product_id) != ("CAROUSEL", product_id)
        for item in identities
    ):
        raise TaskError("CAROUSEL_BATCH_SCOPE", "All tasks must be CAROUSEL for the selected product")
    validate_batch(identities)
    if (set(item.slot for item in identities) != set(CAROUSEL_SLOTS)
            or type(inputs_by_slot) is not dict or set(inputs_by_slot) != set(CAROUSEL_SLOTS)):
        raise TaskError("CAROUSEL_SLOT_COVERAGE", "Each of the four slots needs one task and one input")
    if (type(style_reference) is not dict or set(style_reference) != {"asset_id", "version", "sha256"}
            or not all(type(value) is str and value.strip() for value in style_reference.values())
            or re.fullmatch(r"[0-9a-f]{64}", style_reference["sha256"]) is None):
        raise TaskError("CAROUSEL_STYLE_PIN_REQUIRED", "Provide the exact shared style ID, version and SHA256")
    if color_style is not None and (
        color_style.get("product_id") != product_id or color_style.get("style_reference") != style_reference
    ):
        raise TaskError("CAROUSEL_MAIN_STYLE_MISMATCH", "Color lock must match the product and shared style pin")

    by_slot = {item.slot: item for item in identities}
    tasks = []
    for slot in CAROUSEL_SLOTS:
        inputs = inputs_by_slot[slot]
        if type(inputs) is not dict or {"style_reference", "color_style"} & inputs.keys():
            raise TaskError("CAROUSEL_SLOT_INPUT_INVALID", "Style references are assigned once per batch")
        frozen_inputs = {**inputs, "style_reference": style_reference}
        if color_style is not None:
            if color_style["palette"].keys() & inputs.keys():
                raise TaskError("CAROUSEL_COLOR_OVERRIDE", f"{slot} cannot override the main color system")
            frozen_inputs["color_style"] = color_style
        tasks.append(freeze_candidate(by_slot[slot], frozen_inputs))
    return CarouselBatch(product_id, tuple(tasks))
