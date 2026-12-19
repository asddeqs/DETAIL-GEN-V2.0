"""Read-only SKU fact intake from host-pinned owner evidence and a product master."""

from dataclasses import asdict

from ecommerce_visual.production.candidates.mcs_identity import TaskError
from ecommerce_visual.production.candidates.sku_run_bindings import SkuRunBindings
from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceRef, strict_json


class SkuOwnerFacts:
    """Read confirmed SKU values without granting render or delivery authority."""

    def __init__(self, *, roots, master_ref: SourceRef, confirmation_ref: SourceRef | None = None):
        self._reader = ProductSourceReader(roots=roots)
        self._master = master_ref
        self._confirmation = confirmation_ref

    def read_for_run(self, bindings: SkuRunBindings, identity, *, include_master_color=False):
        assigned = bindings.resolve(identity)
        if self._confirmation is None:
            raise TaskError("SKU_OWNER_SOURCE_INVALID", "Pinned owner confirmation required")
        master = self._reader.read_verified(self._master, expected_version=self._master.version)
        confirmed = self._reader.read_verified(self._confirmation, expected_version=self._confirmation.version)
        master_data = strict_json(master.raw, master.source.relative_path)
        confirmation = strict_json(confirmed.raw, confirmed.source.relative_path)
        if master_data.get("version") != master.source.version:
            raise TaskError("SKU_MASTER_VERSION_MISMATCH", "Product master differs from the host version")
        if any(document.get("product_id") != assigned.product_id for document in (master_data, confirmation)):
            raise TaskError("SKU_FACT_PRODUCT_MISMATCH", "Product master and owner confirmation must match the Run")

        master_row = self._select(master_data.get("skus"), assigned.sku_id)
        row = self._select(confirmation.get("sku_facts"), assigned.sku_id)
        facts = self._check_values(master_row, row)
        owner_decision = confirmation.get("confirmation")
        if type(owner_decision) is not dict or owner_decision.get("color_label") != facts["color"]:
            raise TaskError("SKU_OWNER_COLOR_CONFLICT", "SKU color differs from the owner's confirmed color label")
        result = {
            "identity": assigned.to_dict(),
            "facts": facts,
            "sources": {"master": asdict(master.source), "owner_confirmation": asdict(confirmed.source)},
            "status": "OWNER_FACTS_ACCEPTED_CANDIDATE",
            "production_authorized": False,
        }
        if include_master_color:
            master_color = master_row.get("color")
            if type(master_color) is not str or not master_color.strip():
                raise TaskError("SKU_MASTER_COLOR_REQUIRED", "Original master color label required")
            result["master_color"] = master_color
        return result

    @staticmethod
    def _check_values(master_row, row):
        """Shared fact-value check for both the existing Run and specification entry."""
        size, color, count = (row.get(key) for key in ("size_or_spec", "color", "pieces_per_sales_unit"))
        if (not all(type(value) is str and value.strip() for value in (size, color))
                or type(count) is not int or count <= 0):
            raise TaskError("SKU_OWNER_FACT_INVALID", "Confirmed size, color and integer count are required")
        if (master_row.get("size") != size or type(master_row.get("piece_count")) is not int
                or master_row["piece_count"] != count):
            raise TaskError("SKU_MASTER_FACT_CONFLICT", "Confirmed size or count differs from the product master")
        return {"size_or_spec": size, "color": color, "pieces_per_sales_unit": count}

    def read_for_specification(self, repository, *, expected_snapshot_id, product_id, specification_id,
                               color, size_or_spec, pieces_per_sales_unit, task_scope=None, sku_source=None):
        """Check an internal specification against the live master and independent evidence.

        Existing registered test records can be looked up using their source row's
        historical code. Code-free records require a pinned specification confirmation.
        Neither route grants production authority or creates a Run.
        """
        from ecommerce_visual.repositories.product.repository_r02 import ProductRepository
        from ecommerce_visual.repositories.product.sku_source import JsonSKUAuthoritySource, TEST_SCOPE

        if type(repository) is not ProductRepository:
            raise TaskError("SPECIFICATION_REPOSITORY_REQUIRED", "Expected the live specification repository")
        if (sku_source is None) == (self._confirmation is None):
            raise TaskError("SPECIFICATION_FACT_SOURCE_REQUIRED", "Select exactly one independent fact source")
        selected = repository.match_specification(product_id, expected_snapshot_id=expected_snapshot_id,
            color=color, size_or_spec=size_or_spec, pieces_per_sales_unit=pieces_per_sales_unit,
            task_scope=task_scope, master_ref=self._master)
        combination = selected["specification"]
        if combination["specification_id"] != specification_id or selected["master_ref"] != asdict(self._master):
            raise TaskError("SPECIFICATION_IDENTITY_MISMATCH", "Specification or source differs from the live repository")
        master = self._reader.read_verified(self._master, expected_version=self._master.version)
        master_data = strict_json(master.raw, master.source.relative_path)
        if master_data.get("version") != master.source.version:
            raise TaskError("SKU_MASTER_VERSION_MISMATCH", "Product master differs from the host version")
        if master_data.get("product_id", master_data.get("id")) != product_id:
            raise TaskError("SKU_FACT_PRODUCT_MISMATCH", "Product master differs from the selected product")
        rows = master_data.get("skus", [])
        matches = [row for index, row in enumerate(rows) if f"/skus/{index}" == combination["source_pointer"]]
        if len(matches) != 1 or type(matches[0]) is not dict:
            raise TaskError("SKU_OWNER_SCOPE_MISMATCH", "Expected the original explicit master combination")
        master_row = matches[0]
        sources = {"master": asdict(master.source)}
        if sku_source is not None:
            if type(sku_source) is not JsonSKUAuthoritySource or not isinstance(master_row.get("sku_id"), str) or not master_row["sku_id"].strip():
                raise TaskError("SPECIFICATION_FACT_SOURCE_REQUIRED", "Registered source needs the original registered row code")
            record = sku_source.read_record(product_id=product_id, sku_id=master_row["sku_id"], task_scope=task_scope)
            row = dict(size_or_spec=record["size_or_spec"], color=record["color"],
                       pieces_per_sales_unit=record["packaging"]["pieces_per_sales_unit"])
            sources.update(registered_test_source=sku_source.binding(), ownership_review=record["ownership_review_ref"])
            evidence_scope = TEST_SCOPE
            status = "REGISTERED_SPECIFICATION_CHECKED_CANDIDATE"
        else:
            confirmed = self._reader.read_verified(self._confirmation, expected_version=self._confirmation.version)
            confirmation = strict_json(confirmed.raw, confirmed.source.relative_path)
            if (confirmation.get("version") != confirmed.source.version or confirmation.get("product_id") != product_id
                    or confirmation.get("master_ref") != asdict(self._master) or "task_scope" not in confirmation
                    or (confirmation["task_scope"] is not None and confirmation["task_scope"] != task_scope)):
                raise TaskError("SPECIFICATION_CONFIRMATION_MISMATCH", "Confirmation must bind this master and task scope")
            row = self._select(confirmation.get("specification_facts"), specification_id, field="specification_id")
            owner_decision = confirmation.get("confirmation")
            if type(owner_decision) is not dict or owner_decision.get("color_label") != row.get("color"):
                raise TaskError("SKU_OWNER_COLOR_CONFLICT", "Color differs from the confirmation label")
            sources["owner_confirmation"] = asdict(confirmed.source)
            evidence_scope = "PINNED_SPECIFICATION_CANDIDATE"
            status = "OWNER_SPECIFICATION_CHECKED_CANDIDATE"
        facts = self._check_values(master_row, row)
        if facts["color"] != master_row.get("color") or facts != {key: combination[key] for key in facts}:
            raise TaskError("SPECIFICATION_FACT_CONFLICT", "Checked facts differ from the selected specification")
        # A source update during the independent checks must not change the match.
        if repository.match_specification(product_id, expected_snapshot_id=expected_snapshot_id,
                color=color, size_or_spec=size_or_spec, pieces_per_sales_unit=pieces_per_sales_unit,
                task_scope=task_scope, master_ref=self._master) != selected:
            raise TaskError("SPECIFICATION_IDENTITY_MISMATCH", "Selected specification changed during checking")
        return dict(status=status, product_id=product_id, specification_id=specification_id,
                    facts=facts, sources=sources, evidence_scope=evidence_scope, production_authorized=False)

    @staticmethod
    def _select(rows, sku_id, *, field="sku_id"):
        if type(rows) is not list or any(type(row) is not dict for row in rows):
            raise TaskError("SKU_OWNER_SOURCE_INVALID", "An explicit list of SKU records is required")
        matches = [row for row in rows if row.get(field) == sku_id]
        if len(matches) != 1:
            raise TaskError("SKU_OWNER_SCOPE_MISMATCH", "Expected one confirmed record for the assigned SKU")
        return matches[0]

