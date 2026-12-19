"""R08. File-level decisions from byte-pinned synthetic partial SKUs and reviews."""
from dataclasses import asdict
import json
import os
from pathlib import Path

from ecommerce_visual.product_facts import core, task_facts as tf
from ecommerce_visual.repositories.product.reader import SourceReadError
from test_product_repository import ProductFixture
import test_product_fact_core as legacy

LABEL = 'sales_unit_label'
COUNT = 'pieces_per_sales_unit'
SPEC = 'sales_spec'
ABSENT = object()
INVALID = 'INVALID_REVIEW_EVIDENCE'
MET = 'FACT_REQUIREMENTS_MET'


def wire(value):
    return json.dumps(value,ensure_ascii=True,separators=(',',':')).encode('ascii')


class RawCases(ProductFixture):
    reader = legacy.ProductFactCoreTests.reader
    read = legacy.ProductFactCoreTests.read

    def setUp(self):
        super().setUp()
        self.out = Path(os.environ.get('PC01_OUT',self.root))/self._testMethodName
        self.out.mkdir()
        self.build()
        self.view = self.read()
        self.master = asdict(self.master_refs['master_0.json'])
        self.number = 0

    def case(self, fields, *, task='SKU_SINGLE', review=ABSENT, count=None,
             bad_keys=(), owner='P', ok=False, tamper=False, wrong_master=False,
             extra=None, color=ABSENT):
        self.number += 1
        folder = self.out/str(self.number)
        folder.mkdir()
        if count is None:
            count = 2 if task=='SKU_PAIR' else 1
        package = {COUNT:count, 'unit':'piece', **fields}
        sku = dict(mode='SYNTHETIC_TEST_ONLY',version=tf.PARTIAL,product_id='P',sku_id='S',
                   master_ref=self.master,task_scope=None,color='black',packaging=package)
        if extra:
            sku.update(extra)
        if wrong_master:
            sku['master_ref'] = dict(self.master,relative_path='not_selected.json')
        source = asdict(self.ref('partial.json',wire(sku),tf.PARTIAL))
        def claim(name,value):
            return dict(attribute=name,value=value,method='DOCUMENT_REVIEW',applicable=True,
                        source_ref=self.master if name=='product_id' else source)
        attrs = {k:claim(k,v) for k,v in [('product_id',owner),('sku_id','S'),(COUNT,count)]}
        if review is not ABSENT:
            attrs[SPEC] = claim(SPEC,review)
        if color is not ABSENT:
            attrs['color'] = claim('color',color)
        doc = dict(mode='SYNTHETIC_TEST_ONLY',version=tf.REVIEW,product_id='P',sku_id='S',task=task,
                   source_digest=self.view.source.digest,task_scope=None,attributes=attrs,
                   partial_sku_ref=source)
        ref = self.ref('review.json',wire(doc),tf.REVIEW)
        gate = tf.TaskFactRequirements(frozenset([ref]))
        if tamper:
            (self.root/'partial.json').write_bytes(wire(sku)+b' ')
        for f in self.root.glob('*'):
            if f.is_file():
                (folder/f.name).write_bytes(f.read_bytes())
        expected = ('SOURCE_SHA_MISMATCH' if tamper else 'SKU_PRODUCT_CONFLICT' if wrong_master
                    else MET if ok else 'BLOCKED')
        (folder/'expected.json').write_bytes(wire(dict(task=task,decision=expected,
                    bad_keys=bad_keys,sku_ref=source,review_ref=asdict(ref))))
        phase = 'EVALUATE'
        try:
            result = gate.evaluate(self.view,task,sku_id='S',review_ref=ref)
            (folder/'decision.json').write_bytes(wire(result))
            phase = 'UTF8_EXPORT'
            audit = folder/'audit.utf8.json'
            audit.write_bytes(tf.canonical(result))
            self.assertEqual(tf.strict_json(audit.read_bytes()),result)
        except Exception as exc:
            (folder/'error.json').write_bytes(wire(dict(phase=phase,type=type(exc).__name__,
                    code=getattr(exc,'code',None),message=str(exc))))
            raise
        self.assertEqual(result['decision'],expected)
        self.assertFalse(result['generation_authorized'] or result['production_ready'])
        self.assertEqual(result['review_ref'],asdict(ref))
        fact = result['facts'][SPEC]
        self.assertEqual(fact['source_ref'],source)
        if bad_keys:
            self.assertIn(fact['fact_status'],('UNVERIFIED','CONFLICT'))
            self.assertIsNone(fact['normalized_value'])
            if task.startswith('SKU_'):
                self.assertEqual(result['blockers'][SPEC],INVALID)
            else:
                self.assertNotIn(SPEC,result['blockers'])
            records = fact['packaging_issues']
            original = tf.strict_json((folder/'partial.json').read_bytes())
            recovered = []
            for item in records:
                self.assertEqual(item['code'],INVALID)
                self.assertEqual(item['source_ref'],source)
                key,value = json.loads(item['entry_json'])
                self.assertEqual(value,original[item['container']][key] if item['container'] else original[key])
                recovered.append(key)
            for key in bad_keys:
                self.assertIn(key,recovered)
        return result

    def test_B01_hidden_raw_pair_missing_review(self):
        name = LABEL+'\u200b'
        self.case({name:'PAIR'},bad_keys=(name,))

    def test_B02_invalid_raw_with_single(self):
        self.case({LABEL:'P\ud800AIR'},review='SINGLE',bad_keys=(LABEL,))

    def test_B02_invalid_raw_with_pair(self):
        self.case({LABEL:'P\ud800AIR'},task='SKU_PAIR',review='PAIR',bad_keys=(LABEL,))

    def test_B02_invalid_raw_main(self):
        self.case({LABEL:'P\ud800AIR'},task='MAIN',review='SINGLE',bad_keys=(LABEL,),ok=True)

    def test_B02_invalid_raw_missing_review(self):
        self.case({LABEL:'P\ud800AIR'},bad_keys=(LABEL,))

    def test_B01_keys_and_aliases_across_tasks(self):
        keys = (LABEL+'\u200b', '\ufeff'+LABEL, 'sales_unit_\u2060label',
                'Sales_Unit_Label', 'sales_spec', 'salesUnitLabel', 'label',
                'sales_unit_\ud800label')
        for key in keys:
            for task in ('SKU_SINGLE','SKU_PAIR','MAIN'):
                with self.subTest(key=ascii(key),task=task):
                    self.case({key:'PAIR'},task=task,bad_keys=(key,),ok=task=='MAIN')

    def test_B01_ambiguous_even_when_formal_is_verified(self):
        alias = LABEL+'\u200b'
        for task,raw in (('SKU_SINGLE','SINGLE'),('SKU_PAIR','PAIR')):
            for second in ('PAIR','SINGLE'):
                for reverse in (False,True):
                    with self.subTest(task=task,other=second,reverse=reverse):
                        fields = [(LABEL,raw),(alias,second)]
                        result = self.case(dict(reversed(fields) if reverse else fields),
                                           task=task,review=raw,bad_keys=(LABEL,alias))
                        fact = result['facts'][SPEC]
                        self.assertEqual(fact['fact_status'],'CONFLICT')
                        self.assertEqual(fact['raw_value'],raw)
                        for entry in fact['packaging_issues']:
                            self.assertIn(entry,fact['conflicting_sources'])
                            self.assertIn('CONFLICTING_DECLARATIONS',entry['reasons'])

    def test_B01_exact_and_genuinely_absent_controls(self):
        for task,raw,claim,ok in (
                ('SKU_SINGLE',None,ABSENT,True),('SKU_PAIR',None,ABSENT,False),
                ('SKU_SINGLE','SINGLE','SINGLE',True),('SKU_PAIR','PAIR','PAIR',True),
                ('SKU_SINGLE','PAIR',ABSENT,False),('SKU_PAIR','SINGLE','SINGLE',False),
                ('SKU_PAIR','PAIR','SINGLE',False),('SKU_SINGLE','SINGLE','PAIR',False)):
            with self.subTest(task=task,raw=raw,claim=claim if claim!=ABSENT else None):
                result = self.case({LABEL:raw} if raw else {},task=task,review=claim,ok=ok)
                fact = result['facts'][SPEC]
                self.assertNotIn('packaging_issues',fact)
                if raw is None:
                    self.assertEqual(fact['fact_status'],'NOT_PROVIDED')

    def test_B01_unit_count_and_displaced_fields(self):
        for key in ('unit\u200b',COUNT.upper()):
            with self.subTest(key=ascii(key)):
                self.case({key:2},bad_keys=(key,))
        for key in ('packaging\ufeff','SALES_UNIT_LABEL'):
            with self.subTest(key=ascii(key)):
                self.case({},extra={key:{LABEL:'PAIR'}},bad_keys=(key,))

    def test_B02_surrogates_json_and_real_utf8(self):
        # Separate code units so JSON decoders cannot fold two into one scalar.
        all_units = '|'.join(chr(i) for i in range(0xd800,0xe000))
        for index,bad in enumerate(('\ud800', '\udbff', '\udc00', '\udfff',all_units)):
            for task in ('MAIN','SKU_SINGLE','SKU_PAIR'):
                with self.subTest(index=index,task=task):
                    raw = 'P'+bad+'AIR'
                    result = self.case({LABEL:raw},task=task,bad_keys=(LABEL,),ok=task=='MAIN')
                    fact = result['facts'][SPEC]
                    self.assertEqual(fact['presence'],'INVALID')
                    self.assertEqual(fact['raw_value']['encoding'],'JSON_ASCII')
                    self.assertEqual(json.loads(fact['raw_value']['value_json']),raw)

    def test_B02_combinations_and_review_independence(self):
        for key,raw in ((LABEL,'P\u200bAIR'),(LABEL,'\ufeffPAIR'),(LABEL,'PAI\u2060R'),
                        (LABEL,'\ufeffP\udfffA\u200bIR'),(LABEL+'\u200b','\ud800'),
                        (LABEL,{'nested':['\udc00']}),('unit','\ud800'),(COUNT,'\udfff')):
            for task in ('SKU_SINGLE','SKU_PAIR','MAIN'):
                with self.subTest(key=ascii(key),raw=ascii(raw),task=task):
                    result = self.case({key:raw},task=task,review='P\ud800AIR',
                                       bad_keys=(key,),ok=task=='MAIN')
                    fact = result['facts'][SPEC]
                    note = fact['review_issues'][0]
                    self.assertEqual(json.loads(note['entry_json'])[1]['value'],'P\ud800AIR')
                    self.assertEqual(note['source_ref'],result['review_ref'])

    def test_B02_main_never_bypasses_identity_or_color(self):
        for key in (LABEL,LABEL+'\u200b'):
            fields = {key:'\udfffPAIR'}
            for task,owner,color,ok in (('MAIN','P',ABSENT,True),('MAIN','other',ABSENT,False),
                                        ('MAIN_COLOR','P','black',True),('MAIN_COLOR','P','skin',False),
                                        ('MAIN_COLOR','P',ABSENT,False)):
                with self.subTest(key=ascii(key),task=task,owner=owner,color=color if color!=ABSENT else None):
                    result = self.case(fields,task=task,bad_keys=(key,),owner=owner,color=color,ok=ok)
                    if not ok:
                        self.assertIn('product_id' if owner!='P' else 'color',result['blockers'])
            with self.subTest(key=ascii(key),fault='sha'):
                with self.assertRaises(SourceReadError) as fault:
                    self.case(fields,task='MAIN',tamper=True)
                self.assertEqual(fault.exception.code,'SOURCE_SHA_MISMATCH')
            with self.subTest(key=ascii(key),fault='master'):
                with self.assertRaises(core.ProductFactError) as fault:
                    self.case(fields,task='MAIN',wrong_master=True)
                self.assertEqual(fault.exception.code,'SKU_PRODUCT_CONFLICT')

    def test_B02_valid_unicode_exact_no_alias(self):
        raw = '正常标签 🧵'
        result = self.case({LABEL:raw},review=raw,task='MAIN',ok=True)
        fact = result['facts'][SPEC]
        self.assertEqual(fact['raw_value'],raw)
        self.assertNotIn('packaging_issues',fact)
        self.case({LABEL:raw},review=raw,task='SKU_PAIR')
