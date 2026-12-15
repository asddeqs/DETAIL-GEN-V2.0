from copy import deepcopy
import compiler
import json


def display(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,indent=1)

from .task_run_port import identity, require, digest, sha

# Explicit bridge to existing slots, rejecting unrepresented dimensions.
DEST={
    'lens_language':'camera.lens_type camera.focal_length',
    'camera_angle':'camera.camera_angle',
    'exposure':'camera.iso camera.exposure_compensation',
    'lighting_system':'lighting.light_source_type lighting.light_quality',
    'light_direction':'lighting.key_light_direction lighting.fill_light_direction',
    'light_intensity':'lighting.key_light_intensity lighting.fill_light_intensity',
    'composition':'composition.visual_center composition.aspect_ratio composition.text_safe_area '
                  'composition.shot_scale composition.subject_position composition.product_occupancy',
    'environment_mood':'composition.background color.background_color',
    'color_system':'color.primary_color color.white_balance',
    'contrast':'color.contrast_level'}


def compile_main(t,p,a,c,v,m,brief):
    require(digest(brief)==t['brief_sha256'],'BRIEF_CHANGED')
    req=deepcopy(brief)
    ctx,slots,profile=req['task_context'],req['slot_inputs'],req['prompt_profile']
    require(all(identity(x)==identity(t) for x in (p,a,c,v,m)) and
            all(ctx[k]==t[k] for k in ('product_id','task_id','image_slot_id','production_line'))
            and ctx['sku_id']==t['sku'],'PROMPT_IDENTITY')
    require(v['product_snapshot_sha256']==p['snapshot_sha256'] and
            c['evidence_refs']==[p['snapshot_sha256'],a['asset_sha256'],v['snapshot_sha256']]
            and not c['blocked_items'],'PROMPT_SOURCES')
    refs={key:digest(x) for key,x in zip(('product','asset','constraint','visual','template','task'),(p,a,c,v,m,t))}
    require(len(slots)==8 and profile['template_sha256']==t['prompt_profile_sha256'],'PROMPT_PROFILE')
    def payload(sid):
        return slots['SLOT-'+sid]['exchange']['slot_payload']
    facts=p['verified_facts']
    target=payload('PRODUCT_CONSTRAINT')
    for k in ('appearance','color','proportion','logo_position','key_structures'):
        target[k]=facts[k]
    target.update(structure=display(facts['structure']),product_evidence_asset_ids=[a['asset_id']],
                  immutable_attributes=[k+'='+display(facts[k]) for k in sorted(facts)])
    values=v['parameter_values']
    visual=payload('VISUAL_PARAMETER')
    consumed=set()
    for field,names in DEST.items():
        data={k:values[k] for k in names.split() if k in values}
        if data:
            visual[field]=display(data)
            consumed.update(data)
    require(consumed==set(values),'UNSUPPORTED_VISUAL')
    ratio=values['composition.aspect_ratio'][0]
    w,h=map(int,ratio.split(':'))
    require(w*m['canvas_height']==h*m['canvas_width'] and ctx['image_ratio']==ratio,'TEMPLATE_RATIO')
    for key,binding in profile['context_bindings'].items():
        if binding['slot_id']=='SLOT-VISUAL_PARAMETER':
            ctx[key]=visual[binding['field']]
    visual['primary_colors']=[values['color.primary_color'][0]]
    visual['material_rendering']=display(facts['materials'])
    gen=payload('IMAGE_GENERATION')
    ctx['selling_point']=gen['input_snapshot_ref']='SYNTHETIC_ONLY '+digest(refs)
    gen['source_asset_ids']=[a['asset_id']]
    for sid,item in slots.items():
        ex=item['exchange']
        if ex is None:
            continue
        require(ex['product_id']==t['product_id'] and ex['task_id']==t['task_id']
                and ex['image_slot_id']==t['image_slot_id'],'SLOT_IDENTITY')
        item['input_sha256']=digest(ex)
        pin={'SLOT-PRODUCT_CONSTRAINT':p['source_sha256'],'SLOT-VISUAL_PARAMETER':v['snapshot_sha256'],
             'SLOT-IMAGE_GENERATION':a['asset_sha256']}.get(sid,t['brief_sha256'])
        item['source_sha256']={r['source_object_id']:pin for r in item['source_refs']}
    result=compiler.compile_prompt(ctx,slots,profile)
    prompt=result['compiled_prompt']
    require(result['compile_status']=='PASS' and prompt and sha(prompt.encode())==result['compiled_prompt_sha256'],
            'COMPILE_FAILED '+str(result['validation_errors']))
    return dict(**identity(t),prompt_ref=t['prompt_ref'],prompt_profile_version=profile['template_version'],
        slot_mapping=profile['slot_mapping'],source_refs=refs,visual_parameter_refs=v['snapshot_sha256'],
        compiled_prompt=prompt,compile_status=result['compile_status'],diagnostics=result['warnings'],
        content_fingerprint=dict(kind='EXACT_UTF8_ONLY',evc='NOT_SUPPORTED_MAIN',sha256=sha(prompt.encode())),
        prompt_sha256=sha(prompt.encode()),native=result,production_status='BLOCKED')
