from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import unittest

import test_shared_sku_batch as batch_fixture
import test_shared_sku_reference as shared
from ecommerce_visual.entrypoints.product_asset_query import (
    ProductAssetQueryError, prepare_shared_subject_registration, query_product_assets,
)
from ecommerce_visual.entrypoints.sku_work_order import prepare_shared_sku_reference


class ProductLevelSkuSubjectTests(unittest.TestCase):
    def setUp(self):
        self.batch = batch_fixture.SharedSkuBatchTests()
        self.addCleanup(self.batch.doCleanups)
        self.batch.setUp()
        self.f = self.batch.f
        self.record = deepcopy(self.f.rows[0])
        self.record.update(sku_id=None, source_refs=[])
        self.asset_id = self.record['asset_id']
        self.approval = dict(version='product-material-use/1-candidate', scope='REGISTERED_MATERIAL', decision='APPROVED',
            assets=[dict(resource_id=self.asset_id, version=self.record['version'], sha256=self.f.pin)],
            bindings=[dict(binding=deepcopy(grant['binding']), decision='APPROVED') for grant in self.f.grants],
            commercial_release=False, output_authorized=False)
        self.publish()

    def publish(self):
        path = self.f.root / 'shared-subject-grant.json'
        self.approval_ref = dict(root='PROJECT_ROOT', relative_path=path.name, sha256=shared.write(path, self.approval))
        self.candidate = prepare_shared_subject_registration(record=self.record, approval_ref=self.approval_ref,
                                                               roots=self.f.device['roots'])
        registry = self.f.root / 'single-subject-registry.json'
        registry_pin = shared.write(registry, dict(self.f.registry, assets=[self.candidate], registry_id='SYNTHETIC-ONE-SUBJECT'))
        device = self.f.root / 'device.json'
        catalog = self.f.root / 'single-subject-catalog.json'
        catalog_pin = shared.write(catalog, dict(self.f.catalog, registry_file=registry.name,
            registry_ref=dict(root='PROJECT_ROOT', relative_path=registry.name), device_config=device.name,
            expected_registry_sha256=registry_pin, expected_config_sha256=shared.write(device, self.f.device)))
        self.catalogs = dict(self.batch.catalogs, photo=(catalog, catalog_pin))

    def prepare(self, index, **changes):
        args = dict(bindings=self.f.bindings, identity=self.f.orders[index], source_identity=self.f.orders[0],
                    catalogs=self.catalogs, source_asset_id=self.asset_id, target_asset_id=self.asset_id,
                    reference_sha256=self.f.pin, shared_subject=True)
        return prepare_shared_sku_reference(**(args | changes))

    def test_one_record_both_skus_and_repeat_safe(self):
        self.assertEqual(self.record['source_refs'], [])
        repeated = prepare_shared_subject_registration(record=self.candidate, approval_ref=self.approval_ref,
                                                        roots=self.f.device['roots'])
        self.assertEqual(repeated, self.candidate)
        self.assertEqual(len(self.candidate['source_refs']), 1)
        self.assertIsNone(self.candidate['sku_id'])
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(self.prepare, [0,1,0,1]))
        for n, result in zip([1,2,1,2], results):
            inputs = result['frozen'].read()['inputs']
            self.assertEqual(inputs['source_asset'], inputs['target_asset'])
            self.assertEqual(inputs['target_asset']['asset_id'], self.asset_id)
            self.assertEqual(inputs['pieces_per_sales_unit'], n)
            self.assertTrue(inputs['shared_subject'])
            self.assertFalse(result['generation_authorized'])
        self.assertNotEqual(results[0]['frozen'], results[1]['frozen'])
        self.assertEqual(results[0]['frozen'], results[2]['frozen'])

    def test_actual_batch_interface_uses_one_registration(self):
        jobs = {run: dict(job, source_asset_id=self.asset_id, target_asset_id=self.asset_id, shared_subject=True)
                for run, job in self.batch.jobs.items()}
        result = self.batch.execute(requests_by_run=jobs, catalogs=self.catalogs)
        for n, row in enumerate(result['results'], 1):
            self.assertEqual(row['status'], 'GEOMETRY_READY_FOR_REVIEW', row)
            self.assertEqual(len(row['stages']['geometry'].read()['inputs']['placements']), n)
            self.assertEqual(row['stages']['reference'].read()['inputs']['target_asset']['asset_id'], self.asset_id)
        self.assertFalse(result['generation_authorized'])

    def test_revocation_is_independent(self):
        self.approval['bindings'][1]['revoked'] = True
        self.publish()
        with self.assertRaisesRegex(ProductAssetQueryError, 'PRODUCT_ASSET_USE_DENIED'):
            self.prepare(1)
        self.assertEqual(self.prepare(0)['status'], 'REFERENCE_VERIFIED')

    def test_missing_scope_legacy_and_wrong_line_are_rejected(self):
        self.approval['bindings'].pop()
        self.publish()
        with self.assertRaisesRegex(ProductAssetQueryError, 'PRODUCT_ASSET_USE_DENIED'):
            self.prepare(1)
        with self.assertRaises(ProductAssetQueryError):
            self.prepare(0, shared_subject=False)
        order = self.f.orders[0]
        photo, pin = self.catalogs['photo']
        with self.assertRaisesRegex(ProductAssetQueryError, 'PRODUCT_ASSET_CONTEXT_INVALID'):
            query_product_assets(catalog_path=photo, catalog_sha256=pin, product_id='HX28', sku_id=order.sku_id,
                task_context=dict(product_id='HX28', sku_id=order.sku_id, production_line='MAIN', image_slot_id='MAIN-01',
                                  task_id=order.task_id, run_id=order.run_id), asset_id=self.asset_id,
                require_material=True, shared_sku_subject=True)

    def test_duplicate_grant_and_photo_mutation_block(self):
        self.approval['bindings'].append(deepcopy(self.approval['bindings'][0]))
        with self.assertRaisesRegex(ProductAssetQueryError, 'PRODUCT_ASSET_USE_DENIED'):
            self.publish()
        self.approval['bindings'].pop()
        self.publish()
        self.f.photo.write_bytes(b'changed')
        with self.assertRaises(ProductAssetQueryError):
            self.prepare(0)


if __name__ == '__main__':
    unittest.main()
