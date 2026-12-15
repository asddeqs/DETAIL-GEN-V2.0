"""Conversational order preparation using existing read-only library interfaces."""

from contextlib import closing
from dataclasses import dataclass, replace
import json
import re
import sqlite3


ALL_LINES = ("MAIN", "DETAIL")
LINE_NAMES = {"MAIN": "主图", "DETAIL": "详情页"}
ORDER = re.compile(r"(?:今天\s*)?做\s*([A-Za-z0-9][A-Za-z0-9_-]*)(?:[\s，,]*(只做主图|只做详情页))?[。！!]?")
SCOPES = {"只做主图": ("MAIN",), "只做详情页": ("DETAIL",)}
BARE_ID = re.compile(r"(?=[A-Za-z0-9_-]*[0-9])[A-Za-z0-9][A-Za-z0-9_-]*")


@dataclass(frozen=True)
class ResourceRef:
    resource_id: str
    version: str
    sha256: str

    def matches(self, record, id_field):
        return (record[id_field], record["version"], record["sha256"]) == (
            self.resource_id, self.version, self.sha256
        )


@dataclass(frozen=True)
class TemplateChoice:
    ref: ResourceRef
    line: str
    module_scope: str


@dataclass(frozen=True)
class LibraryBundle:
    """A compatible combination supplied by the host, in recommendation order."""

    product_id: str
    style: ResourceRef
    templates: tuple[TemplateChoice, ...]


@dataclass(frozen=True)
class Plan:
    product_id: str
    master_version: str
    master_sha256: str
    style: ResourceRef
    style_name: str
    templates: tuple[TemplateChoice, ...]

    @property
    def lines(self):
        return tuple(template.line for template in self.templates)

    @property
    def preference_key(self):
        return json.dumps(
            [
                self.master_version, self.master_sha256,
                [self.style.resource_id, self.style.version, self.style.sha256],
                [[t.line, t.module_scope, t.ref.resource_id, t.ref.version, t.ref.sha256]
                 for t in self.templates],
            ],
            separators=(",", ":"),
        )


@dataclass(frozen=True)
class Reply:
    status: str
    message: str
    plan: Plan | None = None


class ProductPreferences:
    """Store confirmed resource references in a host-owned SQLite database."""

    def __init__(self, database):
        self.database = database
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS order_preference (
                    workspace TEXT NOT NULL, product TEXT NOT NULL,
                    lines TEXT NOT NULL, selection TEXT NOT NULL,
                    PRIMARY KEY (workspace, product, lines)
                )
            """)

    def read(self, workspace, product, lines):
        with closing(sqlite3.connect(self.database)) as connection:
            row = connection.execute(
                "SELECT selection FROM order_preference WHERE workspace=? AND product=? AND lines=?",
                (workspace, product, ",".join(lines)),
            ).fetchone()
        return row[0] if row else None

    def save(self, workspace, plan):
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute(
                "INSERT INTO order_preference VALUES (?, ?, ?, ?) "
                "ON CONFLICT(workspace, product, lines) DO UPDATE SET selection=excluded.selection",
                (workspace, plan.product_id, ",".join(plan.lines), plan.preference_key),
            )


class OrderLibrary:
    """Resolve product and offered choices through the existing library readers."""

    def __init__(self, *, products, snapshot_id, assets, templates, bundles):
        self.products = products
        self.snapshot_id = snapshot_id
        self.assets = assets
        self.templates = templates
        self.bundles = tuple(bundles)

    def product(self, product_id):
        result = self.products.get(product_id, expected_snapshot_id=self.snapshot_id)
        if result["status"] == "NOT_FOUND":
            return None
        product = result["product"]
        if (result["status"] != "OK" or product["product_id"] != product_id
                or product["source_integrity"] != "SHA_MATCH"):
            raise ValueError("Product identity could not be verified")
        return product

    def plans(self, product, lines):
        product_id = product["product_id"]
        master = product["master_ref"]
        for bundle in self.bundles:
            if bundle.product_id != product_id:
                continue
            choices = tuple(tuple(t for t in bundle.templates if t.line == line) for line in lines)
            if any(len(matches) != 1 for matches in choices):
                continue
            templates = tuple(matches[0] for matches in choices)
            style = self._style(bundle.style, product_id)
            if style and all(self._template_is_listed(template) for template in templates):
                yield Plan(product_id, master["version"], master["sha256"],
                           bundle.style, style["asset_name"], templates)

    def _style(self, ref, product_id):
        result = self.assets.get(ref.resource_id)
        if result["status"] != "OK" or len(result["records"]) != 1:
            return None
        record = result["records"][0]
        if (ref.matches(record, "asset_id")
                and record["product_id"] in (None, product_id) and record["sku_id"] is None
                and record["asset_type"] in {"STYLE_PROFILE", "STYLE_REFERENCE"}
                and record["status"] in {"APPROVED", "APPROVED_SCOPE", "APPROVED_FOR_STYLE_REFERENCE"}
                and record["usage_permission"] in {"APPROVED", "APPROVED_REFERENCE_USE", "ALLOW_SCOPE"}
                and "STYLE_REFERENCE" in record["usage_scope"]):
            return record
        return None

    def _template_is_listed(self, choice):
        result = self.templates.query_templates(
            production_line=choice.line, module_scope=choice.module_scope,
            version=choice.ref.version,
        )
        return result["status"] == "OK" and any(
            choice.ref.matches(record, "template_id")
            and record["production_line"] == choice.line
            and choice.module_scope in record["module_scope"]
            and record["status"] == "APPROVED"
            and record["artifact_role"] == "MASTER"
            and all(record["permissions"][key] == "APPROVED"
                    for key in ("template_use", "commercial_use", "embedded_content"))
            and all(font["license_status"] == "APPROVED" for font in record["font_dependencies"])
            and all(dep["permission_status"] == "APPROVED" for dep in record["dependency_refs"])
            for record in result["descriptors"]
        )


class OrderConversation:
    """One conversation. Confirmed preferences can be shared by later sessions."""

    def __init__(self, *, library, preferences, workspace):
        self.library = library
        self.preferences = preferences
        self.workspace = workspace
        self.product_id = None
        self.lines = ALL_LINES
        self.selection = None
        self.awaiting_confirmation = False

    def respond(self, message):
        command = message.strip()
        order = ORDER.fullmatch(command)
        if order:
            return self.start(order[1], lines=SCOPES[order[2]] if order[2] else ALL_LINES)
        if BARE_ID.fullmatch(command):
            return self.start(command)
        if command in {"用", "确认"}:
            return self.confirm()
        if command in SCOPES and self.product_id:
            self.lines = SCOPES[command]
            return self._offer(reuse=True)
        if command == "换个风格" and self.product_id:
            return self._offer(reuse=False, skip_style=self.selection.style if self.selection else None)
        return Reply("NEEDS_PRODUCT_ID", "请告诉我商品编号，例如「今天做 HX57」。")

    def start(self, product_id, *, lines=ALL_LINES):
        if lines not in (ALL_LINES, *SCOPES.values()):
            raise ValueError("Unsupported production scope")
        self.selection = None
        self.awaiting_confirmation = False
        self.product_id = product_id
        self.lines = lines
        return self._offer(reuse=True)

    def _available(self):
        product = self.library.product(self.product_id)
        if product is None:
            return Reply("NEEDS_INTAKE", f"{self.product_id} 还未入库。请先提供商品图，完成商品资料入库后再选方案。")
        return tuple(self.library.plans(product, self.lines))

    def _offer(self, *, reuse, skip_style=None):
        previous = self.selection
        was_pending = self.awaiting_confirmation
        self.selection = None
        self.awaiting_confirmation = False
        plans = self._available()
        if isinstance(plans, Reply):
            return plans
        if reuse:
            confirmed = self._confirmed_plan(plans)
            if confirmed:
                self.selection = confirmed
                return Reply("PLAN_READY", "已沿用上次确认的方案。", confirmed)
        for plan in plans:
            if skip_style is None or plan.style.resource_id != skip_style.resource_id:
                return self._propose(plan)
        if skip_style:
            if previous in plans:
                self.selection = previous
                self.awaiting_confirmation = was_pending
            return Reply("NO_ALTERNATIVE", "当前库里没有另一套适用的风格。")
        return Reply("NO_COMPATIBLE_PLAN", "商品已入库，目前缺少适用的风格或模板。")

    def _confirmed_plan(self, plans):
        key = self.preferences.read(self.workspace, self.product_id, self.lines)
        if key or self.lines == ALL_LINES:
            return next((p for p in plans if p.preference_key == key), None)
        full_key = self.preferences.read(self.workspace, self.product_id, ALL_LINES)
        if not full_key or not plans:
            return None
        product = self.library.product(self.product_id)
        if product is None:
            return None
        for plan in self.library.plans(product, ALL_LINES):
            if plan.preference_key == full_key:
                projected = replace(plan, templates=tuple(t for t in plan.templates if t.line in self.lines))
                return projected if projected in plans else None
        return None

    def _propose(self, plan):
        self.selection = plan
        self.awaiting_confirmation = True
        templates = "、".join(f"{LINE_NAMES[t.line]} {t.ref.resource_id}" for t in plan.templates)
        return Reply("NEEDS_CONFIRMATION", f"推荐「{plan.style_name}」，模板为 {templates}。回复「用」即可确认。", plan)

    def confirm(self):
        if not self.awaiting_confirmation:
            return Reply("NO_PENDING_PLAN", "当前没有待确认的方案。")
        selection = self.selection
        plans = self._available()
        self.awaiting_confirmation = False
        self.selection = None
        if isinstance(plans, Reply):
            return plans
        for plan in plans:
            if plan.preference_key == selection.preference_key:
                self.preferences.save(self.workspace, plan)
                self.selection = plan
                return Reply("PLAN_READY", "已确认并记住这套方案。", plan)
        if plans:
            return self._propose(plans[0])
        return Reply("NO_COMPATIBLE_PLAN", "之前的方案已失效，目前没有适用的替代方案。")
