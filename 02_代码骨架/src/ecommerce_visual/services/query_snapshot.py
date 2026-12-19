"""Q-SYN owned synthetic source and frozen review/usable views. No production access."""
import base64
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
import hashlib
from pathlib import Path

from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest, owned_reader, verified_object, text
from ecommerce_visual.repositories.asset.registry import JsonAssetRepository
from ecommerce_visual.repositories.asset.reader import ReaderFactory, CONFIG_VERSION, check_current
from ecommerce_visual.infrastructure.paths.path_resolver import resolve_path

MODE = "SYNTHETIC_TEST_ONLY"
VERSION = "q-syn.product-asset-query/0.1.0"
FIXTURE_VERSION = "q-syn-fixture/0.1.0"
APPROVED_PINS = {'src/ecommerce_visual/repositories/product/reader.py': '9c081a79408bc0e8dfe25db89299592fcd3bd0522d42eaec2a54c6e72d511002', 'tests/unit/test_product_source_reader.py': '3fa20e854812050cd2e63fca6b5d2fb42a09d7d320bf1cc3c98f018dc35753a3', 'src/ecommerce_visual/repositories/product/repository.py': 'f7498af826f91fcc6ba5d342d3d5482c47b2324b54f39c6e5f447f7e22e069b3', 'src/ecommerce_visual/repositories/product/sku_source.py': '7e8dcac7213595e29d1215a3ab69a63eeae7768893ad3f30a1901db743117a81', 'tests/unit/test_product_repository.py': '8b89c6f5f7e23f419dce78d7762f72fe433512845ce73f878b3fde33e5510dde', 'tests/unit/test_sku_authority_source.py': '43d72fe2fe5bd849b8bd14cfb22f72449492715c866052463c5314fe9f1f3799', 'src/ecommerce_visual/repositories/asset/registry.py': 'be9078bd4a2d5a887997e69f124e666eb2adf55256d8cdd5898d87bb89944a7c', 'tests/unit/test_asset_repository.py': '87514834d86b707dfd6adc2646d8bb2a9851937438a68130ccf7d1c02f64f21c', 'src/ecommerce_visual/infrastructure/paths/path_resolver.py': '3cdb742de4971a8aca617f4fa2db17f411c2e85454d9c32e0ea8162a9263ca35', 'tests/unit/test_path_resolver.py': 'cbe21bc13ee2eccff5a052ab13644709d28faa51d612c81abcc4d7ad4588f2b6', 'src/ecommerce_visual/schemas/asset/registry.v2.schema.json': 'd0f64ec17e4e910eebcd4207b2ce2343f559ddba3d0037b04f357c7c2d240bc7', 'src/ecommerce_visual/models/asset/asset_model.py': '48c4d492eee9a54f05358d64b8df51746d4447f59d9c7bca115a063a506852cf', 'src/ecommerce_visual/validators/asset/registry_validator.py': 'cde0d0d85d7270062dbf1a9de2ae93aceba62f36edfc8d9e75506e26333e2236', 'src/ecommerce_visual/repositories/asset/reader.py': 'b7e5e566a3a0e74b7e49facfce90135d9408f6dcf885e59240532e92db8f694a', 'tests/unit/test_asset_reader_binding.py': 'e2ac351106a266d05657923913705854474d6cc7df6a166bf2b0f6f09ab8afc4'}


class QSynError(ValueError):
    def __init__(self, code, location, message, upstream=None):
        self.code, self.location, self.upstream = code, str(location), deepcopy(upstream)
        self.mode, self.production_ready = MODE, False
        super().__init__(f"{code}: {location}: {message}")


def need(ok, code, location, message):
    if not ok:
        raise QSynError(code, location, message)


def issue(exc, stage):
    return {"code": getattr(exc, "code", "DEPENDENCY_ERROR"), "stage": stage,
            "type": type(exc).__name__, "message": str(exc),
            "location": str(getattr(exc, "location", stage)),
            "upstream": deepcopy(getattr(exc, "upstream", None))}


def assert_pins():
    root = Path(__file__).resolve().parents[3]
    for relative, expected in APPROVED_PINS.items():
        need(hashlib.sha256((root/relative).read_bytes()).hexdigest() == expected,
             "APPROVED_PIN_MISMATCH", relative, "Approved dependency changed")


class SyntheticAssetSource:
    """Owns the real Asset core assembled from the same pinned synthetic bytes."""
    __slots__ = ("__reader", "__source", "__manifest", "__core", "__binding", "__asset_reader", "__config_ref")

    def __init__(self):
        raise TypeError("Use SyntheticAssetSource.open with explicit pinned synthetic sources")

    @classmethod
    def open(cls, *, source_ref, fixture_manifest_ref, device_binding, asset_config_ref, expected_asset_device_id):
        assert_pins()
        need(type(source_ref) is SourceRef and type(fixture_manifest_ref) is SourceRef,
             "SOURCE_BINDING_INVALID", "source", "Pinned references required")
        obj = object.__new__(cls)
        obj.__reader = owned_reader(ProductSourceReader, device_binding)
        obj.__source, obj.__manifest = source_ref, fixture_manifest_ref
        need(type(asset_config_ref) is SourceRef and asset_config_ref.version == CONFIG_VERSION
             and source_ref.root == "PROJECT_ROOT" and type(expected_asset_device_id) is str
             and expected_asset_device_id.startswith("Q_SYN_"),
             "SOURCE_BINDING_INVALID", "asset_config", "Explicit synthetic C configuration/ref/device pin required")
        obj.__config_ref = asset_config_ref
        obj.__reader.read_verified(asset_config_ref, expected_version=CONFIG_VERSION)
        ev = obj.__reader.read_verified(source_ref, expected_version="v2.asset-registry/1.0.0")
        data = strict_json(ev.raw)
        _, manifest = verified_object(obj.__reader, fixture_manifest_ref)
        need(fixture_manifest_ref.version == FIXTURE_VERSION and set(manifest) == {"version", "mode", "asset_ref", "device_binding_sha256", "asset_config_ref", "asset_device_id"}
             and manifest["mode"] == MODE and manifest["asset_ref"] == asdict(source_ref)
             and manifest["device_binding_sha256"] == digest(device_binding)
             and manifest["asset_config_ref"] == asdict(asset_config_ref)
             and manifest["asset_device_id"] == expected_asset_device_id,
             "SOURCE_BINDING_INVALID", "manifest", "Manifest must bind the actual synthetic source and device")
        need(data.get("schema_version") == source_ref.version
             and type(data.get("registry_id")) is str and data["registry_id"].startswith("Q_SYN_")
             and type(data.get("assets")) is list and all(type(a) is dict
             and a.get("source") == "Q_SYN" and a.get("provenance") == MODE for a in data["assets"]),
             "NON_SYNTHETIC_SOURCE", "registry", "Only explicitly synthetic records are admitted")
        # Reuse the actual C factory and the exact configuration identity it issues.
        located = resolve_path(asset_config_ref.root, asset_config_ref.relative_path, device_binding["roots"])
        logical_ref = {"root": "PROJECT_ROOT", "relative_path": source_ref.relative_path}
        obj.__asset_reader = ReaderFactory.create(device_config=located["resolved_path"], registry_ref=logical_ref,
            expected_config_sha256=asset_config_ref.sha256, expected_device_id=expected_asset_device_id)
        need(all(name in obj.__asset_reader.device_config['roots']
                 and Path(root).resolve() == Path(obj.__asset_reader.device_config['roots'][name]).resolve()
                 for name, root in device_binding['roots'].items()),
             'SOURCE_BINDING_INVALID', 'C_roots', 'P1 source roots and C configuration must locate the same sources')
        actual = obj.__asset_reader(logical_ref)
        need(digest(actual) == digest(data), "SOURCE_BINDING_INVALID", "C_reader", "C Reader and pinned Q source differ")
        obj.__core = JsonAssetRepository.open(logical_ref,
            device_config=obj.__asset_reader.device_config, reader=obj.__asset_reader)
        obj.__binding = {"mode": MODE, "source": asdict(source_ref), "manifest": asdict(fixture_manifest_ref),
            "raw_sha256": ev.actual_sha256, "semantic_sha256": digest(data), "registry_id": data["registry_id"],
            "device_binding_sha256": digest(device_binding), "approved_pins": deepcopy(APPROVED_PINS),
            "assembly": "ACTUAL_ASSET_C_WITH_FACTORY_READER_SYNTHETIC_DATA",
            "asset_config_ref": asdict(asset_config_ref),
            "reader_binding": obj.__asset_reader.device_config.describe()}
        obj.__binding["snapshot_id"] = digest(obj.__binding)
        obj.verify_current()
        return obj

    def binding(self):
        return deepcopy(self.__binding)

    def verify_current(self):
        assert_pins()
        check_current(self.__asset_reader)
        self.__reader.read_verified(self.__config_ref, expected_version=CONFIG_VERSION)
        raw = self.__reader.read_verified(self.__source, expected_version=self.__source.version)
        self.__reader.read_verified(self.__manifest, expected_version=self.__manifest.version)
        need(raw.actual_sha256 == self.__binding["raw_sha256"] and digest(strict_json(raw.raw)) == self.__binding["semantic_sha256"],
             "SOURCE_BINDING_INVALID", "asset_source", "Source binding no longer matches")
        return self.binding()

    def query(self, **kwargs):
        return self.__core.query(**kwargs)

    def get(self, asset_id):
        return self.__core.get(asset_id)


class QuerySnapshot:
    """Private-construction immutable evidence; current views are guarded and invalidation latches."""
    __slots__ = ("__body", "__guard", "__stamp", "__invalidated")

    def __init__(self):
        raise TypeError("Snapshots are produced by ProductAssetQuery.build_evaluation")

    @classmethod
    def _from_evaluation(cls, body, guard, stamp):
        need(body.get("mode") == MODE and body.get("production_ready") is False,
             "SNAPSHOT_INVALID", "snapshot", "Synthetic evidence required")
        obj = object.__new__(cls)
        obj.__body, obj.__guard, obj.__stamp, obj.__invalidated = deepcopy(body), guard, deepcopy(stamp), False
        return obj

    @property
    def evaluation_id(self):
        return self.__body["evaluation_id"]

    def __check(self):
        if not self.__invalidated:
            try:
                self.__invalidated = self.__guard() != self.__stamp
            except Exception:
                self.__invalidated = True
        need(not self.__invalidated, "EVALUATION_INVALIDATED", self.evaluation_id, "Input/context/policy binding changed; rebuild explicitly")

    def export_evidence(self):
        return {**deepcopy(self.__body), "invalidated": self.__invalidated, "audience": "FROZEN_REVIEW_ONLY", "current_use_authorized": False}

    def __page(self, view, evaluation_id, limit, cursor):
        self.__check()
        need(evaluation_id == self.evaluation_id, "STALE_CURSOR", "evaluation_id", "Wrong evaluation")
        need(type(limit) is int and 1 <= limit <= 100, "QUERY_INVALID", "limit", "Non-bool integer 1..100 required")
        if view == "usable":
            need(self.__body["evaluation_status"] == "COMPLETE", "USABLE_SET_UNAVAILABLE", "usable", "Incomplete evaluation cannot publish U")
        offset = 0
        query = digest({"view": view, "limit": limit, "context": self.__body["context_digest"], "snapshot": self.__body["input_snapshot_digest"]})
        if cursor is not None:
            try:
                need(text(cursor) and len(cursor) <= 4096, "CURSOR_INVALID", "cursor", "Bounded text required")
                value = strict_json(base64.b64decode(cursor.encode('ascii'), altchars=b'-_', validate=True))
                need(set(value) == {"contract", "evaluation_id", "query", "offset"}
                     and value["contract"] == VERSION and value["evaluation_id"] == self.evaluation_id
                     and value["query"] == query and type(value["offset"]) is int and value["offset"] >= 0,
                     "CURSOR_INVALID", "cursor", "Wrong view, query, version or offset")
                offset = value["offset"]
            except QSynError:
                raise
            except Exception as exc:
                raise QSynError("CURSOR_INVALID", "cursor", str(exc)) from exc
        records = self.__body["D"] if view == "decisions" else self.__body["U"]
        page = deepcopy(records[offset:offset+limit]);following=offset+limit
        token = base64.urlsafe_b64encode(canonical({"contract": VERSION, "evaluation_id": self.evaluation_id,
            "query": query, "offset": following})).decode('ascii') if following < len(records) else None
        self.__check()
        return {"mode": MODE, "production_ready": False, "view": view, "evaluation_id": self.evaluation_id,
            "items": page, "total": self.__body["decision_total" if view == "decisions" else "usable_total"],
            "next_cursor": token, "audience": "REVIEW_PARTIAL" if self.__body["candidate_status"] != "COMPLETE" else "SYNTHETIC_ONLY",
            "evaluation_status": self.__body["evaluation_status"]}

    def list_decisions(self, *, evaluation_id, limit=20, cursor=None):
        return self.__page("decisions", evaluation_id, limit, cursor)

    def list_usable(self, *, evaluation_id, limit=20, cursor=None):
        return self.__page("usable", evaluation_id, limit, cursor)
