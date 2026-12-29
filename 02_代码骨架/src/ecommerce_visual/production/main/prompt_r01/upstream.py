"""Only existing review ports. The host supplies its repository, reviews and visual request.
The synthetic contract rehearsal never retries a blocked native gate.
"""
import json
from hashlib import sha256
from pathlib import Path

from .product_snapshot import read_product
from .registry import check, digest, encode, invoke


def verified_master(task, repository, request, evidence):
    product = read_product(task, repository, request, evidence)
    check(product['validation_status']=='VERIFIED_SYNTHETIC' and not product['unresolved_fields'],
          'MASTER_UNRESOLVED')
    return product


def native_constraints(task, repository, binding, product, gate, review, proposal, pins):
    """Requires a live PC01 view. No exported view, pin patch or permissive fallback."""
    from ecommerce_visual.product_facts.core_r09_5 import ProductFactReader, FactField
    from ecommerce_visual.product_constraints.evaluator_r03 import ProductConstraintEvaluator
    from ecommerce_visual.repositories.product.reader import SourceRef
    scope = {key: task[key] for key in ('task_id', 'run_id')}
    master_ref = SourceRef(**product['fact_sources'][0])
    reader = ProductFactReader.open(repository=repository, device_binding=binding)
    view = reader.read(task['product_id'], fields=(FactField('product_id','/id'),),
                       expected_snapshot_id=product['repository_snapshot'], sku_id=task['sku'],
                       master_ref=master_ref, task_scope=scope)
    profile = {'material':'MATERIAL_FEATURE','color':'MAIN_COLOR','structure':'MAIN_STRUCTURE'}.get(
        task['scenario'], 'MAIN')
    decision = gate.evaluate(view, profile, sku_id=task['sku'])
    check(decision['decision']=='FACT_REQUIREMENTS_MET' and not decision['blockers'], 'FACT_GATE')
    result = ProductConstraintEvaluator(pins).evaluate(
        view, product_id=task['product_id'],sku_id=task['sku'],
        master_ref=master_ref,task_scope=scope,
        task_type='MAIN',review_ref=review,proposal=proposal)
    check(result['decision']=='CONSTRAINT_REQUIREMENTS_MET' and result['fact_status']=='VERIFIED'
          and not result['block_reasons'] and result['source_digest']==decision['source_digest'], 'PC02')
    view.verify_current()
    return digest([decision,result])


def _bind_style_visual_request(task, assets, brief, request, style_bytes, tick):
    references = invoke("M03", brief["M03"], {"M02": {"evidence": {"assets": assets}}})["references"]
    lighting = [ref for ref in references if ref["role"] == "light"]
    check(len(lighting) == 1 and isinstance(style_bytes, bytes), "LIGHT_REFERENCE")
    selected = lighting[0]
    check(selected["sha256"] == sha256(style_bytes).hexdigest(), "LIGHT_REFERENCE")

    bound = json.loads(encode(request))
    if "reference_refs" in bound:
        refs = bound["reference_refs"]
        check(isinstance(refs, list) and len(refs) == 1 and isinstance(refs[0], dict)
              and refs[0].get("id") == selected["asset_id"] and refs[0].get("sha256") == selected["sha256"],
              "LIGHT_REFERENCE")
    else:
        # A new preview snapshot derives its reference from the accepted M03 receipt.
        bound["reference_refs"] = [{"id": selected["asset_id"], "sha256": selected["sha256"],
                                    "role": "STYLE_LIGHT", "status": "SYNTHETIC_ACTIVE",
                                    "task_id": task["task_id"], "start": tick, "end": tick + 1}]
    pin = {"reference": selected["asset_id"], "reference_sha256": selected["sha256"]}
    for rule in bound["policy"].values():
        if rule["level"] == "SOFT":
            check(all(key not in rule or rule[key] == value for key, value in pin.items()), "LIGHT_REFERENCE")
            rule.update(pin)
    return bound


def _dispatcher_style(task, context, brief, style_bytes, dispatcher, selection, rehearsal):
    """Project the same verified selection into the existing MAIN light inputs."""
    order = dict(product_id=task['product_id'], sku_id=task.get('sku_id'), production_line='MAIN',
                 image_slot_id=task['image_slot_id'], task_id=task['task_id'], run_id=context['run_id'])
    check(dispatcher.work_order == order, 'DISPATCHER_ORDER_MISMATCH')
    m03 = dispatcher.distribute(selection, consumer='M03', roles=['STYLE'])
    m07 = dispatcher.distribute(selection, consumer='M07', roles=['STYLE'])
    row = m03['roles']['STYLE']
    check(row == m07['roles']['STYLE'] and m03['selection_sha256'] == m07['selection_sha256'], 'DISPATCHER_STYLE_MISMATCH')
    ref = row['reference']
    check(row['evidence']['reference'] == ref and row['evidence']['category'] in ('STYLE', 'STYLE_REFERENCE'), 'DISPATCHER_STYLE_REFERENCE')
    uses = row['evidence']['uses']
    check(bool(uses) and set(uses) <= {'lighting', 'tone'}, 'DISPATCHER_STYLE_USES')
    check(rehearsal or row['use_status'] in ('OFFLINE_SCOPE_MATCH', 'MATERIAL_SCOPE_MATCH'), 'STYLE_PENDING')
    raw = Path(row['evidence']['file_path']).read_bytes()
    check(sha256(raw).hexdigest() == ref['sha256'] and (style_bytes is None or style_bytes == raw), 'LIGHT_REFERENCE')
    prepared = json.loads(encode(brief))
    refs = prepared['M03']['references']
    prepared['M03']['references'] = [item for item in refs if item['role'] != 'light'] + [
        dict(asset_id=ref['asset_id'], role='light', inherit=uses, sha256=ref['sha256'])]
    style = prepared['M07']['visual']['style']
    # A confirmed style declaration belongs to the source reviewed at that time.
    if style['confirmation_status'] == 'CONFIRMED':
        check(style['style_source'] == ref['asset_id'] and style['style_version'] == ref['version'],
              'DISPATCHER_STYLE_REVIEW_MISMATCH')
    style.update(style_source=ref['asset_id'], style_version=ref['version'])
    evidence = dict(work_order=order, binding_sha256=m03['binding_sha256'], selection_sha256=m03['selection_sha256'],
                    reference=ref, uses=uses, use_status=row['use_status'], pending_use=m03['pending_use'])
    return prepared, raw, evidence


def bind_preview(task, context, product, assets, visual_request, style_bytes, tick,
                 brief, *, rehearsal=False, native=None, dispatcher=None, selection=None):
    """Freeze a review-only snapshot at the host, never accept a user-supplied slot."""
    from .visual_product_scope import snapshot
    check(all(task[k]==context[k] for k in ('product_id','task_id','image_slot_id','production_line'))
          and context['production_line']=='MAIN' and task.get('sku_id')==context['sku']
          and context['run_id']==product['run_id'], 'SCOPE')
    check(set(brief)<= {'M03','M04','M05','M06','M07','M08','M09'}, 'BRIEF')
    if rehearsal:
        check(native is None and context['mode']=='SYNTHETIC_ONLY', 'NO_DOWNGRADE')
        gate = 'SIMULATED_CONSTRAINTS_NOT_PC01_PC02'
    else:
        check(native is not None, 'LIVE_INPUT_REQUIRED')
        gate = native_constraints(context, product=product, **native)
    check((dispatcher is None) == (selection is None), 'DISPATCHER_SELECTION_REQUIRED')
    dispatch_evidence = None
    if dispatcher is not None:
        brief, style_bytes, dispatch_evidence = _dispatcher_style(task, context, brief, style_bytes,
                                                                dispatcher, selection, rehearsal)
    visual_request = _bind_style_visual_request(task, assets, brief, visual_request, style_bytes, tick)
    visual, ledger = snapshot(context, product, visual_request, style_bytes, tick)
    ledger.effective()
    inputs = json.loads(encode(brief))
    inputs['M02'] = dict(product=dict(master=product,assets=assets,gate=gate))
    inputs['M07']['visual']['snapshot'] = visual
    packet = dict(mode='SYNTHETIC_ONLY',task=task,inputs=inputs)
    if dispatch_evidence is not None:
        packet['dispatcher_style'] = dispatch_evidence
    return PreviewSource(encode(packet))


class PreviewSource:
    """A data port for a controlled offline caller, not a credential."""
    def __init__(self, payload):
        self._payload = payload

    def read(self, task):
        return json.loads(self._payload)
