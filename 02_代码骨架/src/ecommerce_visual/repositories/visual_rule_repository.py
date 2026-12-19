"""Versioned visual rule references. Registration never grants production authority."""
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
import os

from ecommerce_visual.infrastructure.paths.path_resolver import resolve_path
from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical
from ecommerce_visual.repositories.visual_rule_cache import VisualRuleCache


VERSION = "visual-rule-catalog/1-candidate"
LINES = frozenset(("MAIN", "CAROUSEL", "SKU", "DETAIL"))
CATEGORIES = frozenset((
    "八槽规范", "场景视觉规则", "风格规则", "负面约束规则", "全局视觉规则",
    "人物视觉规则", "商品视觉规则", "生成经验", "四线生产规则", "文案排版规则",
    "BadCase知识", "Prompt Profile",
))


class RuleCatalogError(ValueError):
    pass


@dataclass(frozen=True)
class RuleReference:
    rule_id: str
    category: str
    title: str
    source: SourceRef
    lines: tuple[str, ...]
    product_ids: tuple[str, ...] = ()
    kind: str = "EXISTING_CODE_REFERENCE"

    def __post_init__(self):
        if (not all(type(x) is str and x.strip() for x in (self.rule_id, self.title))
                or self.category not in CATEGORIES or type(self.source) is not SourceRef
                or type(self.lines) is not tuple or not self.lines
                or any(type(x) is not str or x not in LINES for x in self.lines)
                or len(set(self.lines)) != len(self.lines)
                or type(self.product_ids) is not tuple
                or any(type(x) is not str or not x.strip() for x in self.product_ids)
                or len(set(self.product_ids)) != len(self.product_ids)
                or self.kind not in ("EXISTING_CODE_REFERENCE", "RULE_DOCUMENT_REFERENCE")):
            raise RuleCatalogError("Invalid rule reference")


@dataclass(frozen=True)
class ReadRule:
    reference: RuleReference
    raw: bytes
    sha256: str


class VisualRuleRepository:
    """Use the current source reader and PathResolver; query independent pinned snapshots."""

    def __init__(self, *, roots, cache_max_entries=128, cache_max_bytes=16*1024*1024, negative_ttl=0.5):
        self._roots = dict(roots)
        self._reader = ProductSourceReader(roots=self._roots)
        self._cache = VisualRuleCache(max_entries=cache_max_entries, max_bytes=cache_max_bytes,
                                      negative_ttl=negative_ttl)

    def _read_source(self, entry):
        ref = entry.source
        def load():
            evidence = self._reader.read_verified(ref, expected_version=ref.version)
            return evidence, len(evidence.raw)
        evidence = self._cache.read(("source", ref), locate=lambda: self._reader._locate(ref), load=load)
        return ReadRule(entry, evidence.raw, evidence.actual_sha256)

    def register_catalog(self, *, root, relative_path, revision, entries):
        """Register a new immutable catalog of references, preserving existing snapshots."""
        entries = tuple(entries)
        if (not isinstance(revision, str) or not revision.strip() or not entries
                or any(type(row) is not RuleReference for row in entries)
                or len({row.rule_id for row in entries}) != len(entries)):
            raise RuleCatalogError("Invalid catalog or duplicate rule ID")
        for row in entries:
            self._read_source(row)
        raw = canonical(dict(schema_version=VERSION, revision=revision,
                             status="REFERENCE_CANDIDATE", production_authorized=False,
                             entries=[asdict(row) for row in entries]))
        ref = SourceRef(root, relative_path, sha256(raw).hexdigest(), VERSION)
        resolved = resolve_path(root, relative_path, self._roots)
        path = Path(resolved["resolved_path"])
        if resolved["target_status"] == "FILE":
            self._reader.read_verified(ref, expected_version=VERSION)
            return ref
        if resolved["target_status"] != "MISSING" or not path.parent.is_dir():
            raise RuleCatalogError("Catalog destination unavailable")
        with NamedTemporaryFile(dir=path.parent, prefix=".rule-", delete=False) as stream:
            temp = Path(stream.name)
            try:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            except BaseException:
                stream.close()
                temp.unlink(missing_ok=True)
                raise
        try:
            try:
                if os.name == "nt":
                    temp.rename(path)
                else:
                    os.link(temp, path)
            except FileExistsError:
                self._reader.read_verified(ref, expected_version=VERSION)
        finally:
            temp.unlink(missing_ok=True)
        self._reader.read_verified(ref, expected_version=VERSION)
        return ref

    def _catalog(self, catalog_ref):
        def load():
            evidence = self._reader.read_verified(catalog_ref, expected_version=VERSION)
            return self._parse_catalog(evidence.raw), len(evidence.raw)*3
        if type(catalog_ref) is not SourceRef or catalog_ref.version != VERSION:
            raise RuleCatalogError("Expected a pinned rule catalog")
        return self._cache.read(("catalog", catalog_ref), locate=lambda: self._reader._locate(catalog_ref), load=load)

    def _parse_catalog(self, raw):
        doc = strict_json(raw)
        if (set(doc) != {"schema_version", "revision", "status", "production_authorized", "entries"}
                or doc["schema_version"] != VERSION or doc["status"] != "REFERENCE_CANDIDATE"
                or doc["production_authorized"] is not False
                or type(doc["revision"]) is not str or not doc["revision"].strip()
                or type(doc["entries"]) is not list or not doc["entries"]):
            raise RuleCatalogError("Invalid rule catalog")
        entries = []
        for row in doc["entries"]:
            try:
                if type(row["lines"]) is not list or type(row["product_ids"]) is not list:
                    raise RuleCatalogError("Invalid scope")
                entries.append(RuleReference(**(row | dict(source=SourceRef(**row["source"]),
                                lines=tuple(row["lines"]), product_ids=tuple(row["product_ids"])))))
            except (KeyError, TypeError) as exc:
                raise RuleCatalogError("Invalid catalog entry") from exc
        if len({row.rule_id for row in entries}) != len(entries):
            raise RuleCatalogError("Duplicate rule ID")
        return tuple(entries)

    def read(self, catalog_ref, *, line, product_id, category=None):
        """Return only matching references and their verified original bytes."""
        if (line not in LINES or type(product_id) is not str or not product_id.strip()
                or category is not None and category not in CATEGORIES):
            raise RuleCatalogError("Invalid query scope")
        selected = tuple(row for row in self._catalog(catalog_ref)
                         if line in row.lines and (not row.product_ids or product_id in row.product_ids)
                         and (category is None or row.category == category))
        return tuple(self._read_source(row) for row in selected)
