"""Pin the white layout's alpha proof without changing the legacy proof."""

import ast
from copy import deepcopy
import hashlib
from io import BytesIO
from types import SimpleNamespace
from xml.dom import Node, minidom

import unittest
from PIL import Image, ImageFile

from ecommerce_visual.production.candidates import main_c03


OLD = "fba74134f4cc62cffe98116b6fbe5089c81d8c54ef0f4d1c8e7ae7b3df42b488"
CLEAR = "991f9bca867346caf829b9fab2f33be6054e9763058f719af45bb366ab87a464"


class WhiteLayoutAlphaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tree = ast.parse(main_c03.RENDERER.read_bytes())
        wanted = {"_require", "_svg_structure", "_photo_alpha", "_expected_alpha", "_expected_layout_alpha"}
        nodes = [node for node in tree.body if getattr(node, "name", None) in wanted]
        cls.helpers = {"Node": Node, "minidom": minidom, "Image": Image, "ImageFile": ImageFile,
                       "BytesIO": BytesIO}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "<alpha checks>", "exec"), cls.helpers)

    def setUp(self):
        def source(color):
            buffer = BytesIO()
            Image.new("RGBA", (2, 2), color).save(buffer, format="PNG")
            return buffer.getvalue()

        self.photo = source((10, 20, 30, 0))
        self.sha = hashlib.sha256(self.photo).hexdigest()
        self.resources = {"data:photo": (self.photo, self.sha)}
        self.profile = SimpleNamespace(background_policy="PRESERVE_ALPHA", width=800, height=800,
                                       device_scale_factor=1)
        self.layout = self.helpers["_svg_structure"](b"""<svg xmlns="http://www.w3.org/2000/svg">
<rect id="mg-main-01-background" x="0" y="0" width="800" height="800" fill="#FFFFFF"/>
<g><image id="mg-main-01-photo" x="145" y="0" width="510" height="510"
preserveAspectRatio="xMidYMid meet" href="data:photo"/></g></svg>""")

    def verify(self, pin=CLEAR, dom=None, photo_sha=None):
        composition = SimpleNamespace(
            photo_identity=SimpleNamespace(template_sha256=pin, object_id="mg-main-01-photo"),
            image_sha256=self.sha if photo_sha is None else photo_sha,
        )
        return self.helpers["_expected_layout_alpha"](composition, self.profile,
                    self.layout if dom is None else dom, self.resources)

    @staticmethod
    def change(node, name, value):
        node[3] = [a for a in node[3] if a[1] != name] + [["", name, value]]

    def test_opaque_backdrop_proves_full_alpha_even_with_transparent_source(self):
        self.assertEqual(self.verify(), bytes([255]) * 640000)

    def test_original_full_canvas_template_still_preserves_photo_alpha(self):
        dom = deepcopy(self.layout)
        rect, group = (node for node in dom[4] if node[0] == "element")
        self.change(rect, "fill", "none")
        for key, value in (("x", "0"), ("width", "800"), ("height", "800")):
            self.change(group[4][0], key, value)
        self.assertEqual(self.verify(pin=OLD, dom=dom), bytes(640000))

    def test_unknown_template_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "^ALPHA_UNVERIFIED$"):
            self.verify(pin="0" * 64)

    def test_backdrop_with_changed_fill_size_or_opacity_is_rejected(self):
        for attribute, value in (("fill", "none"), ("height", "799"), ("opacity", "0.5")):
            with self.subTest(attribute=attribute):
                dom = deepcopy(self.layout)
                rect = next(node for node in dom[4] if node[0] == "element" and node[2] == "rect")
                self.change(rect, attribute, value)
                with self.assertRaisesRegex(ValueError, "^ALPHA_UNVERIFIED$"):
                    self.verify(dom=dom)

    def test_backdrop_after_photo_is_rejected(self):
        dom = deepcopy(self.layout)
        dom[4].reverse()
        with self.assertRaisesRegex(ValueError, "^ALPHA_UNVERIFIED$"):
            self.verify(dom=dom)

    def test_changed_photo_geometry_is_rejected(self):
        dom = deepcopy(self.layout)
        group = next(node for node in dom[4] if node[0] == "element" and node[2] == "g")
        self.change(group[4][0], "x", "144")
        with self.assertRaisesRegex(ValueError, "^ALPHA_UNVERIFIED$"):
            self.verify(dom=dom)

    def test_changed_photo_digest_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "^IMAGE_SHA_MISMATCH$"):
            self.verify(photo_sha="0" * 64)
