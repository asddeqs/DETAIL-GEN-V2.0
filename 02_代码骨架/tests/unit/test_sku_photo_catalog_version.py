from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ecommerce_visual.entrypoints.codex_daily_assets import load_daily_dispatcher
from ecommerce_visual.entrypoints.product_asset_query import ProductAssetQueryError, query_product_assets
from ecommerce_visual.entrypoints.specification_photo_query import (
    PHOTO_R02_SHA256, PHOTO_R03_SHA256, PHOTO_R04_SHA256, photo_catalog_for_order,
)
from ecommerce_visual.entrypoints.specification_work_order import (
    prepare_specification_work_order, prepare_specification_daily_assets,
)


class SkuPhotoCatalogVersionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[3] / '01_项目骨架'
        self.library = self.root / '02_产品素材库'
        self.product = self.root / '13_跨设备与运行环境/公司电脑/device.company.product.local-r05.json'
        self.product_pin = '259990a80cbdef95e9b0c99d3ad890d1d4de833b66ec36c99f5a7064105906ec'
        self.pins = {2: PHOTO_R02_SHA256, 3: PHOTO_R03_SHA256, 4: PHOTO_R04_SHA256}

    def catalog(self, version):
        return dict(photo=dict(path=str(self.library / f'catalog.product-assets.r0{version}.json'), sha256=self.pins[version]))

    def order(self, n):
        return dict(product_id='HX28', sku_id=f'HX28-BLUE-M-{n}PC', production_line='SKU',
                    image_slot_id=f'SKU-0{n}', task_id=f'ROUTE-T{n}', run_id=f'ROUTE-R{n}')

    def query(self, source, order):
        photo = source['photo']
        return query_product_assets(catalog_path=photo['path'], catalog_sha256=photo['sha256'],
            product_id=order['product_id'], sku_id=order['sku_id'], task_context=order, require_material=True)

    def test_both_registered_skus_use_the_existing_r03_registry(self):
        original = self.catalog(2)
        saved = deepcopy(original)
        def run(n):
            order = self.order(n)
            routed = photo_catalog_for_order(original, order)
            self.assertEqual(routed, self.catalog(4))
            row, = self.query(routed, order)['candidates']
            self.assertEqual(row['sku_id'], order['sku_id'])
            self.assertEqual(row['use_status'], 'MATERIAL_SCOPE_MATCH')
            self.assertTrue(row['material_authorized'])
            return row
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(run, [1,2,1,2]))
        self.assertNotEqual(rows[0]['sha256'], rows[1]['sha256'])
        self.assertEqual(rows[0], rows[2])
        self.assertEqual(rows[1], rows[3])
        self.assertEqual(original, saved)
        self.assertEqual(photo_catalog_for_order(self.catalog(3), self.order(2)), self.catalog(4))

    def test_daily_host_records_new_catalog_for_real_hx28_orders(self):
        with TemporaryDirectory() as directory:
            for n in (1,2):
                order = self.order(n)
                work = Path(directory) / str(n)
                work.mkdir()
                prepared = prepare_specification_work_order(config_path=self.product, config_sha256=self.product_pin,
                    work_root=work, **order)
                result = prepare_specification_daily_assets(prepared, catalogs=self.catalog(3),
                    visual_plan=dict(image_set_id=None, requirements=dict(PHOTO={})), visual_rule_plan=None,
                    task_type='SKU_SINGLE' if n == 1 else 'SKU_PAIR', work_root=work)
                self.assertEqual(result['work_order'], order)
                self.assertNotIn('PHOTO', result['role_blockers'])
                self.assertNotIn('PHOTO', result['pending_use'])
                host = json.loads(Path(result['pc03_host_path']).read_bytes())
                self.assertEqual(host['catalogs']['photo'], self.catalog(4)['photo'])
                _, selection = load_daily_dispatcher(pc03_host_path=result['pc03_host_path'],
                    pc03_host_sha256=result['pc03_host_sha256'])
                self.assertEqual(selection.read()['visual']['roles']['PHOTO']['use_status'], 'MATERIAL_SCOPE_MATCH')
                self.assertFalse(result['generation_authorized'])

    def test_other_lines_custom_catalogs_and_alias_routing(self):
        original = self.catalog(2)
        for line in ('MAIN','CAROUSEL','DETAIL'):
            self.assertIs(photo_catalog_for_order(original, dict(self.order(1), production_line=line, sku_id=None)), original)
        alias = dict(self.order(1), sku_id='SPEC-DIAGNOSTIC')
        self.assertEqual(photo_catalog_for_order(original, alias), self.catalog(4))
        self.assertEqual(photo_catalog_for_order(original, dict(alias, production_line='MAIN')), self.catalog(3))
        custom = dict(photo=dict(path='custom.json', sha256='1'*64))
        self.assertIs(photo_catalog_for_order(custom, self.order(1)), custom)
        current = self.catalog(4)
        self.assertIs(photo_catalog_for_order(current, self.order(1)), current)

    def test_changed_or_missing_successor_and_old_catalog_are_rejected(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / 'catalog.product-assets.r02.json'
            old.write_bytes(Path(self.catalog(2)['photo']['path']).read_bytes())
            source = dict(photo=dict(path=str(old), sha256=PHOTO_R02_SHA256))
            with self.assertRaisesRegex(ProductAssetQueryError, 'PRODUCT_ASSET_CATALOG_CHANGED'):
                photo_catalog_for_order(source, self.order(1))
            new = root / 'catalog.product-assets.r04.json'
            new.write_bytes(b'changed')
            with self.assertRaisesRegex(ProductAssetQueryError, 'PRODUCT_ASSET_CATALOG_CHANGED'):
                photo_catalog_for_order(source, self.order(1))
            new.write_bytes(Path(self.catalog(4)['photo']['path']).read_bytes())
            old.write_bytes(b'changed')
            with self.assertRaisesRegex(ProductAssetQueryError, 'PRODUCT_ASSET_CATALOG_CHANGED'):
                photo_catalog_for_order(source, self.order(1))

    def test_historical_catalogs_and_grants_not_rewritten(self):
        for version in (2,3,4):
            path = Path(self.catalog(version)['photo']['path'])
            self.assertEqual(sha256(path.read_bytes()).hexdigest(), self.pins[version])
        self.assertEqual(sha256((self.library/'registry.product-assets.r03.json').read_bytes()).hexdigest(),
                         'd56c7ddc2f35cc6bfbb1cd12db68f3d6437f4003a4264ed95dcaa2c1c585aa79')
        with self.assertRaisesRegex(ProductAssetQueryError, 'PRODUCT_ASSET_USE_DENIED'):
            self.query(self.catalog(3), self.order(1))


if __name__ == '__main__':
    unittest.main()
