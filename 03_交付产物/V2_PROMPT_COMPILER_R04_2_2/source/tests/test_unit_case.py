"""Regression tests using the original synthetic SIGN-IR-001 pair."""
import copy
import hashlib
import json
import unittest
from pathlib import Path

import compiler
from repair_support import focus, plan, renamed
from support import change, reseal

VIS = 'SLOT-VISUAL_PARAMETER'
FIELD = 'light_intensity'
KEY = VIS + '.' + FIELD
FIXTURE = Path(__file__).with_name('unit_case_collision.json')


class UnitCase(unittest.TestCase):
    def setUp(self):
        self.original = json.loads(FIXTURE.read_bytes())['requests']

    def pair(self, first='1 mW', second='1 mW', field=FIELD):
        a, b = copy.deepcopy(self.original)
        for request, value in [(a, first), (b, second)]:
            change(request, VIS, field, value)
        return a, b

    def content(self, request):
        output = compiler.compile_prompt(**request)
        self.assertEqual(output['compile_status'], 'PASS', output['validation_errors'])
        content = output['carousel_content']
        raw = json.dumps(content['projection'], sort_keys=True, ensure_ascii=False,
                         separators=(',', ':'), allow_nan=False).encode('utf-8')
        self.assertEqual(hashlib.sha256(raw).hexdigest(), content['content_fingerprint'])
        return content

    def compare(self, a, b, *, same=False):
        x, y = self.content(a), self.content(b)
        self.assertEqual(x['projection'] == y['projection'], same)
        self.assertEqual(x['content_fingerprint'] == y['content_fingerprint'], same)
        first, second = compiler.compile_carousel([a, b])
        self.assertEqual(first['compile_status'], 'PASS')
        if same:
            self.assertEqual(second['compile_status'], 'FAIL')
            self.assertIn('duplicate rendered content', str(second['validation_errors']))
            self.assertFalse(second['compiled_prompt'])
        else:
            self.assertIn(second['compile_status'], ('PASS', 'WARNING'))
            self.assertFalse(second['validation_errors'])
            self.assertTrue(second['compiled_prompt'])
        return [x['normalized_content'][KEY], y['normalized_content'][KEY]]

    def duplicate(self, a, b):
        self.compare(a, b, same=True)

    def independent(self, items):
        results = compiler.compile_carousel(items)
        self.assertEqual([o['compile_status'] for o in results], ['PASS'] * len(items))
        self.assertEqual(len({o['carousel_content']['content_fingerprint'] for o in results}), len(items))

    def test_A01_unchanged_audit_requests(self):
        before = copy.deepcopy(self.original)
        self.assertEqual(self.compare(*self.original), ['1 mW', '1 MW'])
        self.assertEqual(before, self.original)

    def test_B01_same_identity_case_only(self):
        a, _ = self.original
        b = copy.deepcopy(a)
        change(b, VIS, FIELD, '1 MW')
        x, y = self.content(a), self.content(b)
        self.assertNotEqual(x['content_fingerprint'], y['content_fingerprint'])
        left, right = x['projection'], y['projection']
        self.assertEqual(left['visual_values'].pop(KEY), '1 mW')
        self.assertEqual(right['visual_values'].pop(KEY), '1 MW')
        self.assertEqual(left, right)

    def test_B02_two(self):
        self.assertEqual(self.compare(*self.pair('2 mW', '2 MW')), ['2 mW', '2 MW'])

    def test_B03_signed_milli(self):
        self.assertEqual(self.compare(*self.pair('-1 mW', '+1 mW')), ['-1 mW', '+1 mW'])

    def test_B04_signed_mega(self):
        self.assertEqual(self.compare(*self.pair('-1 MW', '+1 MW')), ['-1 MW', '+1 MW'])

    def test_B05_prefix(self):
        self.assertEqual(self.compare(*self.pair('1 kW', '1 MW')), ['1 kW', '1 MW'])

    def test_B06_other_symbol(self):
        self.assertEqual(self.compare(*self.pair('1 mV', '1 MV')), ['1 mV', '1 MV'])

    def test_B07_field_binding_swap(self):
        a, b = self.pair('1 mW', '1 MW')
        change(a, VIS, 'exposure', '1 MW')
        change(b, VIS, 'exposure', '1 mW')
        self.compare(a, b)

    def test_B08_reject_wrong_type(self):
        for value in [1, {'value': 1, 'unit': 'mW'}, ['1 MW']]:
            with self.subTest(value=value):
                r, _ = self.pair(value)
                out = compiler.compile_prompt(**r)
                self.assertIn(out['compile_status'], ('BLOCKED', 'FAIL'))
                self.assertIn('TYPE_MISMATCH', [e['code'] for e in out['validation_errors']])
                self.assertFalse(out['compiled_prompt'])

    def test_B09_do_not_convert(self):
        self.assertEqual(self.compare(*self.pair('1 mW', '0.001 W')), ['1 mW', '0.001 W'])

    def test_B10_embedded(self):
        values = self.compare(*self.pair('KEY LIGHT -1mW soft', 'key light -1 MW SOFT'))
        self.assertEqual(values, ['key light -1 mW soft', 'key light -1 MW soft'])

    def test_B11_signed_exponent(self):
        values = self.compare(*self.pair('+2.1E-3 mW', '+2.1e-3 MW'))
        self.assertEqual(values, ['+2.1e-3 mW', '+2.1e-3 MW'])

    def test_B12_unit_case_after_minus(self):
        self.compare(*self.pair('-1 mW', '-1 MW'))

    def test_B13_unit_case_after_plus(self):
        self.compare(*self.pair('+1 mW', '+1 MW'))

    def test_B14_keep_explicit_plus(self):
        self.compare(*self.pair('1 MW', '+1 MW'))

    def test_B15_unit_number_pairing(self):
        self.compare(*self.pair('1 mW, 2 MW', '1 MW, 2 mW'))

    def test_C01_signed_ev(self):
        self.compare(*self.pair('-1 EV', '+1 EV', 'exposure'))

    def test_C02_signed_two_ev(self):
        self.compare(*self.pair('-2 EV', '+2 EV', 'exposure'))

    def test_C03_angle_45(self):
        self.compare(*self.pair('-45°', '+45°', 'camera_angle'))

    def test_C04_angle_30(self):
        self.compare(*self.pair('-30°', '+30°', 'camera_angle'))

    def test_C05_milli(self):
        self.compare(*self.pair('−1mW', '+1mW'))

    def test_C06_mega(self):
        self.compare(*self.pair('−1MW', '+1MW'))

    def test_D01_json_order(self):
        a, b = self.pair()
        self.duplicate(a, json.loads(json.dumps(b, sort_keys=True)))

    def test_D02_spaces(self):
        self.duplicate(*self.pair('1mW', '  1   mW '))

    def test_D03_newlines(self):
        self.duplicate(*self.pair('-1 MW', '\n-\n1\n MW\n'))

    def test_D04_task(self):
        a, _ = self.pair()
        b = renamed(a, 2, image_slot_id=a['task_context']['image_slot_id'])
        self.assertEqual(self.content(a)['projection'], self.content(b)['projection'])

    def test_D05_record(self):
        a, b = self.pair()
        b['task_context'].update(record_id='R02', created_at='2030', random_serial='x')
        self.duplicate(a, b)

    def test_D06_image(self):
        a, _ = self.pair()
        b = renamed(a, 2, task_id=a['task_context']['task_id'])
        self.assertEqual(self.content(a)['content_fingerprint'], self.content(b)['content_fingerprint'])

    def test_D07_source_refs(self):
        a, b = self.pair()
        item = b['slot_inputs'][VIS]
        ex = item['exchange']
        ex['source_refs'][0]['source_version'] = '2.0'
        item['source_refs'] = copy.deepcopy(ex['source_refs'])
        item['input_sha256'] = compiler.digest(ex)
        self.duplicate(a, b)

    def test_D08_add(self):
        a, b = self.pair()
        b['task_context']['binding_metadata'] = ['extra']
        b['prompt_profile']['context_bindings']['extra'] = {'slot_id': VIS, 'field': FIELD}
        reseal(b)
        self.duplicate(a, b)

    def test_D09_remove(self):
        a, b = self.pair()
        a['task_context']['binding_metadata'] = ['old']
        b['prompt_profile']['context_bindings'].pop('composition')
        reseal(b)
        self.duplicate(a, b)

    def test_D10_reorder(self):
        a, b = self.pair()
        a['task_context']['binding_metadata'] = ['x', 'y']
        b['task_context']['binding_metadata'] = ['y', 'x']
        p = b['prompt_profile']
        p['context_bindings'] = dict(reversed(list(p['context_bindings'].items())))
        reseal(b)
        self.duplicate(a, b)

    def test_D11_prose_case_and_metadata(self):
        self.duplicate(*self.pair('SOFT 1 mW TASK_ID=ABC', 'soft 1 mW task_id=XYZ'))

    def test_E01_same_content(self):
        self.duplicate(*self.pair())

    def test_E02_unit_difference(self):
        self.compare(*self.original)

    def test_E03_direction(self):
        self.compare(*self.pair('-1 MW', '+1 MW'))

    def test_E04_selling_point(self):
        a, b = self.pair()
        self.independent([plan(a, selling_point='轮廓'), plan(b, selling_point='包装')])

    def test_E05_composition(self):
        a, b = self.pair()
        self.independent([plan(a, composition='平视全景'), plan(b, composition='俯视局部')])

    def test_E06_focus(self):
        a, b = self.pair()
        self.independent([focus(a, '完整轮廓'), focus(b, '材质纹理')])

    def test_E07_four(self):
        a, _ = self.pair()
        self.independent([plan(renamed(a, i), composition=c)
                          for i, c in enumerate(['平视全景', '局部放大', '上方俯视', '斜侧近景'])])

    def test_E08_metadata_only(self):
        a, b = self.pair()
        b['task_context'].update(binding_metadata={'unit': 'MW'}, record_id='other')
        self.duplicate(a, b)
