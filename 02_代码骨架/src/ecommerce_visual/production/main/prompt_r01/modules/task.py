from ..registry import SCENES, check


def run(x, _):
    check(x['scenario'] in SCENES and x['image_slot_id']=='MAIN-01','MAIN_ONLY')
    check(x['width']>0 and x['height']>0, 'CANVAS')
    parts = x['ratio'].split(':')
    check(len(parts)==2 and all(s.isdecimal() and int(s)>0 for s in parts), 'RATIO')
    check(int(parts[0])*x['height']==int(parts[1])*x['width'], 'CANVAS_RATIO')
    return {'task':dict(x, production_line='MAIN')}
