"""SYNTHETIC_ONLY signing tests against pinned MAIN and Scheduler code."""
from copy import deepcopy
from dataclasses import asdict, replace
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from PIL import Image
import bootstrap

for dependency in ('H01_MCS_SOURCE', 'H01_MAIN_SOURCE'):
    sys.path.append(str(Path(os.environ[dependency]).resolve(strict=True)))

from core_integration_r01 import task_run_port as port
from core_integration_r01.business_receipt_signer import (
    OutputBinding, ParentRequestBinding, issue_business_receipt,
)
from ecommerce_visual.execution.scheduler.candidate.engine import Scheduler
from ecommerce_visual.execution.scheduler.candidate.model import PreparedTask
from ecommerce_visual.execution.scheduler.candidate.store import CheckpointStore
from ecommerce_visual.execution.scheduler.candidate.synthetic import SyntheticExecutor
from ecommerce_visual.production.candidates.main_edge61_bridge import _with_run_gate, verify_png
from ecommerce_visual.production.candidates.main_edge61_contract import Edge61Error
from ecommerce_visual.production.candidates.main_edge61_state import RunStateStore
from ecommerce_visual.production.candidates.mcs_identity import TaskError


class BusinessReceiptSignerTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        outputs = self.directory / 'outputs'
        outputs.mkdir()
        self.target = outputs / 'physical-fixture.png'
        self.task = {
            'product_id': 'SYN-P', 'task_id': 'SYN-T', 'run_id': 'R1',
            'production_line': 'MAIN', 'image_slot_id': 'MAIN-01',
            'mode': port.MODE, 'runtime': 'REAL_RUNTIME_NOT_EXECUTED',
            'authorization_ref': 'SYNTHETIC_ONLY-NO-PRODUCTION',
            'expected_output_ref': 'fixture-output-01', 'asset_refs': ['SYN-ASSET'],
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
        self.execution = port.task(self.task)
        self.scheduler, executor = self.make_scheduler('scheduler', ('render',), {})
        self.assertEqual(self.scheduler.run('R1')['state'], 'SUCCEEDED')
        original = executor.requests[0]
        self.binding = ParentRequestBinding(
            original, port.digest({'approved': asdict(original)}),
            port.digest({'worker': asdict(original)}),
        )
        self.output = OutputBinding('fixture-output-01', 'OUTPUT_ROOT',
                                    self.target.name, {'OUTPUT_ROOT': str(outputs)})
        self.profile = dict(width=800, height=800, browser_version='TEST-ONLY',
                            browser_sha256='a' * 64, driver_version='TEST-ONLY')
        self.store = self.make_state('main')
        self.result, self.stdout = self.complete_png(self.store, self.target, self.binding)

    def make_scheduler(self, name, stages, behavior):
        executor = SyntheticExecutor(behavior)
        scheduler = Scheduler(CheckpointStore(self.directory / name), executor)
        scheduler.submit_batch([PreparedTask(self.frozen, self.execution, self.frozen.sha256)],
                               expected_product_id=self.execution.product_id, module=self.execution.module,
                               expected_slots=[self.execution.slot], stages=stages)
        return scheduler, executor

    def make_state(self, name):
        return RunStateStore.create(self.directory / (name + '.sqlite'),
                                    anchor_path=self.directory / (name + '.anchor'),
                                    store_id='SYNTHETIC_ONLY-' + name)

    def complete_png(self, store, target, binding, *, execution=None):
        execution = self.execution if execution is None else execution
        buffer = io.BytesIO()
        with Image.new('RGB', (800, 800), (5, 10, 15)) as image:
            image.save(buffer, format='PNG')
        data = buffer.getvalue()
        digest = port.sha(data)
        frame = {'synthetic': True}
        evidence = dict(profile=self.profile, profile_sha256=port.digest(self.profile),
                        browser_version_observed=self.profile['browser_version'],
                        browser_sha256_observed=self.profile['browser_sha256'],
                        driver_version_observed=self.profile['driver_version'],
                        render_checks_verified=True, visual_approved=False,
                        stable_frames=[frame, frame], post_frame=frame,
                        font_resource_sha256s=['b' * 64], font_license_sha256='c' * 64,
                        protocol_version='TEST-ONLY', png_sha256=digest)
        worker = dict(ok=True, identity=execution.to_dict(), request_sha256=binding.worker_sha256,
                      target_path=str(target), byte_count=len(data), width=800, height=800,
                      disk_sha256=digest, memory_sha256=digest, output_sha256=digest,
                      png_decode_verified=True, render_evidence=evidence)

        def finish_test_output(_ticket):
            with target.open('xb') as handle:
                handle.write(data)
            return dict(worker, verified_png_sha256=verify_png(target, worker, self.profile))

        result = _with_run_gate(store, execution, binding.admission_sha256,
                                target, finish_test_output)
        return result, port.encoded(worker)

    def issue(self, **overrides):
        args = dict(scheduler=self.scheduler, execution=self.execution, task=self.task,
                    packet=self.packet, frozen=self.frozen, binding=self.binding,
                    state_store=self.store, technical_result=self.result,
                    worker_stdout=self.stdout, profile=self.profile, output=self.output)
        return issue_business_receipt(**(args | overrides))

    def test_issues_complete_receipt_from_current_verified_result(self):
        result = self.issue()
        self.assertEqual(set(result), {
            'product_id', 'task_id', 'run_id', 'production_line', 'image_slot_id',
            'identity', 'frozen_sha256', 'output_ref', 'output_sha256',
        })
        self.assertEqual(port.identity(result), port.identity(self.task))
        self.assertEqual(result['identity'], self.execution.to_dict())
        self.assertEqual(result['frozen_sha256'], self.frozen.sha256)
        self.assertEqual(result['output_ref'], self.task['expected_output_ref'])
        self.assertNotEqual(result['output_ref'], self.target.name)
        self.assertEqual(result['output_sha256'], port.sha(self.target.read_bytes()))

    def test_repeat_value_is_stable_and_does_not_change_inputs_or_state(self):
        request, technical, frozen = deepcopy((self.binding.request, self.result, self.frozen))
        before = self.store.read(self.execution)
        first, second = self.issue(), self.issue()
        self.assertEqual(first, second)
        first['identity']['run_id'] = 'changed-copy'
        self.assertEqual(second['identity']['run_id'], 'R1')
        self.assertEqual(self.binding.request, request)
        self.assertEqual(self.result, technical)
        self.assertEqual(self.frozen, frozen)
        self.assertEqual(self.store.read(self.execution), before)

    def test_missing_png_rejected(self):
        self.target.unlink()
        with self.assertRaises(Edge61Error) as error:
            self.issue()
        self.assertEqual(error.exception.code, 'OUTPUT_MISSING')

    def test_corrupted_png_rejected_by_existing_disk_verifier(self):
        self.target.write_bytes(b'not a PNG')
        with self.assertRaises(Edge61Error) as error:
            self.issue()
        self.assertEqual(error.exception.code, 'OUTPUT_SHA_MISMATCH')

    def test_wrong_worker_digest_rejected(self):
        worker = json.loads(self.stdout)
        worker['output_sha256'] = '0' * 64
        with self.assertRaisesRegex(port.Blocked, '^OUTPUT_SHA$'):
            self.issue(worker_stdout=port.encoded(worker))

    def test_parent_digest_not_matching_state_rejected(self):
        with self.assertRaisesRegex(port.Blocked, '^OUTPUT_SHA$'):
            self.issue(technical_result=dict(self.result, verified_png_sha256='0' * 64))

    def test_worker_identity_mismatch_rejected(self):
        worker = json.loads(self.stdout)
        worker['identity']['run_id'] = 'R2'
        with self.assertRaises(Edge61Error) as error:
            self.issue(worker_stdout=port.encoded(worker))
        self.assertEqual(error.exception.code, 'RETURN_IDENTITY_MISMATCH')

    def test_request_payload_mismatch_rejected(self):
        bad = replace(self.binding.request, request_id='different')
        with self.assertRaisesRegex(port.Blocked, '^CROSS_RUN$'):
            self.issue(binding=replace(self.binding, request=bad))

    def test_technical_request_mismatch_rejected_in_both_digest_domains(self):
        for change in (dict(admission_sha256='0' * 64), dict(worker_sha256='0' * 64)):
            with self.subTest(change=change), self.assertRaisesRegex(port.Blocked, '^CROSS_RUN$'):
                self.issue(binding=replace(self.binding, **change))

    def test_freeze_mismatch_rejected(self):
        wrong = replace(self.binding.request, frozen_sha256='0' * 64)
        with self.assertRaisesRegex(port.Blocked, '^INPUT_CHANGED$'):
            self.issue(binding=replace(self.binding, request=wrong))
        with self.assertRaises(TaskError) as error:
            self.issue(frozen=replace(self.frozen, sha256='0' * 64))
        self.assertEqual(error.exception.code, 'FREEZE_CHANGED')

    def test_output_reference_missing_or_wrong_rejected(self):
        for output in (None, replace(self.output, output_ref=self.target.name),
                       replace(self.output, output_ref=str(self.target))):
            with self.subTest(output=output), self.assertRaisesRegex(port.Blocked, '^OUTPUT_SCOPE$'):
                self.issue(output=output)

        missing_ref = dict(self.task)
        del missing_ref['expected_output_ref']
        with self.assertRaisesRegex(port.Blocked, '^INPUT_CHANGED$'):
            self.issue(task=missing_ref)
        incomplete_frozen = port.freeze_candidate(
            self.execution, dict(task=missing_ref, packet=self.packet),
        )
        with self.assertRaisesRegex(port.Blocked, '^INCOMPLETE_TASK$'):
            self.issue(task=missing_ref, frozen=incomplete_frozen)

    def test_output_reference_pointing_to_other_file_rejected(self):
        with self.assertRaisesRegex(port.Blocked, '^OUTPUT_SCOPE$'):
            self.issue(output=replace(self.output, relative_path='other.png'))

    def test_unknown_execution_in_state_store_rejected(self):
        store = self.make_state('unknown')
        ticket = store.reserve(self.execution, self.binding.admission_sha256,
                               self.directory / 'unknown-output.png')
        store.finish(ticket, state='UNKNOWN_EXECUTION', receipt={'manual_reconciliation_required': True})
        with self.assertRaisesRegex(port.Blocked, '^UNKNOWN_EXECUTION$'):
            self.issue(state_store=store)

    def test_missing_required_identity_is_rejected(self):
        for key in ('product_id', 'task_id', 'run_id', 'production_line', 'image_slot_id'):
            absent = dict(self.task)
            del absent[key]
            variants = (
                ('missing', absent), ('empty', dict(self.task, **{key: ''})),
                ('whitespace', dict(self.task, **{key: '  '})),
                ('wrong_type', dict(self.task, **{key: 7})),
                ('null', dict(self.task, **{key: None})),
            )
            for label, task in variants:
                with self.subTest(key=key, shape=label), self.assertRaisesRegex(port.Blocked, '^CROSS_RUN$'):
                    self.issue(task=task)

    def test_retry_can_sign_its_own_render_without_changing_original_inputs(self):
        scheduler, executor = self.make_scheduler('own-retry', ('render',), {('R1', 'render'): 'FAILED'})
        self.assertEqual(scheduler.run('R1')['state'], 'FAILED')
        scheduler.retry('R1', 'R2')
        self.assertEqual(scheduler.run('R2')['state'], 'SUCCEEDED')
        retry = replace(self.execution, run_id='R2')
        request = executor.requests[-1]
        binding = ParentRequestBinding(request, port.digest({'approved': asdict(request)}),
                                       port.digest({'worker': asdict(request)}))
        target = self.target.with_name('physical-retry-fixture.png')
        store = self.make_state('own-retry-main')
        result, stdout = self.complete_png(store, target, binding, execution=retry)
        receipt = self.issue(scheduler=scheduler, execution=retry, binding=binding,
                             state_store=store, technical_result=result, worker_stdout=stdout,
                             output=replace(self.output, relative_path=target.name))
        self.assertEqual(receipt['identity'], retry.to_dict())
        self.assertEqual(receipt['run_id'], 'R2')
        self.assertEqual(receipt['frozen_sha256'], request.frozen_sha256)
        self.assertNotEqual(receipt['frozen_sha256'], self.frozen.sha256)
        self.assertEqual(receipt['output_sha256'], port.sha(target.read_bytes()))
        self.assertEqual(self.frozen.read()['inputs']['task']['run_id'], 'R1')
        self.assertEqual(request.inputs['task']['run_id'], 'R1')

    def test_retry_cannot_claim_completed_render_owned_by_ancestor(self):
        scheduler, _ = self.make_scheduler('retry', ('render', 'qa'), {('R1', 'qa'): 'FAILED'})
        self.assertEqual(scheduler.run('R1')['state'], 'FAILED')
        scheduler.retry('R1', 'R2')
        retry = replace(self.execution, run_id='R2')
        original = self.binding.request
        new_request = replace(original, identity=retry.to_dict(),
                              frozen_sha256=scheduler.get('R2')['frozen']['sha256'])
        with self.assertRaisesRegex(port.Blocked, '^CROSS_RUN$'):
            self.issue(scheduler=scheduler, execution=retry,
                       binding=replace(self.binding, request=new_request))


if __name__ == '__main__':
    unittest.main(verbosity=2)
