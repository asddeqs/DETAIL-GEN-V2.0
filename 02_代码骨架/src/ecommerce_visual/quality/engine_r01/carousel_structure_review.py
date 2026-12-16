"""Adapt a pinned, per-image visible structure review to the common QA engine."""

from hashlib import sha256
from pathlib import Path

from .core import canonical
from ecommerce_visual.repositories.product.reader import strict_json


class CarouselStructureReview:
    """Verify cited visible features for local QA. This is human review evidence."""

    def __init__(self, *, evidence_path, expected_sha256):
        self._path = Path(evidence_path)
        self._sha = expected_sha256

    def _read(self):
        raw = self._path.read_bytes()
        if sha256(raw).hexdigest() != self._sha:
            raise ValueError("Pinned structure review differs")
        return strict_json(raw, str(self._path))

    @property
    def descriptor(self):
        return {"id": "carousel-visible-structure-review", "version": "1",
                "code_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
                "review_sha256": self._sha}

    def task_facts(self, product_id):
        document = self._read()
        record = document["facts"]
        if (document.get("scope") != "LOCAL_VISIBLE_STRUCTURE_REVIEW"
                or type(record) is not dict or record.get("product_id") != product_id
                or type(record.get("requirements")) is not dict or not record["requirements"]
                or not all(type(key) is str and key.strip() and type(value) is str and value.strip()
                           for key, value in record["requirements"].items())
                or not all(type(document.get(key)) is str and document[key].strip() for key in
                           ("source_ref", "review_scope_ref", "reviewer"))):
            raise ValueError("Structure evidence lacks a product, scope or approved source reference")
        return {"record": record, "record_sha256": sha256(canonical(record)).hexdigest(),
                "source_ref": document["source_ref"], "approval_ref": document["review_scope_ref"]}

    def check(self, rule, snapshot, context, binding):
        document = self._read()
        task = context["integration_contract"]
        expected = {
            **{key: task[key] for key in ("production_line", "product_id", "task_id", "run_id", "work_order_sha256")},
            "slot_id": snapshot["slot_id"], "png_sha256": snapshot["input_sha256"],
            "original_png_sha256": task["original_png_sha256"],
        }
        result = {**binding, **{key: snapshot[key] for key in ("asset_id", "slot_id", "input_sha256")}}
        if (rule != "product_structure" or expected["production_line"] != "CAROUSEL"
                or document.get("binding") != expected or context["facts"] != self.task_facts(task["product_id"])):
            return {**result, "status": "BLOCKED", "code": "STRUCTURE_REVIEW_MISMATCH",
                    "reason": "Review does not match this carousel Run and image"}
        findings = document.get("findings")
        keys = context["facts"]["record"]["requirements"].keys()
        if (type(findings) is not dict or findings.keys() != keys
                or any(type(item) is not dict or item.get("status") not in ("MATCH", "MISMATCH", "NOT_VISIBLE")
                       or type(item.get("observation")) is not str or not item["observation"].strip()
                       for item in findings.values())):
            return {**result, "status": "BLOCKED", "code": "STRUCTURE_CHECKLIST_INCOMPLETE",
                    "reason": "Every required visible component needs an observation"}
        states = {item["status"] for item in findings.values()}
        if "MISMATCH" in states:
            verdict = ("FAIL", "STRUCTURE_MISMATCH", "A reviewed component differs from its reference")
        elif "NOT_VISIBLE" in states:
            verdict = ("BLOCKED", "STRUCTURE_NOT_VISIBLE", "A required component could not be seen")
        else:
            verdict = ("PASS", "STRUCTURE_REVIEW_MATCH", "The components required for this image match in human review")
        return {**result, **dict(zip(("status", "code", "reason"), verdict, strict=True)),
                "evidence": {"method": "HUMAN_REVIEW", "scope": document["scope"],
                             "review_sha256": self._sha, "reviewer": document["reviewer"],
                             "findings": findings}}
