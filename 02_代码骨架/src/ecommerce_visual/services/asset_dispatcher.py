"""Candidate per-work-order asset dispatch identity boundary."""
from dataclasses import dataclass
import re

from ecommerce_visual.entrypoints.product_pc03_r02 import _validated_context
from ecommerce_visual.product_facts.content_binding import make_content_binding, verify_content_binding
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


@dataclass(frozen=True, slots=True)
class AssetSelection:
    """Immutable review evidence for one dispatcher selection."""

    payload: bytes
    sha256: str

    def read(self):
        record = strict_json(self.payload)
        if canonical(record) != self.payload or digest(record) != self.sha256:
            raise TaskError("DISPATCHER_SELECTION_CHANGED", "Selection snapshot differs from its digest")
        return record


@dataclass(frozen=True, slots=True, init=False)
class AssetDispatcher:
    """Hold one immutable work order and its independently checked product content.

    Resource selection and distribution reuse this binding.
    Construction performs no library lookup, render, or production approval.
    """

    _work_order: bytes
    _content_binding: bytes

    def __init__(self, *, work_order, content_binding):
        order = _validated_context(work_order)
        line, slot = order["production_line"], order["image_slot_id"]
        if line == "DETAIL":
            if re.fullmatch(r"M[0-9]{2}", slot) is None:
                raise TaskError("DISPATCHER_DETAIL_SLOT_REQUIRED", "Bind a native DETAIL child work order")
        else:
            TaskIdentity(order["product_id"], order["task_id"], order["run_id"], line, slot,
                         order["sku_id"] if line == "SKU" else None)
            if line == "CAROUSEL" and order["sku_id"] is not None:
                raise TaskError("DISPATCHER_SKU_SCOPE_MISMATCH", "CAROUSEL uses product-level identity")
        verify_content_binding(content_binding, content_binding)
        if content_binding["task_context"] != {key: value for key, value in order.items() if key != "image_slot_id"}:
            raise TaskError("DISPATCHER_ORDER_MISMATCH", "Product content must belong to this work order")
        object.__setattr__(self, "_work_order", canonical(order))
        object.__setattr__(self, "_content_binding", canonical(content_binding))

    @property
    def work_order(self):
        return strict_json(self._work_order)

    @property
    def content_binding(self):
        return strict_json(self._content_binding)

    @property
    def binding_sha256(self):
        return digest(dict(work_order=self.work_order, content_binding=self.content_binding))

    def verify(self, *, work_order, content_binding):
        """Compare a consumer's independently supplied order and content."""
        if _validated_context(work_order) != self.work_order:
            raise TaskError("DISPATCHER_ORDER_MISMATCH", "Asset consumer belongs to another work order or slot")
        verify_content_binding(self.content_binding, content_binding)
        return dict(status="DISPATCHER_IDENTITY_MATCH", work_order=self.work_order,
                    content_binding=self.content_binding, binding_sha256=self.binding_sha256)

    def select(self, *, catalogs, requirements, image_set_id=None):
        """Use existing five-library reads for this one bound work order.

        Results are detached review evidence; the caller chooses the required
        roles and the existing library checks retain all pending-use statuses.
        """
        from ecommerce_visual.entrypoints.product_query import query_product
        from ecommerce_visual.entrypoints.visual_reference_compat import review_visual_references

        order = self.work_order
        context = {key: value for key, value in order.items() if key != "image_slot_id"}
        requirements = strict_json(canonical(requirements))
        if type(requirements) is not dict:
            raise TaskError("DISPATCHER_REQUIREMENTS_INVALID", "Expected explicit role requirements")
        path, pin = catalogs["product"]
        product = query_product(config_path=path, config_sha256=pin,
                                product_id=order["product_id"], sku_id=order["sku_id"], task_context=context)
        if product["status"] != "OK" or product["task_context"] != context:
            raise TaskError("DISPATCHER_PRODUCT_MISMATCH", "Product query belongs to another work order")
        self.verify(work_order=order, content_binding=make_content_binding(context, product["fingerprints"]))
        visual = None
        if requirements:
            visual = review_visual_references(catalogs=catalogs, task_context=order,
                                               requirements=requirements, image_set_id=image_set_id)
            self.verify(work_order=visual["task_context"], content_binding=visual["content_binding"])
            if (visual["requirements_digest"] != digest(requirements)
                    or visual["product_evidence"]["repository_snapshot_id"] != product["evidence"]["repository_snapshot_id"]):
                raise TaskError("DISPATCHER_SELECTION_MISMATCH", "Product and visual reads differ from this selection")
            for role, row in visual["roles"].items():
                expected = dict(order, image_set_id=image_set_id) if role == "CHARACTER" else order
                if row["role"] != role or row["requested_context"] != expected:
                    raise TaskError("DISPATCHER_ROLE_MISMATCH", "Selected role belongs to another work order")
        status = ("PRODUCT_ONLY" if visual is None else
                  "REFERENCES_MATCHED" if visual["all_requested_references_matched"] else "SELECTION_INCOMPLETE")
        result = strict_json(canonical(dict(status=status, work_order=order,
            binding_sha256=self.binding_sha256, content_binding=self.content_binding,
            product=product, requirements=requirements, image_set_id=image_set_id, visual=visual,
            generation_authorized=False, production_authorized=False)))
        return dict(result, selection_sha256=digest(result))

    def bind(self, selection):
        """Freeze one select result before handing copies to consumers."""
        record = strict_json(canonical(selection))
        if type(record) is not dict or "selection_sha256" not in record:
            raise TaskError("DISPATCHER_SELECTION_REQUIRED", "Expected a complete select result")
        pin = record.pop("selection_sha256")
        if digest(record) != pin:
            raise TaskError("DISPATCHER_SELECTION_CHANGED", "Selection changed before binding")
        self.verify(work_order=record["work_order"], content_binding=record["content_binding"])
        if record["binding_sha256"] != self.binding_sha256:
            raise TaskError("DISPATCHER_ORDER_MISMATCH", "Selection belongs to another dispatcher")
        return AssetSelection(canonical(record), pin)

    def distribute(self, selection, *, consumer, roles):
        """Return independent role records from the same bound selection.

        The consumer identifies its own required roles. Unavailable roles are
        rejected and original pending-use evidence remains attached. This is
        a review-data handoff; production authorization stays with native gates.
        """
        if type(selection) is not AssetSelection:
            raise TaskError("DISPATCHER_SELECTION_REQUIRED", "Bind a selection before distribution")
        if (type(consumer) is not str or not consumer.strip() or type(roles) not in (tuple, list)
                or not roles or any(type(role) is not str for role in roles) or len(set(roles)) != len(roles)):
            raise TaskError("DISPATCHER_CONSUMER_INVALID", "Explicit consumer and distinct roles required")
        record = selection.read()
        self.verify(work_order=record["work_order"], content_binding=record["content_binding"])
        if record["binding_sha256"] != self.binding_sha256:
            raise TaskError("DISPATCHER_ORDER_MISMATCH", "Selection belongs to another dispatcher")
        visual = record["visual"] or {}
        available = dict(visual.get("roles", {}), PRODUCT=record["product"])
        missing = [role for role in roles if role not in available]
        if missing:
            raise TaskError("DISPATCHER_ROLE_UNAVAILABLE", ", ".join(missing))
        return dict(status="DISTRIBUTED_REVIEW_ONLY", consumer=consumer, work_order=self.work_order,
                    binding_sha256=self.binding_sha256, selection_sha256=selection.sha256,
                    roles={role: available[role] for role in roles}, selection_status=record["status"],
                    role_blockers=visual.get("role_blockers", {}), pending_use=visual.get("pending_use", {}),
                    generation_authorized=False, production_authorized=False)
