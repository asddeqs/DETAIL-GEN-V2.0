"""R09. Drive file-pinned synthetic partial SKUs through the actual task gate."""
from pathlib import Path
import json
import os

from ecommerce_visual.product_facts import core
from ecommerce_visual.repositories.product.reader import SourceReadError
import test_pc01_r08_sku as prior
from test_product_repository import ProductFixture

LABEL, SPEC, COUNT = prior.LABEL, prior.SPEC, prior.COUNT
DOTTED = 'packaging.'+LABEL
HIDDEN = DOTTED+'\u200b'


class PackageCases(ProductFixture):
    reader = prior.RawCases.reader
    read = prior.RawCases.read
    case = prior.RawCases.case

    def setUp(self):
        super().setUp()
        self.out = Path(os.environ.get('PC01_OUT',self.root))/self._testMethodName
        self.out.mkdir()
        self.build()
        self.view = self.read()
        self.master = prior.asdict(self.master_refs['master_0.json'])
        self.number = 0

    def conflict(self, res, field, required_keys):
        # Re-open the actual files, independently of in-memory decision objects.
        folder = self.out/str(self.number)
        exported = json.loads((folder/'audit.utf8.json').read_bytes().decode('utf8'))
        self.assertEqual(exported,res)
        raw = json.loads((folder/'partial.json').read_bytes())
        fact = exported['facts'][field]
        self.assertEqual(fact['fact_status'],'CONFLICT')
        self.assertEqual(fact['applicability_status'],'CONFLICT')
        self.assertEqual(fact['verification_result'],'CONFLICT')
        self.assertIsNone(fact['normalized_value'])
        names = []
        for item in fact['conflicting_sources']:
            if 'entry_json' not in item:
                continue
            name,value = json.loads(item['entry_json'])
            container = item['container']
            self.assertEqual((raw[container] if container else raw)[name],value)
            self.assertEqual(item['source_ref'],fact['source_ref'])
            self.assertIn('CONFLICTING_DECLARATIONS',item['reasons'])
            names.append(name)
        self.assertTrue(set(required_keys)<=set(names),names)
        self.assertEqual(res['facts']['product_id']['fact_status'],'VERIFIED')
        self.assertEqual(res['facts']['sku_id']['fact_status'],'VERIFIED')

    def test_B01_outer_hidden_no_review(self):
        out = self.case({},extra={HIDDEN:'PAIR'},bad_keys=(HIDDEN,))
        self.conflict(out,COUNT,[COUNT,HIDDEN])

    def test_B01_outer_hidden_with_pair_review(self):
        out = self.case({LABEL:'PAIR'},task='SKU_PAIR',review='PAIR',
                        extra={HIDDEN:'SINGLE'},bad_keys=(HIDDEN,LABEL))
        self.conflict(out,SPEC,[LABEL,HIDDEN])
        self.conflict(out,COUNT,[COUNT,HIDDEN])

    def test_B02_upper_quantity(self):
        key = COUNT.upper()
        out = self.case({key:2})
        self.conflict(out,COUNT,[COUNT,key])

    def test_B02_hidden_quantity_pair(self):
        key = COUNT+'\u2060'
        out = self.case({key:1,LABEL:'PAIR'},task='SKU_PAIR',review='PAIR')
        self.conflict(out,COUNT,[COUNT,key])
        self.assertEqual(out['facts'][SPEC]['fact_status'],'VERIFIED')
        self.assertEqual(out['facts'][SPEC]['normalized_value'],'PAIR')

    def test_B02_hidden_label_contradicts_count(self):
        name = LABEL+'\u200b'
        out = self.case({name:'PAIR'},bad_keys=(name,))
        self.conflict(out,COUNT,[COUNT,name])
        self.conflict(out,SPEC,[COUNT,name])

    def test_B01_dotted_variants(self):
        for key in (DOTTED,'packaging.\ufeffsales_unit_label','packaging.sales_unit_\u2060label',
                    'packaging.sales_\u200dunit_label','PACKAGING.SALES_UNIT_LABEL',
                    'packaging.sales_spec','packaging[sales_unit_label]',
                    'packaging.salesUnitLabel','packaging.\u00adsales_unit_label'):
            with self.subTest(key=ascii(key)):
                out = self.case({},extra={key:'PAIR'},bad_keys=(key,))
                self.conflict(out,COUNT,[COUNT,key])

    def test_B01_outer_and_inner_aliases_both_orders(self):
        alias = '\ufeff'+LABEL
        for rev in (True,False):
            with self.subTest(reverse=rev):
                pack = [(alias,'PAIR'),(LABEL,'SINGLE')]
                out = self.case(dict(reversed(pack) if rev else pack),review='SINGLE',
                                extra={HIDDEN:'PAIR'},bad_keys=(alias,HIDDEN,LABEL))
                self.conflict(out,SPEC,[alias,HIDDEN,LABEL])
                self.conflict(out,COUNT,[alias,HIDDEN,COUNT])

    def test_B02_quantity_at_top_and_repeated(self):
        outer = 'packaging.pieces_per_sales_unit\u200b'
        inner = COUNT+'\u2060'
        out = self.case({inner:3},extra={outer:2})
        self.conflict(out,COUNT,[inner,outer,COUNT])

    def test_B02_unit_variants(self):
        for key in ('unit\u200b','UNIT','packaging.unit\ufeff'):
            with self.subTest(key=ascii(key)):
                fields,extra = ({},{key:'pair'}) if key.startswith('packaging') else ({key:'pair'},None)
                out = self.case(fields,extra=extra)
                self.conflict(out,COUNT,['unit',key,COUNT])

    def test_B02_main_keeps_own_checks(self):
        for task,owner,color,ok in (('MAIN','P',prior.ABSENT,True),('MAIN','other',prior.ABSENT,False),
                                    ('MAIN_COLOR','P','black',True),('MAIN_COLOR','P','skin',False),
                                    ('MAIN_COLOR','P',prior.ABSENT,False)):
            with self.subTest(task=task,owner=owner,color=None if color is prior.ABSENT else color):
                out = self.case({},extra={HIDDEN:'PAIR'},task=task,owner=owner,color=color,ok=ok)
                self.assertEqual(out['facts'][COUNT]['fact_status'],'CONFLICT')
                self.assertIsNone(out['facts'][COUNT]['normalized_value'])
                self.assertNotIn(COUNT,out['blockers'])
                self.assertNotIn(SPEC,out['blockers'])
                if not ok:
                    self.assertIn('product_id' if owner!='P' else 'color',out['blockers'])
        with self.assertRaises(core.ProductFactError) as ctx:
            self.case({},task='MAIN',wrong_master=True,extra={HIDDEN:'PAIR'})
        self.assertEqual(ctx.exception.code,'SKU_PRODUCT_CONFLICT')
        with self.assertRaises(SourceReadError) as ctx:
            self.case({},task='MAIN',tamper=True,extra={HIDDEN:'PAIR'})
        self.assertEqual(ctx.exception.code,'SOURCE_SHA_MISMATCH')

    def test_B02_same_value_never_normalizes_alias(self):
        key = COUNT+'\u200b'
        out = self.case({key:1})
        self.assertIn(out['facts'][COUNT]['fact_status'],('CONFLICT','UNVERIFIED'))
        self.assertIsNone(out['facts'][COUNT]['normalized_value'])

    def test_B02_valid_controls_and_unrelated_facts(self):
        for task,label in (('SKU_SINGLE','SINGLE'),('SKU_PAIR','PAIR')):
            with self.subTest(task=task):
                out = self.case({LABEL:label},task=task,review=label,ok=True)
                for field in (COUNT,SPEC,'product_id','sku_id'):
                    self.assertEqual(out['facts'][field]['fact_status'],'VERIFIED')
        out = self.case({},ok=True)
        self.assertEqual(out['facts'][SPEC]['fact_status'],'NOT_PROVIDED')
        out = self.case({},extra={'packaging_note':'design draft','note':'PAIR'},ok=True)
        self.assertEqual(out['facts'][COUNT]['normalized_value'],1)

    def test_B01_unknown_alias_cannot_replace_absence(self):
        for name in ('packaging.label','packaging.unknown','packaging.mode\u200b'):
            with self.subTest(name=ascii(name)):
                self.case({},extra={name:'PAIR'},bad_keys=(name,))

    def test_B02_escaped_raw_value_and_quantity_conflict(self):
        key = COUNT+'\ufeff'
        for task in ('MAIN','SKU_SINGLE','SKU_PAIR'):
            with self.subTest(task=task):
                raw = 'P\ud800AIR'
                value = 1 if task=='SKU_PAIR' else 2
                out = self.case({key:value,LABEL:raw},task=task,ok=task=='MAIN',
                                review='PAIR' if task=='SKU_PAIR' else 'SINGLE')
                self.conflict(out,COUNT,[COUNT,key])
                self.assertEqual(json.loads(out['facts'][SPEC]['raw_value']['value_json']),raw)
                self.assertIsNone(out['facts'][SPEC]['normalized_value'])
