"""SYNTHETIC_ONLY integration checks for the company's pinned Scheduler and CORE."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import sys
import unittest

import bootstrap
from core_integration_r01 import task_run_port as port

# Keep CORE's dependency pins and namespace precedence.
sys.path.append(str(Path(os.environ['H01_MCS_SOURCE']).resolve(strict=True)))
from ecommerce_visual.execution.scheduler.candidate.engine import Scheduler
from ecommerce_visual.execution.scheduler.candidate.model import PreparedTask
from ecommerce_visual.execution.scheduler.candidate.store import CheckpointStore
from ecommerce_visual.execution.scheduler.candidate.synthetic import SyntheticExecutor
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity


class VerifyOnDispatch(SyntheticExecutor):
    def __init__(self, test):
        super().__init__({('R1', 'qa'): 'FAILED', ('R2', 'qa'): 'FAILED'})
        self.test = test
        self.observed = {}

    def execute(self, request):
        execution = TaskIdentity(**request.identity)
        mapping = self.test.verify(execution)
        self.test.assertEqual(mapping['execution'], request.identity)
        self.test.assertEqual(mapping['request']['current']['request_id'], request.request_id)
        self.test.assertEqual(mapping['request']['current']['idempotency_key'], request.idempotency_key)
        self.test.assertEqual(mapping['frozen']['execution_sha256'], request.frozen_sha256)
        self.observed[(execution.run_id, request.stage)] = mapping
        return super().execute(request)


class RunIdentityTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.task = {
            'product_id': 'SYN-P', 'task_id': 'SYN-T', 'run_id': 'R1',
            'production_line': 'MAIN', 'image_slot_id': 'MAIN-01',
            'mode': port.MODE, 'runtime': 'REAL_RUNTIME_NOT_EXECUTED',
            'authorization_ref': 'SYNTHETIC_ONLY-NO-PRODUCTION',
            'expected_output_ref': 'test.png', 'asset_refs': ['SYN-ASSET'],
            'template_ref': 'SYN-TPL', 'prompt_ref': 'SYN-PROMPT',
            'visual_snapshot_ref': 'SYN-VIS', 'product_version': 'test',
        }
        common = port.identity(self.task)
        self.packet = {
            'prompt': dict(common, prompt_ref=self.task['prompt_ref'], sample=1),
            'visual': dict(common, visual_snapshot_ref=self.task['visual_snapshot_ref']),
            'template': dict(common, template_ref=self.task['template_ref']),
            'asset': dict(common, asset_id=self.task['asset_refs'][0]),
        }
        self.original = port.freeze(self.task, self.packet)
        self.root = port.task(self.task)
        self.executor = VerifyOnDispatch(self)
        self.scheduler = Scheduler(CheckpointStore(temporary), self.executor)
        self.scheduler.submit_batch(
            [PreparedTask(self.original, self.root, self.original.sha256)],
            expected_product_id='SYN-P', module='MAIN',
            expected_slots=['MAIN-01'], stages=('render', 'qa', 'delivery'),
        )

    def verify(self, execution, *, task=None, packet=None, frozen=None):
        return port.verify(
            self.task if task is None else task,
            self.packet if packet is None else packet,
            self.original if frozen is None else frozen,
            scheduler=self.scheduler, execution=execution,
        )

    def third_run(self):
        self.assertEqual(self.scheduler.run('R1')['state'], 'FAILED')
        self.scheduler.retry('R1', 'R2')
        self.assertEqual(self.scheduler.run('R2')['state'], 'FAILED')
        self.scheduler.retry('R2', 'R3')
        return replace(self.root, run_id='R3')

    def test_original_path_and_dispatch(self):
        self.assertIsNone(port.verify(self.task, self.packet, self.original))
        self.scheduler.run('R1')
        first = self.executor.observed['R1', 'render']
        self.assertIsNone(first['parent'])
        self.assertEqual(first['execution'], first['original_input'])
        self.assertEqual(first['frozen']['execution_sha256'], self.original.sha256)

    def test_original_run_can_complete_all_stages(self):
        self.executor.behavior.clear()
        result = self.scheduler.run('R1')
        self.assertEqual(result['state'], 'SUCCEEDED')
        self.assertEqual([request.stage for request in self.executor.requests],
                         ['render', 'qa', 'delivery'])
        mapping = self.verify(self.root)
        self.assertEqual(set(mapping['artifact_origin']), {'render', 'qa', 'delivery'})
        self.assertTrue(all(value['run_id'] == 'R1' for value in mapping['artifact_origin'].values()))

    def test_three_generations_use_original_snapshot_with_independent_current_identity(self):
        original_bytes = self.original.payload
        r3 = self.third_run()
        r2_map = self.executor.observed['R2', 'qa']
        prior_sends = len(self.executor.requests)
        r3_map = self.verify(r3)
        self.assertEqual(len(self.executor.requests), prior_sends)
        self.assertEqual(self.scheduler.get('R3')['state'], 'PENDING')
        self.assertEqual(r2_map['execution']['run_id'], 'R2')
        self.assertEqual(r2_map['parent']['run_id'], 'R1')
        self.assertEqual(r3_map['execution']['run_id'], 'R3')
        self.assertEqual(r3_map['parent']['run_id'], 'R2')
        self.assertEqual(r3_map['original_input']['run_id'], 'R1')
        self.assertEqual(r3_map['artifact_origin']['render']['run_id'], 'R1')
        self.assertNotIn('qa', r3_map['artifact_origin'])
        self.assertIsNone(r3_map['request']['current'])
        self.assertEqual(r3_map['request']['completed']['render']['identity']['run_id'], 'R1')
        self.assertEqual(r3_map['frozen']['original_sha256'], port.sha(original_bytes))
        r3_frozen = self.scheduler.get('R3')['frozen']
        self.assertEqual(r3_map['frozen']['execution_sha256'], port.sha(r3_frozen['payload'].encode()))
        self.assertNotEqual(r3_map['frozen']['execution_sha256'], self.original.sha256)
        self.assertEqual(self.original.payload, original_bytes)
        self.assertEqual(self.original.read()['inputs']['task']['run_id'], 'R1')
        self.assertTrue(all(row['run_id'] == 'R1' for row in self.packet.values()))

    def test_three_generations_preserve_distinct_render_and_qa_origins(self):
        self.executor.behavior[('R2', 'qa')] = 'SUCCEEDED'
        self.executor.behavior[('R2', 'delivery')] = 'FAILED'
        original_bytes = self.original.payload
        original_sha = self.original.sha256

        r1 = self.scheduler.run('R1')
        self.assertEqual(r1['state'], 'FAILED')
        self.assertEqual(r1['last_outcome']['state'], 'FAILED')
        self.assertEqual([item['request']['stage'] for item in r1['completed']], ['render'])
        r2_pending = self.scheduler.retry('R1', 'R2')
        self.assertEqual(r2_pending['completed'], r1['completed'])

        r2 = self.scheduler.run('R2')
        self.assertEqual(r2['state'], 'FAILED')
        self.assertEqual(r2['last_outcome']['state'], 'FAILED')
        self.assertEqual(r2['completed'][0], r1['completed'][0])
        self.assertEqual(r2['completed'][1]['origin_run_id'], 'R2')
        dispatched = deepcopy(self.executor.requests)
        self.assertEqual([(req.identity['run_id'], req.stage) for req in dispatched],
                         [('R1', 'render'), ('R1', 'qa'), ('R2', 'qa'), ('R2', 'delivery')])
        self.assertEqual(r1['last_outcome']['receipt']['request_id'], dispatched[1].request_id)
        self.assertEqual(r2['last_outcome']['receipt']['request_id'], dispatched[3].request_id)
        self.assertEqual(len({req.request_id for req in dispatched}), 4)
        self.assertEqual(len({req.idempotency_key for req in dispatched}), 4)

        self.scheduler.retry('R2', 'R3')
        r3 = replace(self.root, run_id='R3')
        before_read = self.scheduler.store.read()
        pending = self.scheduler.get('R3')
        self.assertEqual(pending['completed'], r2['completed'])
        self.assertEqual([item['request']['stage'] for item in pending['completed']], ['render', 'qa'])
        self.assertEqual([item['origin_run_id'] for item in pending['completed']], ['R1', 'R2'])

        mapping = self.verify(r3)
        self.assertEqual(mapping['execution']['run_id'], 'R3')
        self.assertEqual(mapping['parent']['run_id'], 'R2')
        self.assertEqual(mapping['original_input']['run_id'], 'R1')
        self.assertIsNone(mapping['request']['current'])
        for stage, request in (('render', dispatched[0]), ('qa', dispatched[2])):
            with self.subTest(stage=stage):
                self.assertEqual(mapping['artifact_origin'][stage], request.identity)
                self.assertEqual(mapping['request']['completed'][stage], {
                    'identity': request.identity,
                    'stage': request.stage,
                    'request_id': request.request_id,
                    'idempotency_key': request.idempotency_key,
                    'frozen_sha256': request.frozen_sha256,
                })
        self.assertEqual(set(mapping['artifact_origin']), {'render', 'qa'})
        self.assertEqual(set(mapping['request']['completed']), {'render', 'qa'})

        self.assertEqual(self.original.payload, original_bytes)
        self.assertEqual(self.original.sha256, original_sha)
        self.assertEqual(mapping['frozen']['original_sha256'], port.sha(original_bytes))
        self.assertEqual(mapping['frozen']['execution_sha256'], port.sha(pending['frozen']['payload'].encode()))
        self.assertEqual(self.scheduler.get('R1')['frozen'],
                         {'payload': original_bytes.decode('utf-8'), 'sha256': original_sha})

        changed_packet = deepcopy(self.packet)
        changed_packet['prompt']['sample'] = 2
        with self.assertRaisesRegex(port.Blocked, '^INPUT_CHANGED$'):
            self.verify(r3, packet=changed_packet)
        r2_task = dict(self.task, run_id='R2')
        r2_packet = {stage: dict(row, run_id='R2') for stage, row in self.packet.items()}
        with self.assertRaisesRegex(port.Blocked, '^CROSS_RUN$'):
            self.verify(r3, task=r2_task, packet=r2_packet, frozen=port.freeze(r2_task, r2_packet))

        self.assertEqual(pending['state'], 'PENDING')
        self.assertEqual(self.scheduler.get('R3'), pending)
        self.assertEqual(self.scheduler.store.read(), before_read)
        self.assertEqual(self.executor.requests, dispatched)

    def test_input_change_rejected(self):
        r3 = self.third_run()
        with self.assertRaisesRegex(port.Blocked, '^INPUT_CHANGED$'):
            self.verify(r3, task=dict(self.task, product_version='changed'))
        changed = deepcopy(self.packet)
        changed['prompt']['sample'] = True
        with self.assertRaisesRegex(port.Blocked, '^INPUT_CHANGED$'):
            self.verify(r3, packet=changed)

    def test_resealed_input_change_rejected_by_scheduler_root_binding(self):
        r3 = self.third_run()
        task = dict(self.task, product_version='changed')
        resealed = port.freeze(task, self.packet)
        with self.assertRaisesRegex(port.Blocked, '^INPUT_CHANGED$'):
            self.verify(r3, task=task, frozen=resealed)

    def test_corrupt_original_digest_rejected(self):
        with self.assertRaisesRegex(TaskError, '^FREEZE_CHANGED:'):
            self.verify(self.root, frozen=replace(self.original, sha256='0' * 64))

    def test_execution_scope_conflict_rejected(self):
        r3 = self.third_run()
        with self.assertRaisesRegex(port.Blocked, '^CROSS_RUN$'):
            self.verify(replace(r3, product_id='different'))

    def test_execution_snapshot_cannot_replace_original(self):
        r3 = self.third_run()
        wrong_snapshot = port.freeze_candidate(r3, self.original.read()['inputs'])
        with self.assertRaisesRegex(port.Blocked, '^CROSS_RUN$'):
            self.verify(r3, frozen=wrong_snapshot)

    def test_incomplete_context_and_receipt_are_rejected(self):
        with self.assertRaisesRegex(port.Blocked, '^CROSS_RUN$'):
            port.verify(self.task, self.packet, self.original, execution=self.root)
        with self.assertRaisesRegex(port.Blocked, '^CROSS_RUN$'):
            port.verify(self.task, self.packet, self.original, {},
                        scheduler=self.scheduler, execution=self.root)


if __name__ == '__main__':
    unittest.main(verbosity=2)
