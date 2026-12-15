"""Confirmed order through Scheduler, MAIN parent verification, CORE, QA and delivery."""

from dataclasses import asdict, replace
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from PIL import Image
import bootstrap

for dependency in ('H01_MCS_SOURCE', 'H01_MAIN_SOURCE'):
    sys.path.append(str(Path(os.environ[dependency]).resolve(strict=True)))

from core_integration_r01 import task_run_port as port
from core_integration_r01.business_receipt_signer import OutputBinding, ParentRequestBinding
from core_integration_r01.order_main_handoff import MainCompletion, run_confirmed_main
from ecommerce_visual.execution.scheduler.candidate.engine import Scheduler
from ecommerce_visual.execution.scheduler.candidate.store import CheckpointStore
from ecommerce_visual.execution.scheduler.candidate.synthetic import SyntheticExecutor
from ecommerce_visual.production.candidates.main_edge61_bridge import _with_run_gate, verify_png
from ecommerce_visual.production.candidates.main_edge61_state import RunStateStore
from ecommerce_visual.repositories.asset.registry import JsonAssetRepository
from ecommerce_visual.services.order_intake import (
    LibraryBundle, OrderConversation, OrderLibrary, ProductPreferences, ResourceRef, TemplateChoice,
)
import fixtures
from fixtures import Host, REGISTRY_REF


class _MainExecutor(SyntheticExecutor):
    """A disposable swatch writer exercising the real MAIN parent checks."""

    def __init__(self, host, root, *, fault=None):
        super().__init__()
        self.host = host
        self.fault = fault
        self.completions = {}
        self.store = RunStateStore.create(root / 'main.sqlite', anchor_path=root / 'main.anchor',
                                          store_id='ORDER-MAIN-SYNTHETIC')

    def execute(self, request):
        if self.fault == 'unknown':
            raise TimeoutError('Synthetic result unavailable')
        binding = ParentRequestBinding(request, port.digest({'admission': asdict(request)}),
                                       port.digest({'worker': asdict(request)}))
        profile = self.host.profile
        target = self.host.path
        execution = port.task(self.host.task)
        buffer = io.BytesIO()
        with Image.new('RGB', (profile['width'], profile['height']), (20, 40, 60)) as image:
            image.save(buffer, format='PNG')
        data = buffer.getvalue()
        sha = port.sha(data)
        frame = {'synthetic': True}
        proof = dict(
            profile=profile, profile_sha256=port.digest(profile),
            browser_version_observed=profile['browser_version'],
            browser_sha256_observed=profile['browser_sha256'],
            driver_version_observed=profile['driver_version'], render_checks_verified=True,
            visual_approved=False, stable_frames=[frame, frame], post_frame=frame,
            font_resource_sha256s=['b' * 64], font_license_sha256='c' * 64,
            protocol_version='TEST-ONLY', png_sha256=sha,
        )
        worker = dict(
            ok=True, identity=execution.to_dict(), request_sha256=binding.worker_sha256,
            target_path=str(target), byte_count=len(data), width=profile['width'], height=profile['height'],
            disk_sha256=sha, memory_sha256=sha, output_sha256=sha,
            png_decode_verified=True, render_evidence=proof,
        )

        def finish(_ticket):
            with target.open('xb') as stream:
                stream.write(data)
            return dict(worker, verified_png_sha256=verify_png(target, worker, profile))

        result = _with_run_gate(self.store, execution, binding.admission_sha256, target, finish)
        if self.fault == 'tamper':
            target.write_bytes(b'corrupt after MAIN completed')
        if self.fault != 'missing_business_evidence':
            self.completions[request.request_id] = MainCompletion(
                binding, self.store, result, port.encoded(worker),
            )
        return super().execute(request)


class OrderMainHandoffTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.host = Host(self.root, self)
        host = self.host
        host.profile.update(browser_version='TEST-ONLY', browser_sha256='a' * 64,
                            driver_version='TEST-ONLY')
        host.task['expected_output_ref'] = 'artwork/main/01'
        ref = host.visual['reference_refs'][0]
        style = ResourceRef(ref['id'], 'R1', ref['sha256'])
        descriptor = host.template
        main = TemplateChoice(
            ResourceRef(descriptor['template_id'], descriptor['template_version'], descriptor['template_sha256']),
            'MAIN', host.task['image_slot_id'],
        )

        fixture = fixtures.TemplateTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.add_asset('APPROVED')
        registry_path = Path(fixture.devices['DEVICE_A']['roots']['PROJECT_ROOT']) / 'registry.json'
        registry = json.loads(registry_path.read_bytes())
        row = registry['assets'][0]
        resource_root = Path(fixture.devices['DEVICE_A']['roots']['RESOURCE_ROOT'])
        (resource_root / row['relative_path']).write_bytes(host.style)
        row.update(asset_id=style.resource_id, asset_name='合成暖色', asset_type='STYLE_PROFILE',
                   category='STYLE_ASSET', status='APPROVED_FOR_STYLE_REFERENCE',
                   evidence_level='VISUAL_STYLE_REFERENCE', usage_permission='APPROVED_REFERENCE_USE',
                   usage_scope=['STYLE_REFERENCE'], sha256=style.sha256, sku_id=None)
        registry_path.write_bytes(port.encoded(registry))
        reader = fixture.reader()
        assets = JsonAssetRepository.open(REGISTRY_REF, device_config=reader.device_config, reader=reader)
        library = OrderLibrary(
            products=host.repo, snapshot_id=host.repo.snapshot_id, assets=assets, templates=host.adapter,
            bundles=(LibraryBundle(host.task['product_id'], style, (main,)),),
        )
        chat = OrderConversation(library=library, preferences=ProductPreferences(self.root / 'orders.sqlite'),
                                 workspace='SYNTHETIC_ONLY')
        self.proposal = chat.respond('做P，只做主图')
        self.assertEqual(self.proposal.status, 'NEEDS_CONFIRMATION')
        self.confirmed = chat.respond('用')
        self.assertEqual(self.confirmed.status, 'PLAN_READY')
        self.binding = OutputBinding(host.task['expected_output_ref'], 'OUTPUT_ROOT', host.path.name,
                                     {'OUTPUT_ROOT': str(host.path.parent)})

    def run_order(self, *, reply=None, binding=None, fault=None):
        self.executor = _MainExecutor(self.host, self.root, fault=fault)
        self.scheduler = Scheduler(CheckpointStore(self.root / 'scheduler'), self.executor)
        return run_confirmed_main(
            self.confirmed if reply is None else reply, self.host, scheduler=self.scheduler,
            output=self.binding if binding is None else binding,
            read_completion=self.executor.completions.get,
        )

    def assert_no_output(self, result, *, stage):
        self.assertEqual(result['failed_stage'], stage)
        self.assertEqual(result['production']['status'], 'BLOCKED')
        self.assertNotIn('delivery', result)
        self.assertEqual(list(self.host.output.rglob('package.zip')), [])

    def test_confirmed_choice_to_actual_png_and_zip(self):
        result = self.run_order()
        self.assertEqual(result['status'], 'SYNTHETIC_PACKAGE_ONLY', result.get('reason'))
        self.assertEqual(result['calls'][-5:],
                         ['ORDER_BINDING', 'FREEZE', 'MAIN_SCHEDULER_HANDOFF', 'QA', 'DELIVERY_FIXTURE'])
        self.assertEqual(len(self.executor.requests), 1)
        self.assertEqual(result['remaining_lines'], [])
        order = result['packet']['order']
        receipt = result['receipt']
        scheduler_receipt = self.scheduler.get(self.host.task['run_id'])['completed'][0]['receipt']
        self.assertNotIn('product_id', scheduler_receipt)
        self.assertEqual(scheduler_receipt['identity'], receipt['identity'])
        self.assertEqual(scheduler_receipt['frozen_sha256'], result['frozen_sha256'])
        self.assertEqual(order['style']['sha256'], self.confirmed.plan.style.sha256)
        self.assertEqual(order['output_ref'], receipt['output_ref'])
        self.assertEqual(receipt['output_sha256'], port.sha(self.host.path.read_bytes()))
        self.assertEqual(result['qa']['qa_status'], 'PASS')
        self.assertEqual(result['delivery']['output_sha256'], receipt['output_sha256'])
        package, = self.host.output.rglob('package.zip')
        self.assertEqual(port.sha(package.read_bytes()), result['delivery']['package_sha256'])
        with ZipFile(package) as archive:
            png, = [name for name in archive.namelist() if name.endswith('.png')]
            self.assertEqual(archive.read(png), self.host.path.read_bytes())
        self.assertFalse(result['native_receipt']['publication_authorized'])

    def test_unconfirmed_plan_cannot_dispatch(self):
        with self.assertRaisesRegex(port.Blocked, '^MAIN_ONLY$'):
            self.run_order(reply=self.proposal)
        self.assertEqual(self.executor.requests, [])

    def test_wrong_output_mapping_cannot_dispatch(self):
        result = self.run_order(binding=replace(self.binding, relative_path='some-other-file.png'))
        self.assert_no_output(result, stage='ORDER_BINDING')
        self.assertEqual(result['reason'], 'OUTPUT_SCOPE')
        self.assertEqual(self.executor.requests, [])
        self.assertFalse(self.host.path.exists())

    def test_wrong_template_pin_cannot_dispatch(self):
        plan = self.confirmed.plan
        template, = plan.templates
        altered = replace(template, ref=replace(template.ref, sha256='0' * 64))
        result = self.run_order(reply=replace(self.confirmed, plan=replace(plan, templates=(altered,))))
        self.assert_no_output(result, stage='ORDER_BINDING')
        self.assertEqual(result['reason'], 'TEMPLATE_BINDINGS')
        self.assertEqual(self.executor.requests, [])

    def test_scheduler_success_without_independent_evidence_stops_pipeline(self):
        result = self.run_order(fault='missing_business_evidence')
        self.assertEqual(self.scheduler.get(self.host.task['run_id'])['state'], 'SUCCEEDED')
        self.assert_no_output(result, stage='MAIN_SCHEDULER_HANDOFF')

    def test_unknown_worker_state_stops_pipeline(self):
        result = self.run_order(fault='unknown')
        self.assertEqual(result['status'], 'UNKNOWN_EXECUTION')
        self.assert_no_output(result, stage='MAIN_SCHEDULER_HANDOFF')

    def test_tampered_png_stops_before_qa_and_delivery(self):
        result = self.run_order(fault='tamper')
        self.assert_no_output(result, stage='MAIN_SCHEDULER_HANDOFF')
        self.assertEqual(result['upstream_code'], 'OUTPUT_SHA_MISMATCH')

    def test_post_qa_file_change_still_blocks_delivery(self):
        self.host.fault = 'changed_after_qa'
        result = self.run_order()
        self.assert_no_output(result, stage='QA')
        self.assertEqual(result['qa']['qa_status'], 'PASS')


if __name__ == '__main__':
    unittest.main(verbosity=2)
