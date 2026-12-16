"""Read-only SKU fact intake from host-pinned owner evidence and a product master."""

from dataclasses import asdict

from ecommerce_visual.production.candidates.mcs_identity import TaskError
from ecommerce_visual.production.candidates.sku_run_bindings import SkuRunBindings
from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceRef, strict_json


class SkuOwnerFacts:
    """Read confirmed SKU values without granting render or delivery authority."""

    def __init__(self, *, roots, master_ref: SourceRef, confirmation_ref: SourceRef):
        self._reader = ProductSourceReader(roots=roots)
        self._master = master_ref
        self._confirmation = confirmation_ref

    def read_for_run(self, bindings: SkuRunBindings, identity):
        assigned = bindings.resolve(identity)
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
        size, color, count = (row.get(key) for key in ("size_or_spec", "color", "pieces_per_sales_unit"))
        if (not all(type(value) is str and value.strip() for value in (size, color))
                or type(count) is not int or count <= 0):
            raise TaskError("SKU_OWNER_FACT_INVALID", "Confirmed size, color and integer count are required")
        if (master_row.get("size") != size or type(master_row.get("piece_count")) is not int
                or master_row["piece_count"] != count):
            raise TaskError("SKU_MASTER_FACT_CONFLICT", "Confirmed size or count differs from the product master")
        owner_decision = confirmation.get("confirmation")
        if type(owner_decision) is not dict or owner_decision.get("color_label") != color:
            raise TaskError("SKU_OWNER_COLOR_CONFLICT", "SKU color differs from the owner's confirmed color label")
        return {
            "identity": assigned.to_dict(),
            "facts": {"size_or_spec": size, "color": color, "pieces_per_sales_unit": count},
            "sources": {"master": asdict(master.source), "owner_confirmation": asdict(confirmed.source)},
            "status": "OWNER_FACTS_ACCEPTED_CANDIDATE",
            "production_authorized": False,
        }

    @staticmethod
    def _select(rows, sku_id):
        if type(rows) is not list or any(type(row) is not dict for row in rows):
            raise TaskError("SKU_OWNER_SOURCE_INVALID", "An explicit list of SKU records is required")
        matches = [row for row in rows if row.get("sku_id") == sku_id]
        if len(matches) != 1:
            raise TaskError("SKU_OWNER_SCOPE_MISMATCH", "Expected one confirmed record for the assigned SKU")
        return matches[0]
