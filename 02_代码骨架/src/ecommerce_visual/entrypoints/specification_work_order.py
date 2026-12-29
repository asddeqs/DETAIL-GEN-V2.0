"""Prepare a candidate work order for native daily entries using a SKU-free input."""
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
from io import StringIO
import csv
from pathlib import Path

from ecommerce_visual.entrypoints.local_product_catalog import _ref, _write, _json_bytes
from ecommerce_visual.entrypoints.product_query import _read_config, query_product, CATALOG_VERSION
from ecommerce_visual.entrypoints.specification_sku_compat import resolve_specification_sku
from ecommerce_visual.product_facts.content_binding import make_content_binding, verify_content_binding
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.repositories.product.reader import SourceRef, ProductSourceReader, DESCRIPTOR_VERSION, COLUMNS, strict_json
from ecommerce_visual.repositories.product.repository_r02 import ProductRepository
from ecommerce_visual.repositories.product.sku_source import JsonSKUAuthoritySource, SKU_VERSION, TEST_SCOPE, digest, require


VERSION = "specification-work-order/1-candidate"
_FIELDS = ("product_id", "sku_id", "task_scope", "packaging", "color", "size_or_spec")


def _project_catalog(*, work_root, original_pin, device, config, repository, product, order, compatibility):
    """Publish a separate, test-only compatibility view; keep original sources pinned."""
    master = deepcopy(product["source_payload"])
    scope = {key: order[key] for key in ("task_id", "run_id")}
    specifications = repository.list_matching_specifications(order["product_id"],
        expected_snapshot_id=repository.snapshot_id, task_scope=scope)["matches"]
    aliases = {}
    for specification in specifications:
        index = int(specification["source_pointer"].rsplit("/", 1)[-1])
        row = master["skus"][index]
        if row.get("sku_id") is None:
            row["sku_id"] = specification["specification_id"]
            aliases[row["sku_id"]] = specification["source_pointer"]
    require(len({row["sku_id"] for row in master["skus"]}) == len(master["skus"]),
            "SPECIFICATION_COMPAT_CODE_CONFLICT", order["product_id"], "Projected identities must be unique")
    root = Path(work_root) / ("specification-catalog-" + digest(dict(config=original_pin, order=order, compatibility=compatibility)))
    root.mkdir(parents=True, exist_ok=True)
    reader = ProductSourceReader(roots=device["roots"])
    sku_ref = SourceRef(**config["sku_source_ref"])
    source = JsonSKUAuthoritySource.open(device_binding=device, source_ref=sku_ref,
        authority_ref=SourceRef(**config["sku_authority_ref"]))
    raw_records = strict_json(reader.read_verified(sku_ref, expected_version=SKU_VERSION).raw)["records"]
    records = []
    for row in raw_records:
        if row["product_id"] != order["product_id"] or row["task_scope"] not in (None, scope):
            continue
        record = source.read_record(product_id=order["product_id"], sku_id=row["sku_id"], task_scope=scope)
        require(record["sku_id"] not in aliases, "SPECIFICATION_COMPAT_CODE_CONFLICT", record["sku_id"],
                "Alias conflicts with a previously registered code")
        review = SourceRef(**record["ownership_review_ref"])
        _write(root / review.relative_path, reader.read_verified(review, expected_version=review.version).raw)
        content = {key: record[key] for key in _FIELDS}
        records.append(dict(content, field_sources={key:f"/records/{len(records)}/{key}" for key in content},
                            ownership_review_ref=asdict(review)))
    if compatibility is not None and compatibility["compatibility_mode"] == "INTERNAL_ALIAS":
        content = {key: deepcopy(compatibility["legacy_sku"][key]) for key in _FIELDS}
        require(bool(content["packaging"]["sales_unit_label"]), "SPECIFICATION_LEGACY_LABEL_MISSING", order["product_id"],
                "The compatibility reader requires an explicit package label")
        content["task_scope"] = scope
        proof = _ref(root, "compatibility/ownership.json", dict(version="R1",record_type="SKU_OWNERSHIP",
            scope=TEST_SCOPE,record_sha256=digest(content)), "R1")
        records.append(dict(content,field_sources={key:f"/records/{len(records)}/{key}" for key in content},
                            ownership_review_ref=proof))
    master_ref = _ref(root, "master.json", master, product["master_ref"]["version"])
    row = list(product["index_values"])
    row[0] = row[6] = "master.json"
    row[4] = master_ref["sha256"]
    row[5] = "Derived specification read view; test only"
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(COLUMNS)
    writer.writerow(row)
    index_ref = asdict(SourceRef("PRODUCT_ROOT","index.csv",_write(root/"index.csv",buffer.getvalue().encode("utf8")),CATALOG_VERSION))
    descriptor_ref = _ref(root,"descriptor.json",dict(version=DESCRIPTOR_VERSION,index_profile="product-index-csv/1.0.0",
        master_profile=product["profile"],index=index_ref,masters=[dict(index_relative_path="master.json",source=master_ref)]),DESCRIPTOR_VERSION)
    projected_source = _ref(root,"skus.json",dict(version=SKU_VERSION,records=records),SKU_VERSION)
    projected_authority = _ref(root,"authority.json",dict(version="R1",record_type="SKU_SOURCE",scope=TEST_SCOPE,
        source_ref=projected_source),"R1")
    provenance = _ref(root,"compatibility/provenance.json",dict(version=VERSION,scope=TEST_SCOPE,original_config_sha256=original_pin,
        original_master_ref=product["master_ref"],original_sku_source_ref=config["sku_source_ref"],work_order=order,
        aliases=aliases,selected_compatibility=compatibility,production_authorized=False),VERSION)
    projected = dict(version=CATALOG_VERSION,device_id=device["device_id"],scope=TEST_SCOPE,roots={"PRODUCT_ROOT":"."},
        descriptor_ref=descriptor_ref,sku_source_ref=projected_source,sku_authority_ref=projected_authority,
        specification_projection_ref=provenance)
    path = root/"catalog.json"
    pin = _write(path,_json_bytes(projected))
    return dict(path=str(path),sha256=pin,projection_ref=provenance)


def prepare_specification_work_order(*, config_path, config_sha256, product_id, task_id, run_id,
                                     production_line, image_slot_id, work_root, specification_id=None,
                                     sku_id=None, color=None, size_or_spec=None, pieces_per_sales_unit=None,
                                     confirmation_ref=None):
    """Normalize human order inputs before the native product and asset entrypoints."""
    require(production_line in ("MAIN","CAROUSEL","SKU","DETAIL") and all(type(value) is str and value.strip()
            for value in (product_id,task_id,run_id,image_slot_id)),"SPECIFICATION_ORDER_INVALID",product_id,"Exact work order required")
    root = Path(work_root)
    require(root.is_absolute() and root.is_dir(),"SPECIFICATION_WORK_ROOT_INVALID",str(root),"Existing isolated output directory required")
    config,device = _read_config(Path(config_path).resolve(),config_sha256)
    repo = ProductRepository.open(device_binding=device,descriptor_ref=SourceRef(**config["descriptor_ref"]))
    scope = dict(task_id=task_id,run_id=run_id)
    product_result = repo.get(product_id,expected_snapshot_id=repo.snapshot_id,task_scope=scope)
    require(product_result["status"]=="OK","PRODUCT_NOT_FOUND",product_id,"Indexed product required")
    product = product_result["product"]
    has_selection = any(value is not None for value in (specification_id,sku_id,color,size_or_spec,pieces_per_sales_unit))
    require(not has_selection or production_line in ("MAIN","SKU"),"SPECIFICATION_ORDER_SCOPE_INVALID",product_id,
            "Current carousel and detail native entries use product-level orders")
    compatibility = None
    if production_line == "SKU" or has_selection:
        source = JsonSKUAuthoritySource.open(device_binding=device,source_ref=SourceRef(**config["sku_source_ref"]),
            authority_ref=SourceRef(**config["sku_authority_ref"]))
        compatibility = resolve_specification_sku(repo,roots=device["roots"],expected_snapshot_id=repo.snapshot_id,
            product_id=product_id,specification_id=specification_id,sku_id=sku_id,color=color,size_or_spec=size_or_spec,
            pieces_per_sales_unit=pieces_per_sales_unit,sku_source=source,confirmation_ref=confirmation_ref,task_scope=scope)
    selected_sku = compatibility["sku_id"] if compatibility else None
    order = dict(product_id=product_id,task_id=task_id,run_id=run_id,production_line=production_line,
                 image_slot_id=image_slot_id,sku_id=selected_sku)
    identity = None if production_line=="DETAIL" else TaskIdentity(product_id,task_id,run_id,production_line,image_slot_id,
        selected_sku if production_line=="SKU" else None).to_dict()
    catalog = dict(path=str(Path(config_path).resolve()),sha256=config_sha256)
    if any(isinstance(row,dict) and row.get("sku_id") is None for row in product["source_payload"].get("skus",[])):
        catalog = _project_catalog(work_root=root,original_pin=config_sha256,device=device,config=config,
            repository=repo,product=product,order=order,compatibility=compatibility)
    context = {key:order[key] for key in ("product_id","sku_id","production_line","task_id","run_id")}
    query = query_product(config_path=catalog["path"],config_sha256=catalog["sha256"],product_id=product_id,
                          sku_id=selected_sku,task_context=context)
    if compatibility:
        facts = compatibility["fact_check"]["facts"]
        require((query["sku"]["color"],query["sku"]["size_or_spec"],query["sku"]["packaging"]["pieces_per_sales_unit"])
                == (facts["color"],facts["size_or_spec"],facts["pieces_per_sales_unit"]),"SPECIFICATION_COMPAT_FACT_CONFLICT",
                product_id,"Native read differs from checked specification")
    return dict(version=VERSION,work_order=order,identity=identity,product_catalog=catalog,
                content_binding=make_content_binding(context,query["fingerprints"]),
                expected_specification=dict(size_or_spec=query["sku"]["size_or_spec"],
                    pieces_per_sales_unit=query["sku"]["packaging"]["pieces_per_sales_unit"]) if query["sku"] else None,
                compatibility=compatibility,product_query=query,production_authorized=False,generation_authorized=False)


def bind_specification_main_order(prepared, *, host_path):
    """Pass a normalized MAIN order to its existing native PC01 binder."""
    from ecommerce_visual.entrypoints.main_imagegen_daily import bind_product_only_main_order
    from ecommerce_visual.entrypoints.local_product_catalog import bind_local_order

    order = prepared["work_order"]
    require(order["production_line"] == "MAIN", "SPECIFICATION_ORDER_SCOPE_INVALID", order["product_id"], "MAIN work order required")
    identity = TaskIdentity(**prepared["identity"])
    require(identity.to_dict() == TaskIdentity(order["product_id"], order["task_id"], order["run_id"],
            "MAIN", order["image_slot_id"]).to_dict(), "SPECIFICATION_ORDER_MISMATCH", order["product_id"],
            "Native MAIN identity differs from the normalized order")
    catalog = prepared["product_catalog"]
    arguments = dict(config_path=catalog["path"],config_sha256=catalog["sha256"],host_path=host_path)
    if order["sku_id"] is None:
        return bind_product_only_main_order(identity=identity,**arguments)
    return bind_local_order(order=dict(identity=identity.to_dict(),sales_sku_id=order["sku_id"]),**arguments)


def _constraint_host_fields(prepared, task_type, constraint_inputs):
    """Bind upstream review and prompt evidence to the exact normalized Run."""
    # The asset-only entry is also used for preflight before reviews exist.
    if constraint_inputs is None:
        return dict(review_ref=None, review_pins=[], proposal={}, expected_source_digest=None,
            expected_proposal_digest=digest(dict(proposal={}, variations=None)),
            reviewed_request=None, prepared_request=None, expected_reviewed_request_digest=None)

    order = prepared['work_order']
    evidence = deepcopy(constraint_inputs)
    required = {'work_order', 'content_binding', 'task_type', 'review_ref', 'review_pins',
                'proposal', 'expected_source_digest', 'expected_proposal_digest'}
    prompt_fields = {'reviewed_request', 'prepared_request', 'expected_reviewed_request_digest', 'input_snapshot'}
    require(type(evidence) is dict and set(evidence) in (required, required | prompt_fields),
            'SPECIFICATION_ORDER_MISMATCH', order['product_id'], 'Complete upstream evidence group required')
    require(evidence['work_order'] == order and evidence['content_binding'] == prepared['content_binding']
            and evidence['task_type'] == task_type, 'SPECIFICATION_ORDER_MISMATCH', order['product_id'],
            'Review evidence belongs to another work order or product revision')
    verify_content_binding(evidence['content_binding'], prepared['content_binding'])
    proposal = evidence['proposal']
    require(type(proposal) is dict and bool(proposal)
            and digest(dict(proposal=proposal, variations=None)) == evidence['expected_proposal_digest'],
            'SPECIFICATION_ORDER_MISMATCH', order['product_id'], 'Upstream proposal or its digest is missing or changed')
    require(type(evidence['review_pins']) is list, 'SPECIFICATION_ORDER_MISMATCH', order['product_id'],
            'Review references must be supplied as a list')
    ref_fields = {'root', 'relative_path', 'sha256', 'version'}
    require(all(type(ref) is dict and set(ref) == ref_fields for ref in evidence['review_pins'])
            and (evidence['review_ref'] is None or type(evidence['review_ref']) is dict
                 and set(evidence['review_ref']) == ref_fields),
            'SPECIFICATION_ORDER_MISMATCH', order['product_id'], 'Invalid upstream review reference fields')
    pins = [asdict(SourceRef(**ref)) for ref in evidence['review_pins']]
    review_ref = evidence['review_ref']
    if review_ref is not None:
        review_ref = asdict(SourceRef(**review_ref))
        require(review_ref in pins, 'SPECIFICATION_ORDER_MISMATCH', order['product_id'],
                'Review reference must appear in upstream review pins')
    fields = dict(review_ref=review_ref, review_pins=pins, proposal=proposal,
                  expected_source_digest=evidence['expected_source_digest'],
                  expected_proposal_digest=evidence['expected_proposal_digest'],
                  reviewed_request=None, prepared_request=None, expected_reviewed_request_digest=None)
    if prompt_fields <= set(evidence):
        snapshot = evidence['input_snapshot']
        require(type(snapshot) is dict and snapshot.get('work_order') == order,
                'SPECIFICATION_ORDER_MISMATCH', order['product_id'], 'Prompt snapshot belongs to another Run')
        snapshot_pin = 'snapshot-sha256=' + digest(snapshot) + '; '
        for key in ('reviewed_request', 'prepared_request'):
            request = evidence[key]
            require(type(request) is dict and type(request.get('task_context')) is dict,
                    'SPECIFICATION_ORDER_MISMATCH', order['product_id'], 'Structured prompt request required')
            context = request['task_context']
            slots = request.get('slot_inputs')
            require(type(slots) is dict and type(slots.get('SLOT-IMAGE_GENERATION')) is dict,
                    'SPECIFICATION_ORDER_MISMATCH', order['product_id'], 'Prompt image slot is required')
            exchange = slots['SLOT-IMAGE_GENERATION'].get('exchange')
            require(type(exchange) is dict and type(exchange.get('slot_payload')) is dict,
                    'SPECIFICATION_ORDER_MISMATCH', order['product_id'], 'Prompt image slot payload is required')
            image = exchange['slot_payload']
            reference = image.get('input_snapshot_ref')
            require(all(context.get(name) == order[name] for name in
                        ('product_id', 'sku_id', 'production_line', 'image_slot_id', 'task_id'))
                    and ('run_id' not in context or context['run_id'] == order['run_id'])
                    and type(reference) is str and reference.startswith(snapshot_pin),
                    'SPECIFICATION_ORDER_MISMATCH', order['product_id'], 'Prompt request or snapshot differs from this Run')
        require(digest(evidence['reviewed_request']) == evidence['expected_reviewed_request_digest'],
                'SPECIFICATION_ORDER_MISMATCH', order['product_id'], 'Reviewed prompt digest changed')
        fields.update({key: evidence[key] for key in prompt_fields - {'input_snapshot'}})
    return fields


def prepare_specification_daily_assets(prepared, *, catalogs, visual_plan, visual_rule_plan, task_type, work_root,
                                       constraint_inputs=None, prompt_inputs=None):
    """Supply the normalized order to the existing shared four-line daily asset entry."""
    from ecommerce_visual.entrypoints import main_imagegen_pc03, daily_pc03
    from ecommerce_visual.entrypoints.codex_daily_assets import prepare_daily_assets
    from ecommerce_visual.entrypoints.specification_photo_query import photo_catalog_for_order

    order = prepared["work_order"]
    constraint_inputs = deepcopy(constraint_inputs)
    visual_plan, visual_rule_plan = deepcopy(visual_plan), deepcopy(visual_rule_plan)
    if prompt_inputs is not None:
        require(type(prompt_inputs) is dict and set(prompt_inputs) == {'reader', 'section_refs', 'plan_ref',
                'reviewed_request', 'expected_reviewed_request_digest'}, 'SPECIFICATION_ORDER_MISMATCH',
                order['product_id'], 'Provide exact reviewed slot sources and independent request pin')
        prompt_inputs = dict(prompt_inputs, section_refs=deepcopy(prompt_inputs['section_refs']),
                             reviewed_request=deepcopy(prompt_inputs['reviewed_request']))
    require(visual_rule_plan is None or visual_rule_plan.get("work_order")==order,"SPECIFICATION_ORDER_MISMATCH",
            order["product_id"],"Visual plan must be prepared for the normalized order")
    catalog = dict(path=prepared["product_catalog"]["path"],sha256=prepared["product_catalog"]["sha256"])
    require("product" not in catalogs or catalogs["product"]==catalog,"SPECIFICATION_ORDER_CATALOG_MISMATCH",
            order["product_id"],"Daily host must use the checked product catalog")
    if "PHOTO" in visual_plan["requirements"]:
        catalogs = photo_catalog_for_order(catalogs,order)
    fields = _constraint_host_fields(prepared, task_type, constraint_inputs)
    host = dict(version=main_imagegen_pc03.CONTENT_VERSION if order["production_line"]=="MAIN" else daily_pc03.VERSION,
        catalogs=dict(catalogs,product=catalog),work_order=order,expected_specification=prepared["expected_specification"],
        task_type=task_type,expected_content_binding=prepared["content_binding"],
        visual_plan=visual_plan,visual_rule_plan=visual_rule_plan,**fields)
    root = Path(work_root)
    raw = _json_bytes(host)
    path = root/("specification-host-"+digest(host)+".json")
    pin = _write(path,raw)
    selected = prepare_daily_assets(pc03_host_path=path,pc03_host_sha256=pin,work_root=root)
    if prompt_inputs is None and ("carousel_prompt_review" not in catalogs
            or order["production_line"] != "CAROUSEL" or "input_snapshot" in (constraint_inputs or {})):
        return selected
    return _prepare_specification_prompt(prepared=prepared, selected=selected, constraint_inputs=constraint_inputs,
        prompt_inputs=prompt_inputs, work_root=root)


def _bind_compiled_prompt(prepared, task_type, constraint_inputs, autofilled, reviewed_request,
                          expected_reviewed_request_digest, compiled_result):
    """Use the existing independent PC03 comparison before attaching compiler output."""
    from ecommerce_visual.entrypoints.product_pc03_r04 import verify_compiled_prompt

    order = prepared['work_order']
    require(autofilled.get('work_order') == order and autofilled.get('status') == 'READY_FOR_LOCAL_CHECK'
            and digest(autofilled['request']) == autofilled['request_sha256'],
            'SPECIFICATION_ORDER_MISMATCH', order['product_id'], 'Autofilled request belongs to another Run or changed')
    bound = dict(deepcopy(constraint_inputs), reviewed_request=deepcopy(reviewed_request),
        prepared_request=deepcopy(autofilled['request']), expected_reviewed_request_digest=expected_reviewed_request_digest,
        input_snapshot=deepcopy(autofilled['input_snapshot']))
    _constraint_host_fields(prepared, task_type, bound)
    checked = verify_compiled_prompt(reviewed_request=bound['reviewed_request'], prepared_request=bound['prepared_request'],
        compiled_result=compiled_result, expected_reviewed_request_digest=expected_reviewed_request_digest)
    return dict(status='VERIFIED' if checked['prompt_constraints_ready'] else 'BLOCKED',
        constraint_inputs=bound if checked['prompt_constraints_ready'] else None,
        block_reasons=checked['block_reasons'], compiler_called=True)


def _prepare_specification_prompt(*, prepared, selected, constraint_inputs, prompt_inputs, work_root):
    """Fill, compile and bind reviewed slots through the normal asset work-order entry."""
    from ecommerce_visual.entrypoints.main_slot_autofill import prepare_eight_slots
    from ecommerce_visual.entrypoints.checked_prompt_handoff_r02 import compile_checked_prompt
    from ecommerce_visual.entrypoints.visual_constraint_review_r02 import review_visual_constraints

    order = prepared['work_order']
    if order['production_line'] == 'MAIN' and selected['pending_use'].get('STYLE'):
        reasons = ['STYLE_CURRENT_USE_PENDING']
        if constraint_inputs is None:
            reasons.append('PC03_PC02_BLOCKED')
        return dict(selected, prompt_status='BLOCKED', prompt_block_reasons=reasons,
                    compiler_called=False, compiled_result=None)
    if constraint_inputs is None:
        return dict(selected, prompt_status='BLOCKED', prompt_block_reasons=['PC03_PC02_BLOCKED'],
                    compiler_called=False, compiled_result=None)
    path = Path(selected['pc03_host_path'])
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == selected['pc03_host_sha256'], 'SPECIFICATION_ORDER_MISMATCH',
            order['product_id'], 'Selected host changed before automatic slot filling')
    host = strict_json(raw)
    require(host['work_order'] == order, 'SPECIFICATION_ORDER_MISMATCH', order['product_id'], 'Selected host belongs to another Run')
    refs = host['catalogs']
    catalogs = {name: ((path.parent / ref['path']).resolve(), ref['sha256']) for name, ref in refs.items()}
    plan = host['visual_plan']
    visual = review_visual_constraints(catalogs=catalogs, task_context=order, requirements=plan['requirements'],
        image_set_id=plan['image_set_id'], visual_rule_plan=host.get('visual_rule_plan'))
    if prompt_inputs is None:
        from ecommerce_visual.entrypoints.carousel_reviewed_prompt import prepare_reviewed_carousel_prompt
        prompt_inputs = prepare_reviewed_carousel_prompt(order=order, visual=visual,
            approval_pin=catalogs["carousel_prompt_review"], work_root=work_root)
    filled = prepare_eight_slots(reader=prompt_inputs['reader'], work_order=order, section_refs=prompt_inputs['section_refs'],
        plan_ref=prompt_inputs['plan_ref'], visual_report=visual, conflict_report=visual['visual_rule_report'], mode='REVIEW_ONLY')
    if filled['status'] != 'READY_FOR_LOCAL_CHECK':
        return dict(selected, prompt_status='BLOCKED', prompt_block_reasons=filled['block_reasons'],
                    compiler_called=False, compiled_result=None)
    reviewed = prompt_inputs['reviewed_request']
    reviewed_pin = prompt_inputs['expected_reviewed_request_digest']
    if reviewed is None or reviewed_pin != filled['request_sha256'] or digest(reviewed) != reviewed_pin:
        return dict(selected, prompt_status='BLOCKED', prompt_block_reasons=['PC03_REVIEWED_REQUEST_CHANGED'],
                    compiler_called=False, compiled_result=None)
    checked = compile_checked_prompt(catalogs=catalogs, task_context=order, visual_requirements=plan['requirements'],
        image_set_id=plan['image_set_id'], product_review_pins=frozenset(SourceRef(**ref) for ref in host['review_pins']),
        task_type=host['task_type'], review_ref=SourceRef(**host['review_ref']) if host['review_ref'] else None,
        proposal=host['proposal'], expected_source_digest=host['expected_source_digest'],
        expected_proposal_digest=host['expected_proposal_digest'], compiler_request=filled['request'],
        expected_request_digest=filled['request_sha256'], expected_content_binding=host['expected_content_binding'],
        visual_rule_plan=host.get('visual_rule_plan'))
    compiled = checked['compiler_result']
    if checked['block_reasons'] or compiled is None:
        return dict(selected, prompt_status='BLOCKED', prompt_block_reasons=checked['block_reasons'],
                    compiler_called=checked['compiler_called'], compiled_result=None)
    require(checked['task_context'] == order and checked['content_binding'] == prepared['content_binding']
            and digest(checked['visual_constraints']) == filled['input_snapshot']['visual_evidence_sha256'],
            'SPECIFICATION_ORDER_MISMATCH', order['product_id'], 'Review evidence changed during compilation')
    binding = _bind_compiled_prompt(prepared, host['task_type'], constraint_inputs, filled, reviewed, reviewed_pin, compiled)
    if binding['status'] != 'VERIFIED':
        return dict(selected, prompt_status='BLOCKED', prompt_block_reasons=binding['block_reasons'],
                    compiler_called=True, compiled_result=None)
    completed = prepare_specification_daily_assets(prepared, catalogs=refs, visual_plan=plan,
        visual_rule_plan=host.get('visual_rule_plan'), task_type=host['task_type'], work_root=work_root,
        constraint_inputs=binding['constraint_inputs'])
    require(completed['selection_sha256'] == selected['selection_sha256'], 'SPECIFICATION_ORDER_MISMATCH',
            order['product_id'], 'Asset selection changed while compiling; prepare a new prompt')
    record = dict(work_order=order, pc03_host_sha256=completed['pc03_host_sha256'],
        reviewed_request_sha256=reviewed_pin, compiled_result=compiled)
    result_path = work_root / ('compiled-prompt-' + digest(record) + '.json')
    result_pin = _write(result_path, _json_bytes(record))
    return dict(completed, prompt_status='VERIFIED', prompt_block_reasons=[], compiler_called=True,
                compiled_result=compiled, compiled_result_path=str(result_path),
                compiled_result_sha256=digest(compiled), compiled_result_record_sha256=result_pin)
