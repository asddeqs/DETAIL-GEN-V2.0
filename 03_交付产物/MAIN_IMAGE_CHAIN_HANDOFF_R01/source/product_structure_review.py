"""Adapt a pinned human structure review to the MAIN QA detector interface."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from ecommerce_visual.production.candidates.main_edge61_contract import pinned_json
from ecommerce_visual.quality.engine_r01.core import canonical


def _text(value):
    return type(value) is str and bool(value.strip())


@dataclass(frozen=True)
class EvidencePin:
    path: Path
    sha256: str

    def read(self):
        return pinned_json(self.path, self.sha256)


@dataclass(frozen=True)
class ProductStructureReview:
    """Validate evidence issued by the caller's trusted review workflow."""

    facts: EvidencePin | None = None
    review: EvidencePin | None = None

    @property
    def descriptor(self):
        return {
            "id": "main-product-structure-human-review",
            "version": "0.1.1",
            "code_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
            "facts_sha256": self.facts.sha256 if self.facts else "",
            "review_sha256": self.review.sha256 if self.review else "",
        }

    def task_facts(self, product_id):
        if self.facts is None:
            return None
        document = self.facts.read()
        if not isinstance(document, dict):
            raise ValueError("Approved structure facts must be an object")
        if document.get("schema") != "main-structure-facts/1":
            raise ValueError("Unsupported structure facts schema")
        if document.get("status") != "APPROVED":
            return None
        record = document.get("record")
        requirements = record.get("structure_requirements") if isinstance(record, dict) else None
        if (
            not isinstance(record, dict)
            or record.get("product_id") != product_id
            or not isinstance(requirements, dict)
            or not requirements
            or not all(_text(name) and _text(expected) for name, expected in requirements.items())
            or not all(_text(document.get(key)) for key in ("source_ref", "approval_ref"))
        ):
            raise ValueError("Approved structure facts missing or mismatched")
        return {
            "record": record,
            "record_sha256": sha256(canonical(record)).hexdigest(),
            "source_ref": document["source_ref"],
            "approval_ref": document["approval_ref"],
        }

    def check(self, rule_id, snapshot, task_context, binding):
        bound = {key: snapshot[key] for key in ("input_sha256", "asset_id", "slot_id")}

        def result(status, code, reason, **evidence):
            return {**bound, **binding, "status": status, "code": code, "reason": reason,
                    "evidence": {"method": "HUMAN_REVIEW", **evidence}}

        if rule_id != "product_structure":
            raise ValueError("Review only covers MAIN product structure")
        if self.review is None:
            return result("BLOCKED", "STRUCTURE_REVIEW_REQUIRED", "No pinned structure review provided")

        facts = self.task_facts(task_context["product_id"])
        if facts is None or facts != task_context["facts"]:
            return result("BLOCKED", "STRUCTURE_FACTS_CHANGED", "Review facts differ from the QA context")

        review = self.review.read()
        run = task_context["c03_evidence"]
        required_binding = {
            **{key: task_context[key] for key in ("product_id", "task_id", "run_id", "production_line")},
            "slot_id": snapshot["slot_id"],
            "input_sha256": snapshot["input_sha256"],
            "attempt": run["attempt"],
            "request_sha256": run["request_sha256"],
            "facts_file_sha256": self.facts.sha256,
            "facts_record_sha256": facts["record_sha256"],
        }
        if (not isinstance(review, dict) or review.get("schema") != "main-structure-review/1"
                or review.get("binding") != required_binding):
            return result("BLOCKED", "STRUCTURE_REVIEW_MISMATCH", "Review does not bind this run, image and facts")
        if review.get("status") != "SIGNED_OFF":
            return result("BLOCKED", "STRUCTURE_REVIEW_PENDING", "The review has not been signed off")
        if not all(_text(review.get(key)) for key in ("reviewer", "review_authority_ref")):
            return result("BLOCKED", "STRUCTURE_REVIEW_AUTHORITY_REQUIRED", "Review attribution is required")
        findings = review.get("findings")
        expected = facts["record"]["structure_requirements"]
        if (
            not isinstance(findings, dict)
            or set(findings) != set(expected)
            or any(not isinstance(item, dict) or item.get("status") not in (
                "MATCH", "MISMATCH", "NOT_VISIBLE",
            ) or not _text(item.get("observation")) for item in findings.values())
        ):
            return result("BLOCKED", "STRUCTURE_CHECKLIST_INCOMPLETE",
                          "Each approved requirement needs an observation and status")
        evidence = {
            "review_sha256": self.review.sha256, "reviewer": review["reviewer"],
            "review_authority_ref": review["review_authority_ref"],
            "findings": findings,
        }
        if any(item["status"] == "MISMATCH" for item in findings.values()):
            return result("FAIL", "STRUCTURE_MISMATCH", "A reviewed component differs from approved facts", **evidence)
        if any(item["status"] == "NOT_VISIBLE" for item in findings.values()):
            return result("BLOCKED", "STRUCTURE_NOT_VISIBLE", "A required component could not be reviewed", **evidence)
        return result("PASS", "STRUCTURE_REVIEW_MATCH", "All declared components matched in human review", **evidence)
