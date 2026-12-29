"""R04.2.1. Public carousel calls on synthetic requests. No real task or approval."""
from copy import deepcopy
from hashlib import sha256
import json
import unittest

import compiler
from repair_support import renamed
from support import change, make, reseal

VIS = 'SLOT-VISUAL_PARAMETER'
STYLE = 'SLOT-STYLE_CONFIRMATION'


def data_hash(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                      allow_nan=False).encode('utf-8')
    return sha256(data).hexdigest()


def request(parts, values=None):
    q = make('CAROUSEL')
    for field, value in (values or {}).items():
        change(q, VIS, field, value)
    for sid, text in parts.items():
        if text:
            q['prompt_profile']['slot_mapping'][sid] += '\n' + text
    reseal(q)
    return q


class VisualContract(unittest.TestCase):
    def records(self, req, out):
        t = out['order_trace']
        prov = t['effective_visual_trace']
        self.assertEqual(t['ProvenanceRecord']['sha256'], data_hash(prov))
        slots = {s['slot_id']: s for s in out['slot_reports']}
        body = []
        for sid in out['effective_compile_slots']:
            item = prov[sid]
            self.assertEqual(item['template'], req['prompt_profile']['slot_mapping'][sid])
            text = ''.join(span['text'] for span in item['spans'])
            self.assertEqual(text, slots[sid]['compiled_text'])
            for span in item['spans']:
                self.assertEqual(text[span['start']:span['end']], span['text'])
                if span['variable']:
                    self.assertEqual(span['binding'],req['prompt_profile']['variables'][span['variable']])
            for row in item['clauses']:
                self.assertEqual(text[row['start']:row['end']], row['raw'])
            body.append(slots[sid]['slot_name'] + '\n' + text)
        raw = '\n\n'.join(body).encode('utf-8')
        h = t['FinalContentFingerprint']
        self.assertEqual((h['sha256'],h['bytes']), (sha256(raw).hexdigest(),len(raw)))
        sem = t['VisualSemanticFingerprint']
        if sem['status'] == 'PARSED':
            co = out['carousel_content']
            self.assertEqual(sem['sha256'],data_hash(co['projection']))
            self.assertEqual(sem['sha256'],co['content_fingerprint'])
            self.assertEqual(h['sha256'],co['actual_compiled_prompt_sha256'])
        return raw, sem.get('sha256'), t['ProvenanceRecord']['sha256']

    def compare(self, a, b, same, equal_bytes=False):
        qs = [a,b,renamed(b,2)]
        before = deepcopy(qs)
        singles = [compiler.compile_prompt(**r) for r in qs]
        for x in singles:
            self.assertEqual(x['compile_status'],'PASS',x['validation_errors'])
        rows = [self.records(r,x) for r,x in zip(qs,singles)]
        for r,x in zip(rows,singles):
            self.assertEqual(x['compiled_prompt'].encode(),r[0])
        self.assertEqual(rows[1][1],rows[2][1])
        self.assertEqual(rows[0][1] == rows[1][1],same)
        self.assertEqual(rows[0][0] == rows[1][0],equal_bytes)
        self.assertNotEqual(rows[0][2],rows[1][2])
        statuses = []
        for i,j in ((0,2),(2,0)):
            first,second = compiler.compile_carousel([qs[i],qs[j]])
            self.assertEqual(first['compile_status'],'PASS')
            self.assertEqual(self.records(qs[j],second),rows[j])
            statuses.append(second['compile_status'])
            if same:
                self.assertEqual((second['compile_status'],second['content_independence_status']),
                                 ('FAIL','FAIL'))
                self.assertIn({'code':'MAPPING_CONFLICT',
                               'path':'CAROUSEL independence:duplicate rendered content'},
                              second['validation_errors'])
                self.assertEqual(second['compiled_prompt'],'')
                self.assertEqual(second['compiled_prompt_sha256'],sha256(b'').hexdigest())
            else:
                self.assertFalse(second['validation_errors'])
                self.assertEqual(second['compiled_prompt'].encode(),rows[j][0])
                self.assertIn((second['compile_status'],second['content_independence_status']),
                              [('WARNING','NEEDS_REVISION'),('PASS','PASS')])
        self.assertEqual(qs,before)
        print(json.dumps(dict(method=self._testMethodName,duplicate=same,identical=equal_bytes,
                              ordered_2nd=statuses,hashes=[[sha256(r[0]).hexdigest(),*r[1:]] for r in rows])))
        return singles

    def test_BF01_fixed_light(self):
        v = {'lighting_system':'暖色主光；柔和轮廓光'}
        self.compare(request({VIS:'光影：暖色主光；柔和轮廓光'},v),
                     request({VIS:'光影：{{v2_lighting_system}}'},v),True,True)

    def test_BF01_multiple_slots(self):
        v = {'lens_language':'35 mm；浅景深'}
        a = {VIS:'镜头：35 mm；浅景深',STYLE:'style_name: 合成style_name'}
        b = {VIS:'镜头：{{v2_lens_language}}',STYLE:'style_name: {{v1_style_name}}'}
        self.compare(request(a,v),request(b,v),True,True)

    def test_BF01_two_variables(self):
        v = {'exposure':'-1 EV','lens_language':'35 mm'}
        self.compare(request({VIS:'曝光：-1 EV；镜头：35 mm'},v),
                     request({VIS:'曝光：{{v2_exposure}}；镜头：{{v2_lens_language}}'},v),True,True)

    def test_A02_trace_only(self):
        pair = self.compare(request({VIS:'曝光：-1 EV 审核说明：已核对'}),
                            request({VIS:'曝光：-1 EV 审核说明：待复核'}),True)
        for item, status in zip(pair,('已核对','待复核')):
            rows = item['order_trace']['effective_visual_trace'][VIS]['clauses']
            self.assertEqual((rows[-1]['classification'],rows[-1]['raw']),('TRACE','审核说明：'+status))
            self.assertNotIn(status,json.dumps(item['carousel_content']['projection'],ensure_ascii=False))

    def invalid(self, text):
        req = request({VIS:text})
        out = compiler.compile_prompt(**req)
        self.assertEqual(out['compile_status'],'BLOCKED',out['validation_errors'])
        self.assertEqual(out['compiled_prompt'],'')
        self.assertIn('CONTENT_PROJECTION_INCOMPLETE',[e['code'] for e in out['validation_errors']])
        self.assertEqual(out['order_trace']['VisualSemanticFingerprint']['status'],'UNPARSED')
        self.assertFalse(out.get('carousel_content'))
        raw, semantic, _ = self.records(req,out)
        self.assertIn(text.encode(),raw)
        self.assertIsNone(semantic)
        print(json.dumps(dict(method=self._testMethodName,input=text,status='UNPARSED',sent=0)))


def case(key, left, right, same=False):
    def check(self):
        self.compare(request({VIS:left}),request({VIS:right}),same)
    setattr(VisualContract,'test_'+key,check)


for title,sep in [('space',' '),('wide','\u3000'),('multiple','  \u3000  '),('tab','\t'),
                  ('line','\n'),('comma','，'),('mixed',';　'),('nbsp','\u00a0'),
                  ('em','\u2003'),('ideographic','。'),('line_sep','\u2028')]:
    case('A01_'+title,'审核说明：已核对'+sep+'曝光：-1 EV','审核说明：已核对'+sep+'曝光：+1 EV')
    case('A02_'+title,'曝光：-1 EV'+sep+'审核说明：已核对','曝光：-1 EV'+sep+'审核说明：待复核',True)

case('A01_many','审核说明：通过　曝光：-1 EV 色温：<4000 K 光圈：f/2.8',
     '审核说明：通过　曝光：-1 EV 色温：>4000 K 光圈：f/2.8')
case('A02_mix','审核说明：已核对 曝光：-1 EV；色温：<4000 K 审核说明：已签收',
     '色温：<4000 K，审核说明：通过　曝光：-1 EV',True)
case('A01_compact_order','审核说明：已审　曝光-1EV 色温<4000K','色温<4000K 曝光-1EV　审核说明：已审',True)
case('A02_note','审核说明：已核对','审核说明：待复核',True)
case('A02_quoted','审核说明：“曝光：-1 EV”仅供审核','审核说明：“曝光：+1 EV”仅供审核',True)
case('A02_opposite','曝光：-1 EV 审核说明：已核对','曝光：+1 EV 审核说明：已核对')
case('BF02_exposure','曝光：−1 EV','曝光：+1 EV')
case('BF02_saturation','饱和度：+10%','饱和度：-10%')
case('BF02_light','光源方向：左→右','光源方向：右→左')
case('BF02_arrow','光源方向：←','光源方向：→')
case('BF02_sign','曝光：<-1 EV','曝光：<+1 EV')
case('BF02_inclusive','色温：>=4000K','色温：>4000K')
case('BF02_ne','色温：!=4000K','色温：=4000K')
case('BF02_word_ne','色温不等于4000K','色温等于4000K')
case('BF02_word_range','色温大于等于4000K','色温小于等于4000K')
case('BF02_word_bounds','色温小于4000K','色温大于4000K')
for i,(word,symbol) in enumerate([('小于','<'),('大于','>'),('等于','='),('不等于','≠'),
                                   ('大于等于','≥'),('小于等于','≤')]):
    case('BF02_operator_'+str(i),'色温：'+word+'4000K','色温：'+symbol+'4000 K',True)
for i,text in enumerate(('色温：≈4000K','色温：><4000K','曝光：???','unknown_extension: 8',
                         '色温：≉4000K','审核说明：已核对　色温≈4000K','曝光：!1 EV')):
    setattr(VisualContract,'test_BF02_unparsed_'+str(i),lambda self,text=text:self.invalid(text))
