from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import unittest

import test_sku_placement_geometry as geometry_fixture
from ecommerce_visual.entrypoints.codex_work_orders import create_codex_work_order
from ecommerce_visual.entrypoints.sku_work_order import prepare_shared_sku_batch
from ecommerce_visual.production.candidates.mcs_identity import TaskError


class SharedSkuBatchTests(unittest.TestCase):
    def setUp(self):
        self.fixture = geometry_fixture.SkuPlacementGeometryTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.f = self.fixture.f
        self.order_root = self.f.root / 'orders'
        self.order_root.mkdir()
        self.request = dict(product_id='HX28', orders=[dict(production_line='MAIN'),
            dict(production_line='SKU', sku_ids=[order.sku_id for order in self.f.orders])])
        self.order = self.create_order()
        self.sku_child = next(child for child in self.order['child_orders'] if child['order']['production_line'] == 'SKU')
        self.runs = [task['identity']['run_id'] for task in self.sku_child['tasks']]
        self.catalogs = dict(self.f.catalogs, template=self.fixture.fixture.template)
        self.jobs = {}
        for index, run in enumerate(self.runs):
            reference = self.f.prepare(index)
            mask, review = self.fixture.evidence(reference)
            self.jobs[run] = dict(source_run_id=self.runs[0], source_asset_id=self.f.rows[0]['asset_id'],
                target_asset_id=self.f.rows[index]['asset_id'], reference_sha256=self.f.pin,
                canvas_ratio=self.fixture.fixture.canvas, subject_mask=mask, geometry_review=review)

    def create_order(self):
        return create_codex_work_order(self.request, config_path=self.f.product[0], config_sha256=self.f.product[1],
                                       work_root=self.order_root, intent_id='offline-HX28-SKU-batch')

    def execute(self, **changes):
        return prepare_shared_sku_batch(**(dict(work_order=self.order, requests_by_run=self.jobs,
                                              catalogs=self.catalogs, max_workers=2) | changes))

    def test_host_orders_both_successful_and_repeat_safe(self):
        before = {p.name: sha256(p.read_bytes()).hexdigest() for p in self.order_root.iterdir()}
        result = self.execute()
        self.assertEqual(self.create_order(), self.order)
        self.assertEqual(result, self.execute(max_workers=1))
        self.assertEqual([row['identity']['run_id'] for row in result['results']], self.runs)
        self.assertEqual(result['child_order_id'], self.sku_child['child_order_id'])
        self.assertFalse(result['generation_authorized'])
        for n, row in enumerate(result['results'], 1):
            self.assertEqual(row['status'], 'GEOMETRY_READY_FOR_REVIEW', row)
            self.assertEqual(set(row['stages']), {'reference', 'placement', 'geometry'})
            for frozen in row['stages'].values():
                self.assertEqual(frozen.read()['identity'], row['identity'])
            self.assertEqual(len(row['stages']['geometry'].read()['inputs']['placements']), n)
            self.assertFalse(row['generation_authorized'])
        self.assertEqual(before, {p.name: sha256(p.read_bytes()).hexdigest() for p in self.order_root.iterdir()})

    def test_pair_wrong_geometry_leaves_single_ready(self):
        jobs = deepcopy(self.jobs)
        jobs[self.runs[1]]['geometry_review'] = None
        result = self.execute(requests_by_run=jobs)
        single, pair = result['results']
        self.assertEqual(single['status'], 'GEOMETRY_READY_FOR_REVIEW', single)
        self.assertEqual(pair['status'], 'BLOCKED', pair)
        self.assertEqual(set(pair['stages']), {'reference', 'placement'})

    def test_pair_revoked_leaves_single_ready(self):
        self.f.grants[1]['revoked'] = True
        self.f.publish()
        result = self.execute(catalogs=dict(self.f.catalogs, template=self.catalogs['template']))
        single, pair = result['results']
        self.assertEqual(single['status'], 'GEOMETRY_READY_FOR_REVIEW', single)
        self.assertEqual(pair['status'], 'BLOCKED', pair)
        self.assertEqual(pair['error']['code'], 'PRODUCT_ASSET_USE_DENIED')
        self.assertEqual(pair['stages'], {})

    def test_modified_parent_and_foreign_request_fail_closed(self):
        modified = deepcopy(self.order)
        modified['child_orders'][1]['tasks'][0]['identity']['run_id'] = 'FOREIGN'
        with self.assertRaisesRegex(TaskError, 'CODEX_WORK_ORDER_CHANGED'):
            self.execute(work_order=modified)
        with self.assertRaisesRegex(TaskError, 'SKU_RUN_UNASSIGNED'):
            self.execute(requests_by_run=dict(self.jobs, FOREIGN=self.jobs[self.runs[0]]))

    def test_missing_and_cross_run_source_are_isolated(self):
        jobs = deepcopy(self.jobs)
        jobs[self.runs[1]]['source_run_id'] = 'FOREIGN'
        result = self.execute(requests_by_run=jobs)
        self.assertEqual(result['results'][0]['status'], 'GEOMETRY_READY_FOR_REVIEW')
        self.assertEqual(result['results'][1]['error']['code'], 'SKU_RUN_UNASSIGNED')
        jobs.pop(self.runs[1])
        result = self.execute(requests_by_run=jobs)
        self.assertEqual(result['results'][0]['status'], 'GEOMETRY_READY_FOR_REVIEW')
        self.assertEqual(result['results'][1]['status'], 'BLOCKED')


if __name__ == '__main__':
    unittest.main()
