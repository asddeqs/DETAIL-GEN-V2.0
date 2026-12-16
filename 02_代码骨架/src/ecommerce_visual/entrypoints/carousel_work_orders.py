"""Create four independently identified first-run carousel orders."""

import re

from ecommerce_visual.entrypoints.carousel_reference_inputs import read_carousel_reference_inputs
from ecommerce_visual.production.candidates.carousel_batch import CAROUSEL_SLOTS, prepare_carousel_batch
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity


def create_carousel_work_orders(*, batch_id, content_plan, color_style,
                               character_slots=(), character_preflight=None,
                               reference_repository=None, shooting_by_slot=None):
    """Use a host-assigned batch ID to issue one deterministic Task and first Run per slot."""
    if type(batch_id) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,63}", batch_id):
        raise TaskError("CAROUSEL_BATCH_ID_INVALID", "Use a portable batch ID assigned by the host")
    product_id = content_plan["product_id"]
    identities = [
        TaskIdentity(product_id, f"{batch_id}-{slot}", f"{batch_id}-{slot}-RUN-01", "CAROUSEL", slot)
        for slot in CAROUSEL_SLOTS
    ]
    inputs_by_slot = content_plan["inputs_by_slot"]
    if (type(character_slots) not in (list, tuple)
            or any(type(slot) is not str or slot not in CAROUSEL_SLOTS for slot in character_slots)
            or len(set(character_slots)) != len(character_slots)):
        raise TaskError("CAROUSEL_SLOT_INVALID", "Choose distinct CAROUSEL slots for the shared character")
    if type(inputs_by_slot) is dict and any(
        type(values) is dict and "character" in values for values in inputs_by_slot.values()
    ):
        raise TaskError("REFERENCE_SCOPE", "Pass character use through CAROUSEL preflight")
    if reference_repository is not None or shooting_by_slot is not None:
        if reference_repository is None or color_style["product_id"] != product_id:
            raise TaskError("CAROUSEL_REFERENCE_SOURCE_REQUIRED", "Use a reference library for the selected product")
        if type(inputs_by_slot) is not dict or set(inputs_by_slot) != set(CAROUSEL_SLOTS):
            raise TaskError("CAROUSEL_SLOT_COVERAGE", "Provide the four planned slots before reading references")
        references = read_carousel_reference_inputs(
            repository=reference_repository, color_style=color_style, shooting_by_slot=shooting_by_slot,
        )
        inputs_by_slot = {slot: {**inputs_by_slot[slot], **references[slot]} for slot in CAROUSEL_SLOTS}
    if character_slots:
        inputs_by_slot = _with_character(identities, inputs_by_slot, character_slots, character_preflight)
    return prepare_carousel_batch(
        product_id=product_id,
        identities=identities,
        inputs_by_slot=inputs_by_slot,
        style_reference=color_style["style_reference"],
        color_style=color_style,
    )


def _with_character(identities, inputs_by_slot, character_slots, preflight):
    if (not callable(preflight) or type(inputs_by_slot) is not dict
            or set(inputs_by_slot) != set(CAROUSEL_SLOTS)
            or any(type(inputs) is not dict for inputs in inputs_by_slot.values())):
        raise TaskError("REFERENCE_SCOPE", "A CAROUSEL preflight and complete slot inputs are required")
    amended = dict(inputs_by_slot)
    shared = None
    for identity in identities:
        if identity.slot not in character_slots:
            continue
        verified = preflight(identity)
        expected = dict(product_id=identity.product_id, production_line=identity.module, image_slot_id=identity.slot,
                        task_id=identity.task_id, run_id=identity.run_id)
        if type(verified) is not dict or any(verified.get(key) != value for key, value in expected.items()):
            raise TaskError("CROSS_RUN", "Character preflight belongs to another CAROUSEL order")
        image_set_id, character = verified.get("image_set_id"), verified.get("character")
        if (type(image_set_id) is not str or not image_set_id.strip() or type(character) is not dict
                or character.get("role") != "model" or type(character.get("reference")) is not dict):
            raise TaskError("REFERENCE_SCOPE", "CAROUSEL preflight must return a shared character reference")
        pin = (image_set_id, character["reference"])
        if shared is not None and pin != shared:
            raise TaskError("SOURCE_CHANGED", "CAROUSEL character slots must use the same image-set reference")
        shared = pin
        if amended[identity.slot].get("image_set_id", image_set_id) != image_set_id:
            raise TaskError("REFERENCE_SCOPE", "CAROUSEL slot belongs to another image set")
        amended[identity.slot] = dict(amended[identity.slot], image_set_id=image_set_id, character=character)
    return amended
