"""P2 offline SKU source contract; only synthetic authority is supported in this batch."""
from copy import deepcopy
from dataclasses import asdict
import hashlib
import json
from typing import Protocol

from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceRef, strict_json

SKU_VERSION = "sku-authority-read/0.1.0"
TEST_SCOPE = "SYNTHETIC_TEST_ONLY"


class ProductReadError(ValueError):
    def __init__(self, code, location, message, upstream=None):
        self.code, self.location = code, str(location)
        self.upstream = deepcopy(upstream)
        super().__init__(f"{code}: {location}: {message}")


def require(ok, code, location, message):
    if not ok:
        raise ProductReadError(code, location, message)


def text(value):
    return type(value) is str and bool(value.strip())


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def scope(value):
    require(value is None or (type(value) is dict and {"task_id", "run_id"} <= set(value)
            <= {"task_id", "run_id", "module_id", "object_id", "group_id"}
            and all(text(v) for v in value.values())), "QUERY_INVALID", "task_scope", "Explicit task/run strings required")
    return deepcopy(value)


def reference(value):
    require(type(value) is dict and set(value) == {"root", "relative_path", "sha256", "version"},
            "SOURCE_REF_INVALID", "source_ref", "Exact source reference fields required")
    return SourceRef(**value)


def owned_reader(factory, binding):
    # Bind the public P1 factory to an owned roots copy; no private Reader state is accessed.
    require(factory is ProductSourceReader, "READER_UNSUPPORTED", "reader", "Pinned P1 Reader class required")
    require(type(binding) is dict and set(binding) == {"device_id", "roots", "scope"}
            and text(binding["device_id"]) and binding["scope"] == TEST_SCOPE
            and type(binding["roots"]) is dict and bool(binding["roots"])
            and all(text(k) and text(v) for k, v in binding["roots"].items()),
            "DEVICE_BINDING_INVALID", "device_binding", "Explicit controlled synthetic roots required")
    return factory(roots=deepcopy(binding["roots"]))


def verified_object(reader, ref):
    evidence = reader.read_verified(ref, expected_version=ref.version)
    obj = strict_json(evidence.raw, ref.relative_path)
    require(obj.get("version") == ref.version, "SOURCE_VERSION_MISMATCH", ref.relative_path, "Pinned document version differs")
    return evidence, obj


def wrapped(exc, location):
    return ProductReadError(getattr(exc, "code", "SOURCE_READ_FAILED"), location, str(exc),
                            {"type": type(exc).__name__, "code": getattr(exc, "code", None),
                             "location": getattr(exc, "location", None), "message": str(exc)})


class SKUAuthoritySource(Protocol):
    def binding(self) -> dict: ...
    def read_record(self, *, product_id, sku_id, task_scope=None) -> dict: ...


class JsonSKUAuthoritySource:
    """Pinned synthetic JSON implementation. No approval service, inference or writes."""
    __slots__ = ("__reader", "__source", "__authority", "__binding")

    def __init__(self):
        raise TypeError("Use JsonSKUAuthoritySource.open")

    @classmethod
    def open(cls, *, reader=ProductSourceReader, device_binding, source_ref, authority_ref):
        require(type(source_ref) is SourceRef and type(authority_ref) is SourceRef,
                "SKU_SOURCE_UNVERIFIED", "source", "Pinned source and authority references required")
        require(source_ref.version == SKU_VERSION, "PROFILE_UNSUPPORTED", "sku_source", "Supported SKU contract required")
        obj = object.__new__(cls)
        obj.__reader = owned_reader(reader, device_binding)
        obj.__source, obj.__authority = source_ref, authority_ref
        obj.__binding = {"source": asdict(source_ref), "authority": asdict(authority_ref),
                         "device_binding_sha256": digest(device_binding), "contract": SKU_VERSION}
        obj.__load()  # Invalid/unverified input does not create a successful source.
        return obj

    def binding(self):
        return deepcopy(self.__binding)

    def __load(self):
        try:
            _, authority = verified_object(self.__reader, self.__authority)
            require(set(authority) == {"version", "record_type", "scope", "source_ref"}
                    and authority["record_type"] == "SKU_SOURCE" and authority["scope"] == TEST_SCOPE
                    and authority["source_ref"] == asdict(self.__source),
                    "SKU_SOURCE_UNVERIFIED", "authority", "Pinned synthetic source authority required")
            evidence, data = verified_object(self.__reader, self.__source)
            require(set(data) == {"version", "records"} and type(data["records"]) is list,
                    "SKU_SOURCE_UNVERIFIED", "records", "Closed SKU source object required")
            for i, row in enumerate(data["records"]):
                self.__validate_row(row, i, self.__source)
            return evidence, data
        except ProductReadError:
            raise
        except Exception as exc:
            raise wrapped(exc, "sku_source") from exc

    @staticmethod
    def __validate_row(row, index, source_ref):
        keys = {"sku_id", "product_id", "task_scope", "packaging", "color", "size_or_spec", "field_sources", "ownership_review_ref"}
        require(type(row) is dict and set(row) == keys and text(row["sku_id"]) and text(row["product_id"]),
                "SKU_FIELDS_INCOMPLETE", index, "Exact SKU fields and identifiers required")
        scope(row["task_scope"])
        pack = row["packaging"]
        require(type(pack) is dict and set(pack) == {"pieces_per_sales_unit", "unit", "sales_unit_label"}
                and type(pack["pieces_per_sales_unit"]) is int and pack["pieces_per_sales_unit"] > 0
                and pack["unit"] == "piece" and text(pack["sales_unit_label"]),
                "SKU_PACKAGING_UNRESOLVED", index, "Explicit piece count, unit and original sales label required")
        for key in ("color", "size_or_spec"):
            value = row[key]
            valid = (text(value) and value.strip().casefold() != "unknown") or (
                type(value) is dict and set(value) == {"status", "reason"}
                and value["status"] == "NOT_APPLICABLE" and text(value["reason"]))
            if not valid:
                raise ProductReadError("SKU_FIELDS_INCOMPLETE", key,
                    "Verified text or evidenced NOT_APPLICABLE required",
                    {"raw_value": deepcopy(value), "source": asdict(source_ref),
                     "pointer": f"/records/{index}/{key}"})
        fields = {"sku_id", "product_id", "packaging", "color", "size_or_spec", "task_scope"}
        require(type(row["field_sources"]) is dict and set(row["field_sources"]) == fields,
                "SKU_FIELDS_INCOMPLETE", "field_sources", "All field pointers required")
        for field in fields:
            # Fixed canonical pointers prevent arbitrary indirection or another record's facts.
            require(row["field_sources"][field] == f"/records/{index}/{field}",
                    "SKU_SOURCE_UNVERIFIED", field, "Field must point to its own original value")
        reference(row["ownership_review_ref"])

    def read_record(self, *, product_id, sku_id, task_scope=None):
        require(text(product_id) and text(sku_id), "QUERY_INVALID", "sku", "Exact nonempty IDs required")
        task_scope = scope(task_scope)
        evidence, data = self.__load()
        matches = [r for r in data["records"] if r["sku_id"] == sku_id]
        require(bool(matches), "SKU_UNKNOWN", sku_id, "ID absent from complete pinned source")
        # Any cross-product duplicate is a conflict, not a first-match choice.
        require(all(r["product_id"] == product_id for r in matches),
                "SKU_PRODUCT_MISMATCH" if len(matches) == 1 else "SKU_CONFLICT", sku_id, "SKU ownership differs")
        matches = [r for r in matches if r["task_scope"] is None or r["task_scope"] == task_scope]
        require(len(matches) == 1, "SKU_CONFLICT" if matches else "SKU_SOURCE_UNVERIFIED", sku_id, "Unique scoped SKU required")
        row = matches[0]
        try:
            review_ref = reference(row["ownership_review_ref"])
            _, review = verified_object(self.__reader, review_ref)
            content = {k: row[k] for k in ("sku_id", "product_id", "task_scope", "packaging", "color", "size_or_spec")}
            require(set(review) == {"version", "record_type", "scope", "record_sha256"}
                    and review["record_type"] == "SKU_OWNERSHIP" and review["scope"] == TEST_SCOPE
                    and review["record_sha256"] == digest(content),
                    "SKU_SOURCE_UNVERIFIED", "ownership_review", "Current record ownership evidence required")
            # Recheck both pinned source and source-authority after review I/O.
            self.__reader.read_verified(self.__source, expected_version=self.__source.version)
            self.__reader.read_verified(self.__authority, expected_version=self.__authority.version)
        except ProductReadError:
            raise
        except Exception as exc:
            raise wrapped(exc, "sku_review") from exc
        return {"result_version": SKU_VERSION, **deepcopy(content), "source": asdict(evidence.source),
                "field_sources": {k: {"source": asdict(evidence.source), "pointer": v} for k, v in row["field_sources"].items()},
                "ownership_review_ref": asdict(review_ref), "authority_ref": asdict(self.__authority),
                "authority_state": "PINNED_SYNTHETIC_EVIDENCE_ONLY", "authorization": "NOT_EVALUATED"}


APPLICABILITY_VERSION = "sku-master-applicability/0.1.0"
COLOR_PROFILE = "synthetic-master-color/0.1.0"


def verify_master_applicability(reader, binding_ref, product, sku, task_scope):
    """Explicit sidecar evidence + fixed field contract, never filename/SHA-based inference.

    This profile checks only the original root /color and the SKU's verified color.
    Package/spec values remain pinned by the complete SKU record digest; this does
    not infer master-level package/spec facts where the profile defines none.
    """
    require(binding_ref is not None, "SKU_MASTER_BINDING_REQUIRED", "applicability",
            "SKU ownership/scope alone does not establish master fact applicability")
    try:
        _, manifest = verified_object(reader, binding_ref)
        require(binding_ref.version == APPLICABILITY_VERSION and set(manifest) == {"version", "bindings"}
                and type(manifest["bindings"]) is list, "SKU_MASTER_BINDING_INVALID", "applicability",
                "Closed supported applicability manifest required")
        keys = {"product_id", "sku_id", "task_scope", "master_ref", "sku_source_ref",
                "sku_record_sha256", "fact_profile", "evidence_ref"}
        for row in manifest["bindings"]:
            require(type(row) is dict and set(row) == keys and text(row["product_id"]) and text(row["sku_id"]),
                    "SKU_MASTER_BINDING_INVALID", "bindings", "Exact explicit binding fields required")
            scope(row["task_scope"])
            reference(row["master_ref"]); reference(row["sku_source_ref"]); reference(row["evidence_ref"])
        matches = [r for r in manifest["bindings"] if r["product_id"] == sku["product_id"]
                   and r["sku_id"] == sku["sku_id"] and r["task_scope"] == task_scope]
        require(bool(matches), "SKU_MASTER_BINDING_MISSING", "applicability", "No binding for the exact product/SKU/task")
        require(len(matches) == 1, "SKU_MASTER_BINDING_CONFLICT", "applicability", "Multiple bindings for one scope")
        row = matches[0]
        require(row["master_ref"] == product["master_ref"] and row["sku_source_ref"] == sku["source"],
                "SKU_MASTER_BINDING_MISMATCH", "source", "Specific master and SKU source references must match")
        record = {k: sku[k] for k in ("sku_id", "product_id", "task_scope", "packaging", "color", "size_or_spec")}
        require(row["sku_record_sha256"] == digest(record), "SKU_MASTER_BINDING_MISMATCH", "sku_record",
                "Binding must cover the complete current SKU facts, including packaging/specification")
        require(row["fact_profile"] == COLOR_PROFILE, "SKU_MASTER_PROFILE_UNSUPPORTED", "fact_profile",
                "Only explicitly declared synthetic root /color comparison is supported")
        evidence_ref = reference(row["evidence_ref"])
        _, evidence = verified_object(reader, evidence_ref)
        require(set(evidence) == {"version", "record_type", "scope", "binding_sha256",
                                 "master_color_sha256", "sku_color_sha256"}
                and evidence["record_type"] == "SKU_MASTER_APPLICABILITY" and evidence["scope"] == TEST_SCOPE
                and evidence["binding_sha256"] == digest({k: row[k] for k in keys if k != "evidence_ref"}),
                "SKU_MASTER_BINDING_UNVERIFIED", "evidence", "Pinned synthetic applicability evidence required")
        payload = product["source_payload"]
        require("color" in payload, "SKU_MASTER_FACT_UNVERIFIED", "/color", "Profile fact missing from original master")
        master_color = payload["color"]
        known = (text(master_color) and master_color.strip().casefold() != "unknown") or (
            type(master_color) is dict and set(master_color) == {"status", "reason"}
            and master_color["status"] == "NOT_APPLICABLE" and text(master_color["reason"]))
        require(known, "SKU_MASTER_FACT_UNVERIFIED", "/color", "Profile fact is unknown or malformed")
        require(evidence["master_color_sha256"] == digest(master_color)
                and evidence["sku_color_sha256"] == digest(sku["color"]),
                "SKU_MASTER_BINDING_UNVERIFIED", "fact_evidence", "Evidence must cover both original field values")
        # Equality is a necessary check under this declared profile, never sufficient without the binding above.
        if canonical(master_color) != canonical(sku["color"]):
            raise ProductReadError("SKU_MASTER_FACT_CONFLICT", "/color", "Master/SKU facts differ under the explicit profile",
                {"master_value": deepcopy(master_color), "sku_value": deepcopy(sku["color"]),
                 "master_ref": deepcopy(product["master_ref"]), "sku_source_ref": deepcopy(sku["source"]),
                 "binding_ref": asdict(binding_ref), "evidence_ref": asdict(evidence_ref)})
        reader.read_verified(binding_ref, expected_version=APPLICABILITY_VERSION)
        reader.read_verified(evidence_ref, expected_version=evidence_ref.version)
        return {"binding_ref": asdict(binding_ref), "evidence_ref": asdict(evidence_ref),
                "fact_profile": COLOR_PROFILE, "master_pointer": "/color", "sku_field": "color",
                "status": "PINNED_SYNTHETIC_COLOR_COMPATIBLE", "unverified_master_facts": ["packaging", "size_or_spec"]}
    except ProductReadError:
        raise
    except Exception as exc:
        raise wrapped(exc, "sku_master_applicability") from exc
