from hashlib import sha256
import json
from ecommerce_visual.production.candidates.mcs_identity import (
    TaskIdentity, freeze_candidate, verify_return_identity)

MODE = 'SYNTHETIC_ONLY'
BLOCKERS = ('TASK_RUN_PORT_NOT_FOUND', 'MAIN_R11_6_RUNTIME_NOT_RESTORED',
            'PRODUCTION_AUTHORIZATION_NOT_PROVIDED', 'R031_REVIEW_PENDING',
            'EVC_V3_NEEDS_REVISION','PRODUCT_GATE_UNRESOLVED',
            'TEMPLATE_REGISTRY_NOT_CONNECTED','VISUAL_QA_NOT_SUPPORTED')
KEYS = ('product_id','task_id','run_id','production_line','image_slot_id')


class Blocked(ValueError):
    pass


def require(ok, code):
    if not ok:
        raise Blocked(code)


def encoded(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',',':'),
                      allow_nan=False).encode()


def sha(data):
    return sha256(data).hexdigest()


def digest(obj):
    return sha(encoded(obj))


def identity(row):
    return {key:row[key] for key in KEYS}


def task(row):
    require(row['production_line']=='MAIN' and row['image_slot_id']=='MAIN-01','MAIN_ONLY')
    ident=TaskIdentity(row['product_id'],row['task_id'],row['run_id'],
                       row['production_line'],row['image_slot_id'])
    require(row.get('mode')==MODE and row.get('runtime')=='REAL_RUNTIME_NOT_EXECUTED',
            'NO_RUNTIME')
    require(all(row.get(k) for k in ('expected_output_ref','authorization_ref','asset_refs',
            'template_ref','prompt_ref','visual_snapshot_ref','product_version')), 'INCOMPLETE_TASK')
    require(row['authorization_ref']=='SYNTHETIC_ONLY-NO-PRODUCTION','NO_PRODUCTION')
    return ident


def freeze(t, packet):
    for row in packet.values():
        require(identity(row)==identity(t),'CROSS_RUN')
    require(packet['prompt']['prompt_ref']==t['prompt_ref'] and
            packet['visual']['visual_snapshot_ref']==t['visual_snapshot_ref'] and
            packet['template']['template_ref']==t['template_ref'] and
            [packet['asset']['asset_id']]==t['asset_refs'],'CROSS_REFERENCE')
    return freeze_candidate(task(t),dict(task=t,packet=packet))


def _request_binding(request):
    if request is None:
        return None
    fields = ('identity', 'stage', 'request_id', 'idempotency_key', 'frozen_sha256')
    return {field: request[field] for field in fields}


def _root_and_parent(scheduler, current):
    parent = scheduler.get(current['retry_of']) if current['retry_of'] is not None else None
    root = current if parent is None else parent
    while root['retry_of'] is not None:
        root = scheduler.get(root['retry_of'])
    return root, parent


def _verify_run_identity(scheduler, execution, original, original_identity, inputs):
    """Read lineage from Scheduler.get(), which validates checkpoint ancestry and receipts."""
    require(isinstance(execution, TaskIdentity), 'CROSS_RUN')
    current = scheduler.get(execution.run_id)
    require(current['identity'] == execution.to_dict(), 'CROSS_RUN')

    root, parent = _root_and_parent(scheduler, current)
    require(root['identity'] == original_identity.to_dict(), 'CROSS_RUN')
    expected_original = freeze_candidate(original_identity, inputs)
    require(original == expected_original, 'INPUT_CHANGED')
    require(root['frozen']['sha256'] == original.sha256
            and root['frozen']['payload'].encode('utf-8') == original.payload,
            'INPUT_CHANGED')

    expected_execution = freeze_candidate(execution, inputs)
    require(current['frozen']['sha256'] == expected_execution.sha256
            and current['frozen']['payload'].encode('utf-8') == expected_execution.payload,
            'INPUT_CHANGED')

    origins = {}
    completed_requests = {}
    for completion in current['completed']:
        request = completion['request']
        stage = request['stage']
        origins[stage] = request['identity']
        completed_requests[stage] = _request_binding(request)

    return {
        'execution': current['identity'],
        'parent': None if parent is None else parent['identity'],
        'original_input': root['identity'],
        'artifact_origin': origins,
        'request': {
            'current': _request_binding(current['active']),
            'completed': completed_requests,
        },
        'frozen': {'original_sha256': original.sha256, 'execution_sha256': expected_execution.sha256},
        'output': None,
    }


def verify(t, packet, frozen, receipt=None, *, scheduler=None, execution=None):
    """Verify original inputs and, when supplied, the independent Scheduler identity.

    The Scheduler argument is the trusted local Scheduler, rather than a caller's
    checkpoint dictionary. Receipt handling is available on the original path.
    """
    snapshot = frozen.read()
    inputs = dict(task=t, packet=packet)
    require(encoded(snapshot['inputs']) == encoded(inputs), 'INPUT_CHANGED')
    original_identity = task(t)
    require(snapshot['identity'] == original_identity.to_dict(), 'CROSS_RUN')

    if scheduler is not None or execution is not None:
        require(scheduler is not None and execution is not None and receipt is None, 'CROSS_RUN')
        require(all(identity(row) == identity(t) for row in packet.values()), 'CROSS_RUN')
        return _verify_run_identity(scheduler, execution, frozen, original_identity, inputs)

    if receipt is not None:
        verify_return_identity(frozen, receipt)
        require(identity(receipt) == identity(t) and receipt['output_ref'] == t['expected_output_ref'],
                'OUTPUT_SCOPE')
