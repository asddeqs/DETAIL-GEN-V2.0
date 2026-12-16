"""Bind a human MAIN structure review to a Codex ImageGen receipt."""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from .core import canonical


def _text(value):
    return type(value) is str and bool(value.strip())


@dataclass(frozen=True)
class EvidencePin:
    path: Path
    sha256: str

    def read(self):
        raw = self.path.read_bytes()
        if sha256(raw).hexdigest() != self.sha256:
            raise ValueError("Structure review evidence differs from the host pin")
        return json.loads(raw)


@dataclass(frozen=True)
class ImagegenStructureReview:
    facts: EvidencePin | None = None
    review: EvidencePin | None = None

    @property
    def descriptor(self):
        return {"id": "main-imagegen-human-structure-review", "version": "1.0.0",
                "code_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
                "facts_sha256": self.facts.sha256 if self.facts else "",
                "review_sha256": self.review.sha256 if self.review else ""}

    def task_facts(self, product_id):
        if self.facts is None:
            return None
        document = self.facts.read()
        record = document.get("record") if isinstance(document, dict) else None
        requirements = record.get("structure_requirements") if isinstance(record, dict) else None
        if (not isinstance(record, dict) or document.get("schema") != "main-structure-facts/1"
                or document.get("status") != "APPROVED" or record.get("product_id") != product_id
                or not isinstance(requirements, dict) or not requirements
                or not all(_text(key) and _text(value) for key, value in requirements.items())
                or not all(_text(document.get(key)) for key in ("source_ref", "approval_ref"))):
            raise ValueError("Approved structure checklist missing or for a different product")
        return {"record": record, "record_sha256": sha256(canonical(record)).hexdigest(),
                "source_ref": document["source_ref"], "approval_ref": document["approval_ref"]}

    def review_binding(self, receipt, facts):
        return {"identity": receipt["identity"], "frozen_sha256": receipt["frozen_sha256"],
                "input_sha256": receipt["output_sha256"], "facts_file_sha256": self.facts.sha256,
                "facts_record_sha256": facts["record_sha256"]}

    def check(self, rule_id, snapshot, task_context, binding):
        if rule_id != "product_structure":
            raise ValueError("Only MAIN product structure is covered")
        image = {key: snapshot[key] for key in ("input_sha256", "asset_id", "slot_id")}

        def result(status, code, reason, **evidence):
            return dict(image, **binding, status=status, code=code, reason=reason, evidence=evidence)

        receipt = task_context["imagegen_receipt"]
        facts = self.task_facts(task_context["product_id"])
        if (facts != task_context["facts"] or receipt.get("engine") != "CODEX_IMAGEGEN"
                or receipt["output_sha256"] != image["input_sha256"]):
            return result("BLOCKED", "STRUCTURE_REVIEW_MISMATCH", "Structure inputs differ from the QA image")
        expected = self.review_binding(receipt, facts)
        if self.review is None:
            return result("BLOCKED", "STRUCTURE_REVIEW_REQUIRED", "Waiting for sign-off of this PNG",
                          review_binding=expected, requirements=facts["record"]["structure_requirements"])
        review = self.review.read()
        if (not isinstance(review, dict) or review.get("schema") != "main-imagegen-structure-review/1"
                or review.get("binding") != expected):
            return result("BLOCKED", "STRUCTURE_REVIEW_MISMATCH", "Sign-off belongs to different inputs")
        if (review.get("status") != "SIGNED_OFF"
                or not all(_text(review.get(key)) for key in ("reviewer", "review_authority_ref"))):
            return result("BLOCKED", "STRUCTURE_REVIEW_REQUIRED", "This PNG needs an attributed sign-off")
        findings = review.get("findings")
        if (not isinstance(findings, dict) or findings.keys() != facts["record"]["structure_requirements"].keys()
                or any(not isinstance(item, dict) or item.get("status") not in ("MATCH", "MISMATCH", "NOT_VISIBLE")
                       or not _text(item.get("observation")) for item in findings.values())):
            return result("BLOCKED", "STRUCTURE_CHECKLIST_INCOMPLETE", "Each item needs a result and observation")
        evidence = dict(findings=findings, reviewer=review["reviewer"], review_sha256=self.review.sha256)
        if any(item["status"] == "MISMATCH" for item in findings.values()):
            return result("FAIL", "STRUCTURE_MISMATCH", "A reviewed structure differs", **evidence)
        if any(item["status"] == "NOT_VISIBLE" for item in findings.values()):
            return result("BLOCKED", "STRUCTURE_NOT_VISIBLE", "A required structure could not be assessed", **evidence)
        return result("PASS", "STRUCTURE_REVIEW_MATCH", "All required structures match the human review", **evidence)
