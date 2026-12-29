"""Synthetic R04.1 test data; no approved real product or material access."""
import copy,json
from support import make,ROOT,reseal,change
from compiler import adapt_r01_request
from contracts import digest
def full(line='SKU',language='zh'):
    data=json.loads((ROOT/'tests/golden_R01.json').read_bytes());item=next(x for x in data if x['request']['task_context']['production_line']==line and x['language']==language)
    return adapt_r01_request(**item['request'],language=language,screen_id='R04.1-SYNTHETIC-SCREEN')
def renamed(req,index,task_id=None,image_slot_id=None):
    r=copy.deepcopy(req);c=r['task_context'];c['task_id']=task_id if task_id is not None else 'REPAIR-TASK-'+str(index);c['image_slot_id']=image_slot_id if image_slot_id is not None else 'REPAIR-POSITION-'+str(index)
    for item in r['slot_inputs'].values():
        ex=item['exchange']
        if ex is None:continue
        ex.update(task_id=c['task_id'],image_slot_id=c['image_slot_id'])
        for field in ('task_id','image_slot_id'):
            if field in ex['slot_payload']:ex['slot_payload'][field]=c[field]
        for ref in ex['source_refs']+ex['inherited_data']:ref['inheritance_scope']=c['image_slot_id']
        item['source_refs']=copy.deepcopy(ex['source_refs']);item['input_sha256']=digest(ex)
    return r
def plan(req,composition=None,selling_point=None,composition_id=None,selling_point_id=None):
    r=copy.deepcopy(req);ctx=r['task_context'];p=r['prompt_profile']
    for field,value in [('composition',composition),('selling_point',selling_point)]:
        if value is not None:
            ctx[field]=value;b=p['context_bindings'][field];change(r,b['slot_id'],b['field'],value)
    if composition_id is not None:ctx['composition_id']=composition_id
    if selling_point_id is not None:ctx['selling_point_id']=selling_point_id
    return r
def focus(req,text):
    r=copy.deepcopy(req);r['task_context']['visual_focus']=text;p=r['prompt_profile'];sid=p['context_bindings']['composition']['slot_id'];name='repair_visual_focus'
    p['variables'][name]={'source':'task_context','slot_id':sid,'field':'visual_focus'};p['context_types']['visual_focus']={'type':'string'};p['required_variables'].append(name);p['slot_mapping'][sid]+='\nVisual focus: {{'+name+'}}';reseal(r);return r
