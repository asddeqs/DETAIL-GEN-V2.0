from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from threading import Barrier
import unittest

from PIL import Image, ImageDraw

from ecommerce_visual.rendering.product_fitter import (
    FitDispatch,
    FitError,
    FitGeometry,
    FitPolicy,
    FitRequest,
    PinnedImage,
    ProductFitPhoto,
    ProductFitter,
)


def pin(image):
    stream = BytesIO()
    image.save(stream, 'PNG')
    data = stream.getvalue()
    return PinnedImage(data, sha256(data).hexdigest())


def mask(size, box):
    image = Image.new('L', size)
    ImageDraw.Draw(image).rectangle(box, fill=255)
    return pin(image)


def request(product='HX28', category='knee_sleeve', region='knee', line='MAIN', color='blue'):
    slot = {'MAIN': 'MAIN-01', 'CAROUSEL': 'CAR-02', 'DETAIL': 'M02_T01'}[line]
    dispatch = FitDispatch(f'{product}-001', f'{product}-{slot}-TASK', f'{product}-{slot}-RUN', line, slot)
    source = Image.new('RGB', (70, 70), 'magenta')
    ImageDraw.Draw(source).rectangle((12, 10, 31, 49), fill=color)
    photo = pin(source)
    product_geometry = FitGeometry(photo.sha256, 'front', region, ((20, 15), (20, 45), (27, 30)),
                                   mask(source.size, (12, 10, 31, 49)))
    model = pin(Image.new('RGB', (100, 100), 'white'))
    # Half scale and a translation of (20, 20). The margin is provided by the fixture policy.
    model_geometry = FitGeometry(model.sha256, 'front', region, ((30, 27.5), (30, 42.5), (33.5, 35)),
                                 mask((100, 100), (24, 23, 38, 47)))
    return FitRequest(dispatch, product, ProductFitPhoto(product, category, photo, product_geometry),
                      model, model_geometry, FitPolicy(category, region, 0.4, 1.0, 0.6, 0.0))


def fit_in_worker(order):
    return ProductFitter({order.dispatch: order}.__getitem__).fit(order.dispatch)


class ProductFitterTests(unittest.TestCase):
    def setUp(self):
        self.order = request()

    def fit(self, order=None, dispatch=None):
        supplied = self.order if order is None else order
        return ProductFitter(lambda key: supplied).fit(self.order.dispatch if dispatch is None else dispatch)

    def test_uniform_transform_preserves_color_and_leaves_background(self):
        result = self.fit()
        self.assertEqual(result.dispatch, self.order.dispatch)
        self.assertEqual(result.transform.scale, 0.5)
        self.assertEqual(result.transform.apply((27, 30)), (33.5, 35))
        self.assertEqual(result.outside_fraction, 0)
        self.assertEqual(result.png_sha256, sha256(result.png).hexdigest())
        with Image.open(BytesIO(result.png)) as image:
            self.assertEqual(image.getpixel((30, 34)), (0, 0, 255))
            self.assertEqual(image.getpixel((15, 12)), (255, 255, 255))
            self.assertEqual(image.getpixel((30, 45)), (255, 255, 255))
        self.assertEqual(self.fit(), result)

    def test_parallel_lines_share_one_order_and_other_products_stay_isolated(self):
        requests = [
            self.order,
            request(line='CAROUSEL'),
            request(line='DETAIL'),
            request('WR01', 'wrist_support', 'wrist', color='red'),
            request('WB01', 'back_support', 'waist', color='green'),
        ]
        wrong = replace(request('WB02', 'back_support', 'waist'), product=self.order.product)
        requests.append(wrong)
        orders = {item.dispatch: item for item in requests}
        barrier = Barrier(len(requests), timeout=10)

        def read(dispatch):
            barrier.wait()
            return orders[dispatch]

        fitter = ProductFitter(read)
        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            futures = {item.dispatch: pool.submit(fitter.fit, item.dispatch) for item in requests}
        self.assertEqual({item.dispatch.work_order_id for item in requests[:3]}, {'HX28-001'})
        with self.assertRaisesRegex(FitError, 'another product'):
            futures[wrong.dispatch].result()
        for item in requests[:-1]:
            output = futures[item.dispatch].result()
            self.assertEqual(output.dispatch, item.dispatch)
            self.assertEqual(output.product_id, item.product_id)
            self.assertEqual(output.product_sha256, item.product.photo.sha256)
            colors = {'HX28': (0, 0, 255), 'WR01': (255, 0, 0), 'WB01': (0, 128, 0)}
            with Image.open(BytesIO(output.png)) as image:
                self.assertEqual(image.getpixel((30, 34)), colors[item.product_id])

    def test_cannot_reuse_another_line_or_run_under_same_work_order(self):
        for dispatch in (replace(self.order.dispatch, run_id='R2'),
                         replace(self.order.dispatch, line='DETAIL', slot='M02_T01'),
                         replace(self.order.dispatch, task_id='another-task'),
                         replace(self.order.dispatch, work_order_id='HX28-002')):
            with self.subTest(dispatch=dispatch), self.assertRaisesRegex(FitError, 'requested order'):
                self.fit(dispatch=dispatch)

    def test_worker_processes_share_work_order_without_sharing_task_identity(self):
        orders = [request(line=line) for line in ('MAIN', 'CAROUSEL', 'DETAIL')]
        with ProcessPoolExecutor(max_workers=3) as workers:
            results = list(workers.map(fit_in_worker, orders, timeout=25))
        self.assertEqual([result.dispatch for result in results], [order.dispatch for order in orders])
        self.assertEqual(len({result.dispatch.run_id for result in results}), 3)
        self.assertEqual({result.dispatch.work_order_id for result in results}, {'HX28-001'})

    def test_wrong_image_and_stale_bytes_are_rejected(self):
        geometry = replace(self.order.model_geometry, image_sha256='0' * 64)
        with self.assertRaisesRegex(FitError, 'different image'):
            self.fit(replace(self.order, model_geometry=geometry))
        geometry = replace(self.order.product.geometry, mask=replace(self.order.product.geometry.mask, data=b'old'))
        with self.assertRaisesRegex(FitError, 'differ from the work order'):
            self.fit(replace(self.order, product=replace(self.order.product, geometry=geometry)))

    def test_wrong_category_or_pose_is_rejected(self):
        wrong = replace(self.order.policy, category='waist')
        with self.assertRaisesRegex(FitError, 'category, body region or photo angle'):
            self.fit(replace(self.order, policy=wrong))
        wrong = replace(self.order.model_geometry, view='back')
        with self.assertRaisesRegex(FitError, 'category, body region or photo angle'):
            self.fit(replace(self.order, model_geometry=wrong))

    def test_mirroring_and_stretching_are_rejected(self):
        for edge, reason in (((26, 35), 'mirroring'), ((37, 35), 'without distortion')):
            geom = replace(self.order.model_geometry, anchors=(*self.order.model_geometry.anchors[:2], edge))
            with self.subTest(edge=edge), self.assertRaisesRegex(FitError, reason):
                self.fit(replace(self.order, model_geometry=geom))

    def test_product_cannot_overhang_body_region(self):
        small = mask((100, 100), (30, 27, 34, 43))
        geometry = replace(self.order.model_geometry, mask=small)
        with self.assertRaisesRegex(FitError, 'crosses the allowed body region'):
            self.fit(replace(self.order, model_geometry=geometry))

    def test_rotated_placement_uses_one_scale(self):
        geometry = replace(self.order.model_geometry, anchors=((45, 30), (30, 30), (37.5, 33.5)),
                           mask=mask((100, 100), (26, 23, 50, 38)))
        result = self.fit(replace(self.order, model_geometry=geometry))
        self.assertEqual((result.transform.a, result.transform.b), (0, 0.5))
        with Image.open(BytesIO(result.png)) as image:
            self.assertEqual(image.getpixel((37, 31)), (0, 0, 255))
            self.assertEqual(image.getpixel((30, 38)), (255, 255, 255))

    def test_host_can_reject_revoked_input_before_fitting(self):
        def read(dispatch):
            raise PermissionError('photo revoked')

        with self.assertRaisesRegex(PermissionError, 'photo revoked'):
            ProductFitter(read).fit(self.order.dispatch)


if __name__ == '__main__':
    unittest.main()
