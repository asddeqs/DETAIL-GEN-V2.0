import copy,json
from pathlib import Path
from compiler import digest,template_digest
ROOT=Path(__file__).resolve().parent.parent
def make(line='MAIN',language='zh',index=1):
    request=json.loads((ROOT/'examples'/f'{line}_{language}.json').read_bytes());ctx=request['task_context'];ctx['task_id']=f'TEST-{line}-{index}';ctx['image_slot_id']=f'{line}-{index}'
    if line=='CAROUSEL':ctx.update(composition=f'composition {index}',selling_point=f'selling point {index}')
    p=request['prompt_profile']
    for item in request['slot_inputs'].values():
        ex=item['exchange']
        if ex is None:continue
        for field in ('task_id','product_id','image_slot_id'):ex[field]=ctx[field]
        for field in ('task_id','product_id','image_slot_id'):
            if field in ex['slot_payload']:ex['slot_payload'][field]=ctx[field]
        for ref in ex['source_refs']+ex['inherited_data']:ref['inheritance_scope']=ctx['image_slot_id']
        item['source_refs']=copy.deepcopy(ex['source_refs']);item['input_sha256']=digest(ex)
    for name,binding in p['context_bindings'].items():
        if name in ctx:
            item=request['slot_inputs'][binding['slot_id']]
            if item['exchange'] is not None:item['exchange']['slot_payload'][binding['field']]=ctx[name];item['input_sha256']=digest(item['exchange'])
    return request
def reseal(request):request['prompt_profile']['template_sha256']=template_digest(request['prompt_profile'])
def change(request,sid,field,value):
    item=request['slot_inputs'][sid];item['exchange']['slot_payload'][field]=value;item['input_sha256']=digest(item['exchange'])
def variable(request,sid,field):return next(k for k,v in request['prompt_profile']['variables'].items() if v=={'slot_id':sid,'field':field})
