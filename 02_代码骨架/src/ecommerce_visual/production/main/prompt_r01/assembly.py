"""UI preview API. User input selects a task, not arbitrary slots, modules or claims."""
import json

from .mapping import PINS
from .native import compile_native
from .registry import REGISTRY, check, encode, digest, invoke, load


def _verify_dispatched_style(task, inputs, evidence):
    order = evidence['work_order']
    visual = inputs['M07']['visual']
    ref = evidence['reference']
    check(all(order[key] == task.get(key) for key in
              ('product_id', 'sku_id', 'production_line', 'image_slot_id', 'task_id'))
          and order['run_id'] == visual['snapshot']['run_id'], 'DISPATCHER_ORDER_MISMATCH')
    lights = [row for row in inputs['M03']['references'] if row['role'] == 'light']
    check(lights == [dict(asset_id=ref['asset_id'], role='light', inherit=evidence['uses'], sha256=ref['sha256'])]
          and visual['snapshot']['reference_image_sha256'] == {ref['asset_id']: ref['sha256']}
          and visual['style']['style_source'] == ref['asset_id']
          and visual['style']['style_version'] == ref['version'], 'DISPATCHER_STYLE_MISMATCH')


def assemble(task, source, *, enable=(), disable=()):
    task = json.loads(encode(task))
    first = invoke('M01', task, {})
    supplied = source.read(dict(first['task']))
    check(supplied['mode']=='SYNTHETIC_ONLY', 'NOT_AUTHORIZED')
    check(supplied['task']==first['task'], 'TASK_DRIFT')
    inputs = json.loads(encode(supplied['inputs']))
    check(inputs.keys() <= set(REGISTRY)-{'M01','M10'}, 'MODULE_INJECTION')
    evidence = supplied.get('dispatcher_style')
    if evidence is not None:
        _verify_dispatched_style(first['task'], inputs, evidence)
    active = set(enable)
    if 'M09' in inputs and inputs['M09'].get('rules'):
        check('M09' not in disable, 'LOCKED_RULES')
        active.add('M09')
    for name in ('M05','M06','M08'):
        if name in inputs and name not in disable:
            active.add(name)
    check('M05' not in inputs or 'M05' not in disable, 'LOCKED_PERSON')
    order = load(task['scenario'],active,disable)
    inputs.update(M01=task, M10={'format':'structured_prompt'})
    results = {}
    trace = []
    for mid in order:
        spec = REGISTRY[mid]
        check(mid in inputs, 'MISSING_MODULE '+mid)
        deps = results if mid=='M10' else {key:results[key] for key in spec.dependencies}
        contribution = first if mid=='M01' else invoke(mid, inputs[mid], deps)
        trace.append(dict(module_id=mid, version=spec.module_version, contract_sha256=digest(spec.export()),
                          input_sha256=digest([inputs[mid],deps]), output_sha256=digest(contribution),
                          evidence=spec.evidence_reference))
        results[mid] = contribution
    output = results['M10']
    native = compile_native(output['request'])
    result = dict(mode=supplied['mode'],production_authorized=False, task=first['task'],
                visual_snapshot=inputs['M07']['visual']['snapshot']['snapshot_sha256'],
                module_outputs={k:v for k,v in results.items() if k!='M10'},
                reference_rules=results['M03']['references'],
                prompt_fingerprint=native['compiled_prompt_sha256'],
                modules=trace, assembly_trace_sha256=digest(trace),compiler_sha256=PINS['compiler.py'],
                claims=results.get('M08',{}).get('claims',[]), evidence=results['M02']['evidence'],
                positive=output['positive'],negative=output['exclusions'],native=native,
                final_prompt=native['compiled_prompt'])
    if evidence is not None:
        ref = evidence['reference']
        check(results['M07']['style']['style_source'] == ref['asset_id']
              and results['M07']['style']['style_version'] == ref['version'], 'DISPATCHER_STYLE_MISMATCH')
        result['dispatcher_style'] = evidence
    return result
