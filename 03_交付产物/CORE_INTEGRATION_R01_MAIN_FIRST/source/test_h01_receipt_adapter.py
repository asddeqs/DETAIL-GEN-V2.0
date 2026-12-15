"""SYNTHETIC_ONLY receipt adaptation with independent CORE and Scheduler evidence."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import sys
import unittest

import bootstrap

sys.path.append(str(Path(os.environ['H01_MCS_SOURCE']).resolve(strict=True)))
from core_integration_r01 import task_run_port as port
from core_integration_r01.integration_orchestrator import run_offline
from core_integration_r01.receipt_adapter import adapt_receipt
from ecommerce_visual.execution.scheduler.candidate.engine import Scheduler
from ecommerce_visual.execution.scheduler.candidate.model import EngineError, PreparedTask
from ecommerce_visual.execution.scheduler.candidate.store import CheckpointStore
from ecommerce_visual.execution.scheduler.candidate.synthetic import SyntheticExecutor
from ecommerce_visual.production.candidates.mcs_identity import TaskError
from fixtures import Host


class ReceiptAdapterTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.task = {
            'product_id': 'SYN-P', 'task_id': 'SYN-T', 'run_id': 'R1',
            'production_line': 'MAIN', 'image_slot_id': 'MAIN-01',
            'mode': port.MODE, 'runtime': 'REAL_RUNTIME_NOT_EXECUTED',
            'authorization_ref': 'SYNTHETIC_ONLY-NO-PRODUCTION',
            'expected_output_ref': 'receipt-fixture.png', 'asset_refs': ['SYN-ASSET'],
            'template_ref': 'SYN-TPL', 'prompt_ref': 'SYN-PROMPT',
            'visual_snapshot_ref': 'SYN-VIS', 'product_version': 'test',
        }
        common = port.identity(self.task)
        self.packet = {
            'prompt': dict(common, prompt_ref=self.task['prompt_ref']),
            'visual': dict(common, visual_snapshot_ref=self.task['visual_snapshot_ref']),
            'template': dict(common, template_ref=self.task['template_ref']),
            'asset': dict(common, asset_id=self.task['asset_refs'][0]),
        }
        self.frozen = port.freeze(self.task, self.packet)
        self.request, self.stage = self.scheduler_evidence(self.task, self.frozen)
        original_identity = port.task(self.task)
        self.business = dict(
            **port.identity(self.task),
            identity=original_identity.to_dict(),
            frozen_sha256=self.frozen.sha256, output_ref=self.task['expected_output_ref'],
            output_dimensions=[1, 1], status='SYNTHETIC_OUTPUT', engine='CONTRACT_FIXTURE',
        )

    def scheduler_evidence(self, task, frozen):
        identity = port.task(task)
        executor = SyntheticExecutor()
        scheduler = Scheduler(CheckpointStore(self.directory / identity.task_id), executor)
        scheduler.submit_batch([PreparedTask(frozen, identity, frozen.sha256)],
                               expected_product_id=identity.product_id, module=identity.module,
                               expected_slots=[identity.slot], stages=('render',))
        record = scheduler.run(identity.run_id)
        self.assertEqual(record['state'], 'SUCCEEDED')
        return executor.requests[0], record['completed'][0]['receipt']

    def adapt(self, **overrides):
        arguments = dict(scheduler_receipt=self.stage, business_receipt=self.business,
                         request=self.request, task=self.task, packet=self.packet, frozen=self.frozen)
        return adapt_receipt(**(arguments | overrides))

    def assert_task_error(self, code, **overrides):
        with self.assertRaises(TaskError) as caught:
            self.adapt(**overrides)
        self.assertEqual(caught.exception.code, code)

    def assert_scheduler_error(self, **overrides):
        with self.assertRaises(EngineError) as caught:
            self.adapt(**overrides)
        self.assertEqual(caught.exception.code, 'RECEIPT_MISMATCH')

    def test_valid_independent_receipts_are_verified_and_returned_without_filling_fields(self):
        self.assertNotIn('stage', self.stage)
        result = self.adapt()
        self.assertEqual(result, self.business)
        self.assertEqual(result['identity'], self.stage['identity'])
        self.assertEqual(result['frozen_sha256'], self.request.frozen_sha256)
        self.assertEqual(result['output_ref'], self.task['expected_output_ref'])
        self.assertEqual(self.stage['request_id'], self.request.request_id)
        self.assertEqual(self.stage['idempotency_key'], self.request.idempotency_key)
        self.assertIsNone(port.verify(self.task, self.packet, self.frozen, result))
        self.assertNotIn('output_sha256', result)

    def test_core_synthetic_host_produces_separate_business_receipt(self):
        host_root = self.directory / 'core-host'
        host_root.mkdir()
        host = Host(host_root, self)
        result = run_offline(host, measurement='CONTRACT_FIXTURE')
        self.assertEqual(result['status'], 'SYNTHETIC_PACKAGE_ONLY', result.get('reason'))
        self.assertEqual(result['production']['status'], 'BLOCKED')
        self.assertEqual(host.renders, 1)
        request, stage = self.scheduler_evidence(host.task, host.frozen)
        output = self.adapt(scheduler_receipt=stage, business_receipt=result['receipt'],
                            request=request, task=host.task, packet=result['packet'], frozen=host.frozen)
        self.assertEqual(output, result['receipt'])
        self.assertEqual(output['output_ref'], host.path.name)
        self.assertEqual(output['output_sha256'], port.sha(host.path.read_bytes()))

    def test_original_inputs_and_return_value_are_independent(self):
        original = deepcopy((self.stage, self.business, self.request, self.task, self.packet, self.frozen))
        result = self.adapt()
        self.assertIsNot(result, self.business)
        result['identity']['run_id'] = 'changed-copy'
        result['output_dimensions'].append(9)
        self.assertEqual((self.stage, self.business, self.request, self.task, self.packet, self.frozen),
                         original)

    def test_scheduler_receipt_cannot_stand_in_for_business(self):
        with self.assertRaisesRegex(port.Blocked, '^OUTPUT_SCOPE$'):
            self.adapt(business_receipt=deepcopy(self.stage))

    def test_absent_business_receipt_is_rejected(self):
        with self.assertRaisesRegex(port.Blocked, '^OUTPUT_SCOPE$'):
            self.adapt(business_receipt=None)

    def test_each_missing_business_identity_field_is_rejected(self):
        for field in ('product_id', 'task_id', 'run_id', 'production_line', 'image_slot_id'):
            with self.subTest(field=field):
                receipt = deepcopy(self.business)
                del receipt[field]
                with self.assertRaisesRegex(port.Blocked, '^OUTPUT_SCOPE$'):
                    self.adapt(business_receipt=receipt)

    def test_invalid_or_inconsistent_top_level_identity_is_rejected(self):
        for field, bad in (('product_id', 1), ('task_id', 'different'), ('run_id', 'R3'),
                           ('production_line', 'SKU'), ('image_slot_id', 'MAIN-02')):
            with self.subTest(field=field):
                with self.assertRaisesRegex(port.Blocked, '^OUTPUT_SCOPE$'):
                    self.adapt(business_receipt=dict(self.business, **{field: bad}))

    def test_wrong_or_missing_nested_identity_is_rejected(self):
        for field in ('product_id', 'task_id', 'run_id', 'module', 'slot'):
            with self.subTest(field=field):
                receipt = dict(self.business, identity=dict(self.business['identity'], **{field: 'wrong'}))
                self.assert_task_error('RETURN_IDENTITY_MISMATCH', business_receipt=receipt)
        self.assert_task_error('RETURN_IDENTITY_MISMATCH', business_receipt=dict(self.business, identity=None))
        stage = dict(self.stage, identity=dict(self.stage['identity'], task_id='wrong'))
        self.assert_task_error('RETURN_IDENTITY_MISMATCH', scheduler_receipt=stage)

    def test_request_id_and_idempotency_key_are_required_and_match_request(self):
        for field in ('request_id', 'idempotency_key'):
            for bad in ('wrong', 42, ''):
                with self.subTest(field=field, value=bad):
                    self.assert_scheduler_error(scheduler_receipt=dict(self.stage, **{field: bad}))
            stage = dict(self.stage)
            del stage[field]
            self.assert_scheduler_error(scheduler_receipt=stage)

    def test_synthetic_marker_and_original_render_stage_are_required(self):
        self.assert_scheduler_error(scheduler_receipt=dict(self.stage, synthetic=1))
        stage = dict(self.stage)
        del stage['synthetic']
        self.assert_scheduler_error(scheduler_receipt=stage)
        self.assert_scheduler_error(request=replace(self.request, stage='qa'))

    def test_frozen_digest_is_checked_on_both_receipts_and_request(self):
        for key, receipt in (('scheduler_receipt', self.stage), ('business_receipt', self.business)):
            self.assert_task_error('RETURN_FREEZE_MISMATCH', **{key: dict(receipt, frozen_sha256='0' * 64)})
        self.assert_scheduler_error(request=replace(self.request, frozen_sha256='0' * 64))

    def test_request_identity_and_original_inputs_cannot_drift(self):
        self.assert_scheduler_error(request=replace(self.request, identity=dict(self.request.identity,
                                                                                run_id='R3')))
        changed = deepcopy(self.request.inputs)
        changed['task']['product_version'] = 'different'
        with self.assertRaisesRegex(port.Blocked, '^INPUT_CHANGED$'):
            self.adapt(request=replace(self.request, inputs=changed))

    def test_output_reference_cannot_be_missing_wrong_or_blank(self):
        missing = dict(self.business)
        del missing['output_ref']
        for receipt in (missing, dict(self.business, output_ref='another.png'),
                        dict(self.business, output_ref=' ')):
            with self.assertRaisesRegex(port.Blocked, '^OUTPUT_SCOPE$'):
                self.adapt(business_receipt=receipt)

    def test_frozen_bytes_and_original_business_inputs_are_still_verified(self):
        self.assert_task_error('FREEZE_CHANGED', frozen=replace(self.frozen, payload=self.frozen.payload+b' '))
        with self.assertRaisesRegex(port.Blocked, '^INPUT_CHANGED$'):
            self.adapt(task=dict(self.task, product_version='different'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
