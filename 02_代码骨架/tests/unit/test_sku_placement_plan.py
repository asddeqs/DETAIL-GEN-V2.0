from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import unittest

import test_shared_sku_reference as shared
from ecommerce_visual.entrypoints.product_asset_query import ProductAssetQueryError
from ecommerce_visual.entrypoints.sku_work_order import plan_shared_sku_layout
from ecommerce_visual.entrypoints.template_query import TemplateQueryError
from ecommerce_visual.production.candidates.mcs_identity import TaskError, freeze_candidate


class SkuPlacementPlanTests(unittest.TestCase):
    def setUp(self):
        self.fixture = shared.SharedSkuReferenceTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        catalog = self.fixture.library.parent / '05_模板资源库/catalog.templates.r03.home.local.json'
        self.template = (catalog, 'fee1df60f808d0253d3de5e70d265fe04ba84d3e1ced91291dc60ccef648dd54')
        self.canvas = dict(width=800, height=800, view_box=[0, 0, 800, 800])

    def plan(self, index, reference=None, **changes):
        f = self.fixture
        args = dict(bindings=f.bindings, identity=f.orders[index],
                    reference=f.prepare(index) if reference is None else reference,
                    catalogs=dict(f.catalogs, template=self.template), canvas_ratio=self.canvas)
        return plan_shared_sku_layout(**(args | changes))

    def test_exact_quantity_bounds_and_isolation(self):
        with ThreadPoolExecutor(max_workers=4) as workers:
            results = list(workers.map(self.plan, [0, 1, 0, 1]))
        for n, result in zip([1, 2, 1, 2], results):
            frozen = result['frozen'].read()
            inputs = frozen['inputs']
            self.assertEqual(frozen['identity'], self.fixture.orders[n-1].to_dict())
            self.assertEqual(inputs['pieces_per_sales_unit'], n)
            self.assertEqual(len(inputs['placements']), n)
            self.assertEqual(len({p['object_id'] for p in inputs['placements']}), n)
            self.assertEqual(inputs['template_ref']['asset_id'], f'HX57-REVIEW-SKU-0{n}')
            for placement in inputs['placements']:
                self.assertEqual(placement['source_sha256'], self.fixture.pin)
                self.assertTrue(placement['preserve_aspect_ratio'])
                self.assertEqual(placement['fit_mode'], 'FIT_NO_CROP')
                self.assertGreater(placement['bounds']['width'], 0)
                self.assertGreater(placement['bounds']['height'], 0)
            self.assertFalse(result['generation_authorized'])
            self.assertEqual(result['subject_geometry_status'], 'REVIEW_REQUIRED')
        self.assertNotEqual(results[0]['frozen'].sha256, results[1]['frozen'].sha256)
        self.assertEqual(results[0]['frozen'], results[2]['frozen'])
        self.assertEqual(results[1]['frozen'], results[3]['frozen'])

    def test_other_order_reference_rejected(self):
        with self.assertRaisesRegex(TaskError, 'SKU_RUN_BINDING_MISMATCH'):
            self.plan(1, reference=self.fixture.prepare(0))

    def test_revoked_reference_blocks_without_blocking_other_order(self):
        single, pair = self.fixture.prepare(0), self.fixture.prepare(1)
        self.fixture.grants[1]['revoked'] = True
        self.fixture.publish()
        with self.assertRaisesRegex(ProductAssetQueryError, 'PRODUCT_ASSET_USE_DENIED'):
            self.plan(1, reference=pair)
        # Global catalog changed, so the single order refreshes its own reference before planning.
        self.assertEqual(self.plan(0)['status'], 'PLACEMENT_PLAN_PREPARED')

    def test_forged_quantity_and_changed_photo_blocked(self):
        ref = self.fixture.prepare(1)
        snapshot = ref['frozen'].read()
        changed = freeze_candidate(self.fixture.orders[1], dict(snapshot['inputs'], pieces_per_sales_unit=1))
        with self.assertRaisesRegex(TaskError, 'SKU_PHOTO_PIN_MISMATCH'):
            self.plan(1, reference=dict(ref, frozen=changed))
        with self.assertRaisesRegex(TaskError, 'SKU_PHOTO_PIN_MISMATCH'):
            self.plan(1, reference=dict(ref, photo_bytes=b'replaced'))

    def test_wrong_canvas_and_template_pin_block(self):
        reference = self.fixture.prepare(0)
        with self.assertRaisesRegex(TemplateQueryError, 'TEMPLATE_QUERY_NO_MATCH'):
            self.plan(0, reference=reference, canvas_ratio=dict(width=900, height=900, view_box=[0, 0, 900, 900]))
        with self.assertRaisesRegex(TemplateQueryError, 'TEMPLATE_CATALOG_CHANGED'):
            self.plan(0, reference=reference, catalogs=dict(self.fixture.catalogs, template=(self.template[0], '0'*64)))


if __name__ == '__main__':
    unittest.main()
