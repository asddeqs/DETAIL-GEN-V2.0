"""SYNTHETIC_ONLY. UC-IR-001 / UC-IR-002, including unchanged review requests."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import compiler
from support import make, change, reseal
from repair_support import renamed, plan

VIS = 'SLOT-VISUAL_PARAMETER'
IMG = 'SLOT-IMAGE_GENERATION'
CASES = json.loads(Path(__file__).with_name('uc_original_requests.json').read_bytes())


def canonical(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def append(req, text, sid=VIS):
    req['prompt_profile']['slot_mapping'][sid] += '\n' + text
    reseal(req)
    return req


def context(req, name, value, label=None):
    p = req['prompt_profile']
    key = 'ctx_test_' + name
    req['task_context'][name] = value
    p['variables'][key] = dict(source='task_context', slot_id=VIS, field=name)
    p['context_types'][name] = {'type': 'string'}
    p['required_variables'].append(key)
    return append(req, (label or name) + ': {{' + key + '}}')


class EffectiveVisualContentTests(unittest.TestCase):
    def pair(self):
        a = make('CAROUSEL')
        return a, renamed(a, 2)

    def single(self, r):
        result = compiler.compile_prompt(**r)
        self.assertEqual(result['compile_status'], 'PASS', result['validation_errors'])
        content = result['carousel_content']
        self.assertEqual(content['content_fingerprint'],
                         sha256(canonical(content['projection']).encode()).hexdigest())
        self.assertEqual(content['actual_compiled_prompt_sha256'],
                         sha256(result['compiled_prompt'].encode()).hexdigest())
        return result

    def fp(self, r):
        return self.single(r)['carousel_content']['content_fingerprint']

    def compare(self, a, b, same):
        before = deepcopy([a, b])
        x, y = [self.single(r) for r in (a, b)]
        batch = compiler.compile_carousel([a, b])
        self.assertEqual([a, b], before)
        self.assertEqual(batch[0]['compile_status'], 'PASS')
        for item, one in zip(batch, [x, y]):
            self.assertEqual(item['carousel_content'], one['carousel_content'])
        for key in ('projection', 'content_fingerprint'):
            self.assertEqual(x['carousel_content'][key] == y['carousel_content'][key], same)
        if same:
            self.assertEqual(batch[1]['compile_status'], 'FAIL')
            self.assertIn('duplicate rendered content', str(batch[1]['validation_errors']))
            self.assertFalse(batch[1]['compiled_prompt'])
        else:
            self.assertIn(batch[1]['compile_status'], ('PASS', 'WARNING'))
            self.assertEqual(batch[1]['compiled_prompt'], y['compiled_prompt'])
            self.assertFalse(batch[1]['validation_errors'])
        return batch

    def original(self, key, field, expected):
        source = CASES[key]
        a, b = deepcopy(source['requests'])
        fixed = dict(deepcopy(a), prompt_profile=deepcopy(b['prompt_profile']))
        rows = []
        for request, want in zip((a, b), expected):
            expansions = []
            render = compiler._render_verified

            def capture(render_plan):
                result = render(render_plan)
                expansions.append(dict(values=render_plan.variables, fragments=render_plan.expanded,
                                       segments=render_plan.segments, texts=result))
                return result

            with patch.object(compiler, '_render_verified', capture):
                out = self.single(request)
            self.assertEqual(len(expansions), 1)
            proj = out['carousel_content']['projection']
            self.assertIn(field + ': ' + want, out['compiled_prompt'].splitlines())
            self.assertEqual(proj['visual_values'][VIS + '.' + field], want)
            rows.append(dict(expansion=expansions[0], single=out,
                             normalized_serialization=canonical(proj),
                             sha256=sha256(canonical(proj).encode()).hexdigest()))
        self.assertEqual(self.fp(fixed), rows[1]['sha256'])
        self.assertNotEqual(rows[0]['normalized_serialization'], rows[1]['normalized_serialization'])
        forward = self.compare(a, b, False)
        reverse = self.compare(b, a, False)
        self.assertEqual(source['requests'], [a, b])
        if os.getenv('EFFECTIVE_EVIDENCE'):
            dest = Path(os.environ['EFFECTIVE_EVIDENCE']) / (key + '.json')
            with dest.open('x', encoding='utf-8') as f:
                json.dump(dict(scope='SYNTHETIC_ONLY', source=source, rows=rows,
                               forward=forward, reverse=reverse), f, ensure_ascii=False, indent=2)

    def test_uc_ir_001_original(self):
        self.original('T01_template_unit', 'light_intensity', ['1 mW', '1 MW'])

    def test_uc_ir_002_original(self):
        self.original('T02_template_sign', 'exposure', ['-1 EV', '+1 EV'])

    def test_c_cartesian(self):
        base = make('CAROUSEL')
        items = []
        for unit in ('1 mW', '1 MW'):
            for ev in ('-1 EV', '+1 EV'):
                r = append(renamed(base, len(items)), 'Fill light: ' + unit)
                change(r, VIS, 'exposure', ev)
                items.append(r)
        batch = compiler.compile_carousel(items)
        self.assertEqual(len({self.fp(r) for r in items}), 4)
        for r, out in zip(items, batch):
            self.assertIn(out['compile_status'], ('PASS', 'WARNING'))
            self.assertEqual(self.single(r)['compiled_prompt'], out['compiled_prompt'])

    def test_d_variables(self):
        for label, slot, field in [('卖点', IMG, 'input_snapshot_ref'), ('构图', VIS, 'composition'),
                                   ('光影', VIS, 'shadow_character'),
                                   ('动作', 'SLOT-CHARACTER_ACTION_CONSTRAINT', 'limb_action'),
                                   ('场景', VIS, 'environment_mood')]:
            with self.subTest(label=label):
                a, b = self.pair()
                change(b, slot, field, label + '新版')
                for k, v in b['prompt_profile']['context_bindings'].items():
                    if (v['slot_id'], v['field']) == (slot, field):
                        b['task_context'][k] = label + '新版'
                self.compare(a, b, False)

    def test_endpoint_split_equivalence(self):
        for key, field, full in [('T01_template_unit', 'light_intensity', '1 mW'),
                                 ('T02_template_sign', 'exposure', '-1 EV')]:
            a = deepcopy(CASES[key]['requests'][0])
            b = renamed(a, 2)
            change(b, VIS, field, full)
            t = b['prompt_profile']['slot_mapping'][VIS]
            b['prompt_profile']['slot_mapping'][VIS] = '\n'.join(
                field + ': {{v2_' + field + '}}' if row.startswith(field + ':') else row
                for row in t.splitlines())
            reseal(b)
            self.compare(a, b, True)

    def test_adjacent_substitutions(self):
        a, b = self.pair()
        for r, unit in zip((a, b), ('mW', 'MW')):
            change(r, VIS, 'light_intensity', '2')
            change(r, VIS, 'contrast', unit)
            append(r, 'Fill light: {{v2_light_intensity}}{{v2_contrast}}')
        self.compare(a, b, False)

    def test_multiple_fields_order(self):
        a, b = self.pair()
        append(a, 'Camera: {{v2_exposure}} then {{v2_camera_angle}}')
        append(b, 'Camera: {{v2_camera_angle}} then {{v2_exposure}}')
        self.compare(a, b, False)

    def test_structured_boundaries(self):
        a, b = self.pair()
        change(a, VIS, 'primary_colors', ['blue', 'green'])
        change(b, VIS, 'primary_colors', ['blue green'])
        self.compare(a, b, False)

    def test_value_not_template_syntax(self):
        a, b = self.pair()
        change(a, VIS, 'exposure', 'soft\nreview: -2 EV')
        change(b, VIS, 'exposure', 'soft\nreview: +2 EV')
        self.compare(a, b, False)

    def test_native_numeric_trace_keys(self):
        from repair_support import full
        for lang in ('zh', 'en'):
            a = full('CAROUSEL', lang)
            report = self.single(a)
            self.assertIn('output_sha256:', report['compiled_prompt'])
            data = report['carousel_content']['projection']
            self.assertNotIn('output_sha256', canonical(data))
            self.assertNotIn('SLOT-FINAL_IMAGE_OUTPUT', data['visual_slot_order'])
            b = deepcopy(a)
            change(b, 'SLOT-FINAL_IMAGE_OUTPUT', 'output_sha256', 'a' * 64)
            self.assertEqual(self.fp(a), self.fp(b))

    def test_f_profile_identity(self):
        a, b = self.pair()
        p = b['prompt_profile']
        p['template_id'] = 'SIM-NEW-CAROUSEL'
        for sid, item in b['slot_inputs'].items():
            ex = item['exchange']
            if ex is not None:
                ex['prompt_profile_ref'] = p['template_id']
                if 'prompt_profile_id' in ex['slot_payload']:
                    ex['slot_payload']['prompt_profile_id'] = p['template_id']
                item['input_sha256'] = compiler.digest(ex)
        reseal(b)
        self.compare(a, b, True)

    def test_f_profile_version(self):
        a, b = self.pair()
        b['prompt_profile']['template_version'] = 'R100.9'
        reseal(b)
        self.compare(a, b, True)

    def test_f_placeholder_rename(self):
        a, b = self.pair()
        p = b['prompt_profile']
        name = 'v2_exposure'
        p['variables']['other'] = p['variables'].pop(name)
        p['slot_mapping'][VIS] = p['slot_mapping'][VIS].replace('{{'+name+'}}', '{{other}}')
        p['required_variables'][p['required_variables'].index(name)] = 'other'
        reseal(b)
        self.compare(a, b, True)

    def test_id_only(self):
        a, b = self.pair()
        for key in ('task_id', 'image_slot_id'):
            c = renamed(b, 3, **{key: a['task_context'][key]})
            self.assertEqual(self.fp(a), self.fp(c))

    def test_metadata_keys(self):
        for field in ('record_id', 'created_at', 'template_id', 'template_version',
                      'source_refs', 'binding_metadata'):
            with self.subTest(field=field):
                a, b = self.pair()
                context(b, field, 'opaque serial')
                self.compare(a, b, True)

    def test_binding_metadata(self):
        a, b = self.pair()
        b['task_context']['binding_metadata'] = ['left', 'right']
        self.compare(a, b, True)
        a['task_context']['binding_metadata'] = ['right', 'left']
        self.compare(a, b, True)
        del b['task_context']['binding_metadata']
        self.compare(a, b, True)

    def test_source_refs(self):
        for count in (0, 2):
            a, b = self.pair()
            item = b['slot_inputs'][VIS]
            item['exchange']['source_refs'] *= count
            item['source_refs'] = deepcopy(item['exchange']['source_refs'])
            item['input_sha256'] = compiler.digest(item['exchange'])
            self.compare(a, b, True)

    def test_mixed(self):
        a, b = self.pair()
        append(a, 'audit_note: 1; Camera angle: -45° | task_id: AA')
        append(b, 'audit_note: 2; Camera angle: -45° | task_id: BB')
        self.compare(a, b, True)
        b['prompt_profile']['slot_mapping'][VIS] = b['prompt_profile']['slot_mapping'][VIS].replace('-45°', '+45°')
        reseal(b)
        self.compare(a, b, False)

    def test_literal_next_to_identity(self):
        a, b = self.pair()
        for r, side in zip((a, b), ('left', 'right')):
            append(r, 'Light direction: ' + side + ' {{v6_task_id}}', IMG)
        self.compare(a, b, False)

    def test_unknown_role(self):
        for text in ('unknown_extension: token', 'opaque unknown text', '???'):
            self.blocked(append(make('CAROUSEL'), text))

    def test_unknown_context(self):
        self.blocked(context(make('CAROUSEL'), 'unknown_extension', 'opaque'))

    def blocked(self, r):
        o = compiler.compile_prompt(**r)
        self.assertEqual(o['compile_status'], 'BLOCKED')
        self.assertEqual(o['validation_errors'][0]['code'], 'CONTENT_PROJECTION_INCOMPLETE')
        self.assertNotIn('carousel_content', o)
        self.assertFalse(o['compiled_prompt'])

    def test_batch_four_repeat_isolation(self):
        base = make('CAROUSEL')
        items = [plan(renamed(base, i), composition='angle ' + str(i)) for i in range(4)]
        batch = compiler.compile_carousel(items)
        self.assertEqual([o['compile_status'] for o in batch], ['PASS'] * 4)
        self.assertEqual([self.fp(r) for r in items],
                         [o['carousel_content']['content_fingerprint'] for o in batch])
        self.assertEqual(batch, compiler.compile_carousel(items))
        duplicate = renamed(items[0], 9)
        outputs = compiler.compile_carousel([items[0], duplicate, *items[2:]])
        self.assertEqual([o['compile_status'] for o in outputs], ['PASS', 'FAIL', 'PASS', 'PASS'])
        self.assertEqual(outputs[1]['content_independence_status'], 'FAIL')
        self.assertEqual(outputs[2:], batch[2:])

    def test_batch_incomplete(self):
        a, b = self.pair()
        c = plan(renamed(a, 3), composition='side view')
        batch = compiler.compile_carousel([a, append(b, 'unknown_extension: token'), c])
        self.assertEqual([x['compile_status'] for x in batch], ['PASS', 'BLOCKED', 'PASS'])
        self.assertNotIn('carousel_content', batch[1])

    def test_batch_both_signatures(self):
        items = [make('CAROUSEL', 'en', i) for i in (1, 2)]
        self.assertEqual(compiler.compile_carousel(items), compiler.compile_carousel(
            [r['task_context'] for r in items], [r['slot_inputs'] for r in items], items[0]['prompt_profile']))


def literal(label, left, right):
    def test(self):
        a, b = self.pair()
        append(a, label + ': ' + left)
        append(b, label + ': ' + right)
        outputs = self.compare(a, b, False)
        self.assertIn(label + ': ' + right, outputs[1]['compiled_prompt'].splitlines())
    return test


for name, args in {
    'A01': ('Fill light', '1 mW', '1 MW'), 'A02': ('Fill light', '2 mW', '2 MW'),
    'B01': ('Exposure', '-1 EV', '+1 EV'), 'B02': ('Camera angle', '-45°', '+45°'),
    'B03': ('Camera angle', '-30°', '+30°'), 'B04': ('光源', '-3.5 mV', '+3.5 mV'),
    'E01': ('Light direction', 'left', 'right'), 'E02': ('摄影要求', '俯拍', '平视'),
    'E03': ('Lens', '35 mm', '85 mm'), 'E04': ('Composition', 'center', 'diagonal'),
    'E05': ('光影效果', '柔和', '硬阴影'), 'E06': ('Shadow', 'soft', 'hard'),
}.items():
    setattr(EffectiveVisualContentTests, 'test_literal_' + name, literal(*args))


if __name__ == '__main__':
    unittest.main(verbosity=2)
