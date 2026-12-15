"""MAIN receipt signing boundary, for a caller holding verified parent evidence."""
from dataclasses import asdict, dataclass
from pathlib import Path, PureWindowsPath
import re

from ecommerce_visual.execution.scheduler.candidate.model import Request
from ecommerce_visual.infrastructure.paths.path_resolver import resolve_path
from ecommerce_visual.production.candidates.main_edge61_bridge import (
    check_render_evidence, read_worker_reply, verify_png,
)
from ecommerce_visual.production.candidates.main_edge61_state import RunStateStore
from ecommerce_visual.production.candidates.mcs_identity import FrozenTask, TaskIdentity

from . import task_run_port as port


@dataclass(frozen=True)
class ParentRequestBinding:
    """Original Scheduler request and digests captured by the trusted MAIN parent."""

    request: Request
    admission_sha256: str
    worker_sha256: str


@dataclass(frozen=True)
class OutputBinding:
    """An externally confirmed logical output reference and its resolver inputs."""

    output_ref: str
    logical_root: str
    relative_path: str
    roots: dict[str, str]


def _verify_request(scheduler, execution, task, packet, frozen, request):
    port.require(isinstance(request, Request), 'CROSS_RUN')
    mapping = port.verify(task, packet, frozen, scheduler=scheduler, execution=execution)
    origin = mapping['artifact_origin'].get('render')
    port.require(request.stage == 'render' and request.identity == mapping['execution']
                 and (origin is None or origin == mapping['execution']), 'CROSS_RUN')
    port.require(request.frozen_sha256 == mapping['frozen']['execution_sha256']
                 and port.encoded(request.inputs) == port.encoded(frozen.read()['inputs']), 'INPUT_CHANGED')

    record = scheduler.get(execution.run_id)
    completed = next((item['request'] for item in record['completed']
                      if item['request']['stage'] == 'render'), None)
    recorded = record['active'] if origin is None else completed
    port.require(recorded is not None and port.encoded(recorded) == port.encoded(asdict(request)), 'CROSS_RUN')


def _resolve_target(binding, expected_ref):
    port.require(isinstance(binding, OutputBinding), 'OUTPUT_SCOPE')
    ref = binding.output_ref
    port.require(type(ref) is str and bool(ref.strip()) and ref == expected_ref
                 and not PureWindowsPath(ref).anchor and not Path(ref).is_absolute(), 'OUTPUT_SCOPE')
    resolved = resolve_path(binding.logical_root, binding.relative_path, binding.roots)
    return Path(resolved['resolved_path'])


def _verify_completion(state_store, execution, technical, binding, target):
    port.require(type(state_store) is RunStateStore and type(technical) is dict, 'CROSS_RUN')
    row = state_store.read(execution)
    port.require(row is not None and row['state'] == 'COMPLETED'
                 and technical.get('execution_state') == 'COMPLETED', 'UNKNOWN_EXECUTION')
    parent_receipt = technical.get('execution_receipt')
    stored_receipt = row['receipt']
    port.require(type(parent_receipt) is dict and type(stored_receipt) is dict, 'CROSS_RUN')
    port.require(row['identity'] == stored_receipt.get('identity')
                 == parent_receipt.get('identity') == technical.get('identity')
                 == execution.to_dict(), 'CROSS_RUN')
    port.require(row['request_sha'] == stored_receipt.get('request_sha256')
                 == parent_receipt.get('request_sha256') == binding.admission_sha256
                 and technical.get('request_sha256') == binding.worker_sha256, 'CROSS_RUN')
    port.require(row['attempt'] == stored_receipt.get('attempt') == parent_receipt.get('attempt')
                 and parent_receipt.get('state_store_id') == state_store.store_id
                 and parent_receipt.get('state_anchor_sha256') == state_store.expected_anchor_sha256
                 and stored_receipt.get('manual_reconciliation_required') is False, 'CROSS_RUN')
    targets = (row['target'], stored_receipt.get('target_path'), technical.get('target_path'))
    port.require(all(type(path) is str and Path(path) == target for path in targets), 'OUTPUT_SCOPE')
    persisted = {key: value for key, value in technical.items()
                 if key not in ('execution_state', 'execution_receipt')}
    port.require(stored_receipt.get('result') == persisted and technical.get('ok') is True, 'OUTPUT_SHA')


def issue_business_receipt(
    *, scheduler, execution: TaskIdentity, task: dict, packet: dict, frozen: FrozenTask,
    binding: ParentRequestBinding, state_store: RunStateStore, technical_result: dict,
    worker_stdout: bytes, profile: dict, output: OutputBinding | None,
) -> dict:
    """Build the receipt only after correlating and rereading the completed output.

    The caller supplies a trusted parent binding and an authorized output lookup.
    The worker has already rendered and saved the PNG. This function issues a
    value only. It does not publish the receipt, dispatch work or update state.
    """
    port.require(isinstance(binding, ParentRequestBinding)
                 and isinstance(execution, TaskIdentity) and type(task) is dict
                 and all(type(task.get(key)) is str and task[key].strip() for key in port.KEYS),
                 'CROSS_RUN')
    port.require(all(type(value) is str and re.fullmatch(r'[0-9a-f]{64}', value)
                     for value in (binding.admission_sha256, binding.worker_sha256)), 'CROSS_RUN')
    _verify_request(scheduler, execution, task, packet, frozen, binding.request)
    target = _resolve_target(output, task['expected_output_ref'])
    _verify_completion(state_store, execution, technical_result, binding, target)

    worker = read_worker_reply(worker_stdout, identity=execution, request_sha256=binding.worker_sha256)
    worker_target = worker.get('target_path')
    port.require(type(worker_target) is str and Path(worker_target) == target, 'OUTPUT_SCOPE')
    fields = ('disk_sha256', 'memory_sha256', 'output_sha256', 'byte_count', 'width', 'height',
              'png_decode_verified', 'render_evidence')
    port.require(all(worker.get(key) == technical_result.get(key) for key in fields), 'OUTPUT_SHA')
    check_render_evidence(worker, profile)
    digest = verify_png(target, worker, profile)
    port.require(technical_result.get('verified_png_sha256') == digest, 'OUTPUT_SHA')

    return dict(port.identity(dict(task, run_id=execution.run_id)), identity=execution.to_dict(),
                frozen_sha256=binding.request.frozen_sha256, output_ref=output.output_ref,
                output_sha256=digest)
