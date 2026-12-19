"""Versioned MAIN product-facts intake candidate for independently pinned reviews."""

from dataclasses import asdict

from ecommerce_visual.entrypoints.main_product_facts import REQUIRED_FACTS, _valid_value
from ecommerce_visual.infrastructure.paths.path_resolver import load_device_config
from ecommerce_visual.production.main.prompt_r01.registry import digest, encode
from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceReadError, SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import ProductReadError, text, verified_object


CONTRACT_VERSION = "main-approved-product-facts/1-candidate"
REVIEW_VERSION = "main-product-facts-review/1-candidate"
_TASK_FIELDS = {"task_id", "run_id", "product_id", "production_line", "image_slot_id", "sku_id"}


class MainApprovedProductFacts:
    """The host must configure the original sources and reviews it trusts."""

    def __init__(self, *, roots, descriptor_ref=None, trusted_reviews=()):
        self._reader = ProductSourceReader(roots=roots)
        self._descriptor_ref = descriptor_ref
        self._trusted_reviews = frozenset(trusted_reviews)

    @classmethod
    def from_device_config(cls, *, device_config, descriptor_ref, trusted_reviews=()):
        """Bind the same catalog and trusted reviews to one device's local directories."""
        config = load_device_config(device_config)
        return cls(roots=config["roots"], descriptor_ref=descriptor_ref, trusted_reviews=trusted_reviews)

    def accept(self, *, task, review_ref=None, allow_missing_materials=False):
        """Return the candidate M02 facts and evidence for this MAIN-01 Run."""
        result = {"contract_version": CONTRACT_VERSION, "status": "BLOCKED",
                  "production_authorized": False, "facts": {}}

        def block(code, **detail):
            return result | {"blockers": [{"code": code, **detail}]}

        if (type(task) is not dict or set(task) != _TASK_FIELDS
                or not all(text(task[key]) for key in _TASK_FIELDS - {"sku_id"})
                or (task["sku_id"] is not None and not text(task["sku_id"]))
                or (task["production_line"], task["image_slot_id"]) != ("MAIN", "MAIN-01")):
            return block("MAIN_PRODUCT_TASK_INVALID")
        result["task"] = dict(task)
        if self._descriptor_ref is None:
            return block("PRODUCT_DESCRIPTOR_REQUIRED")
        try:
            descriptor = self._reader.load_descriptor(self._descriptor_ref)
            index = self._reader.inspect_index(descriptor)
            matches = [row for row in index.rows if row[1] == task["product_id"]]
            if not matches:
                return block("PRODUCT_NOT_FOUND")
            if len(matches) != 1:
                return block("AMBIGUOUS_PRODUCT_MASTER")
            identity = self._reader.read_master(descriptor, matches[0])
            master = identity.evidence
            master_document = strict_json(master.raw)
        except SourceReadError as exc:
            return block(exc.code, stage="product_source", location=exc.location)
        source = {"descriptor_ref": asdict(descriptor.evidence.source),
                  "index_ref": asdict(index.evidence.source), "master_ref": asdict(master.source)}
        result["product_source"] = source

        if review_ref is None:
            return block("PRODUCT_FACT_REVIEW_REQUIRED")
        if (type(review_ref) is not SourceRef or review_ref.version != REVIEW_VERSION
                or review_ref not in self._trusted_reviews):
            return block("PRODUCT_FACT_REVIEW_UNTRUSTED")
        try:
            _, review = verified_object(self._reader, review_ref)
        except (SourceReadError, ProductReadError) as exc:
            return block(exc.code, stage="review", location=exc.location)
        if review.get("task") != task or review.get("product_source") != source:
            return block("PRODUCT_FACT_REVIEW_MISMATCH")
        if (review.get("status") != "SIGNED_OFF" or not text(review.get("reviewer"))
                or not text(review.get("approval_ref")) or type(review.get("facts")) is not dict):
            return block("PRODUCT_FACT_SIGNOFF_REQUIRED")

        approved = {}
        blockers = []
        for field in REQUIRED_FACTS:
            entry = review["facts"].get(field)
            if (type(entry) is not dict or entry.get("status") != "VERIFIED"
                    or "value" not in entry or not text(entry.get("evidence_ref"))):
                if field == "materials" and allow_missing_materials is True:
                    result["warnings"] = [{
                        "field": field, "code": "PRODUCT_MATERIALS_PENDING",
                        "question": f"{task['product_id']} 的主体面料以哪份资料为准？",
                    }]
                    continue
                blockers.append({"field": field, "code": "PRODUCT_FACT_UNVERIFIED"})
                continue
            value = entry["value"]
            if not _valid_value(field, value, task["sku_id"]):
                blockers.append({"field": field, "code": "PRODUCT_FACT_INVALID"})
            elif field in master_document and master_document[field] != value:
                blockers.append({"field": field, "code": "PRODUCT_FACT_SOURCE_CONFLICT"})
            else:
                approved[field] = value
        if blockers:
            return result | {"blockers": blockers}

        try:
            self._reader.read_master(descriptor, matches[0])
            self._reader.read_verified(review_ref, expected_version=REVIEW_VERSION)
        except SourceReadError as exc:
            return block(exc.code, stage="source_recheck", location=exc.location)
        evidence = {"run_id": task["run_id"], "master": master.actual_sha256,
                    "review_ref": asdict(review_ref), "reviewer": review["reviewer"],
                    "approval_ref": review["approval_ref"],
                    "fact_sources": {key: review["facts"][key]["evidence_ref"] for key in approved},
                    "fact_hashes": {key: digest(value) for key, value in approved.items()}}
        evidence["snapshot"] = digest({"task": task, "source": source, "evidence": evidence})
        facts = dict(approved)
        if type(facts["structure"]) is not str:
            facts["structure"] = encode(facts["structure"])
        return result | {"status": "M02_PRODUCT_FACTS_ACCEPTED_CANDIDATE",
                         "facts": facts, "evidence": evidence, "blockers": []}
