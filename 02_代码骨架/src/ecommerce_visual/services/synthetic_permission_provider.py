"""Explicit synthetic policy only. Never follows original approval_source or calls approvals."""
from copy import deepcopy
from dataclasses import asdict
from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceRef
from ecommerce_visual.repositories.product.sku_source import digest, owned_reader, verified_object, text
from ecommerce_visual.services.query_snapshot import MODE, QSynError, need

POLICY_VERSION = "synthetic-permission/0.1.0"
DECISIONS = {"ALLOW", "DENY", "REVIEW_REQUIRED", "INDETERMINATE", "BLOCKED"}
REQUIREMENTS = {"SIM_VISUAL_STYLE": set(), "SIM_VISUAL_COMPOSITION": set(), "SIM_VISUAL_ACTION": set(),
                "SIM_COLOR_REFERENCE": {"color"}, "SIM_PACKAGE_FACT": {"packaging"}, "SIM_SIZE_FACT": {"size_or_spec"}}
REQUIREMENTS_VERSION = "synthetic-use-requirements/0.1.0"


def required_facts(use):
    need(type(use) is dict and set(use) == {"role", "kind", "purpose", "object_id", "required_master_facts"}
         and all(text(use[k]) for k in ("role", "kind", "purpose", "object_id"))
         and type(use["required_master_facts"]) is list and all(text(v) for v in use["required_master_facts"]),
         "QUERY_INVALID", "use", "Complete explicit use required")
    minimum = REQUIREMENTS.get(use["purpose"])
    return None if minimum is None else minimum | set(use["required_master_facts"])


class SyntheticPermissionProvider:
    __slots__ = ("__reader", "__ref", "__data", "__binding")
    def __init__(self):
        raise TypeError("Use SyntheticPermissionProvider.open")

    @classmethod
    def open(cls, *, source_ref, device_binding):
        need(type(source_ref) is SourceRef and source_ref.version == POLICY_VERSION,
             "POLICY_INVALID", "source", "Pinned synthetic policy required")
        obj = object.__new__(cls);obj.__reader = owned_reader(ProductSourceReader, device_binding);obj.__ref=source_ref
        ev, data = verified_object(obj.__reader, source_ref)
        need(set(data) == {"version", "mode", "epoch", "rules"} and data["mode"] == MODE
             and type(data["epoch"]) is int and data["epoch"] >= 0 and type(data["rules"]) is list,
             "POLICY_INVALID", "policy", "Closed synthetic version/epoch/rules required")
        keys={"asset_id", "record_digest", "context_digest", "use_digest", "master_ref", "decision", "reason_codes", "evidence_id"}
        for row in data["rules"]:
            need(type(row) is dict and set(row)==keys and all(text(row[k]) for k in ("asset_id","record_digest","context_digest","use_digest","decision","evidence_id"))
                 and row["decision"] in DECISIONS and type(row["reason_codes"]) is list and bool(row["reason_codes"])
                 and all(text(v) for v in row["reason_codes"]) and type(row["master_ref"]) is dict,
                 "POLICY_INVALID", "rule", "Explicit complete synthetic rule required")
        obj.__data=deepcopy(data);obj.__binding={"mode":MODE,"contract":POLICY_VERSION,"epoch":data["epoch"],
            "source":asdict(source_ref),"raw_sha256":ev.actual_sha256,"semantic_sha256":digest(data)}
        return obj

    def binding(self):
        ev = self.__reader.read_verified(self.__ref, expected_version=POLICY_VERSION)
        need(ev.actual_sha256==self.__binding["raw_sha256"],"POLICY_INVALID","policy","Policy changed")
        return deepcopy(self.__binding)

    def evaluate(self, record, context, use, master_ref, *, expected_binding):
        need(self.binding()==expected_binding,"POLICY_STALE","policy","Unexpected policy generation")
        matches=[r for r in self.__data["rules"] if r["asset_id"]==record["asset_id"]
                 and r["context_digest"]==digest(context) and r["use_digest"]==digest(use)]
        decision, reasons, evidence = "INDETERMINATE", ["SYNTHETIC_EVIDENCE_MISSING"], None
        if len(matches)>1:
            decision,reasons="BLOCKED",["SYNTHETIC_POLICY_CONFLICT"]
        elif matches:
            rule=matches[0]
            if rule["record_digest"] != digest(record) or rule["master_ref"] != master_ref:
                decision,reasons="BLOCKED",["SYNTHETIC_EVIDENCE_MISMATCH"]
            else:
                decision,reasons,evidence=rule["decision"],deepcopy(rule["reason_codes"]),rule["evidence_id"]
        need(self.binding()==expected_binding,"POLICY_STALE","policy","Policy changed during evaluation")
        return {"mode":MODE,"production_ready":False,"contract":POLICY_VERSION,"decision":decision,"reason_codes":reasons,
            "record_digest":digest(record),"context_digest":digest(context),"use_digest":digest(use),
            "binding":deepcopy(expected_binding),"evidence":None if evidence is None else {"source":asdict(self.__ref),"evidence_id":evidence}}
