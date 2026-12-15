"""Verify separate MAIN synthetic receipts against their original render request."""
from copy import deepcopy
from typing import NotRequired, TypedDict, cast

from ecommerce_visual.execution.scheduler.candidate.model import EngineError, Request
from ecommerce_visual.production.candidates.mcs_identity import FrozenTask, verify_return_identity

from . import task_run_port as port


class _NativeIdentity(TypedDict):
    product_id: str
    task_id: str
    run_id: str
    module: str
    slot: str
    sku_id: str | None


class SchedulerReceipt(TypedDict):
    identity: _NativeIdentity
    frozen_sha256: str
    request_id: str
    idempotency_key: str
    synthetic: bool


class BusinessReceipt(TypedDict):
    product_id: str
    task_id: str
    run_id: str
    production_line: str
    image_slot_id: str
    identity: _NativeIdentity
    frozen_sha256: str
    output_ref: str
    output_sha256: NotRequired[str]
    output_dimensions: NotRequired[list[int]]
    status: NotRequired[str]
    engine: NotRequired[str]


_CORE_TO_NATIVE = {
    'product_id': 'product_id',
    'task_id': 'task_id',
    'run_id': 'run_id',
    'production_line': 'module',
    'image_slot_id': 'slot',
}


def _required_strings(row: dict, fields) -> bool:
    return all(type(row.get(field)) is str and row[field].strip() for field in fields)


def _validate_scheduler_receipt(receipt, request: Request, frozen: FrozenTask) -> None:
    verify_return_identity(frozen, receipt)
    if (request.stage != 'render' or not _required_strings(receipt, ('request_id', 'idempotency_key'))
            or receipt.get('synthetic') is not True or receipt['request_id'] != request.request_id
            or receipt['idempotency_key'] != request.idempotency_key
            or receipt['identity'] != request.identity
            or receipt['frozen_sha256'] != request.frozen_sha256):
        raise EngineError('RECEIPT_MISMATCH', 'Synthetic render request correlation differs')


def _validate_business_receipt(receipt, task: dict, packet: dict, frozen: FrozenTask) -> None:
    port.require(type(receipt) is dict, 'OUTPUT_SCOPE')
    port.require(_required_strings(receipt, (*_CORE_TO_NATIVE, 'output_ref')), 'OUTPUT_SCOPE')
    verify_return_identity(frozen, receipt)
    nested = receipt['identity']
    port.require(all(receipt[top] == nested[native] for top, native in _CORE_TO_NATIVE.items()),
                 'OUTPUT_SCOPE')
    port.verify(task, packet, frozen, receipt)


def adapt_receipt(
    scheduler_receipt: SchedulerReceipt,
    business_receipt: BusinessReceipt | None,
    *,
    request: Request,
    task: dict,
    packet: dict,
    frozen: FrozenTask,
) -> BusinessReceipt:
    """Return a detached copy of a verified same-Run business receipt.

    The caller supplies the original Scheduler request and an independently
    obtained output receipt. Output references are checked against the frozen
    task. File contents and the origin of the receipt are outside this API.
    """
    port.require(isinstance(request, Request), 'CROSS_RUN')
    port.require(port.encoded(request.inputs) == port.encoded(dict(task=task, packet=packet)),
                 'INPUT_CHANGED')
    _validate_scheduler_receipt(scheduler_receipt, request, frozen)
    port.require(business_receipt is not scheduler_receipt, 'OUTPUT_SCOPE')
    _validate_business_receipt(business_receipt, task, packet, frozen)
    return deepcopy(cast(BusinessReceipt, business_receipt))
