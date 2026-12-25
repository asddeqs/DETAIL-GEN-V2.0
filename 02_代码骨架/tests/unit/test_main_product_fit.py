from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
import unittest

from PIL import Image

from ecommerce_visual.entrypoints.product_fit_orders import ProductFitOrders
from ecommerce_visual.entrypoints.main_product_fit import render_main_fit
from ecommerce_visual.rendering.product_fitter import FitError, PinnedImage
from test_product_fitter import request


class MainProductFitTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.current = {}
        self.database = Path(temp.name) / 'orders.sqlite'
        self.orders = ProductFitOrders(self.database, self.current.__getitem__)
        self.template = b'local-template-fixture'
        self.template_sha = sha256(self.template).hexdigest()
        self.order = self.orders.reserve('confirmed-1', 'HX28')
        example = request()
        self.task = replace(example, dispatch=replace(example.dispatch, work_order_id=self.order))
        self.dispatch = self.task.dispatch
        self.current[self.dispatch] = self.task
        self.orders.freeze(self.task, self.template_sha)
        self.calls = 0

    def render(self, fit, template):
        self.calls += 1
        self.assertEqual(template, self.template)
        with Image.open(BytesIO(fit.png)) as photo:
            self.assertEqual(photo.getpixel((30, 34)), (0, 0, 255))
            canvas = photo.resize((800, 800))
            stream = BytesIO()
            canvas.save(stream, 'PNG')
        return stream.getvalue()

    def run_order(self, **kwargs):
        return render_main_fit(self.orders, self.dispatch,
            template_bytes=kwargs.get('template', self.template), render=kwargs.get('render', self.render))

    def test_persistent_order_and_local_render(self):
        self.orders = ProductFitOrders(self.database, self.current.__getitem__)
        fit, png = self.run_order()
        self.assertEqual(fit.dispatch, self.dispatch)
        self.assertEqual(Image.open(BytesIO(png)).size, (800, 800))
        self.assertEqual(self.calls, 1)

    def test_concurrent_confirmation_and_replay(self):
        with ThreadPoolExecutor(max_workers=5) as pool:
            ids = list(pool.map(lambda n: self.orders.reserve('confirmed-1', 'HX28'), range(12)))
        self.assertEqual(set(ids), {self.order})
        self.orders.freeze(self.task, self.template_sha)
        self.assertNotEqual(self.orders.reserve('confirmed-2', 'HX28'), self.order)
        with self.assertRaisesRegex(FitError, 'another product'):
            self.orders.reserve('confirmed-1', 'WR01')

    def test_shared_order_can_bind_another_line_independently(self):
        other = request(line='CAROUSEL')
        other = replace(other, dispatch=replace(other.dispatch, work_order_id=self.order))
        self.current[other.dispatch] = other
        self.orders.freeze(other, self.template_sha)
        self.assertEqual(self.orders.read(other.dispatch), other)
        with self.assertRaisesRegex(FitError, 'MAIN-01'):
            render_main_fit(self.orders, other.dispatch, template_bytes=self.template, render=self.render)
        self.run_order()

    def test_changed_inputs_and_template_stop_before_renderer(self):
        self.current[self.dispatch] = replace(self.task, policy=replace(self.task.policy, min_scale=0.3))
        with self.assertRaisesRegex(FitError, 'Live inputs'):
            self.run_order()
        self.current[self.dispatch] = self.task
        with self.assertRaisesRegex(FitError, 'Template differs'):
            self.run_order(template=b'changed')
        self.assertEqual(self.calls, 0)

    def test_wrong_run_wrong_product_and_changed_freeze_rejected(self):
        with self.assertRaisesRegex(FitError, 'missing'):
            self.orders.read(replace(self.dispatch, run_id='wrong'))
        wrong = replace(self.task, product_id='WR01', product=replace(self.task.product, product_id='WR01'))
        with self.assertRaisesRegex(FitError, 'another product'):
            self.orders.freeze(wrong, self.template_sha)
        with self.assertRaisesRegex(FitError, 'changed'):
            self.orders.freeze(self.task, '0' * 64)

    def test_revocation_during_render_blocks_result(self):
        def revoke(fit, template):
            png = self.render(fit, template)
            self.current.pop(self.dispatch)
            return png
        with self.assertRaises(KeyError):
            self.run_order(render=revoke)
        self.assertEqual(self.calls, 1)

    def test_actual_jpeg_format_supported(self):
        original = self.task.product
        stream = BytesIO()
        Image.open(BytesIO(original.photo.data)).save(stream, 'JPEG', quality=100, subsampling=0)
        data = stream.getvalue()
        pin = PinnedImage(data, sha256(data).hexdigest())
        new = replace(self.task, dispatch=replace(self.dispatch, work_order_id=self.orders.reserve('jpeg','HX28'),
            task_id='jpeg-task', run_id='jpeg-run'), product=replace(original, photo=pin,
            geometry=replace(original.geometry, image_sha256=pin.sha256)))
        self.current[new.dispatch] = new
        self.orders.freeze(new, self.template_sha)
        result, png = render_main_fit(self.orders, new.dispatch, template_bytes=self.template,
            render=lambda fit, raw: self.render_jpeg(fit))
        self.assertEqual(result.product_sha256, pin.sha256)
        self.assertEqual(Image.open(BytesIO(png)).size, (800, 800))

    def render_jpeg(self, fit):
        stream = BytesIO()
        Image.open(BytesIO(fit.png)).resize((800,800)).save(stream,'PNG')
        return stream.getvalue()
