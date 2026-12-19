"""Isolated C/D/U simulation over the approved repositories. Never a production gate."""
import base64
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
import hashlib
from pathlib import Path

from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceRef
from ecommerce_visual.repositories.product.repository import ProductRepository
from ecommerce_visual.repositories.product.sku_source import digest, owned_reader, verified_object, reference, scope, text
from ecommerce_visual.services.query_snapshot import (
    MODE, VERSION, QuerySnapshot, SyntheticAssetSource, QSynError, need, issue, assert_pins,
)
from ecommerce_visual.services.synthetic_permission_provider import (
    SyntheticPermissionProvider, POLICY_VERSION, DECISIONS, REQUIREMENTS, REQUIREMENTS_VERSION, required_facts,
)

# Explicit synthetic-purpose adapter to the existing frozen scope vocabulary.
# It conveys no real authorization; the pinned provider still decides each use.
REGISTRY_SCOPES = {'SIM_VISUAL_STYLE':'STYLE_REFERENCE', 'SIM_VISUAL_COMPOSITION':'COMPOSITION_REFERENCE',
                   'SIM_VISUAL_ACTION':'PRODUCT_REFERENCE', 'SIM_COLOR_REFERENCE':'PRODUCT_REFERENCE',
                   'SIM_PACKAGE_FACT':'PRODUCT_FACT', 'SIM_SIZE_FACT':'PRODUCT_FACT'}
CANDIDATE_VERSION = "q-syn-candidates/0.1.0"
KINDS = {"SIM_VISUAL_STYLE":"STYLE", "SIM_VISUAL_COMPOSITION":"COMPOSITION", "SIM_VISUAL_ACTION":"ACTION",
         "SIM_COLOR_REFERENCE":"COLOR", "SIM_PACKAGE_FACT":"PRODUCT_FACT", "SIM_SIZE_FACT":"PRODUCT_FACT"}


def safe(value):
    if type(value) is bytes:
        return {"encoding":"base64", "data":base64.b64encode(value).decode('ascii'), "sha256":hashlib.sha256(value).hexdigest()}
    if type(value) is dict:return {k:safe(v) for k,v in value.items()}
    if type(value) in (list,tuple):return [safe(v) for v in value]
    return deepcopy(value)


def normalize_context(value):
    keys={"mode","product_id","sku_id","product_snapshot_id","task_scope","uses","filters","test_layer","request_ref","selector_ref"}
    need(type(value) is dict and keys <= set(value) <= keys|{"master_ref","evaluation_epoch"},
         "CONTEXT_REQUIRED","context","Explicit complete synthetic context required")
    need(value["mode"]==MODE and text(value["product_id"]) and text(value["product_snapshot_id"])
         and (value["sku_id"] is None or text(value["sku_id"])) and value["task_scope"] is not None
         and value["test_layer"] in {"ACTUAL_COMPONENT_COMPOSITION","TEST_FAULT_INJECTION"},
         "CONTEXT_REQUIRED","context","Synthetic product/task scope and test layer required")
    scope(value["task_scope"])
    reference(value["request_ref"]);reference(value["selector_ref"])
    need(type(value["uses"]) is list and bool(value["uses"]),"CONTEXT_REQUIRED","uses","At least one explicit use required")
    for use in value["uses"]:required_facts(use)
    need(type(value["filters"]) is dict and set(value["filters"]) <= {"asset_type","category"}
         and all(text(v) for v in value["filters"].values()),"QUERY_INVALID","filters","Exact optional filters required")
    result=deepcopy(value);result.setdefault("master_ref",None);result.setdefault("evaluation_epoch",0)
    need(type(result["evaluation_epoch"]) is int and result["evaluation_epoch"]>=0,"QUERY_INVALID","evaluation_epoch","Explicit nonnegative epoch required")
    if result["master_ref"] is not None:reference(result["master_ref"])
    return result


class ProductAssetQuery:
    __slots__=("__assets","__products","__provider","__reader","__device_digest")
    def __init__(self, *, asset_source, product_repository, permission_provider, device_binding):
        assert_pins()
        need(type(asset_source) is SyntheticAssetSource and type(product_repository) is ProductRepository
             and type(permission_provider) is SyntheticPermissionProvider,
             "SOURCE_BINDING_INVALID","assembly","Actual approved components with synthetic sources required")
        self.__assets,self.__products,self.__provider=asset_source,product_repository,permission_provider
        self.__reader=owned_reader(ProductSourceReader,device_binding);self.__device_digest=digest(device_binding)

    def __product_state(self,ctx):
        kw={"expected_snapshot_id":ctx["product_snapshot_id"],"task_scope":ctx["task_scope"]}
        if ctx["master_ref"] is not None:kw["master_ref"]=reference(ctx["master_ref"])
        product=self.__products.get(ctx["product_id"],**kw)
        sku=None
        if ctx["sku_id"] is not None:
            sku=self.__products.resolve_sku(ctx["product_id"],ctx["sku_id"],
                expected_snapshot_id=ctx["product_snapshot_id"],task_scope=ctx["task_scope"])
            need(product["status"]=="OK" and sku["product_master_ref"]==product["product"]["master_ref"],
                 "PRODUCT_CONTEXT_CONFLICT","product/sku","Product master references differ")
        return safe({"product":product,"sku":sku})

    def __capture(self,ctx,refs):
        def observe(fn,stage):
            try:return {"ok":True,"value":safe(fn())}
            except Exception as exc:return {"ok":False,"error":issue(exc,stage)}
        code={p:hashlib.sha256((Path(__file__).parent/p).read_bytes()).hexdigest()
              for p in ['product_asset_query.py','synthetic_permission_provider.py','query_snapshot.py']}
        def scoped_document(key):
            _,value=verified_object(self.__reader,reference(ctx[key+'_ref']))
            need(set(value)=={'version','mode','kind','product_id','sku_id','task_scope'} and value['mode']==MODE
                 and value['kind']==key.upper() and all(value[k]==ctx[k] for k in ['product_id','sku_id','task_scope']),
                 'SCOPE_EVIDENCE_MISMATCH',key,'Synthetic request/selector must match the current subject and scope')
            return value
        return {"context_digest":digest(ctx),"device_digest":self.__device_digest,"query_code":code,
            "product":observe(lambda:self.__product_state(ctx),"product"),
            "asset":observe(self.__assets.verify_current,"asset"),"provider":observe(self.__provider.binding,"provider"),
            "request":observe(lambda:scoped_document('request'),'request'),"selector":observe(lambda:scoped_document('selector'),'selector'),
            "candidate_sources":[observe(lambda ref=ref:self.__reader.read_verified(ref,expected_version=CANDIDATE_VERSION).actual_sha256,kind)
                                 for kind,ref in refs]}

    def build_evaluation(self,context,*,task_ref,scope_ref):
        ctx=normalize_context(context)
        need(type(task_ref) is SourceRef and type(scope_ref) is SourceRef,"SOURCE_BINDING_INVALID","candidates","Explicit source refs required")
        refs=[("E_task",task_ref),("E_scope",scope_ref)]
        start=self.__capture(ctx,refs);findings=[];candidates={};calls={};candidate_complete=True
        def finding(code,stage,**details):findings.append({"code":code,"stage":stage,**safe(details)})
        for key in ['asset','provider','product','request','selector']:
            if not start[key]["ok"]:finding("DEPENDENCY_BLOCKED",key,error=start[key]["error"])
        if not start['asset']['ok']:candidate_complete=False
        dependencies_ok=all(start[k]['ok'] for k in ['asset','provider','product','request','selector'])
        state=start["product"].get("value")
        product_ok=state is not None and state["product"]["status"]=="OK"
        if not product_ok:finding("PRODUCT_CONTEXT_UNVERIFIED","product")
        master_ref=state["product"]["product"]["master_ref"] if product_ok else None
        limits={"unverified_master_facts":["packaging","size_or_spec"],"color_applicability":"NOT_VERIFIED"}
        if state and state.get("sku"):
            limits={"unverified_master_facts":deepcopy(state["sku"]["master_applicability"]["unverified_master_facts"]),
                    "color_applicability":deepcopy(state["sku"]["master_applicability"])}
        provider_binding=start["provider"].get("value")
        def add(record,origin,call_id,use_indices):
            aid=record["asset_id"]
            if aid in candidates and digest(candidates[aid]["record"]) != digest(record):
                finding("RECORD_CONFLICT","candidate",asset_id=aid,origin=origin);return False
            item=candidates.setdefault(aid,{"record":deepcopy(record),"origins":[],"use_indices":set()})
            item["origins"].append({**origin,"core_call":call_id});item["use_indices"].update(use_indices)
            return True
        try:
            offset=0
            while True:
                result=self.__assets.query(product_id=ctx["product_id"],sku_id=ctx["sku_id"],offset=offset,limit=1000,**ctx["filters"])
                need(result["status"]=="OK","ASSET_QUERY_FAILED","B","Core query did not complete")
                call=f'B:{offset}';calls[call]=deepcopy(result)
                for i,record in enumerate(result["records"]):
                    if not add(record,{"kind":"B","offset":offset,"position":i},call,range(len(ctx["uses"]))):candidate_complete=False
                if len(result["records"])<1000:break
                offset+=1000
        except Exception as exc:
            candidate_complete=False;finding("CANDIDATE_ENUMERATION_FAILED","B",error=issue(exc,"B"))
        for kind,ref in refs:
            try:
                _,doc=verified_object(self.__reader,ref)
                need(ref.version==CANDIDATE_VERSION and set(doc)=={"version","mode","kind","context_digest","complete","refs"}
                     and doc["mode"]==MODE and doc["kind"]==kind and doc["context_digest"]==digest(ctx)
                     and doc["complete"] is True and type(doc["refs"]) is list,
                     "CANDIDATE_SOURCE_INVALID",kind,"Pinned complete scoped synthetic candidate list required")
                for i,entry in enumerate(doc["refs"]):
                    origin={"kind":kind,"source":asdict(ref),"pointer":f'/refs/{i}',"reference":deepcopy(entry)}
                    try:
                        need(type(entry) is dict and set(entry)=={"asset_id","asset_snapshot_id","record_digest","use_indices","reason"}
                             and text(entry["reason"]) and type(entry["use_indices"]) is list and bool(entry["use_indices"])
                             and all(type(u) is int and 0<=u<len(ctx["uses"]) for u in entry["use_indices"]),
                             "REFERENCE_INVALID",kind,"Explicit candidate identity/use provenance required")
                        if entry["asset_id"] is None:
                            finding("UNSUPPORTED_UNREGISTERED_REFERENCE",kind,origin=origin);candidate_complete=False;continue
                        result=self.__assets.get(entry["asset_id"]);call=f'{kind}:{i}';calls[call]=deepcopy(result)
                        if result["status"]=="NOT_FOUND":
                            finding("REFERENCE_ASSET_NOT_FOUND",kind,origin=origin,core_result=result);candidate_complete=False;continue
                        record=result["records"][0]
                        if not add(record,origin,call,entry["use_indices"]):candidate_complete=False
                        if entry["asset_snapshot_id"]!=self.__assets.binding()["snapshot_id"]:
                            finding("SNAPSHOT_CONFLICT",kind,origin=origin);candidate_complete=False
                        if entry["record_digest"]!=digest(record):
                            finding("RECORD_CONFLICT",kind,origin=origin);candidate_complete=False
                    except Exception as exc:
                        candidate_complete=False;finding("REFERENCE_FAILED",kind,origin=origin,error=issue(exc,kind))
            except Exception as exc:
                candidate_complete=False;finding("CANDIDATE_SOURCE_FAILED",kind,source=asdict(ref),error=issue(exc,kind))
        # Requirements belong to the request, including a genuinely empty C.
        unmet_uses = set()
        for index, use in enumerate(ctx['uses']):
            facts = required_facts(use)
            if facts is None or bool(facts-{'color'}) or ('color' in (facts or set()) and not (state and state.get('sku'))):
                unmet_uses.add(index)
                finding('UNVERIFIED_MASTER_FACTS','use',use_index=index,required=sorted(facts) if facts is not None else None)
        D=[]
        for aid,item in sorted(candidates.items()):
            record=item["record"];decisions=[]
            for index in sorted(item["use_indices"]):
                use=ctx["uses"][index];checks=[]
                def decision(value,code,permission=None):
                    return {"use_index":index,"use":deepcopy(use),"decision":value,"reason_codes":[code],
                            "permission_result":deepcopy(permission),"checks":deepcopy(checks)}
                unmet = index in unmet_uses
                raw=record["usage_permission"]
                if raw in ['DENY','REVIEW_REQUIRED']:
                    decisions.append(decision(raw,"ORIGINAL_PERMISSION_"+raw));continue
                if not product_ok or not dependencies_ok or provider_binding is None or unmet:
                    decisions.append(decision("BLOCKED","PREREQUISITE_UNVERIFIED"));continue
                if KINDS.get(use["purpose"]) != use["kind"] or use["role"]!='REFERENCE':
                    decisions.append(decision("DENY","USE_KIND_MISMATCH"));continue
                cross=record["product_id"]!=ctx["product_id"]
                explicit=any(o["kind"] in ['E_task','E_scope'] for o in item["origins"])
                if ((cross and (not explicit or use["kind"] not in ['STYLE','COMPOSITION','ACTION']))
                    or record["sku_id"] not in [None,ctx["sku_id"]]
                    or (ctx["sku_id"] is not None and record["sku_id"] is None and not explicit)
                    or any(record[k]!=v for k,v in ctx["filters"].items())):
                    decisions.append(decision("DENY","ASSET_APPLICABILITY_MISMATCH"));continue
                restrictions=record["usage_restrictions"]
                if any(r not in ['SYNTHETIC_VISUAL_ONLY','SYNTHETIC_COLOR_ONLY'] for r in restrictions):
                    decisions.append(decision("INDETERMINATE","UNKNOWN_RESTRICTION"));continue
                if (('SYNTHETIC_VISUAL_ONLY' in restrictions and use['kind'] not in ['STYLE','COMPOSITION','ACTION'])
                    or ('SYNTHETIC_COLOR_ONLY' in restrictions and use['purpose']!='SIM_COLOR_REFERENCE')
                    or REGISTRY_SCOPES.get(use["purpose"]) not in record["usage_scope"]):
                    decisions.append(decision("DENY","USAGE_SCOPE_MISMATCH"));continue
                checks.append({"name":"identity_fact_scope","status":"SYNTHETIC_CHECKED"})
                try:
                    p=self.__provider.evaluate(record,ctx,use,master_ref,expected_binding=provider_binding)
                    need(type(p) is dict and p.get("mode")==MODE and p.get("production_ready") is False
                         and p.get("contract")==POLICY_VERSION and p.get("decision") in DECISIONS
                         and p.get("binding")==provider_binding and p.get("record_digest")==digest(record)
                         and p.get("context_digest")==digest(ctx) and p.get("use_digest")==digest(use)
                         and type(p.get("reason_codes")) is list and bool(p["reason_codes"])
                         and all(text(r) for r in p["reason_codes"]),"PROVIDER_PROTOCOL_ERROR","provider","Unbound synthetic decision")
                    if p["decision"]=="ALLOW":
                        need(type(p.get("evidence")) is dict and p["evidence"].get("source")==provider_binding["source"]
                             and text(p["evidence"].get("evidence_id")),"PROVIDER_PROTOCOL_ERROR","evidence","ALLOW requires pinned evidence")
                    decisions.append({**decision(p['decision'],p['reason_codes'][0],p),"reason_codes":deepcopy(p['reason_codes'])})
                except Exception as exc:
                    failed=decision("BLOCKED","PROVIDER_FAILED");failed["error"]=issue(exc,"provider");decisions.append(failed)
            values={v["decision"] for v in decisions}
            top=next(v for v in ['BLOCKED','INDETERMINATE','DENY','REVIEW_REQUIRED','ALLOW'] if v in values)
            D.append({"asset_id":aid,"record":deepcopy(record),"candidate_origins":deepcopy(item["origins"]),
                      "decision":top,"use_decisions":decisions,"provisional":False})
        end=self.__capture(ctx,refs)
        if end!=start:finding("INPUT_CHANGED_DURING_EVALUATION","final_guard")
        complete=candidate_complete and not findings and all(d["decision"] not in ['BLOCKED','INDETERMINATE'] for d in D)
        for d in D:d["provisional"]=not complete and d["decision"]=='ALLOW'
        C=[{"asset_id":aid,"record":deepcopy(item["record"]),"origins":deepcopy(item["origins"]),"use_indices":sorted(item["use_indices"])}
           for aid,item in sorted(candidates.items())]
        body={"mode":MODE,"production_ready":False,"test_layer":ctx["test_layer"],"contract":VERSION,
            "context":ctx,"context_digest":digest(ctx),"input_snapshot_digest":digest(start),"input_bindings":start,
            "candidate_status":"COMPLETE" if candidate_complete else "INCOMPLETE",
            "decision_coverage":"COMPLETE" if candidate_complete else "INCOMPLETE",
            "evaluation_status":"COMPLETE" if complete else "INCOMPLETE","synthetic_ready":complete,
            "candidate_total":len(C) if candidate_complete else None,"decision_total":len(D) if candidate_complete else None,
            "usable_total":sum(d['decision']=='ALLOW' for d in D) if complete else None,
            "partial_candidate_count":len(C),"partial_decision_count":len(D),
            "decision_counts":dict(Counter(d['decision'] for d in D)),
            "use_decision_counts":dict(Counter(u['decision'] for d in D for u in d['use_decisions'])),
            "C":C,"D":D,"U":[deepcopy(d) for d in D if d['decision']=='ALLOW'] if complete else [],
            "findings":findings,"core_calls":calls,"product_evidence":state,"limitations":limits,
            "requirements_contract":REQUIREMENTS_VERSION,"requirements_digest":digest({k:sorted(v) for k,v in REQUIREMENTS.items()})}
        body['evaluation_id']=digest(body)
        return QuerySnapshot._from_evaluation(body,lambda:self.__capture(ctx,refs),start)
