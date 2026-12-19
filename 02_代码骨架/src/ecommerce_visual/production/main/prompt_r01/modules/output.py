"""M10 produces native exchanges, never renders templates itself."""
from copy import deepcopy
import json

from ..mapping import FROZEN, STYLE, VISUAL, PRODUCT, PERSON, COPY, IMAGE, OWNERS, verify
from ..registry import REGISTRY, check, digest, display as encode, unique, agree


def run(x, prior):
    check(x['format']=='structured_prompt', 'FORMAT')
    verify()
    profile = json.loads((FROZEN/'profiles/MAIN/zh.json').read_bytes())
    registry = json.loads((FROZEN/'resources/native/registry.json').read_bytes())
    t = prior['M01']['task']
    facts = prior['M02']['facts']
    refs = prior['M03']['references']
    display = prior['M04']['display']
    fields = profile['field_types']
    person = prior.get('M05',{}).get('person')
    copy = prior.get('M08',{}).get('copy')
    check(bool(person)==bool(display.get('relation')), 'PERSON_SCOPE')
    check(person or not any(r['role'] in ('model','action') for r in refs), 'PERSON_REFERENCE')
    check(copy or not any(r['role']=='layout' for r in refs), 'LAYOUT_REFERENCE')
    product = {k:facts[k] for k in ('appearance','structure','color','proportion','logo_position','key_structures')}
    product['product_evidence_asset_ids'] = [r['asset_id'] for r in refs if r['role']=='product']
    product['immutable_attributes'] = [k+'='+encode(v) for k,v in sorted(facts.items()) if k not in product]
    visual = deepcopy(prior['M07']['parameters'])
    visual['composition'] = encode(dict(layout=visual['composition'], display=display))
    if 'M06' in prior:
        env = prior['M06']['environment']
        agree('scene', {'M06':env['scene'],'M07':visual['environment_mood']})
        visual['environment_mood'] = encode(env)
    ctx = {k:t[k] for k in ('task_id','product_id','production_line','image_slot_id')}
    ctx.update(task_type='IMAGE_PROMPT',language='zh',image_ratio=t['ratio'],sku_id=t.get('sku_id'))
    snapshot = dict(purpose=t['purpose'],scenario=t['scenario'],size=[t['width'], t['height']],
                    sku=t.get('sku_id'), references=refs, evidence=prior['M02']['evidence']['snapshot'])
    slots = {
        STYLE:prior['M07']['style'], VISUAL:visual, PRODUCT:product,
        PERSON: person or dict.fromkeys(fields[PERSON], '不出现人物'),
        COPY: copy or dict.fromkeys(fields[COPY], '不绘制文字'),
        IMAGE: dict(task_id=t['task_id'],product_id=t['product_id'],image_slot_id=t['image_slot_id'],
                    prompt_profile_id=profile['template_id'],slot_interface_version=registry['slot_interface_version'],
                    input_snapshot_ref=encode(snapshot),source_asset_ids=[r['asset_id'] for r in refs])
    }
    positive = deepcopy(slots)
    exclusions = prior.get('M09',{}).get('negative',[])
    targets = dict(person=(PERSON,'anatomy_limits'),composition=(VISUAL,'composition'),
                   scene=(VISUAL,'environment_mood'), copy=(COPY,'layer_requirements'),
                   task=(IMAGE,'input_snapshot_ref'),product=(PRODUCT,'immutable_attributes'))
    for target,(sid,field) in targets.items():
        items = unique(rule['text'] for rule in exclusions if rule['target']==target)
        if items:
            existing = slots[sid][field]
            slots[sid][field] = (unique(existing+items) if isinstance(existing,list)
                                 else encode(dict(value=existing,prohibited=items)))
    for key,binding in profile['context_bindings'].items():
        ctx[key] = slots[binding['slot_id']][binding['field']]
    inputs = {}
    for spec in sorted(registry['slots'], key=lambda value:value['slot_order']):
        sid = spec['slot_id']
        sources = []
        hashes = {}
        ex = None
        if sid in slots:
            for mid in OWNERS[sid]:
                if mid not in prior and mid != 'M10':
                    continue
                sources.append(dict(source_object_id=mid,source_version=REGISTRY[mid].module_version,
                                    source_asset_id=None,inheritance_scope=t['image_slot_id'],
                                    inheritance_status='CONFIRMED'))
                hashes[mid] = digest(prior[mid] if mid!='M10' else x)
            if not sources:
                sources.append(dict(source_object_id='M10',source_version=REGISTRY['M10'].module_version,
                                    source_asset_id=None,inheritance_scope=t['image_slot_id'],inheritance_status='N_A'))
                hashes['M10'] = digest(slots[sid])
            ex = dict(contract_version=registry['slot_interface_version'],slot_id=sid,slot_version=spec['version'],
                      task_id=t['task_id'],product_id=t['product_id'],image_slot_id=t['image_slot_id'],
                      sku_ids=[t['sku_id']] if t.get('sku_id') else [],source_refs=sources,
                      inherited_data=sources,slot_payload=slots[sid],prompt_profile_ref=profile['template_id'],
                      status='CONFIRMED')
        inputs[sid] = dict(exchange=ex,input_version='1.0',input_sha256=digest(ex) if ex else None,
                           source_refs=sources,variables={},source_sha256=hashes)
    return dict(request=dict(task_context=ctx,slot_inputs=inputs), positive=positive, exclusions=exclusions)
