from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from ecommerce_visual.entrypoints.product_asset_query import ProductAssetQueryError
from ecommerce_visual.entrypoints.sku_work_order import prepare_shared_sku_reference
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity, TaskError
from ecommerce_visual.production.candidates.sku_run_bindings import SkuRunBindings


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    raw = json.dumps(value, ensure_ascii=False).encode('utf8')
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


class SharedSkuReferenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        skeleton = Path(__file__).resolve().parents[3] / '01_项目骨架'
        self.library = skeleton / '02_产品素材库'
        product = skeleton / '13_跨设备与运行环境/公司电脑/device.company.product.local-r05.json'
        self.product = (product, '259990a80cbdef95e9b0c99d3ad890d1d4de833b66ec36c99f5a7064105906ec')
        self.orders = [TaskIdentity('HX28', f'T-{n}', f'R-{n}', 'SKU', f'SKU-0{n}', f'HX28-BLUE-M-{n}PC')
                       for n in (1, 2)]
        self.bindings = SkuRunBindings(self.orders)
        original = read(self.library / 'registry.product-assets.r03.json')
        self.rows = [deepcopy(next(row for row in original['assets'] if row.get('sku_id') == order.sku_id))
                     for order in self.orders]
        self.pin = self.rows[0]['sha256']
        self.original_photo = self.library / self.rows[0]['relative_path']
        self.photo = self.root / self.rows[0]['relative_path']
        self.photo.parent.mkdir(parents=True)
        self.photo.write_bytes(self.original_photo.read_bytes())
        self.assertEqual(sha256(self.photo.read_bytes()).hexdigest(), self.pin)
        self.registry = original
        self.catalog = read(self.library / 'catalog.product-assets.r02.json')
        self.device = read((self.library / self.catalog['device_config']).resolve())
        self.device['roots'].update(PROJECT_ROOT=str(self.root), RESOURCE_ROOT=str(self.root))
        self.grants = []
        # Disposable approvals explicitly exercise two scopes with one set of image bytes.
        # No actual permissions or registry entries are changed.
        for n, (order, row) in enumerate(zip(self.orders, self.rows), 1):
            row.update(relative_path=self.rows[0]['relative_path'], sha256=self.pin)
            grant = dict(version='product-material-use/1-candidate', scope='REGISTERED_MATERIAL',
                         decision='APPROVED', binding=dict(product_id='HX28', sku_id=order.sku_id,
                         production_line='SKU', image_slot_id=order.slot, use='PRODUCT_REFERENCE'),
                         assets=[dict(resource_id=row['asset_id'], version=row['version'], sha256=self.pin)],
                         output_authorized=False, commercial_release=False)
            self.grants.append(grant)
            row['approval_source'] = f'grant-{n}.json'
        self.publish()

    def publish(self):
        for row, grant in zip(self.rows, self.grants):
            path = self.root / row['approval_source']
            row['source_refs'] = [dict(root='PROJECT_ROOT', relative_path=path.name, sha256=write(path, grant))]
        registry = self.root / 'registry.json'
        registry_pin = write(registry, dict(self.registry, assets=self.rows, registry_id='SYNTHETIC-SHARED-SKU'))
        device = self.root / 'device.json'
        device_pin = write(device, self.device)
        catalog = self.root / 'catalog.json'
        self.catalog_pin = write(catalog, dict(self.catalog, registry_file=registry.name,
            registry_ref=dict(root='PROJECT_ROOT', relative_path=registry.name), device_config=device.name,
            expected_registry_sha256=registry_pin, expected_config_sha256=device_pin))
        self.catalogs = dict(product=self.product, photo=(catalog, self.catalog_pin))

    def prepare(self, index, **changes):
        args = dict(bindings=self.bindings, identity=self.orders[index], source_identity=self.orders[0],
                    catalogs=self.catalogs, source_asset_id=self.rows[0]['asset_id'],
                    target_asset_id=self.rows[index]['asset_id'], reference_sha256=self.pin)
        return prepare_shared_sku_reference(**(args | changes))

    def test_same_bytes_distinct_counts_and_concurrent_runs(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(self.prepare, [0, 1, 0, 1]))
        for index, result in zip([0, 1, 0, 1], results):
            frozen = result['frozen'].read()
            self.assertEqual(frozen['identity'], self.orders[index].to_dict())
            self.assertEqual(frozen['inputs']['pieces_per_sales_unit'], index + 1)
            self.assertEqual(sha256(result['photo_bytes']).hexdigest(), self.pin)
            self.assertEqual(result['subject_geometry_status'], 'REVIEW_REQUIRED')
            self.assertFalse(result['generation_authorized'])
        self.assertNotEqual(results[0]['frozen'].sha256, results[1]['frozen'].sha256)
        self.assertEqual(results[0]['frozen'].sha256, results[2]['frozen'].sha256)

    def test_revocation_blocks_pair_only(self):
        self.grants[1]['revoked'] = True
        self.publish()
        with self.assertRaisesRegex(ProductAssetQueryError, 'PRODUCT_ASSET_USE_DENIED'):
            self.prepare(1)
        self.assertEqual(self.prepare(0)['status'], 'REFERENCE_VERIFIED')

    def test_reference_changed_rejected(self):
        self.photo.write_bytes(b'changed')
        with self.assertRaises(ProductAssetQueryError):
            self.prepare(1)

    def test_other_run_and_wrong_asset_rejected(self):
        other = TaskIdentity('HX28', 'OTHER', 'OTHER', 'SKU', 'SKU-02', self.orders[1].sku_id)
        with self.assertRaisesRegex(TaskError, 'SKU_RUN_UNASSIGNED'):
            self.prepare(1, identity=other)
        with self.assertRaises(ProductAssetQueryError):
            self.prepare(1, target_asset_id=self.rows[0]['asset_id'])
        with self.assertRaisesRegex(TaskError, 'SKU_PHOTO_PIN_MISMATCH'):
            self.prepare(1, reference_sha256='0' * 64)
        with self.assertRaisesRegex(TaskError, 'SKU_PHOTO_PIN_MISMATCH'):
            self.prepare(1, target_asset_id=None)
        foreign = TaskIdentity('HX57', 'T-FOREIGN', 'R-FOREIGN', 'SKU', 'SKU-01', 'HX57-M-1PC')
        with self.assertRaisesRegex(TaskError, 'SKU_FACT_IDENTITY_MISMATCH'):
            self.prepare(1, source_identity=foreign, bindings=SkuRunBindings([*self.orders, foreign]))

    def test_actual_catalog_permissions_are_not_extended(self):
        current = self.library / 'catalog.product-assets.r03.json'
        with self.assertRaisesRegex(ProductAssetQueryError, 'PRODUCT_ASSET_USE_DENIED'):
            self.prepare(1, catalogs=dict(product=self.product, photo=(current,
                '9946f81c0f24588479a79913ba85056845db307da25cdd8596ad2993d0b4acc5')))
        self.assertEqual(sha256(self.original_photo.read_bytes()).hexdigest(), self.pin)


if __name__ == '__main__':
    unittest.main()
