"""Synthetic MAIN handoff from a confirmed order to the existing CORE pipeline."""

from dataclasses import asdict, dataclass
from pathlib import Path

from ecommerce_visual.execution.scheduler.candidate.model import PreparedTask
from ecommerce_visual.infrastructure.paths.path_resolver import resolve_path
from ecommerce_visual.services.order_intake import Reply

from . import task_run_port as port
from .business_receipt_signer import OutputBinding, ParentRequestBinding, issue_business_receipt
from .integration_orchestrator import run_offline
from .receipt_adapter import adapt_receipt


@dataclass(frozen=True)
class MainCompletion:
    """Separate MAIN parent evidence, retained outside the Scheduler receipt."""

    binding: ParentRequestBinding
    state_store: object
    result: dict
    worker_stdout: bytes


class ConfirmedMainHandoff:
    def __init__(self, reply, scheduler, output, read_completion):
        port.require(isinstance(reply, Reply) and reply.status == 'PLAN_READY'
                     and reply.plan is not None and 'MAIN' in reply.plan.lines, 'MAIN_ONLY')
        self.plan = reply.plan
        self.scheduler = scheduler
        self.output = output
        self.read_completion = read_completion

    def bind_order(self, task, packet, host):
        plan = self.plan
        template = next(ref for ref in plan.templates if ref.line == 'MAIN')
        product = packet['product']
        resolved_template = packet['template']
        style_hashes = packet['visual']['reference_image_sha256']
        port.require(
            plan.product_id == task['product_id']
            and plan.master_version == product['product_version']
            and plan.master_sha256 == product['source_sha256'],
            'PRODUCT_BINDING',
        )
        port.require(
            template.module_scope == task['image_slot_id']
            and (template.ref.resource_id, template.ref.version, template.ref.sha256)
            == (resolved_template['template_id'], resolved_template['template_version'],
                resolved_template['template_sha256']),
            'TEMPLATE_BINDINGS',
        )
        port.require(style_hashes.get(plan.style.resource_id) == plan.style.sha256, 'REFERENCE_SCOPE')
        output = self.output
        port.require(isinstance(output, OutputBinding)
                     and output.output_ref == task['expected_output_ref'], 'OUTPUT_SCOPE')
        target = resolve_path(output.logical_root, output.relative_path, output.roots)
        port.require(Path(target['resolved_path']) == host.path, 'OUTPUT_SCOPE')
        packet['order'] = dict(
            port.identity(task), master_version=plan.master_version, master_sha256=plan.master_sha256,
            style=asdict(plan.style), template=asdict(template), output_ref=output.output_ref,
        )

    def render(self, task, packet, frozen, host):
        execution = port.task(task)
        self.scheduler.submit_batch(
            [PreparedTask(frozen, execution, frozen.sha256)],
            expected_product_id=execution.product_id, module=execution.module,
            expected_slots=[execution.slot], stages=('render',),
        )
        record = self.scheduler.run(execution.run_id)
        port.require(record['state'] != 'UNKNOWN_EXECUTION', 'UNKNOWN_EXECUTION')
        port.require(record['state'] == 'SUCCEEDED' and len(record['completed']) == 1, 'ENGINE_RECEIPT')
        completed = record['completed'][0]
        parent = self.read_completion(completed['request']['request_id'])
        port.require(isinstance(parent, MainCompletion), 'ENGINE_RECEIPT')
        business = issue_business_receipt(
            scheduler=self.scheduler, execution=execution, task=task, packet=packet, frozen=frozen,
            binding=parent.binding, state_store=parent.state_store, technical_result=parent.result,
            worker_stdout=parent.worker_stdout, profile=host.profile, output=self.output,
        )
        dimensions = [parent.result['width'], parent.result['height']]
        template = packet['template']
        port.require(dimensions == [template['canvas_width'], template['canvas_height']], 'ENGINE_RECEIPT')
        business['output_dimensions'] = dimensions
        verified = adapt_receipt(
            completed['receipt'], business, request=parent.binding.request,
            task=task, packet=packet, frozen=frozen,
        )
        port.verify(task, packet, frozen, verified)
        return verified


def run_confirmed_main(reply, host, *, scheduler, output, read_completion):
    """Execute the MAIN portion of an order using a trusted synthetic MAIN host."""

    handoff = ConfirmedMainHandoff(reply, scheduler, output, read_completion)
    result = run_offline(host, measurement='CONTRACT_FIXTURE', main_handoff=handoff)
    result['remaining_lines'] = [line for line in handoff.plan.lines if line != 'MAIN']
    return result
