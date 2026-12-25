from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
import unittest

from PIL import Image, ImageDraw
import test_sku_placement_plan as placement
from ecommerce_visual.entrypoints.sku_work_order import check_shared_sku_geometry, _checked_sku_positions
from ecommerce_visual.production.candidates.mcs_identity import TaskError, freeze_candidate
from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin
from ecommerce_visual.rendering.product_fitter import PinnedImage, _open_image


class SkuPlacementGeometryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = placement.SkuPlacementPlanTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.f = self.fixture.fixture

    def evidence(self, reference, *, size=None, **changes):
        # Synthetic geometry on the real HX28 reference dimensions. This is not a product annotation.
        image = _open_image(PinnedImage(reference['photo_bytes'], self.f.pin))
        mask = Image.new('L', size or image.size)
        w, h = mask.size
        ImageDraw.Draw(mask).rectangle((w//4, h//4, 3*w//4-1, 3*h//4-1), fill=255)
        stream = BytesIO()
        mask.save(stream, format='PNG')
        raw = stream.getvalue()
        pinned = PinnedImage(raw, sha256(raw).hexdigest())
        inputs = reference['frozen'].read()['inputs']
        review = dict(scope='SYNTHETIC_TEST_ONLY', reviewer='offline geometry fixture', subject_count=1,
                      complete_subject=True, binding=dict(product_id='HX28', product_sha256=inputs['content_binding']['product_sha256'],
                      source_sha256=self.f.pin, mask_sha256=pinned.sha256)) | changes
        path = self.f.root / ('geometry-' + reference['frozen'].sha256 + '-' + sha256(repr(changes).encode()).hexdigest() + '.json')
        pin = placement.shared.write(path, review)
        return pinned, EvidencePin(path, pin)

    def prepare(self, index):
        ref = self.f.prepare(index)
        plan = self.fixture.plan(index, reference=ref)
        mask, review = self.evidence(ref)
        return dict(bindings=self.f.bindings, identity=self.f.orders[index], reference=ref, plan=plan,
                    catalogs=dict(self.f.catalogs, template=self.fixture.template), subject_mask=mask, geometry_review=review)

    def test_same_scale_and_no_overlap_concurrent(self):
        args = [self.prepare(0), self.prepare(1)]
        with ThreadPoolExecutor(max_workers=4) as workers:
            verified = list(workers.map(lambda i: check_shared_sku_geometry(**args[i]), [0, 1, 0, 1]))
        for count, result in zip((1, 2, 1, 2), verified):
            data = result['frozen'].read()['inputs']
            self.assertEqual(result['status'], 'PLACEMENT_GEOMETRY_VERIFIED')
            self.assertFalse(result['generation_authorized'])
            self.assertEqual(data['review_scope'], 'SYNTHETIC_TEST_ONLY')
            self.assertEqual(len(data['placements']), count)
            source = data['source_subject_bounds']
            scales = set()
            boxes = []
            for row in data['placements']:
                scale = Fraction(*row['scale'])
                l, t, r, b = (Fraction(*n) for n in row['subject_bounds'])
                self.assertEqual((r-l)/(b-t), Fraction(source[2]-source[0], source[3]-source[1]))
                self.assertEqual(r-l, (source[2]-source[0])*scale)
                self.assertTrue(0 <= l < r <= 800 and 0 <= t < b <= 800)
                scales.add(scale)
                boxes.append((l,t,r,b))
            self.assertEqual(len(scales), 1)
            if count == 2:
                self.assertLessEqual(boxes[0][2], boxes[1][0])
        self.assertEqual(verified[0]['frozen'], verified[2]['frozen'])
        self.assertEqual(verified[1]['frozen'], verified[3]['frozen'])
        self.assertNotEqual(verified[0]['frozen'], verified[1]['frozen'])

    def test_overlap_and_canvas_boundary_rejected_by_geometry_math(self):
        inputs = self.fixture.plan(1)['frozen'].read()['inputs']
        subject = (10, 10, 110, 210)
        overlapping = deepcopy(inputs)
        overlapping['placements'][1]['bounds'] = overlapping['placements'][0]['bounds'].copy()
        with self.assertRaisesRegex(TaskError, 'overlap'):
            _checked_sku_positions(overlapping, subject, self.f.pin)
        outside = deepcopy(inputs)
        outside['placements'][1]['bounds']['x'] = 799
        with self.assertRaisesRegex(TaskError, 'canvas boundary'):
            _checked_sku_positions(outside, subject, self.f.pin)

    def test_missing_wrong_mask_or_incomplete_subject_rejected(self):
        args = self.prepare(0)
        with self.assertRaisesRegex(TaskError, 'mask and geometry review required'):
            check_shared_sku_geometry(**dict(args, geometry_review=None))
        mask, review = self.evidence(args['reference'], size=(32,32))
        with self.assertRaisesRegex(TaskError, 'Mask dimensions differ'):
            check_shared_sku_geometry(**dict(args, subject_mask=mask, geometry_review=review))
        mask, review = self.evidence(args['reference'], complete_subject=False)
        with self.assertRaisesRegex(TaskError, 'Single complete subject'):
            check_shared_sku_geometry(**dict(args, subject_mask=mask, geometry_review=review))
        mask, review = self.evidence(args['reference'], subject_count=2)
        with self.assertRaisesRegex(TaskError, 'Single complete subject'):
            check_shared_sku_geometry(**dict(args, subject_mask=mask, geometry_review=review))

    def test_wrong_run_and_changed_plan_block(self):
        args = self.prepare(1)
        with self.assertRaisesRegex(TaskError, 'another SKU Run'):
            check_shared_sku_geometry(**dict(args, identity=self.f.orders[0]))
        changed = args['plan']['frozen'].read()['inputs']
        changed['placements'][0]['bounds']['width'] = 799
        forged = dict(args['plan'], frozen=freeze_candidate(self.f.orders[1], changed))
        with self.assertRaisesRegex(TaskError, 'Placement or live source evidence changed'):
            check_shared_sku_geometry(**dict(args, plan=forged))

    def test_revocation_after_geometry_plan_blocks(self):
        args = self.prepare(1)
        self.f.grants[1]['revoked'] = True
        self.f.publish()
        from ecommerce_visual.entrypoints.product_asset_query import ProductAssetQueryError
        with self.assertRaisesRegex(ProductAssetQueryError, 'PRODUCT_ASSET_USE_DENIED'):
            check_shared_sku_geometry(**dict(args, catalogs=dict(self.f.catalogs, template=self.fixture.template)))


if __name__ == '__main__':
    unittest.main()
