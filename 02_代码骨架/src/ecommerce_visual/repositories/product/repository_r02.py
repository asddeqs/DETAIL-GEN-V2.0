"""R02 candidate: read a product's declared specifications by product number."""
from copy import deepcopy

from ecommerce_visual.repositories.product.repository import ProductRepository as PreviousRepository
from ecommerce_visual.repositories.product.sku_source import digest, require


SPECIFICATION_VERSION = "product-specification-read/1-candidate"
SPECIFICATION_ID_VERSION = "product-specification-identity/1-candidate"


def _label(value):
    return type(value) is str and bool(value.strip()) and value == value.strip()


def _quantity(value):
    return type(value) is int and value > 0


def _specification_id(product_id, combination):
    # The internal identity describes the exact business combination. A device,
    # source revision, row position or sales-platform code must not change it.
    identity = dict(version=SPECIFICATION_ID_VERSION, product_id=product_id,
                    color=combination["color"], size_or_spec=combination["size_or_spec"],
                    pieces_per_sales_unit=combination["pieces_per_sales_unit"])
    return "SPEC-" + digest(identity)


class ProductRepository(PreviousRepository):
    """Extend the pinned repository without changing its existing entrypoints."""

    __slots__ = ()

    def get_specifications(self, product_id, *, expected_snapshot_id, master_ref=None, task_scope=None):
        """Read declared options and explicit combinations; do not invent extra combinations."""
        result = self.get(product_id, expected_snapshot_id=expected_snapshot_id,
                          master_ref=master_ref, task_scope=task_scope)
        require(result["status"] == "OK", "PRODUCT_NOT_FOUND", product_id,
                "Specifications require an indexed, verified product master")
        product = result["product"]
        master = product["source_payload"]

        sizes = master.get("sizes", [])
        require(type(sizes) is list and all(_label(size) for size in sizes)
                and len(sizes) == len(set(sizes)), "PRODUCT_SPECIFICATION_INVALID", "sizes",
                "Declared sizes must be unique, nonempty labels")
        packs = master.get("packs", [])
        require(type(packs) is list and all(type(pack) is dict and _label(pack.get("name"))
                and _quantity(pack.get("quantity")) for pack in packs),
                "PRODUCT_SPECIFICATION_INVALID", "packs", "Declared packages require a label and positive integer quantity")
        names = [pack["name"] for pack in packs]
        require(len(names) == len(set(names)), "PRODUCT_SPECIFICATION_CONFLICT", "packs",
                "Declared package labels must be unambiguous")
        counts = list(dict.fromkeys(pack["quantity"] for pack in packs))

        color = master.get("sales_color")
        if color is None:
            color = master.get("color")
        require(color is None or _label(color), "PRODUCT_SPECIFICATION_INVALID", "color",
                "Declared sales color must be a nonempty label")
        rows = master.get("skus", [])
        require(type(rows) is list, "PRODUCT_SPECIFICATION_INVALID", "skus", "Expected explicit specification rows")
        combinations, seen = [], set()
        for index, row in enumerate(rows):
            location = f"/skus/{index}"
            require(type(row) is dict and _label(row.get("size")) and _quantity(row.get("piece_count"))
                    and _label(row.get("color")), "PRODUCT_SPECIFICATION_INVALID", location,
                    "An explicit combination requires size, color and positive integer quantity")
            size, quantity, row_color = row["size"], row["piece_count"], row["color"]
            require((not sizes or size in sizes) and (not counts or quantity in counts),
                    "PRODUCT_SPECIFICATION_CONFLICT", location, "Combination conflicts with declared size or package choices")
            key = (row_color, size, quantity)
            require(key not in seen, "PRODUCT_SPECIFICATION_CONFLICT", location, "Duplicate explicit specification combination")
            seen.add(key)
            display_name = row.get("display_name")
            require(display_name is None or _label(display_name), "PRODUCT_SPECIFICATION_INVALID", location,
                    "Combination display name must be a nonempty label when present")
            combinations.append(dict(color=row_color, size_or_spec=size, pieces_per_sales_unit=quantity,
                                     display_name=display_name, source_pointer=location))

        # Declared dimensions and actual listed combinations are different pieces
        # of evidence. Do not form a Cartesian product or assign sales identifiers.
        available_sizes = sizes or list(dict.fromkeys(row["size_or_spec"] for row in combinations))
        available_counts = counts or list(dict.fromkeys(row["pieces_per_sales_unit"] for row in combinations))
        colors = list(dict.fromkeys(([color] if color is not None else []) + [row["color"] for row in combinations]))
        require(available_sizes and available_counts and colors, "PRODUCT_SPECIFICATION_INCOMPLETE", product_id,
                "The product master does not state all size, package and color options")
        return dict(version=SPECIFICATION_VERSION, status="OK", product_id=product_id,
                    snapshot_id=result["snapshot_id"], master_ref=deepcopy(product["master_ref"]),
                    selection_evidence=deepcopy(product["selection_evidence"]),
                    master_source_integrity=product["source_integrity"],
                    sizes=list(available_sizes), package_quantities=list(available_counts), colors=colors,
                    declared_packages=deepcopy(packs), explicit_combinations=combinations,
                    combination_status="MASTER_ROWS_PRESENT" if combinations else "NO_EXPLICIT_MASTER_ROWS",
                    fact_authority=product["fact_authority"], authorization=product["authorization"],
                    generation_authorized=False)

    def list_matching_specifications(self, product_id, *, expected_snapshot_id, color=None,
                                     size_or_spec=None, pieces_per_sales_unit=None,
                                     master_ref=None, task_scope=None):
        """Return internal identities only for exact, explicit master combinations."""
        require(_label(product_id) and (color is None or _label(color))
                and (size_or_spec is None or _label(size_or_spec))
                and (pieces_per_sales_unit is None or _quantity(pieces_per_sales_unit)),
                "PRODUCT_SPECIFICATION_QUERY_INVALID", product_id,
                "Expected exact product/optional color, size and positive integer package quantity")
        result = self.get_specifications(product_id, expected_snapshot_id=expected_snapshot_id,
                                         master_ref=master_ref, task_scope=task_scope)
        rows = result["explicit_combinations"]
        require(bool(rows), "PRODUCT_SPECIFICATION_COMBINATIONS_MISSING", product_id,
                "Declared dimensions alone do not establish an explicit combination")
        matches = [dict(row, specification_id=_specification_id(product_id, row)) for row in rows
                   if (color is None or row["color"] == color)
                   and (size_or_spec is None or row["size_or_spec"] == size_or_spec)
                   and (pieces_per_sales_unit is None or row["pieces_per_sales_unit"] == pieces_per_sales_unit)]
        require(bool(matches), "PRODUCT_SPECIFICATION_COMBINATION_NOT_FOUND", product_id,
                "No explicit combination matches the requested specifications")
        require(len({row["specification_id"] for row in matches}) == len(matches),
                "PRODUCT_SPECIFICATION_ID_CONFLICT", product_id, "Ambiguous internal specification identity")
        return dict(version=SPECIFICATION_ID_VERSION, status="OK", product_id=product_id,
                    snapshot_id=result["snapshot_id"], master_ref=result["master_ref"],
                    selection_evidence=result["selection_evidence"], master_source_integrity=result["master_source_integrity"],
                    matches=matches, fact_authority=result["fact_authority"],
                    authorization=result["authorization"], generation_authorized=False)

    def match_specification(self, product_id, *, expected_snapshot_id, color=None,
                            size_or_spec=None, pieces_per_sales_unit=None,
                            master_ref=None, task_scope=None):
        """Resolve a single exact combination, rejecting an ambiguous request."""
        result = self.list_matching_specifications(product_id, expected_snapshot_id=expected_snapshot_id,
                                                   color=color, size_or_spec=size_or_spec,
                                                   pieces_per_sales_unit=pieces_per_sales_unit,
                                                   master_ref=master_ref, task_scope=task_scope)
        matches = result.pop("matches")
        require(len(matches) == 1, "PRODUCT_SPECIFICATION_SELECTION_AMBIGUOUS", product_id,
                "Multiple combinations match; provide more specification details or list available choices")
        return dict(result, specification=matches[0])
