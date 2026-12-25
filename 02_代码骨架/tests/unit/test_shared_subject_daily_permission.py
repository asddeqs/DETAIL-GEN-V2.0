from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import unittest

import test_product_level_sku_subject as fixture
from ecommerce_visual.entrypoints.codex_daily_assets import load_daily_dispatcher
from ecommerce_visual.entrypoints.specification_work_order import prepare_specification_work_order, prepare_specification_daily_assets
from ecommerce_visual.entrypoints.sku_work_order import render_daily_sku_work_order
from ecommerce_visual.entrypoints.visual_reference_compat import review_visual_references
from ecommerce_visual.repositories.product.sku_source import digest


class SharedSubjectDailyPermissionTests(unittest.TestCase):
    def setUp(self):
        self.subject = fixture.ProductLevelSkuSubjectTests()
        self.addCleanup(self.subject.doCleanups)
        self.subject.setUp()
        self.f = self.subject.f
        self.root = self.f.library.parent
        self.canvas = dict(width=800, height=800, view_box=[0,0,800,800])
        self.style = (self.root / '04_风格与视觉知识库/catalog.style.r02.home.local.json',
                      'c68d25c348b63ea565c9e9e21291dc0ee63236c635bbdb2777de6e8e678df31e')
        self.rules = (self.root / '07_视觉生产知识与规则中心/rule_catalog_R02.json',
                      '4863e1bfa1e75c201552af484368e500394125d02e636597cf5216dc09780620')
        self.requirements = dict(PHOTO=dict(asset_id=self.subject.asset_id, shared_subject=True),
            STYLE=dict(tags=['暖色','窗光'], uses=['lighting','tone']), TEMPLATE=dict(canvas_ratio=self.canvas))

    def order(self, index):
        i = self.f.orders[index]
        return dict(product_id=i.product_id, sku_id=i.sku_id, production_line=i.module,
                    image_slot_id=i.slot, task_id=i.task_id, run_id=i.run_id)

    def catalogs(self):
        return dict(self.subject.catalogs, style=self.style, rules=self.rules)

    def host(self, index, name):
        root = self.f.root / name
        root.mkdir()
        order = self.order(index)
        prepared = prepare_specification_work_order(config_path=self.f.product[0], config_sha256=self.f.product[1],
            work_root=root, **order)
        catalogs = {key:dict(path=str(value[0]), sha256=value[1]) for key,value in self.catalogs().items() if key != 'product'}
        result = prepare_specification_daily_assets(prepared, catalogs=catalogs,
            visual_plan=dict(requirements=self.requirements, image_set_id=None), visual_rule_plan=None,
            task_type='SKU_SINGLE' if index == 0 else 'SKU_PAIR', work_root=root)
        return result, root

    def dispatch(self, index, host, root):
        calls = []
        def forbidden(*args):
            calls.append(args)
            raise AssertionError('Renderer must not run during permission checks')
        result = render_daily_sku_work_order(bindings=self.f.bindings, identity=self.f.orders[index],
            owner_facts=None, templates=None, canvas_ratio=self.canvas, photo_bytes=self.f.original_photo.read_bytes(),
            photo_sha256=self.f.pin, render=forbidden, manifest_dir=root/'manifests',
            pc03_host_path=host['pc03_host_path'], pc03_host_sha256=host['pc03_host_sha256'])
        self.assertEqual(calls, [])
        self.assertEqual(result['status'], 'BLOCKED')
        return result

    def test_real_daily_entry_both_orders_same_asset_and_live_permission(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            hosts = list(pool.map(lambda n: self.host(n, f'host-{n}'), [0,1]))
        for n,(host,root) in enumerate(hosts):
            self.assertNotIn('PHOTO', host['role_blockers'])
            self.assertNotIn('PHOTO', host['pending_use'])
            _, selection = load_daily_dispatcher(pc03_host_path=host['pc03_host_path'], pc03_host_sha256=host['pc03_host_sha256'])
            selected = selection.read()['visual']
            self.assertEqual(selected['requirements_digest'], digest(self.requirements))
            photo = selected['roles']['PHOTO']
            self.assertTrue(photo['shared_subject'])
            self.assertEqual(photo['requested_context'], self.order(n))
            self.assertEqual(photo['evidence'][0]['asset_id'], self.subject.asset_id)
            self.assertEqual(photo['use_status'], 'MATERIAL_SCOPE_MATCH')
            result = self.dispatch(n, host, root)
            self.assertEqual(result['shared_subject_geometry_status'], 'REVIEW_REQUIRED')
            check = result['pc03']['upstream']['prior']['visual']
            self.assertEqual(check['roles']['PHOTO']['use_status'], 'MATERIAL_SCOPE_MATCH')
        self.assertNotEqual(hosts[0][0]['selection_sha256'], hosts[1][0]['selection_sha256'])

    def test_revocation_blocks_stale_host_and_fresh_pair_only(self):
        old, root = self.host(1, 'old-pair')
        self.subject.approval['bindings'][1]['revoked'] = True
        self.subject.publish()
        result = self.dispatch(1, old, root)
        self.assertFalse(result['constraint_handoff_ready'])
        single, single_root = self.host(0, 'fresh-single')
        pair, pair_root = self.host(1, 'fresh-pair')
        self.assertNotIn('PHOTO', single['role_blockers'])
        self.assertEqual(pair['role_blockers']['PHOTO'], 'PRODUCT_ASSET_USE_DENIED')
        self.assertEqual(self.dispatch(0, single, single_root)['shared_subject_geometry_status'], 'REVIEW_REQUIRED')
        self.assertFalse(self.dispatch(1, pair, pair_root)['constraint_handoff_ready'])

    def test_shared_request_cannot_fall_back_to_legacy_sku_assets(self):
        legacy = self.f.library / 'catalog.product-assets.r04.home.local.json'
        catalogs = dict(self.catalogs(), photo=(legacy,'48c65e7b4f4485187f244d8c42dd5c9cfbf570035369718dd8dd4c546189b77c'))
        requirements = dict(PHOTO=dict(asset_id=self.subject.asset_id, shared_subject=True))
        result = review_visual_references(catalogs=catalogs, task_context=self.order(0), requirements=requirements)
        self.assertIn('PHOTO', result['role_blockers'])
        self.assertNotIn('PHOTO', result['roles'])
        self.assertFalse(result['all_requested_references_matched'])
        with self.assertRaisesRegex(ValueError, 'VISUAL_ROLE_FIELDS_INVALID'):
            review_visual_references(catalogs=self.catalogs(), task_context=dict(self.order(0), production_line='MAIN'), requirements=requirements)


if __name__ == '__main__':
    unittest.main()
