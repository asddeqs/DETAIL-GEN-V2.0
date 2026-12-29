"""Resolve local library candidates for an existing intake. Never grant usage."""
from hashlib import sha256
from pathlib import Path

from ecommerce_visual.entrypoints.local_product_catalog import _write
from ecommerce_visual.entrypoints.product_asset_query import query_product_assets
from ecommerce_visual.entrypoints.specification_photo_query import photo_catalog_for_order
from ecommerce_visual.entrypoints.specification_work_order import prepare_specification_work_order
from ecommerce_visual.production.candidates.mcs_identity import TaskError
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest
from ecommerce_visual.services.asset_dispatcher import AssetDispatcher
from ecommerce_visual.repositories.visual_rule_repository import VisualRuleRepository


ROLES = ("PHOTO", "STYLE", "TEMPLATE")
ERRORS = (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError)
MISSING = dict(PHOTO="补本商品实拍", STYLE="接入可用的风格库", TEMPLATE="接入本图位的模板库",
               RULES="接入规则库")
REVIEW = dict(PHOTO="确认实拍适用于本图及规格，并补使用授权", STYLE="确认本图的风格用途",
              TEMPLATE="确认模板适用范围和使用授权")


def _read(ref):
    raw = Path(ref["path"]).read_bytes()
    if sha256(raw).hexdigest() != ref["sha256"]:
        raise TaskError("LIBRARY_HASH_MISMATCH", ref["path"])
    return strict_json(raw)


def _ref(root, entry):
    return dict(path=str((root / entry["path"]).resolve()), sha256=entry["sha256"])


def _options(role, data, catalogs, prepared):
    order = prepared["work_order"]
    line, slot = order["production_line"], order["image_slot_id"]
    if role == "STYLE":
        for item in data["style_tags"].values():
            uses = ["lighting", "tone"] if line == "MAIN" and "lighting" in item["uses"] else ["tone"]
            if set(uses) <= set(item["uses"]):
                yield dict(tags=item["tags"], uses=uses, expected_reference=item["reference"])
    elif role == "TEMPLATE":
        for item in data["templates"]:
            if item["production_line"] != line or slot not in item["module_scope"]:
                continue
            if line == "SKU" and item["product_slot_count"] != prepared["expected_specification"]["pieces_per_sales_unit"]:
                continue
            yield dict(canvas_ratio=item["canvas_ratio"], template_id=item["template_id"],
                       template_version=item["version"], expected_sha256=item["source_ref"]["sha256"])
    else:
        ref = catalogs["photo"]
        # Discover product-level subjects as well. SKU reuse still needs a checked shared grant.
        for sku in ([order["sku_id"], None] if line == "SKU" else [None]):
            try:
                photos = query_product_assets(catalog_path=ref["path"], catalog_sha256=ref["sha256"],
                                              product_id=order["product_id"], sku_id=sku)
            except ValueError as error:
                if getattr(error, "code", "") != "PRODUCT_ASSET_NO_MATCH":
                    raise
                continue
            for photo in photos["candidates"]:
                if photo["sku_id"] != sku:
                    continue
                rule = dict(asset_id=photo["asset_id"])
                if line == "SKU" and sku is None:
                    rule["shared_subject"] = True
                yield rule


def _select(dispatcher, catalogs, requirements):
    pins = {key: (Path(ref["path"]), ref["sha256"]) for key, ref in catalogs.items()}
    return dispatcher.select(catalogs=pins, requirements=requirements)


def _lookup(root, entries, prepared, dispatcher, role):
    order = prepared["work_order"]
    line, slot = order["production_line"], order["image_slot_id"]
    candidates, issues, searched = {}, [], []
    for entry in entries:
        if entry["role"] != role or slot not in entry.get("slots", [slot]):
            continue
        path = entry.get("path")
        try:
            catalogs = {role.lower(): _ref(root, entry), "product": prepared["product_catalog"]}
            if role == "PHOTO":
                catalogs = photo_catalog_for_order(catalogs, order)
            ref = catalogs[role.lower()]
            path = ref["path"]
            searched.append(path)
            data = _read(ref)
            if "review" in entry:
                name = line.lower() + "_" + role.lower() + "_review"
                if name not in {"main_style_review", "carousel_photo_review", "carousel_style_review",
                                "carousel_template_review"}:
                    raise TaskError("UNSUPPORTED_REVIEW", name)
                catalogs[name] = _ref(root, entry["review"])
                _read(catalogs[name])
            for rule in _options(role, data, catalogs, prepared):
                key = rule.get("asset_id") or rule.get("template_id") or rule["expected_reference"]["asset_id"]
                if entry.get("asset_id", key) != key:
                    continue
                visual = _select(dispatcher, catalogs, {role: rule})["visual"]
                if role in visual["role_blockers"]:
                    issues.append(dict(path=path, asset_id=key, code=visual["role_blockers"][role]))
                    continue
                row = visual["roles"][role]
                identity = row["evidence"][0] if role == "PHOTO" else row["reference"]
                pending = visual["pending_use"].get(role, [])
                candidate = dict(asset_id=key, sha256=identity["sha256"], path=path,
                                 use_status=row["use_status"], pending=pending)
                if role == "PHOTO":
                    candidate["file_path"] = identity["file_path"]
                candidates.setdefault((key, identity["sha256"], row["use_status"], tuple(pending)),
                                      (candidate, rule, catalogs))
        except ERRORS as error:
            issues.append(dict(path=path, code=getattr(error, "code", "LIBRARY_INVALID"), detail=str(error)))
    available = [item for item in candidates.values() if not item[0]["pending"]]
    report = dict(searched=searched, candidates=[item[0] for item in candidates.values()], issues=issues)
    if len(available) == 1:
        candidate, rule, catalogs = available[0]
        return dict(report, status="MATCHED", selected=candidate), rule, catalogs
    if available:
        code, action = "AMBIGUOUS", "有多个可用候选，请指定一个素材编号"
    elif candidates and any(item[0]["use_status"] != "OUT_OF_SCOPE" for item in candidates.values()):
        code, action = "REVIEW_REQUIRED", REVIEW[role]
        if any("TEMPLATE_DESCRIPTOR_REQUIRED" in item[0]["pending"] for item in candidates.values()):
            action = "补模板描述文件并核对使用授权"
    elif candidates:
        code, action = "OUT_OF_SCOPE", "现有素材授权不适用，" + MISSING[role]
    elif any(i["code"] in {"LIBRARY_INVALID", "LIBRARY_HASH_MISMATCH"} for i in issues):
        code, action = "LIBRARY_INVALID", "核对资料库路径和文件校验值"
    elif role == "PHOTO" and line == "SKU":
        code, action = "SKU_PHOTO_REQUIRED", "补该规格实拍或确认共用实拍对应此规格并补授权"
    else:
        code, action = "NO_MATCH", MISSING[role]
    return dict(report, status=code, action=action), None, {}


def _slot(root, folder, record, task, entries):
    config = record["product_catalog"]
    prepared = prepare_specification_work_order(config_path=config["path"], config_sha256=config["sha256"],
                                                work_root=folder, **task["specification_request"])
    if prepared["identity"] != task["identity"]:
        raise TaskError("LOOKUP_ORDER_MISMATCH", task["identity"]["slot"])
    dispatcher = AssetDispatcher(work_order=prepared["work_order"], content_binding=prepared["content_binding"])
    roles, requirements, catalogs = {}, {}, {}
    for role in ROLES:
        report, rule, refs = _lookup(root, entries, prepared, dispatcher, role)
        roles[role] = report
        if rule:
            requirements[role] = rule
            catalogs.update(refs)
    if requirements:
        result = _select(dispatcher, catalogs, requirements)
        if result["visual"]["pending_use"] or result["visual"]["role_blockers"]:
            raise TaskError("LOOKUP_SELECTION_CHANGED", task["identity"]["slot"])
        frozen = dispatcher.bind(result)
        path = folder / ("selection-" + frozen.sha256 + ".json")
        selection = dict(path=str(path), sha256=_write(path, frozen.payload))
    else:
        selection = None
    rules = [entry for entry in entries if entry["role"] == "RULES"
             and task["identity"]["slot"] in entry.get("slots", [task["identity"]["slot"]])]
    if len(rules) == 1:
        try:
            ref = _ref(root, rules[0])
            repo = VisualRuleRepository(roots={})
            references = repo._parse_catalog(canonical(_read(ref)))
            ids = [r.rule_id for r in references if task["identity"]["module"] in r.lines
                   and (not r.product_ids or record["product_id"] in r.product_ids)]
            if not ids:
                raise TaskError("RULE_SCOPE_MISSING", ref["path"])
            catalogs["rules"] = ref
            roles["RULES"] = dict(status="CONNECTED", path=ref["path"], rule_ids=ids, sources_verified=False)
        except ERRORS as error:
            roles["RULES"] = dict(status="LIBRARY_INVALID", action="检查规则库文件", detail=str(error))
    else:
        roles["RULES"] = dict(status="AMBIGUOUS" if rules else "NO_MATCH",
                              action="指定一个规则库" if rules else MISSING["RULES"])
    missing = [dict(role=k, code=v["status"], action=v["action"]) for k, v in roles.items() if "action" in v]
    return dict(status="WAITING_ASSETS" if missing else "ASSETS_MATCHED", roles=roles, missing=missing,
                selection=selection, catalogs=catalogs, visual_plan=dict(requirements=requirements, image_set_id=None))


def lookup_assets(record, root, folder):
    config = root / "libraries.json"
    report = dict(order=record["order"], sku=record["sku_input"], config=str(config), slots=[],
                  generation_authorized=False, production_authorized=False)
    try:
        entries = strict_json(config.read_bytes())["catalogs"] if config.exists() else []
        if not isinstance(entries, list) or any(not isinstance(e, dict) or e.get("role") not in (*ROLES, "RULES")
                or not isinstance(e.get("slots", []), list) for e in entries):
            raise TaskError("LIBRARIES_INVALID", str(config))
        report["configured_catalogs"] = list(entries)
        if record["photo_catalog"]:
            entries.append(dict(role="PHOTO", **record["photo_catalog"]))
        order = _read(record["order"])
        for child in order["child_orders"]:
            for task in child["tasks"]:
                try:
                    result = _slot(root, folder, record, task, entries)
                except ERRORS as error:
                    result = dict(status="WAITING_ASSETS", code=getattr(error, "code", "LOOKUP_FAILED"),
                                  detail=str(error))
                report["slots"].append(dict(identity=task["identity"], **result))
        complete = len(report["slots"]) == len(record["tasks"]) and all(
            row["status"] == "ASSETS_MATCHED" for row in report["slots"])
        report["status"] = "ASSETS_MATCHED" if complete else "WAITING_ASSETS"
    except ERRORS as error:
        report.update(status="WAITING_ASSETS", code=getattr(error, "code", "LIBRARIES_INVALID"), detail=str(error))
    path = folder / ("lookup-" + digest(report) + ".json")
    return dict(report, receipt=dict(path=str(path), sha256=_write(path, canonical(report))))
