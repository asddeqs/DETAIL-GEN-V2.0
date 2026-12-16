"""P2 immutable product metadata snapshot. No Asset assembly or production access."""
import base64
from copy import deepcopy
from dataclasses import asdict
import hashlib
from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import (
    ProductReadError, JsonSKUAuthoritySource, require, text, scope, reference,
    canonical, digest, owned_reader, verified_object, wrapped, TEST_SCOPE,
    verify_master_applicability, APPLICABILITY_VERSION,
)

RESULT_VERSION = "product-repository-read/0.1.0"
SELECTION_VERSION = "product-master-selection/0.1.0"
P1_READER_SHA256 = "9c081a79408bc0e8dfe25db89299592fcd3bd0522d42eaec2a54c6e72d511002"
P1_TEST_SHA256 = "3fa20e854812050cd2e63fca6b5d2fb42a09d7d320bf1cc3c98f018dc35753a3"


class ProductRepository:
    __slots__ = ("__reader", "__descriptor", "__index", "__groups", "__selection_ref",
                 "__selection", "__sku", "__sku_binding", "__snapshot", "__sku_master_ref")

    def __init__(self):
        raise TypeError("Use ProductRepository.open")

    @classmethod
    def open(cls, *, reader=ProductSourceReader, descriptor_ref, device_binding, selection_ref=None, sku_source=None, sku_master_binding_ref=None):
        require(type(descriptor_ref) is SourceRef, "SOURCE_REF_INVALID", "descriptor_ref", "Pinned reference required")
        # Check the owning P1 source at assembly; never refresh approved pins automatically.
        from pathlib import Path
        from ecommerce_visual.repositories.product import reader as p1
        require(hashlib.sha256(Path(p1.__file__).read_bytes()).hexdigest() == P1_READER_SHA256,
                "P1_BASELINE_MISMATCH", "reader", "Approved Reader bytes changed")
        require(sku_source is None or type(sku_source) is JsonSKUAuthoritySource,
                "SKU_SOURCE_UNVERIFIED", "sku_source", "Only the scoped synthetic source implementation is admitted")
        obj = object.__new__(cls)
        obj.__reader = owned_reader(reader, device_binding)
        try:
            obj.__descriptor = obj.__reader.load_descriptor(descriptor_ref)
            obj.__index = obj.__reader.inspect_index(obj.__descriptor)
        except Exception as exc:
            raise wrapped(exc, "open") from exc
        obj.__groups = {}
        for number, row in enumerate(obj.__index.rows, 1):
            if row[1].strip():
                obj.__groups.setdefault(row[1], []).append((number, row))
        obj.__selection_ref = selection_ref
        obj.__selection = obj.__read_selection() if selection_ref is not None else None
        require(sku_master_binding_ref is None or (type(sku_master_binding_ref) is SourceRef
                and sku_master_binding_ref.version == APPLICABILITY_VERSION),
                "SKU_MASTER_BINDING_INVALID", "sku_master_binding_ref", "Pinned applicability contract required")
        obj.__sku_master_ref = sku_master_binding_ref
        obj.__sku = deepcopy(sku_source)
        obj.__sku_binding = obj.__sku.binding() if obj.__sku else None
        obj.__snapshot = digest({"contract": RESULT_VERSION, "reader_sha256": P1_READER_SHA256,
            "reader_test_sha256": P1_TEST_SHA256, "descriptor_ref": asdict(descriptor_ref),
            "descriptor_sha256": obj.__descriptor.evidence.actual_sha256,
            "index_sha256": obj.__index.evidence.actual_sha256, "device_binding_sha256": digest(device_binding),
            "selection_ref": asdict(selection_ref) if selection_ref else None, "sku_binding": obj.__sku_binding,
            "sku_master_binding_ref": asdict(sku_master_binding_ref) if sku_master_binding_ref else None})
        return obj

    @property
    def snapshot_id(self):
        return self.__snapshot

    def source_dependencies(self, *, expected_snapshot_id):
        """Copy pinned dependency evidence, not current-file validity or authority."""
        self.__check_snapshot(expected_snapshot_id)
        descriptor = self.__descriptor.evidence
        index = self.__index.evidence
        require(type(descriptor.source) is SourceRef and type(index.source) is SourceRef
                and descriptor.source.sha256 == descriptor.actual_sha256
                and index.source.sha256 == index.actual_sha256
                and self.__descriptor.index == index.source,
                "DEPENDENCY_EVIDENCE_INVALID", "source_dependencies", "Frozen P1 bindings must agree")
        return {"version": "product-repository-dependencies/0.1.0",
                "repository_snapshot_id": self.__snapshot,
                "dependencies": {
                    "DESCRIPTOR": {"source_ref": asdict(descriptor.source),
                                   "expected_sha256": descriptor.actual_sha256},
                    "INDEX": {"source_ref": asdict(index.source),
                              "expected_sha256": index.actual_sha256}}}

    @property
    def diagnostics(self):
        return {"unresolved_rows": [{"data_row": n, "values": list(row), "status": "PRODUCT_ID_UNRESOLVED"}
                for n, row in enumerate(self.__index.rows, 1) if not row[1].strip()],
                "snapshot_kind": "INDEX_METADATA_AND_EXPECTED_MASTER_PINS", "master_verification": "ON_GET_ONLY"}

    def __check_snapshot(self, expected):
        require(type(expected) is str and expected == self.__snapshot, "SNAPSHOT_MISMATCH", "snapshot_id", "Exact snapshot required")

    def __read_selection(self):
        require(type(self.__selection_ref) is SourceRef and self.__selection_ref.version == SELECTION_VERSION,
                "MASTER_SELECTION_UNVERIFIED", "selection", "Pinned supported SelectionManifest required")
        try:
            _, value = verified_object(self.__reader, self.__selection_ref)
            require(set(value) == {"version", "descriptor_sha256", "index_sha256", "selections"}
                    and value["descriptor_sha256"] == self.__descriptor.evidence.actual_sha256
                    and value["index_sha256"] == self.__index.evidence.actual_sha256
                    and type(value["selections"]) is list,
                    "MASTER_SELECTION_UNVERIFIED", "selection", "Selection must bind original descriptor/index")
            seen = set()
            for row in value["selections"]:
                require(type(row) is dict and set(row) == {"product_id", "task_scope", "master_ref", "authority_ref"}
                        and text(row["product_id"]), "MASTER_SELECTION_UNVERIFIED", "selection", "Exact selection fields required")
                scope(row["task_scope"])
                master = reference(row["master_ref"]); reference(row["authority_ref"])
                require(master in dict(self.__descriptor.masters).values() and any(
                    r[1] == row["product_id"] and dict(self.__descriptor.masters).get(r[0]) == master
                    for r in self.__index.rows), "MASTER_SELECTION_UNVERIFIED", "master_ref", "Selected source not in indexed candidates")
                key = (row["product_id"], canonical(row["task_scope"]))
                require(key not in seen, "SELECTION_CONFLICT", "selection", "Multiple choices for identical scope")
                seen.add(key)
            return value
        except ProductReadError:
            raise
        except Exception as exc:
            raise wrapped(exc, "selection") from exc

    def __select(self, product_id, candidates, master_ref, task_scope):
        if master_ref is not None:
            require(type(master_ref) is SourceRef, "QUERY_INVALID", "master_ref", "SourceRef required")
        choices = []
        if self.__selection is not None:
            require(self.__read_selection() == self.__selection, "MASTER_SELECTION_UNVERIFIED", "selection", "Selection snapshot changed")
            rules = [r for r in self.__selection["selections"] if r["product_id"] == product_id]
            if rules:
                require(task_scope is not None or any(r["task_scope"] is None for r in rules),
                        "MASTER_SCOPE_REQUIRED", product_id, "Scoped selection requires task/run context")
                choices = [r for r in rules if r["task_scope"] is None or r["task_scope"] == task_scope]
                require(len(choices) == 1, "SELECTION_CONFLICT" if choices else "MASTER_SELECTION_UNVERIFIED",
                        product_id, "Exactly one applicable selection required")
        if choices:
            choice = choices[0]; selected_ref = reference(choice["master_ref"])
            require(master_ref is None or selected_ref == master_ref, "MASTER_SELECTION_UNVERIFIED", "master_ref", "Caller differs from fixed choice")
            try:
                auth_ref = reference(choice["authority_ref"])
                _, authority = verified_object(self.__reader, auth_ref)
                require(set(authority) == {"version", "record_type", "scope", "selection_sha256"}
                        and authority["record_type"] == "MASTER_SELECTION" and authority["scope"] == TEST_SCOPE
                        and authority["selection_sha256"] == digest({k: choice[k] for k in ("product_id", "task_scope", "master_ref")}),
                        "MASTER_SELECTION_UNVERIFIED", "authority", "Current synthetic scoped selection evidence required")
            except ProductReadError:
                raise
            except Exception as exc:
                raise wrapped(exc, "selection_authority") from exc
            candidates = [(n, r) for n, r in candidates if dict(self.__descriptor.masters).get(r[0]) == selected_ref]
            require(len(candidates) == 1, "AMBIGUOUS_PRODUCT_MASTER", product_id, "Selected reference must identify one index row")
            return candidates[0], {"selection_ref": asdict(self.__selection_ref), "authority_ref": asdict(auth_ref),
                                   "task_scope": deepcopy(choice["task_scope"])}
        require(len(candidates) == 1, "MASTER_SELECTION_UNVERIFIED" if master_ref else "AMBIGUOUS_PRODUCT_MASTER",
                product_id, "Explicit evidenced selection required for multiple masters")
        if master_ref is not None:
            require(dict(self.__descriptor.masters).get(candidates[0][1][0]) == master_ref,
                    "MASTER_SELECTION_UNVERIFIED", "master_ref", "Caller source not indexed")
        return candidates[0], None

    def get(self, product_id, *, expected_snapshot_id, master_ref=None, task_scope=None):
        self.__check_snapshot(expected_snapshot_id)
        require(text(product_id), "QUERY_INVALID", "product_id", "Exact nonempty string required")
        require(master_ref is None or type(master_ref) is SourceRef,
                "QUERY_INVALID", "master_ref", "Explicit SourceRef required")
        task_scope = scope(task_scope)
        candidates = self.__groups.get(product_id)
        if not candidates:
            return {"result_version": RESULT_VERSION, "snapshot_id": self.__snapshot, "status": "NOT_FOUND", "product": None}
        (number, row), selection = self.__select(product_id, candidates, master_ref, task_scope)
        try:
            identity = self.__reader.read_master(self.__descriptor, row)
            if selection:
                self.__reader.read_verified(self.__selection_ref, expected_version=self.__selection_ref.version)
                auth = reference(selection["authority_ref"])
                self.__reader.read_verified(auth, expected_version=auth.version)
        except Exception as exc:
            raise wrapped(exc, "get") from exc
        product = {"product_id": identity.product_id, "master_ref": asdict(identity.evidence.source),
                   "data_row": number, "index_values": list(row), "source_fields": list(identity.source_fields),
                   "profile": identity.profile, "source_integrity": "SHA_MATCH", "selection_evidence": selection,
                   "identity_scope": "SCOPED_SYNTHETIC_SELECTION" if selection else "IDENTITY_ONLY",
                   "source_payload": strict_json(identity.evidence.raw), "source_raw": identity.evidence.raw,
                   "fact_authority": "NOT_EVALUATED", "authorization": "NOT_EVALUATED"}
        return {"result_version": RESULT_VERSION, "snapshot_id": self.__snapshot, "status": "OK", "product": product}

    def list(self, *, expected_snapshot_id, limit=20, cursor=None, status_filter=None):
        self.__check_snapshot(expected_snapshot_id)
        require(type(limit) is int and 1 <= limit <= 100 and (status_filter is None or text(status_filter)),
                "QUERY_INVALID", "pagination", "limit 1..100 non-bool; exact optional status")
        query = digest({"view": "product-metadata", "status_filter": status_filter, "limit": limit})
        offset = 0
        if cursor is not None:
            try:
                require(text(cursor) and len(cursor) <= 4096, "CURSOR_INVALID", "cursor", "Bounded cursor text required")
                raw = base64.b64decode(cursor.encode('ascii'), altchars=b'-_', validate=True)
                value = strict_json(raw)
                require(set(value) == {"contract", "snapshot_id", "query", "offset"}
                        and value["contract"] == RESULT_VERSION and value["snapshot_id"] == self.__snapshot
                        and value["query"] == query and type(value["offset"]) is int and value["offset"] >= 0,
                        "CURSOR_INVALID", "cursor", "Stale or invalid continuation state")
                offset = value["offset"]
            except ProductReadError:
                raise
            except Exception as exc:
                raise ProductReadError("CURSOR_INVALID", "cursor", str(exc)) from exc
        groups = [(key, self.__groups[key]) for key in sorted(self.__groups)
                  if status_filter is None or any(r[3] == status_filter for _, r in self.__groups[key])]
        items = [{"product_id": key, "master_count": len(rows),
                  "selection_state": "MULTIPLE_REQUIRES_SELECTION" if len(rows) > 1 else "SINGLE_CANDIDATE",
                  "verification_state": "NOT_EVALUATED", "candidates": [{"data_row": n, "index_values": list(r),
                      "master_ref": asdict(dict(self.__descriptor.masters)[r[0]]) if r[0] in dict(self.__descriptor.masters) else None}
                      for n, r in rows]} for key, rows in groups[offset:offset+limit]]
        following = offset + limit
        token = base64.urlsafe_b64encode(canonical({"contract": RESULT_VERSION, "snapshot_id": self.__snapshot,
                    "query": query, "offset": following})).decode('ascii') if following < len(groups) else None
        return {"result_version": RESULT_VERSION, "snapshot_id": self.__snapshot, "items": items, "total": len(groups),
                "unresolved_row_count": len(self.diagnostics["unresolved_rows"]), "next_cursor": token}

    def resolve_sku(self, product_id, sku_id, *, expected_snapshot_id, task_scope=None):
        self.__check_snapshot(expected_snapshot_id)
        require(text(product_id) and text(sku_id), "QUERY_INVALID", "sku", "Explicit product and sales SKU required")
        task_scope = scope(task_scope)
        require(self.__sku is not None, "SKU_SOURCE_UNCONFIGURED", "sku_source", "No authority source selected")
        product = self.get(product_id, expected_snapshot_id=expected_snapshot_id, task_scope=task_scope)
        require(product["status"] == "OK", "PRODUCT_NOT_FOUND", product_id, "SKU requires a verified product identity")
        require(self.__sku.binding() == self.__sku_binding, "SKU_SOURCE_UNVERIFIED", "sku_source", "Source binding changed")
        result = self.__sku.read_record(product_id=product_id, sku_id=sku_id, task_scope=task_scope)
        require(self.__sku.binding() == self.__sku_binding, "SKU_SOURCE_UNVERIFIED", "sku_source", "Source binding changed")
        selection = product["product"]["selection_evidence"]
        if selection is not None:
            require(result["task_scope"] == selection["task_scope"], "SKU_SOURCE_UNVERIFIED", "task_scope",
                    "SKU evidence cannot broaden the selected master scope")
        applicability = verify_master_applicability(self.__reader, self.__sku_master_ref,
            product["product"], result, task_scope)
        # Close the aggregate read window: SKU I/O must not hide a changed product source.
        final_product = self.get(product_id, expected_snapshot_id=expected_snapshot_id, task_scope=task_scope)
        require(final_product == product, "SOURCE_CHANGED_DURING_READ", "product/sku", "Product changed during SKU lookup")
        self.__reader.read_verified(self.__sku_master_ref, expected_version=APPLICABILITY_VERSION)
        evidence_ref = reference(applicability["evidence_ref"])
        self.__reader.read_verified(evidence_ref, expected_version=evidence_ref.version)
        return {**deepcopy(result), "snapshot_id": self.__snapshot,
                "product_master_ref": product["product"]["master_ref"], "master_applicability": applicability}
