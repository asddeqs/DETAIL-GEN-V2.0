from contextlib import ExitStack
from dataclasses import replace
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import test_h01_order_main_handoff as fixture
from core_integration_r01 import integration_orchestrator as core
from core_integration_r01 import order_main_handoff as handoff
from core_integration_r01 import task_run_port as port
from ecommerce_visual.execution.scheduler.candidate.model import EngineError


class BlockingMatrix(unittest.TestCase):
    def setUp(self):
        self.case = fixture.OrderMainHandoffTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.host = self.case.host

    def run_with_trace(self, *, reply=None, binding=None, fault=None, after_execute=None, replay=False):
        calls = {
            'dispatch': [], 'signer': [], 'adapter': [], 'qa': [], 'delivery': [],
        }
        execute = fixture._MainExecutor.execute

        def observe(executor, request):
            calls['dispatch'].append(request.request_id)
            outcome = execute(executor, request)
            if after_execute:
                after_execute(executor, request)
            return outcome

        with ExitStack() as stack:
            stack.enter_context(patch.object(fixture._MainExecutor, 'execute', observe))
            watches = {
                'signer': (handoff, 'issue_business_receipt'),
                'adapter': (handoff, 'adapt_receipt'),
                'qa': (core.qa_port, 'assess'),
                'delivery': (core.delivery_port, 'deliver_fixture'),
            }
            def track(label, fn):
                def call(*args, **kwargs):
                    calls[label].append('entered')
                    value = fn(*args, **kwargs)
                    calls[label].append('returned')
                    return value
                return call
            for label, (module, name) in watches.items():
                stack.enter_context(patch.object(module, name, track(label, getattr(module, name))))
            self.calls = calls
            if replay:
                return handoff.run_confirmed_main(
                    self.case.confirmed, self.host, scheduler=self.case.scheduler,
                    output=self.case.binding, read_completion=self.case.executor.completions.get,
                )
            return self.case.run_order(reply=reply, binding=binding, fault=fault)

    def no_package(self):
        self.assertEqual(list(self.host.output.rglob('package.zip')), [])

    def no_registration(self):
        with self.assertRaises(EngineError) as missing:
            self.case.scheduler.get(self.host.task['run_id'])
        self.assertEqual(missing.exception.code, 'RUN_NOT_FOUND')

    def pre_dispatch(self, result, stage, reason):
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual((result['failed_stage'], result['reason']), (stage, reason))
        self.assertTrue(all(not entered for entered in self.calls.values()), self.calls)
        self.assertFalse(self.host.path.exists())
        self.assertNotIn('receipt', result)
        self.no_registration()
        self.no_package()

    def before_core(self, result, reason=None, *, code=None, signer_called):
        self.assertEqual(result['failed_stage'], 'MAIN_SCHEDULER_HANDOFF')
        if reason:
            self.assertEqual(result['reason'], reason)
        if code:
            self.assertEqual(result['upstream_code'], code)
        self.assertEqual(len(self.calls['dispatch']), 1)
        self.assertEqual(self.calls['signer'], ['entered'] if signer_called else [])
        for stage in ('adapter', 'qa', 'delivery'):
            self.assertEqual(self.calls[stage], [])
        self.assertNotIn('receipt', result)
        self.no_package()

    def test_01_unconfirmed_order_does_not_register(self):
        with self.assertRaisesRegex(port.Blocked, '^MAIN_ONLY$'):
            self.run_with_trace(reply=self.case.proposal)
        self.assertTrue(all(not entered for entered in self.calls.values()), self.calls)
        self.no_registration()
        self.no_package()

    def test_02_production_task_rejected_in_test_entry(self):
        self.host.task['runtime'] = 'PRODUCTION'
        self.pre_dispatch(self.run_with_trace(), 'TASK', 'NO_RUNTIME')

    def test_03_wrong_product_pin_does_not_register(self):
        confirmed = self.case.confirmed
        reply = replace(confirmed, plan=replace(confirmed.plan, master_sha256='0' * 64))
        self.pre_dispatch(self.run_with_trace(reply=reply), 'ORDER_BINDING', 'PRODUCT_BINDING')

    def test_04_wrong_style_pin_does_not_register(self):
        confirmed = self.case.confirmed
        plan = replace(confirmed.plan, style=replace(confirmed.plan.style, sha256='0' * 64))
        self.pre_dispatch(self.run_with_trace(reply=replace(confirmed, plan=plan)),
                          'ORDER_BINDING', 'REFERENCE_SCOPE')

    def test_05_wrong_template_pin_does_not_register(self):
        confirmed = self.case.confirmed
        template, = confirmed.plan.templates
        bad = replace(template, ref=replace(template.ref, sha256='0' * 64))
        plan = replace(confirmed.plan, templates=(bad,))
        self.pre_dispatch(self.run_with_trace(reply=replace(confirmed, plan=plan)),
                          'ORDER_BINDING', 'TEMPLATE_BINDINGS')

    def test_06_wrong_target_does_not_register(self):
        binding = replace(self.case.binding, relative_path='different.png')
        self.pre_dispatch(self.run_with_trace(binding=binding), 'ORDER_BINDING', 'OUTPUT_SCOPE')

    def test_07_frozen_input_change_does_not_register(self):
        self.host.fault = 'change'
        self.pre_dispatch(self.run_with_trace(), 'FREEZE', 'INPUT_CHANGED')

    def test_08_scheduler_success_without_worker_evidence_does_not_sign(self):
        result = self.run_with_trace(fault='missing_business_evidence')
        self.assertEqual(self.case.scheduler.get(self.host.task['run_id'])['state'], 'SUCCEEDED')
        self.before_core(result, 'ENGINE_RECEIPT', signer_called=False)

    def test_09_unknown_worker_does_not_sign_or_deliver(self):
        result = self.run_with_trace(fault='unknown')
        self.assertEqual(result['status'], 'UNKNOWN_EXECUTION')
        self.assertEqual(self.case.scheduler.get(self.host.task['run_id'])['state'], 'UNKNOWN_EXECUTION')
        self.before_core(result, 'UNKNOWN_EXECUTION', signer_called=False)

    def test_10_modified_png_does_not_sign(self):
        result = self.run_with_trace(fault='tamper')
        self.before_core(result, code='OUTPUT_SHA_MISMATCH', signer_called=True)

    def test_11_missing_png_does_not_sign(self):
        result = self.run_with_trace(after_execute=lambda *_: self.host.path.unlink())
        self.before_core(result, code='OUTPUT_MISSING', signer_called=True)

    def test_12_cross_run_worker_evidence_does_not_sign(self):
        def change(executor, request):
            completion = executor.completions[request.request_id]
            worker = json.loads(completion.worker_stdout)
            worker['identity']['run_id'] = 'OTHER-RUN'
            executor.completions[request.request_id] = replace(completion, worker_stdout=port.encoded(worker))
        result = self.run_with_trace(after_execute=change)
        self.before_core(result, code='RETURN_IDENTITY_MISMATCH', signer_called=True)

    def test_13_mandatory_qa_failure_prevents_delivery(self):
        self.host.technical_only = False
        result = self.run_with_trace()
        self.assertEqual((result['failed_stage'], result['reason']), ('QA', 'QA_NOT_PASS'))
        self.assertEqual(result['qa']['qa_status'], 'BLOCKED')
        self.assertEqual(self.calls['qa'], ['entered', 'returned'])
        self.assertEqual(self.calls['delivery'], [])
        self.no_package()

    def test_14_png_changed_after_qa_prevents_delivery(self):
        self.host.fault = 'changed_after_qa'
        result = self.run_with_trace()
        self.assertEqual((result['failed_stage'], result['reason']), ('QA', 'QA_STALE_OR_FAILED'))
        self.assertEqual(result['qa']['qa_status'], 'PASS')
        self.assertEqual(self.calls['delivery'], [])
        self.no_package()

    def test_15_missing_delivery_approval_prevents_package(self):
        self.host.fault = 'no_grant'
        result = self.run_with_trace()
        self.assertEqual(result['failed_stage'], 'DELIVERY_FIXTURE')
        self.assertEqual(self.calls['delivery'], ['entered'])
        self.assertNotIn('delivery', result)
        self.no_package()

    def test_16_duplicate_submission_never_dispatches_or_overwrites_existing_package(self):
        first = self.run_with_trace()
        self.assertEqual(first['status'], 'SYNTHETIC_PACKAGE_ONLY', first.get('reason'))
        package, = self.host.output.rglob('package.zip')
        original = {path: port.sha(path.read_bytes()) for path in (self.host.path, package)}
        repeated = self.run_with_trace(replay=True)
        self.assertEqual((repeated['failed_stage'], repeated['upstream_code']),
                         ('MAIN_SCHEDULER_HANDOFF', 'RUN_DUPLICATE'))
        self.assertTrue(all(not entered for entered in self.calls.values()), self.calls)
        self.assertEqual({path: port.sha(path.read_bytes()) for path in original}, original)


if __name__ == '__main__':
    unittest.main(verbosity=2)
