"""Fixed R04.2.2 acceptance. Only synthetic requests through the public API."""
import copy
import gzip
import hashlib
import json
import os
from pathlib import Path
import unittest

import compiler
from repair_support import renamed
from support import change, make, reseal

VIS = 'SLOT-VISUAL_PARAMETER'
STYLE = 'SLOT-STYLE_CONFIRMATION'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'),
                      allow_nan=False).encode('utf8')


def request(tail, fields=None, style=None):
    q = make('CAROUSEL')
    for field, value in (fields or {}).items():
        change(q, VIS, field, value)
    slots = q['prompt_profile']['slot_mapping']
    slots[VIS] += '\n' + tail
    if style is not None:
        slots[STYLE] += '\n' + style
    reseal(q)
    return q


class FixedScope(unittest.TestCase):
    def capture(self, name, requests, expected):
        before = copy.deepcopy(requests)
        actual = dict(single=[compiler.compile_prompt(**r) for r in requests],
                      forward=compiler.compile_carousel(requests[:2]),
                      reverse=compiler.compile_carousel(requests[:2][::-1]))
        dst = os.getenv('EVC422_RECORDS')
        if dst:
            raw = encoded(dict(method=self.id(), id=name, expected=expected,
                               requests=before, actual=actual))
            with (Path(dst)/(name+'.json.gz')).open('xb') as out:
                out.write(gzip.compress(raw, compresslevel=2, mtime=0))
        self.assertEqual(before, requests)
        return actual

    def inspect(self, out, q):
        trace = out['order_trace']
        proof = trace['effective_visual_trace']
        self.assertEqual(sha(encoded(proof)), trace['ProvenanceRecord']['sha256'])
        slots = {s['slot_id']:s for s in out['slot_reports']}
        pieces = []
        for key in out['effective_compile_slots']:
            report = slots[key]
            p = proof[key]
            self.assertEqual(q['prompt_profile']['slot_mapping'][key], p['template'])
            text = ''.join(s['text'] for s in p['spans'])
            self.assertEqual(text, report['compiled_text'])
            for row in p['clauses']:
                self.assertEqual(row['raw'], text[row['start']:row['end']])
            for span in p['spans']:
                if span['variable']:
                    self.assertEqual(span['binding'], q['prompt_profile']['variables'][span['variable']])
            pieces.append(report['slot_name']+'\n'+text)
        body = '\n\n'.join(pieces).encode('utf8')
        final = trace['FinalContentFingerprint']
        self.assertEqual((sha(body), len(body)), (final['sha256'], final['bytes']))
        self.assertEqual(sha(out['compiled_prompt'].encode('utf8')), out['compiled_prompt_sha256'])
        sem = trace['VisualSemanticFingerprint']
        if sem['status'] == 'PARSED':
            content = out['carousel_content']
            self.assertEqual(sem['sha256'], sha(encoded(content['projection'])))
            self.assertEqual(sem['sha256'], content['content_fingerprint'])
            self.assertEqual(sha(body), content['actual_compiled_prompt_sha256'])
        return body, sem.get('sha256'), trace['ProvenanceRecord']['sha256']

    def compare(self, key, left, right, same, identical=False):
        a = request(left) if isinstance(left, str) else left
        b = request(right) if isinstance(right, str) else right
        req = [a, renamed(b, 2), b]
        actual = self.capture(key, req, dict(duplicate=same, identical=identical))
        rows = []
        for out, q in zip(actual['single'], req):
            self.assertEqual(out['compile_status'], 'PASS', out['validation_errors'])
            row = self.inspect(out, q)
            self.assertEqual(out['compiled_prompt'].encode(), row[0])
            self.assertTrue(row[1])
            rows.append(row)
        self.assertEqual(rows[1][1], rows[2][1])
        self.assertEqual(rows[0][0] == rows[2][0], identical)
        self.assertNotEqual(rows[0][2], rows[2][2])
        self.assertEqual(rows[0][1] == rows[2][1], same)
        for name, index in [('forward',1),('reverse',0)]:
            first, second = actual[name]
            self.assertEqual(first['compile_status'], 'PASS')
            self.assertEqual(self.inspect(second, req[index]), rows[index])
            if same:
                self.assertEqual((second['compile_status'],second['content_independence_status']),
                                 ('FAIL','FAIL'))
                self.assertEqual(second['compiled_prompt'], '')
                self.assertIn(dict(code='MAPPING_CONFLICT',
                                   path='CAROUSEL independence:duplicate rendered content'),
                              second['validation_errors'])
            else:
                self.assertEqual(second['compiled_prompt'].encode(), rows[index][0])
                self.assertFalse(second['validation_errors'])
                self.assertIn((second['compile_status'],second['content_independence_status']),
                              [('PASS','PASS'),('WARNING','NEEDS_REVISION')])
        return actual['single']

    def test_01_exposure_and_notes(self):
        for key, prefix, suffix in [
            ('N01','审核说明：已核对　',' 审核说明：已复核'),
            ('N03','审核说明：已核对　',''),
            ('N04','审核说明：已核对　','，审核说明：已复核'),
            ('N05','审核说明：已核对　曝光：',' 审核说明：已复核'),
            ('N13','审核说明：已核对 ',' 审核说明：已核对'),
            ('post','','　审核说明：已复核')]:
            with self.subTest(id=key):
                pair = self.compare(key,prefix+'-1 EV'+suffix,prefix+'+1 EV'+suffix,False)
                for item, sign in zip(pair,['-1 EV','+1 EV']):
                    projection = encoded(item['carousel_content']['projection'])
                    self.assertIn(sign.encode(), projection)
                    for note in ['审核说明','已核对','已复核']:
                        self.assertNotIn(note.encode(), projection)

    def test_02_different_notes_same_value(self):
        for key,prefix,a,b in [
            ('N02','审核说明：已核对　-1 EV 审核说明：','甲','乙'),
            ('N06','审核说明：已核对　曝光：-1 EV 审核说明：','甲','乙'),
            ('X01','镜头：35 mm；浅景深 审核说明：','已核对','已复核'),
            ('X07','光影：暖色主光；柔和轮廓光　审核说明：','已核对','已复核'),
            ('L13','镜头：35 mm；浅景深，审核说明：','已核对','已复核'),
            ('only','审核说明：','已核对','已复核')]:
            with self.subTest(id=key):
                outputs = self.compare(key,prefix+a,prefix+b,True)
                for out, expected in zip(outputs,(a,b)):
                    item = out['order_trace']['effective_visual_trace'][VIS]['clauses'][-1]
                    self.assertEqual(item['classification'],'TRACE')
                    self.assertIn(expected,item['raw'])

    def test_03_boundaries(self):
        for key,left,right in [
            ('N07','审核说明：已审　曝光-1EV　审核说明：已复核','审核说明：已审　曝光+1EV　审核说明：已复核'),
            ('N08','审核说明：已审　光源从左前方照射　审核说明：已复核','审核说明：已审　光源从右前方照射　审核说明：已复核'),
            ('X05','审核说明：\n曝光-1 EV','审核说明：\n曝光+1 EV'),
            ('L11','审核说明：已核对\nEV -1','审核说明：已核对\nEV +1'),
            ('L12','审核说明：已核对　EV -1','审核说明：已核对　EV +1'),
            ('L14','审核说明：已核对　-1 EV 审核说明：已复核','审核说明：已核对　-2 EV 审核说明：已复核'),
            ('L15','审核说明：已核对','审核说明：已核对　-1 EV 审核说明：已复核')]:
            with self.subTest(id=key):
                self.compare(key,left,right,False)

    def test_04_alternating(self):
        mixed = '审核说明：已核对　-1 EV 审核说明：已复核　色温：>4000K 审核说明：甲'
        for key,other,same in [
            ('alternating_keep','-1 EV\n色温：>4000K',True),
            ('alternating_note',mixed.replace('甲','乙').replace('已核对','已审'),True),
            ('alternating_sign',mixed.replace('-1','+1'),False),
            ('alternating_op',mixed.replace('>','<'),False)]:
            with self.subTest(id=key):
                self.compare(key,mixed,other,same)

    def test_05_complete_comparisons(self):
        for word, symbol, name in [('大于','>','gt'),('小于','<','lt'),
                                    ('大于等于','>=','ge'),('小于等于','<=','le')]:
            with self.subTest(id=name):
                pair = self.compare(name,'色温：'+word+'4000K','色温：'+symbol+'4000K',True)
                for item in pair:
                    clause = item['order_trace']['effective_visual_trace'][VIS]['clauses'][-1]
                    self.assertEqual(clause['normalized'],symbol+' 4000 K')

    def test_06_distinct_comparisons(self):
        for key,left,right in [
            ('temp_direction','色温：大于4000K','色温：小于4000K'),
            ('temp_value','色温：>=4000K','色温：>=4500K'),
            ('inclusive','色温：>4000K','色温：>=4000K'),
            ('ev_sign','曝光：<-1 EV','曝光：<+1 EV'),
            ('ev_decimal','曝光：<−.5 EV','曝光：<+.5 EV'),
            ('aperture','光圈：≤ f/2.8','光圈：≥ f/2.8')]:
            with self.subTest(id=key):
                self.compare(key,left,right,False)

    def rejected(self, key, text):
        q = request(text)
        result = self.capture(key,[q],dict(status='UNPARSED'))
        for channel in ['single','forward','reverse']:
            out = result[channel][0]
            self.assertEqual(out['compile_status'],'BLOCKED')
            self.assertFalse(out['compiled_prompt'])
            self.assertFalse(out.get('carousel_content'))
            self.assertIn('CONTENT_PROJECTION_INCOMPLETE',[e['code'] for e in out['validation_errors']])
            raw, semantic, _ = self.inspect(out,q)
            self.assertIn(text.encode(),raw)
            self.assertIsNone(semantic)
            record = out['order_trace']
            self.assertEqual(record['VisualSemanticFingerprint']['status'],'UNPARSED')
            tail = record['effective_visual_trace'][VIS]['clauses'][-1]
            self.assertEqual(tail['classification'],'UNPARSED')
            self.assertTrue(tail['reason'])

    def test_07_reviewed_invalid(self):
        for i,text in enumerate(['色温：≈4000K','色温：><4000K','曝光：???','色温：>',
                                 '色温：大于','色温：小于等于','色温：大于等于','色温：< K',
                                 '色温：≥≤4000K','色温：大于小于4000K','色温：>+','曝光：-',
                                 '色温：!=','色温：不等于']):
            key = 'invalid'+str(i)
            with self.subTest(id=key):
                self.rejected(key,text)

    def test_08_required_operand_and_unit(self):
        for i,text in enumerate(['色温：小于','色温：>4000','色温：<4000EV','色温：>4..0K',
                                 '色温：>NaNK','色温：>--4000K','曝光：<-1','光圈：≥ f/',
                                 '审核说明：已审　色温：大于 审核说明：已复核']):
            key = 'operand'+str(i)
            with self.subTest(id=key):
                self.rejected(key,text)

    def test_09_fixed_and_variable(self):
        values = {'lens_language':'35 mm；浅景深','exposure':'-1 EV'}
        for key,literal,binding in [('lens','镜头：35 mm；浅景深','镜头：{{v2_lens_language}}'),
            ('mixed_binding','审核说明：已核对　-1 EV 审核说明：已复核',
             '审核说明：已核对　{{v2_exposure}} 审核说明：已复核')]:
            with self.subTest(id=key):
                self.compare(key,request(literal,values),request(binding,values),True,True)

    def test_10_cross_slot_origin(self):
        v = {'lens_language':'35 mm；浅景深'}
        with self.subTest(id='multiple'):
            self.compare('multiple',request('镜头：35 mm；浅景深',v,'style_name: 合成style_name'),
                         request('镜头：{{v2_lens_language}}',v,'style_name: {{v1_style_name}}'),True,True)
