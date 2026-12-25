"""Read an existing visual port snapshot. Reject unsupported bindings instead of losing controls."""
import json

from ..mapping import DELIVERY, FROZEN, STYLE, VISUAL
from ..registry import check, digest, display, encode, validate, agree

ROUTES = DELIVERY/'VISUAL_SPECIFICATION_SYSTEM_R01_1_FINAL_CONVERGENCE_R03_1/source/interface_routes.json'


def run(x, prior):
    v = x['visual']
    validate(v,dict(snapshot='dict',style='dict',parameters='dict'))
    snap = v['snapshot']
    task = prior['M02']['evidence']
    t = prior['M01']['task']
    check(all(snap[k]==t[k] for k in ('product_id','task_id','image_slot_id')), 'VISUAL_SCOPE')
    check(snap['parameter_values']['composition.aspect_ratio'][0]==t['ratio'], 'RATIO_LOCK')
    lighting = {r['asset_id']: r['sha256'] for r in prior['M03']['references'] if r['role']=='light'}
    check(lighting==snap['reference_image_sha256'], 'LIGHT_REFERENCE')
    check(snap['snapshot_sha256']==digest({k:y for k,y in snap.items() if k!='snapshot_sha256'})
          and snap['production_status']=='BLOCKED' and snap['product_snapshot_sha256']==task['snapshot']
          and snap['run_id']==task['run_id'] and snap['production_line']=='MAIN', 'VISUAL_SOURCE')
    style, params = v['style'], v['parameters']
    check(style['confirmation_status']=='CONFIRMED','STYLE_PENDING')
    fields = json.loads((FROZEN/'profiles/MAIN/zh.json').read_bytes())['field_types']
    check(set(style)==set(fields[STYLE]) and set(params)==set(fields[VISUAL]), 'STYLE_FIELDS')
    facts = prior['M02']['facts']
    agree('material', {'M02':encode(facts['materials']), 'M07':params['material_rendering']})
    layout = prior['M04']['display']
    agree('angle', {'M04':layout['angle'], 'M07':params['camera_angle']})
    routes = json.loads(ROUTES.read_bytes())['bindings']
    by_field = {}
    for key, pair in snap['parameter_values'].items():
        path = routes.get(key)
        check(path and 'MAIN' in path['lines'] and path['carrier'] in params, 'UNMAPPED_VISUAL '+key)
        value = pair[0]
        expected = {'camera.camera_angle':layout['angle'],'composition.subject_position':layout['position'],
                    'lighting.key_light_direction':params['light_direction'],
                    'composition.background':params['environment_mood'],'color.primary_color':params['primary_colors'][0]}
        if key in expected:
            check(value==expected[key], 'VISUAL_CONFLICT '+key)
        field = path['carrier']
        if field in ('primary_colors','secondary_colors'):
            check(value==params[field], 'LOCKED_COLORS')
            continue
        check(field!='material_rendering', 'LOCKED_FIELD')
        by_field.setdefault(field,{})[key] = pair
    for field, bindings in by_field.items():
        params[field] = display(dict(base=params[field],bindings=bindings))
    return dict(style=style, parameters=params)
