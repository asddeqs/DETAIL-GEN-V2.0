"""R07. Task gate decisions from exact UTF-8 JSON files, including escaped code units."""
from dataclasses import asdict
import json
import os
from pathlib import Path

from ecommerce_visual.product_facts import core, task_facts as tf
from ecommerce_visual.repositories.product.reader import SourceReadError
from test_product_repository import ProductFixture
import test_product_fact_core as legacy

INVALID = 'INVALID_REVIEW_EVIDENCE'
MET = 'FACT_REQUIREMENTS_MET'
SPEC = 'sales_spec'
ABSENT = object()


class EvidenceCases(ProductFixture):
    reader = legacy.ProductFactCoreTests.reader
    read = legacy.ProductFactCoreTests.read

    def setUp(self):
        super().setUp()
        self.out = Path(os.environ.get('PC01_OUT', self.root)) / self._testMethodName
        self.out.mkdir()
        self.build()
        self.view = self.read()
        self.master = asdict(self.master_refs['master_0.json'])
        self.number = 0

    def case(self, name=SPEC, value='PAIR', *, task='SKU_SINGLE', declared=SPEC,
             raw=ABSENT, count=1, second=ABSENT, owner='P', invalid=True,
             ok=False, malformed=False, wrong_review=False, corrupt=False):
        self.number += 1
        folder = self.out / str(self.number)
        folder.mkdir()
        package = dict(unit='piece',pieces_per_sales_unit=count)
        if raw is not ABSENT:
            package['sales_unit_label'] = raw
        sku = dict(mode='SYNTHETIC_TEST_ONLY', version=tf.PARTIAL, product_id='P',sku_id='S',
                   master_ref=self.master, task_scope=None, color='black', packaging=package)
        partial = asdict(self.ref('partial.json',sku,tf.PARTIAL))

        def claim(field, item):
            return dict(attribute=field, value=item, applicable=True, method='DOCUMENT_REVIEW',
                        source_ref=self.master if field=='product_id' else partial)
        attrs = {key:claim(key,item) for key,item in
                 [('product_id',owner),('sku_id','S'),('pieces_per_sales_unit',count)]}
        if name is not ABSENT:
            attrs[name] = [value] if malformed else claim(declared,value)
        if second is not ABSENT:
            attrs[SPEC] = claim(SPEC,second)
        review = dict(mode='SYNTHETIC_TEST_ONLY', version=tf.REVIEW, product_id='Q' if wrong_review else 'P',
                      sku_id='S', task_scope=None, source_digest=self.view.source.digest, task=task,
                      partial_sku_ref=partial, attributes=attrs)
        original = json.dumps(review, ensure_ascii=True, separators=(',',':')).encode('ascii')
        ref = self.ref('review.json',original,tf.REVIEW)
        gate = tf.TaskFactRequirements(frozenset([ref]))
        if corrupt:
            (self.root/'review.json').write_bytes(original + b' ')
        for path in self.root.glob('*'):
            if path.is_file():
                (folder/path.name).write_bytes(path.read_bytes())
        expected = 'SOURCE_SHA_MISMATCH' if corrupt else 'TASK_REVIEW_MISMATCH' if wrong_review else MET if ok else 'BLOCKED'
        (folder/'expected.json').write_text(json.dumps(dict(task=task,decision=expected,
                 invalid=invalid,original_ref=asdict(ref))),encoding='utf8')
        try:
            result = gate.evaluate(self.view,task,sku_id='S',review_ref=ref)
        except Exception as exc:
            (folder/'error.json').write_text(json.dumps(dict(type=type(exc).__name__,
                       code=getattr(exc,'code',None),message=str(exc)),ensure_ascii=True),encoding='ascii')
            raise
        # Both escaped JSON logging and ordinary UTF-8 audit export must be safe.
        buf = json.dumps(result,ensure_ascii=True).encode('ascii')
        (folder/'decision.json').write_bytes(buf)
        self.assertEqual(tf.strict_json(buf),result)
        encoded = tf.canonical(result)
        self.assertEqual(tf.strict_json(encoded),result)
        self.assertEqual(result['decision'],expected)
        self.assertFalse(result['generation_authorized'] or result['production_ready'])
        self.assertEqual(result['review_ref'],asdict(ref))
        if invalid:
            if task.startswith('SKU_'):
                self.assertEqual(result['blockers'][SPEC],INVALID)
            elif ok:
                self.assertFalse(result['blockers'])
            spec = result['facts'][SPEC]
            self.assertIn(spec['fact_status'],('UNVERIFIED','CONFLICT'))
            self.assertIsNone(spec['normalized_value'])
            self.assertEqual(spec['evidence_ref'],asdict(ref))
            issues = spec['review_issues']
            self.assertEqual(issues[0]['code'],INVALID)
            self.assertEqual(issues[0]['source_ref'],asdict(ref))
            pairs = [json.loads(row['entry_json']) for row in issues]
            self.assertIn([name,attrs[name]],pairs)
            if second is not ABSENT:
                self.assertEqual(spec['fact_status'],'CONFLICT')
                self.assertIn([SPEC,attrs[SPEC]],pairs)
                self.assertTrue(spec['conflicting_sources'])
        return result

    def test_B01_zero_width_key(self):
        self.case('sales_spec\u200b','P\u200bAIR')

    def test_B02_lone_surrogate_single(self):
        self.case(value='P\ud800AIR')

    def test_B02_lone_surrogate_main(self):
        self.case(value='P\ud800AIR',task='MAIN',ok=True)

    def test_B01_hidden_and_noncanonical_names(self):
        for name in ('\ufeffsales_spec','sales_\u2060spec','SALES_SPEC','Sales_Spec',
                     'sales_spec ','sales_unit_label','opaque_alias'):
            with self.subTest(name=ascii(name)):
                self.case(name)

    def test_B01_invalid_inner_declaration_and_alias(self):
        for name,declared in [(SPEC,'sales_spec\u200b'),(SPEC,None),(SPEC,17),
                              (SPEC,['sales_spec']),('other','other'),('color',SPEC)]:
            with self.subTest(name=name,declared=ascii(declared)):
                self.case(name,declared=declared)

    def test_B01_unknown_name_types_at_contract_boundary(self):
        # JSON object keys are strings. Exercise non-string keys at the
        # in-memory boundary and invalid literal keys via the real parser.
        ref = self.ref('test_review.json',dict(version=tf.REVIEW),tf.REVIEW)
        for name in (None,False,123):
            with self.subTest(name=name):
                item = dict(attribute=SPEC,value='PAIR')
                usable,issues = tf._review_fields({name:item},ref)
                self.assertFalse(usable)
                self.assertEqual(json.loads(issues[SPEC][0]['entry_json']),[name,item])
        with self.assertRaises(SourceReadError):
            tf.strict_json(b'{"attributes":{7:1}}')
        with self.assertRaises(SourceReadError):
            tf.strict_json(b'{"attributes":{"sales_spec":1,"sales_spec":2}}')

    def test_B01_duplicate_sales_declarations(self):
        for alias,claim in [('sales_spec\u200b','PAIR'),('SALES_SPEC','SINGLE'),('alias','P\udfffAIR')]:
            with self.subTest(alias=ascii(alias)):
                self.case(alias,claim,raw='SINGLE',second='SINGLE')

    def test_B01_valid_missing_and_bidirectional_controls(self):
        for label,count,task,ok in [('SINGLE',1,'SKU_SINGLE',True),('PAIR',2,'SKU_PAIR',True),
                                   ('PAIR',1,'SKU_SINGLE',False),('SINGLE',2,'SKU_PAIR',False),
                                   (ABSENT,1,'SKU_SINGLE',True),(ABSENT,2,'SKU_PAIR',False)]:
            with self.subTest(label=label if label is not ABSENT else 'ABSENT',task=task):
                result = self.case(value=label,raw=label,name=SPEC if label is not ABSENT else ABSENT,
                                   count=count,task=task,ok=ok,invalid=False)
                fact = result['facts'][SPEC]
                self.assertNotIn('review_issues',fact)
                if label is ABSENT:
                    self.assertEqual(fact['fact_status'],'NOT_PROVIDED')
                    self.assertIsNone(fact['evidence_ref'])

    def test_B01_invalid_keys_isolated_by_task(self):
        for task in ('MAIN','SKU_PAIR','SKU_SINGLE'):
            with self.subTest(task=task):
                pair = task=='SKU_PAIR'
                self.case('\ufeffsales_spec','PAIR',task=task,raw='PAIR' if pair else ABSENT,
                          count=2 if pair else 1,ok=task=='MAIN')

    def test_B02_one_code_unit_at_a_time(self):
        # Eight subtests, each exercising 256 distinct values at the parser /
        # field-validation boundary, not 2048 separate end-to-end gate calls.
        ref = self.ref('test_review.json',dict(version=tf.REVIEW),tf.REVIEW)
        report = []
        for start in range(0xd800,0xe000,256):
            with self.subTest(first=hex(start)):
                for code in range(start,start+256):
                    raw = ('{"sales_spec":{"attribute":"sales_spec","value":"P\\u%04xAIR"}}'%code).encode('ascii')
                    attrs = tf.strict_json(raw)
                    clean,issues = tf._review_fields(attrs,ref)
                    self.assertFalse(clean)
                    entry = issues[SPEC][0]
                    self.assertEqual(entry['code'],INVALID)
                    self.assertIn('INVALID_UNICODE',entry['reasons'])
                    self.assertEqual(json.loads(entry['entry_json']),[SPEC,attrs[SPEC]])
                    report.append([hex(code),entry['code'],entry['entry_json']])
        (self.out/'range.json').write_text(json.dumps(report,ensure_ascii=True),encoding='ascii')

    def test_B02_surrogate_boundaries_and_combinations(self):
        for claim in ('\ud800PAIR','P\udbffAIR','PA\udc00IR','PAIR\udfff',
                      '\u200b\ud800\ufeffPAIR\u2060','\udc00\ud800','P\u200bAIR','\ufeffPAIR','P\u2060AIR'):
            with self.subTest(claim=ascii(claim)):
                self.case(value=claim,raw='PAIR',count=2,task='SKU_PAIR')

    def test_B02_hidden_name_and_invalid_value(self):
        for task in ('MAIN','SKU_PAIR','SKU_SINGLE'):
            with self.subTest(task=task):
                self.case('sales_\u2060spec','pA\udfff\ufeffIr',task=task,ok=task=='MAIN',
                          raw='PAIR' if task=='SKU_PAIR' else ABSENT,count=2 if task=='SKU_PAIR' else 1)

    def test_B02_invalid_key_or_nested_proof(self):
        for name,claim,bad in [('sales_spec\ud800','PAIR',False),(SPEC,'\udfff',True),
                               (SPEC,dict(status='NOT_APPLICABLE',reason='x\ud800'),False)]:
            with self.subTest(name=ascii(name),claim=ascii(claim)):
                self.case(name,claim,malformed=bad)

    def test_B02_ordinary_unicode_retained(self):
        for value in ('一对装','合法字符 🧦','é'):
            with self.subTest(text=ascii(value)):
                facts = self.case(value=value,task='MAIN',invalid=False,ok=True)['facts']
                self.assertEqual(facts[SPEC]['candidate_evidence'][0]['value'],value)
                self.assertNotIn('review_issues',facts[SPEC])
                self.assertEqual(facts[SPEC]['fact_status'],'CONFLICT')

    def test_B02_main_still_checks_product(self):
        for owner in ('Q','P\ud800'):
            with self.subTest(owner=ascii(owner)):
                result = self.case(value='P\ud800AIR',task='MAIN',owner=owner)
                self.assertIn('product_id',result['blockers'])
                self.assertNotIn(SPEC,result['blockers'])

    def test_B02_invalid_evidence_does_not_bypass_source_checks(self):
        with self.assertRaises(core.ProductFactError) as bad:
            self.case(value='P\ud800AIR',task='MAIN',wrong_review=True)
        self.assertEqual(bad.exception.code,'TASK_REVIEW_MISMATCH')
        with self.assertRaises(SourceReadError) as changed:
            self.case(value='P\ud800AIR',task='MAIN',corrupt=True)
        self.assertEqual(changed.exception.code,'SOURCE_SHA_MISMATCH')
        self.view.verify_current()
