"""Find review candidates from a small, explicitly tagged visual asset library."""

import re

from ecommerce_visual.adapters.resources.library_refs import inspect_asset_ref, query_assets


_CATEGORY_WORDS = {"人物": "CHARACTER", "模特": "CHARACTER", "风格": "STYLE"}
_STYLE_TERMS = {
    "暖中性材质": ("暖中性材质",),
    "暖米色配色": ("暖米色配色",),
    "暖色": ("暖中性材质", "暖米色配色"),
    "自然投影": ("自然投影",),
    "窗边空间": ("窗边空间",),
    "窗光": ("窗光",),
    "构图": ("构图",),
}
_CHARACTER_TERMS = {"居家": ("居家",)}
_PREFIX = re.compile(r"^(?:我想要|我想找|我要|我想|找一张|找|想要)")
_SUFFIX = re.compile(r"(?:参考图|素材|参考)?[\s。！？!?]*$")


def _parse_brief(brief):
    if not isinstance(brief, str) or not brief.strip():
        return None, (), "BRIEF_REQUIRED"
    text = _PREFIX.sub("", brief.strip())
    text = _SUFFIX.sub("", text)
    categories = {category for word, category in _CATEGORY_WORDS.items() if word in text}
    if len(categories) > 1:
        return None, (), "BRIEF_REQUIRES_SEPARATE_CATEGORIES"
    library = next(iter(categories), "STYLE")
    words = _CHARACTER_TERMS if library == "CHARACTER" else _STYLE_TERMS
    vocabulary = words | {word: () for word, category in _CATEGORY_WORDS.items() if category == library}
    delimiter = re.compile(r"^[\s,，。、“”\"、；;和及与的]+")
    tokens = sorted(vocabulary, key=len, reverse=True)
    terms = []
    while text:
        text = delimiter.sub("", text)
        if not text:
            break
        token = next((candidate for candidate in tokens if text.startswith(candidate)), None)
        if token is None:
            return library, tuple(terms), "UNSUPPORTED_BRIEF_TERM"
        if token in words and token not in terms:
            terms.append(token)
        text = text[len(token):]
    if not terms:
        return library, (), "VISUAL_TERMS_REQUIRED"
    return library, tuple(terms), None


def find_visual_candidates(*, repository, brief, product_id, tag_evidence, limit=3):
    """Match every requested term and return only byte-verified, review-only cards."""
    if type(limit) is not int or not 1 <= limit <= 3:
        raise ValueError("limit must be between 1 and 3")
    if not isinstance(product_id, str) or not product_id.strip():
        raise ValueError("product_id is required")
    library, terms, error = _parse_brief(brief)
    result = dict(status="BLOCKED" if error else "NO_MATCH", library_id=library,
                  product_id=product_id, requested_terms=list(terms), candidates=[], diagnostics=[])
    if error:
        result["diagnostics"].append({"code": error})
        return result

    vocabulary = _CHARACTER_TERMS if library == "CHARACTER" else _STYLE_TERMS
    page_size = 100
    offset = 0
    while True:
        page = query_assets(repository=repository, library_id=library, product_id=product_id,
                            offset=offset, limit=page_size)
        if page["status"] == "BLOCKED":
            result.update(status="BLOCKED", candidates=[])
            result["diagnostics"].append({"code": "LIBRARY_QUERY_BLOCKED",
                                          "repository_evidence": page["repository_evidence"]})
            return result
        if page["status"] in ("EMPTY_LIBRARY", "NO_MATCH", "PAGE_EXHAUSTED"):
            if not offset:
                result["diagnostics"].append({"code": page["status"]})
            break
        for item in page["items"]:
            if item["permission_status"] == "DENY":
                continue
            record = item["record"]
            asset_id = record["asset_id"]
            evidence = tag_evidence.get(asset_id, {})
            identity = evidence.get("legacy_identity", {})
            if (evidence.get("pilot_category") != library or identity.get("asset_id") != asset_id
                    or identity.get("version") != record["version"]
                    or evidence.get("image_sha256") != record["sha256"]
                    or identity.get("asset_sha256") != record["sha256"]):
                result["diagnostics"].append({"code": "TAG_EVIDENCE_MISMATCH", "asset_id": asset_id})
                continue
            tags = evidence.get("pilot_tags_from_historical_scope")
            if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
                result["diagnostics"].append({"code": "TAG_EVIDENCE_INVALID", "asset_id": asset_id})
                continue
            matches = {term: [tag for tag in vocabulary[term] if tag in tags] for term in terms}
            if not all(matches.values()):
                continue
            inspected = inspect_asset_ref(repository=repository, library_id=library, asset_id=asset_id,
                                          expected_product_id=product_id, expected_version=record["version"],
                                          expected_sha256=record["sha256"], verify_sha=True)
            if inspected["status"] != "OK" or inspected["items"][0]["integrity"]["status"] != "MATCH":
                result["diagnostics"].append({"code": "CANDIDATE_FILE_UNVERIFIED", "asset_id": asset_id,
                                              "repository_evidence": inspected["repository_evidence"]})
                continue
            verified = inspected["items"][0]
            result["candidates"].append({
                "asset_id": asset_id, "name": record["asset_name"], "version": record["version"],
                "sha256": record["sha256"], "matched_tags": matches, "preview_file": verified["file"],
                "permission": verified["permission_status"], "current_usage": "REVIEW_ONLY",
                "historical_scope": evidence.get("historical_scope", []),
                "historical_restrictions": evidence.get("historical_restrictions", []),
            })
            if len(result["candidates"]) == limit:
                break
        if len(result["candidates"]) == limit or len(page["items"]) < page_size:
            break
        offset += page_size
    if result["candidates"]:
        result["status"] = "OK"
    elif not result["diagnostics"]:
        result["diagnostics"].append({"code": "NO_TAG_MATCH"})
    return result
