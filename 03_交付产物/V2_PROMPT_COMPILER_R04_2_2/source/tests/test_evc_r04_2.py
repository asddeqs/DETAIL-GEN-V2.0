"""R04.2. Synthetic, end-to-end calls. Test success and compile status are separate."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import unittest

import compiler
from repair_support import renamed
from support import change, make, reseal

VIS = 'SLOT-VISUAL_PARAMETER'
STYLE = 'SLOT-STYLE_CONFIRMATION'
BASE = 'Exposure: -1 EV'
VAR = 'Exposure: {{v2_exposure}}'


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                      allow_nan=False).encode('utf-8')


def append(request, text, slot=VIS):
    if text:
        request['prompt_profile']['slot_mapping'][slot] += '\n' + text
    reseal(request)


def pair(left, right, *, values=None):
    a = make('CAROUSEL')
    for field, value in (values or {}).items():
        change(a, VIS, field, value)
    b = renamed(a, 2)
    append(a, left)
    append(b, right)
    return a, b


def fingerprint(out):
    return out['carousel_content']['content_fingerprint']


class RenderedTests(unittest.TestCase):
    def save(self, data):
        root = os.environ.get('EVC_R042_RECORDS')
        if root:
            folder = Path(root) / self._testMethodName
            folder.mkdir(parents=True)
            (folder / 'record.json').write_bytes(encoded(data))
            for name, item in zip(('A', 'B', 'fixed_B'), data.get('single', [])):
                (folder / (name + '.utf8')).write_bytes(item['compiled_prompt'].encode('utf-8'))

    def compare(self, a, b, same, identical=False, fixed=True):
        before = deepcopy([a, b])
        single = [compiler.compile_prompt(**q) for q in (a, b)]
        if fixed:
            single.append(compiler.compile_prompt(**dict(deepcopy(a),
                          prompt_profile=deepcopy(b['prompt_profile']))))
        forward = compiler.compile_carousel([a, b])
        reverse = compiler.compile_carousel([b, a])
        self.save(dict(requests=before, single=single, same=same, identical=identical,
                       forward=forward, reverse=reverse))
        self.assertEqual(before, [a, b])
        for item in single:
            self.assertEqual(item['compile_status'], 'PASS', item['validation_errors'])
            self.assertEqual(sha256(item['compiled_prompt'].encode('utf-8')).hexdigest(),
                             item['compiled_prompt_sha256'])
            self.assertEqual(sha256(encoded(item['carousel_content']['projection'])).hexdigest(),
                             fingerprint(item))
        if fixed:
            self.assertEqual(fingerprint(single[2]), fingerprint(single[1]))
            if identical:
                self.assertEqual(single[0]['compiled_prompt'].encode(), single[2]['compiled_prompt'].encode())
        self.assertEqual(fingerprint(single[0]) == fingerprint(single[1]), same)
        for outputs, direct in ((forward, single[:2]), (reverse, single[1::-1])):
            self.assertEqual(outputs[0]['compile_status'], 'PASS')
            self.assertEqual(outputs[0]['compiled_prompt'], direct[0]['compiled_prompt'])
            second = outputs[1]
            self.assertEqual([fingerprint(o) for o in outputs], [fingerprint(o) for o in direct])
            if same:
                self.assertEqual((second['compile_status'], second['content_independence_status']),
                                 ('FAIL', 'FAIL'))
                self.assertEqual(second['compiled_prompt'], '')
                self.assertEqual(second['compiled_prompt_sha256'], sha256(b'').hexdigest())
                self.assertIn({'code':'MAPPING_CONFLICT',
                               'path':'CAROUSEL independence:duplicate rendered content'},
                              second['validation_errors'])
            else:
                self.assertEqual(second['compiled_prompt'], direct[1]['compiled_prompt'])
                self.assertFalse(second['validation_errors'])
                self.assertIn((second['compile_status'], second['content_independence_status']),
                              (('PASS','PASS'), ('WARNING','NEEDS_REVISION')))
                if second['compile_status'] == 'WARNING':
                    self.assertIn('CAROUSEL_INDEPENDENCE_REVIEW_REQUIRED',
                                  [w['code'] for w in second['warnings']])
        return single

    def test_001_original(self):
        items = self.compare(*pair('审核说明：已核对。曝光：-1 EV', '审核说明：已核对。曝光：+1 EV'), False)
        self.assertNotEqual(items[0]['compiled_prompt'], items[2]['compiled_prompt'])

    def test_002_original(self):
        items = self.compare(*pair(BASE, VAR, values={'exposure':'-1 EV'}), True, True)
        self.assertEqual(items[0]['compiled_prompt_sha256'],
                         'f580dffe0b4ba2eb8ff0ac6ce0cbd4f28f9ff396cb6753fd25a9dde39f6d8bda')

    def test_002_distinct_equal_sources(self):
        self.compare(*pair(VAR, 'Exposure: {{v2_contrast}}',
                           values={'exposure':'-1 EV','contrast':'-1 EV'}), True, True)

    def test_002_swap_values(self):
        a, b = pair('Exposure: {{v2_exposure}}\nContrast: {{v2_contrast}}',
                    'Exposure: {{v2_contrast}}\nContrast: {{v2_exposure}}',
                    values={'exposure':'-1 EV','contrast':'+1 EV'})
        self.compare(a, b, False)

    def test_002_two_slots(self):
        a, b = pair(BASE, VAR, values={'exposure':'-1 EV'})
        change(a, STYLE, 'style_name', 'portrait')
        change(b, STYLE, 'style_name', 'portrait')
        append(a, 'Scene: {{v1_style_name}}', STYLE)
        append(b, 'Scene: portrait', STYLE)
        self.compare(a, b, True, True)

    def test_002_collection(self):
        self.compare(*pair('Color: ["blue","green"]', 'Color: {{v2_primary_colors}}',
                           values={'primary_colors':['blue','green']}), True, True)

    def test_002_adjacent(self):
        self.compare(*pair('Fill light: 1 mW', 'Fill light: {{v2_light_intensity}} {{v2_contrast}}',
                           values={'light_intensity':'1','contrast':'mW'}), True, True)

    def test_002_order_of_inputs(self):
        a, b = pair(VAR, VAR, values={'exposure':'-1 EV'})
        for group in ('slot_mapping','variables','context_bindings'):
            p = b['prompt_profile']
            p[group] = dict(reversed(list(p[group].items())))
        b['slot_inputs'] = dict(reversed(list(b['slot_inputs'].items())))
        reseal(b)
        self.compare(a, b, True, True)

    def test_002_variable_only(self):
        a, b = pair(VAR, VAR, values={'exposure':'-1 EV'})
        change(b, VIS, 'exposure', '+1 EV')
        self.compare(a, b, False, fixed=False)

    def test_001_variable_does_not_inject_audit(self):
        a, b = pair('', '')
        change(a, VIS, 'exposure', 'low\nreview: -2 EV')
        change(b, VIS, 'exposure', 'low\nreview: +2 EV')
        self.compare(a, b, False, fixed=False)

    def test_001_mixed_variable(self):
        self.compare(*pair('审核说明：甲。曝光：{{v2_exposure}}', '曝光：-1 EV',
                           values={'exposure':'-1 EV'}), True)

    def test_002_trace_roundtrip(self):
        a, b = pair(BASE, VAR, values={'exposure':'-1 EV'})
        items = self.compare(a, b, True, True)
        for req, item in zip((a, b), items):
            trace = item['order_trace']['effective_visual_trace']
            reports = {s['slot_id']:s for s in item['slot_reports']}
            for sid, slot in trace.items():
                self.assertEqual(slot['template'], req['prompt_profile']['slot_mapping'][sid])
                self.assertEqual(''.join(s['text'] for s in slot['spans']),
                                 reports[sid]['compiled_text'])
                for span in slot['spans']:
                    if span['variable'] is not None:
                        self.assertEqual(span['binding'],
                                         req['prompt_profile']['variables'][span['variable']])
        self.assertNotEqual(items[0]['order_trace']['effective_visual_trace'][VIS]['spans'],
                            items[2]['order_trace']['effective_visual_trace'][VIS]['spans'])


def scenario(left, right, same):
    def test(self):
        self.compare(*pair(left, right), same)
    return test


for name, (left, right) in {
    'angle': ('audit_note: checked, Camera angle: -45°', 'audit_note: checked, Camera angle: +45°'),
    'native': ('task_id: X, Exposure: -1 EV', 'task_id: X, Exposure: +1 EV'),
    'period': ('Review: approved. Exposure: -1.25 EV', 'Review: approved. Exposure: +1.25 EV'),
    'aperture': ('审核说明：已审，光圈：f/1.8', '审核说明：已审，光圈：f/5.6'),
    'depth': ('审核说明：已审。景深：浅', '审核说明：已审。景深：深'),
    'temperature': ('审核说明：完成。色温：3200 K', '审核说明：完成。色温：5600 K'),
    'lighting': ('审核说明：已审。光源方向：左前', '审核说明：已审。光源方向：右前'),
    'frame': ('审核说明：已审。构图：居中', '审核说明：已审。构图：三分法'),
    'lens': ('审核说明：已核对，镜头：35 mm', '审核说明：已核对，镜头：85 mm'),
    'compact': ('审核说明：已核对。曝光-1EV', '审核说明：已核对。曝光+1EV'),
    'space': ('审核说明：已核对 曝光：-1 EV', '审核说明：已核对 曝光：+1 EV'),
    'temperature_en': ('review: OK, Color temperature: 3200 K', 'review: OK, Color temperature: 6000 K'),
    'many': ('审核说明：已审。光圈：f/2.8，曝光：-1 EV，镜头：35 mm',
             '审核说明：已审。光圈：f/2.8，曝光：+1 EV，镜头：35 mm'),
    'shared': ('Lens: 35 mm; Exposure: -1 EV', 'Lens: 35 mm; Exposure: +1 EV'),
    'repeated': ('Exposure: -1 EV; Exposure: +1 EV', 'Exposure: +1 EV; Exposure: -1 EV'),
    'list': ('Color: ["blue","green"]', 'Color: ["blue green"]'),
    'unit': ('审核说明：已审。光强：1 mW', '审核说明：已审。光强：1 MW'),
    'decimal': ('审核说明：完成。曝光：-1.25 EV', '审核说明：完成。曝光：-1.75 EV'),
}.items():
    setattr(RenderedTests, 'test_001_different_' + name, scenario(left, right, False))

for name, (left, right) in {
    'fixed': (BASE, BASE),
    'alone': ('审核说明：已核对。已签字', ''),
    'review_only': ('审核说明：已核对曝光、光圈和色温。', 'audit_note: camera angle and lens checked'),
    'metadata_number': ('审核说明：第 1 轮，审核通过', '审核说明：第 9 轮，待签字'),
    'review_change': ('审核说明：甲。曝光：-1 EV', '审核说明：乙。曝光：-1 EV'),
    'review_after': ('曝光：-1 EV，审核说明：已审', '曝光：-1 EV'),
    'order': ('曝光：-1 EV，光圈：f/2.8，色温：5600 K', '色温：5600 K，曝光：-1 EV，光圈：f/2.8'),
    'separator': ('审核说明：已核。曝光：-1 EV', '曝光：-1 EV; audit_note: checked'),
    'format': ('审核说明：复核。曝光：− 1 EV', '曝光: -1EV'),
    'standard_space': ('Exposure :  -1 EV  ', 'Exposure: -1EV'),
    'fullwidth': ('曝光：＋１ ＥＶ', '曝光: +1 EV'),
    'review_in_middle': ('镜头：35 mm。审核说明：乙。曝光：-1 EV', '曝光：-1 EV；镜头：35 mm'),
}.items():
    setattr(RenderedTests, 'test_002_same_' + name, scenario(left, right, True))


def spanning(value, first='', second=''):
    def test(self):
        self.compare(*pair(first + value + second, first + '{{v2_exposure}}' + second,
                           values={'exposure':value}), True, True)
    return test


for name, args in {
    'joined_header': ('Exposure: -1 EV',),
    'within_label': ('posure: -1 EV', 'Ex'),
    'within_value': ('-1 EV; Lens: 35 mm', 'Exposure: '),
    'within_value_cn': ('-1 EV，光圈：f/2.8', '曝光：'),
    'after_note': ('曝光：-1 EV', '审核说明：已核对。'),
    'split_quantity': ('1', 'Exposure: -', ' EV'),
    'two_directives': ('-1 EV\nCamera angle: -45°', 'Exposure: '),
}.items():
    setattr(RenderedTests, 'test_002_boundary_' + name, spanning(*args))


for name, (left, right, same) in {
    'review_paragraph': ('审核说明：已签。已复核，曝光：-1 EV', '曝光：-1 EV', True),
    'review_status': ('审核说明：已审。曝光：已核对，光圈：已确认', '审核说明：完成', True),
    'review_quotes': ('审核说明：仅存档「曝光：-1 EV，镜头：35 mm」', '审核说明：只读', True),
    'review_numeric': ('审核说明：第2轮，已复核曝光参数。', '审核说明：完成', True),
    'narrative_cn': ('审核说明：已审。光源从左侧照射', '审核说明：已审。光源从右侧照射', False),
    'narrative_en': ('review: approved, use a 35 mm lens', 'review: approved, use an 85 mm lens', False),
    'compact_kelvin': ('审核说明：已审。色温3200K', '审核说明：已审。色温5600K', False),
    'review_suffix': ('曝光：-1 EV。审核说明：第 2 轮。已审', '曝光：-1 EV', True),
    'no_evidence_loss': ('review: ok, Exposure: -1 EV, Aperture: f/2.8, Lens: 35 mm',
                         'review: ok, Exposure: -1 EV, Aperture: f/2.8, Lens: 85 mm', False),
    'trace_order': ('Lens: 35 mm, task_id: A, Exposure: -1 EV', 'Exposure: -1 EV; Lens: 35 mm', True),
    'same_list_punctuation': ('Color: ["blue;green","light"]','Color: ["blue;green","light"]',True),
}.items():
    setattr(RenderedTests, 'test_001_boundary_' + name, scenario(left, right, same))


for name, (left, right, same) in {
    'compact_space': ('审核说明：已核对 曝光-1EV', '审核说明：已核对 曝光+1EV', False),
    'space_en': ('audit_note: checked Camera angle -45°', 'audit_note: checked Camera angle +45°', False),
    'ev_heading': ('审核说明：已核对，EV：-1', '审核说明：已核对，EV：+1', False),
    'ev_quantity': ('审核说明：已核对，-1 EV', '审核说明：已核对，+1 EV', False),
    'bare_aperture': ('审核说明：已核对，光圈 f/1.8', '审核说明：已核对，光圈 f/5.6', False),
    'review_only_numbers': ('审核说明：复核第 1 版，已确认', '审核说明：复核第 2 版，已确认', True),
    'ev_quoted': ('审核说明：原文为「样本，-1 EV」', '审核说明：原文为「样本，+1 EV」', True),
    'multiple_review': ('audit_note: done, Lens: 35 mm, review: OK, Exposure: -1 EV',
                        'Exposure: -1 EV; Lens: 35 mm', True),
}.items():
    setattr(RenderedTests, 'test_001_parameter_' + name, scenario(left, right, same))
