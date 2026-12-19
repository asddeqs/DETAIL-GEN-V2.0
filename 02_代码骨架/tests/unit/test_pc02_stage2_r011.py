"""Targeted PC02 evidence tests; real synthetic files, no default trust change."""
from decimal import localcontext
import json
import unittest

import test_pc02_stage2 as joint
from ecommerce_visual.product_constraints import evidence, material


class RevisionTests(unittest.TestCase):
    setUp = joint.StageTests.setUp
    create = joint.StageTests.create
    select = joint.StageTests.select
    prepare = joint.StageTests.prepare
    decide = joint.StageTests.decide

    def ratio(self, amounts):
        data = joint.fixture()
        layer = data['materials']['knit']['outer']
        layer['assembly']['members'] = list(amounts)
        layer['shares']['percent'] = amounts
        self.create(master=data)
        return self.prepare('MATERIAL_FEATURE', ratio=True)

    def test_over_100(self):
        plan, claim = self.ratio({'A': 100, 'B': 1})
        for precision in (2, 28):
            with self.subTest(precision=precision), localcontext() as ctx:
                ctx.prec = precision
                self.decide(f'over-{precision}', plan, claim,
                            'LOCK-03:/materials/knit/outer/shares:UNVERIFIED')

    def test_tiny_excess(self):
        plan, claim = self.ratio({'A': 100, 'B': 1e-30})
        for precision in (28, 50):
            with self.subTest(precision=precision), localcontext() as ctx:
                ctx.prec = precision
                self.decide(f'tiny-{precision}', plan, claim,
                            'LOCK-03:/materials/knit/outer/shares:UNVERIFIED')

    def check_marker(self, marker):
        data = joint.fixture()
        data['materials']['knit']['outer']['category'] = marker
        data['component_colors']['knit']['inner'] = marker
        self.create(master=data)
        for task, lock, path in [
                ('MATERIAL_FEATURE', 'LOCK-03', '/materials/knit/outer/category'),
                ('COLOR_DISPLAY', 'LOCK-04', '/component_colors/knit/inner'),
                ('MAIN', 'LOCK-03', '/materials/knit/outer/category')]:
            with self.subTest(task=task):
                rows = self.decide(task, *self.prepare(task), lock+':'+path+':UNVERIFIED')
                for k in set(rows) & {'LOCK-03', 'LOCK-04'}:
                    item = next(f for f in rows[k]['facts'] if f['raw'] == marker)
                    self.assertEqual(item['fact_status'], 'UNVERIFIED')
                    self.assertEqual(item['review'], marker)
                    self.assertEqual(item['source_sha256'], self.ref.sha256)
                    self.assertTrue(item['evidence_sha256'])
                    self.assertEqual(rows[k]['decision'], 'BLOCKED')

    def test_not_provided(self):
        self.check_marker('NOT PROVIDED')

    def test_not_applicable(self):
        self.check_marker('Not Applicable')

    def test_thirds(self):
        plan, claim = self.ratio({'A': 33.3, 'B': 33.3, 'C': 33.4})
        for precision in (1, 2, 28, 50):
            with self.subTest(precision=precision), localcontext() as ctx:
                ctx.prec = precision
                self.decide(f'thirds-{precision}', plan, claim)

    def test_exact_matrix(self):
        cases = [
            ([60, 40], True), ([100, 1], False), ([100, 1e-30], False),
            ([33.3, 33.3, 33.4], True), ([0, 100], False), ([-1, 101], False),
            ([101], False), (['60', 40], False), ([True, 99], False), ([None, 100], False),
            ([[], 100], False), ([{}, 100], False), ([100, 1e-31], False),
            ([100], True), (['NaN', 100], False), ([99, 0.99], False)]
        matrix = []
        for numbers, expected in cases:
            with self.subTest(amounts=numbers):
                for precision in (1, 2, 28, 50):
                    with localcontext() as ctx:
                        ctx.prec = precision
                        amounts = {str(i): v for i, v in enumerate(numbers)}
                        actual = material._shares(dict(basis='LAYER_MASS', unit='%', percent=amounts))
                        matrix.append(dict(input=numbers, precision=precision,
                                           expected=expected, actual=actual))
                        self.assertIs(actual, expected)
        self.assertEqual(material._units('1e-30'), 1)
        for token in ('1e-31', '60.' + '0'*30 + '1', 'NaN', 'Infinity', '1.', '1e999'):
            self.assertIsNone(material._units(token))
        (self.root/'ratios.matrix.json').write_text(json.dumps(matrix), encoding='utf8')

    def test_marker_matrix(self):
        self.create()
        matrix = []
        values = ['UNKNOWN', 'UNVERIFIED', 'NOT_PROVIDED', 'NOT PROVIDED', 'NOT-PROVIDED',
                  'MISSING', 'NOT_APPLICABLE', 'NOT APPLICABLE', 'NOT-APPLICABLE', '',
                  '  ', '\t', 'uNkNoWn', 'not\tprovided', 'Not\u3000Applicable',
                  'not  ProViDed', '\u00a0', 'Not Applicable', 'not\u00a0provided',
                  ' not_applicable ', 'CONFLICT', 'VERIFIED', None, False, 12,
                  dict(status='NOT_APPLICABLE', basis='NOT PROVIDED')]
        for value in values:
            with self.subTest(value=value):
                for path, known in [('/color', 'blue'), ('/materials/knit/outer/category', 'fabric')]:
                    for raw, proof in [(value, value), (value, known), (known, value)]:
                        row = dict(evidence_reference=None, evidence_sha256=None, facts=[], block_reasons=[])
                        item = evidence.compare(row, path, raw, proof, known, self.ctx['master_ref'])
                        matrix.append(dict(path=path, raw=raw, review=proof,
                                           expected='UNVERIFIED', actual=item['fact_status']))
                        self.assertEqual(item['fact_status'], 'UNVERIFIED')
                        self.assertEqual(item['raw'], raw)
                        self.assertIs(type(item['raw']), type(raw))
                        self.assertEqual(item['review'], proof)
                        self.assertTrue(item['raw_present'])
        (self.root/'markers.matrix.json').write_text(json.dumps(matrix), encoding='utf8')

    def test_six_states(self):
        self.create()
        matrix = []
        for raw, proof, ref, status in [
                ('black', 'black', self.ctx['master_ref'], 'VERIFIED'),
                ('black', 'white', self.ctx['master_ref'], 'CONFLICT'),
                (None, None, self.ctx['master_ref'], 'UNVERIFIED'),
                (evidence.ABSENT, 'black', self.ctx['master_ref'], 'NOT_PROVIDED'),
                (joint.NA, joint.NA, self.ctx['master_ref'], 'NOT_APPLICABLE'),
                ('black', 'black', None, 'MISSING')]:
            with self.subTest(status=status):
                row = evidence.decision(self.ctx, 'COLOR_DISPLAY', 'LOCK-04', None)
                item = evidence.compare(row, '/color', raw, proof, 'black', ref)
                matrix.append(dict(expected=status, item=item))
                self.assertEqual(item['fact_status'], status)
                self.assertEqual(item['raw_present'], raw is not evidence.ABSENT)
        (self.root/'states.matrix.json').write_text(json.dumps(matrix), encoding='utf8')

    def test_optional_main(self):
        master = joint.fixture()
        del master['materials']['knit']['outer']['shares']
        master['component_colors']['edge']['other'] = 'NOT PROVIDED'
        self.create(master=master)
        plan, claim = self.prepare('MAIN')
        for packet in (plan, claim):
            del packet['colors']['zones']['edge']['other']
        rows = self.decide('optional', plan, claim)
        self.assertEqual(rows['LOCK-03']['fact_status'], 'VERIFIED')
        self.assertEqual(rows['LOCK-04']['fact_status'], 'VERIFIED')
        claim['colors']['base'] = 'Not Applicable'
        self.decide('necessary', plan, claim, 'LOCK-04:/color:CLAIM_UNVERIFIED')

    def test_source_decimal_lexeme(self):
        master = joint.fixture()
        token = '60.' + '0'*29 + '1'
        data = joint.pc.canonical(master).replace(b'"A":60', b'"A":' + token.encode('ascii'))
        self.create(master=data)
        self.master = master
        plan, claim = self.prepare('MATERIAL_FEATURE', ratio=True)
        row = self.decide('source-token', plan, claim,
                          'LOCK-03:/materials/knit/outer/shares:UNVERIFIED')['LOCK-03']
        facts = {f['attribute']: f for f in row['facts']}
        item = facts['/materials/knit/outer/shares']
        self.assertEqual(item['percent_tokens']['raw']['A'], token)
        self.assertEqual(item['source_sha256'], self.ref.sha256)
        self.assertEqual(facts['/materials/knit/outer/category']['fact_status'], 'VERIFIED')
        self.decide('no-ratio-claim', *self.prepare('MATERIAL_FEATURE'))

    def test_review_decimal_lexeme(self):
        self.create()
        plan, claim = self.prepare('MATERIAL_FEATURE', ratio=True)
        for decimals in (30, 31):
            with self.subTest(decimals=decimals):
                token = '60.' + '0'*(decimals-1) + '1'
                data = joint.pc.canonical(plan).replace(b'"A":60', b'"A":' + token.encode('ascii'))
                row = self.decide(f'review-{decimals}', data, claim,
                                  'LOCK-03:/materials/knit/outer/shares:UNVERIFIED',
                                  task='MATERIAL_FEATURE')['LOCK-03']
                item = next(f for f in row['facts'] if f['attribute']=='/materials/knit/outer/shares')
                self.assertEqual(item['percent_tokens']['review']['A'], token)
                self.assertEqual(item['percent_tokens']['claim']['A'], '60')
                self.assertEqual(item['evidence_sha256'], row['evidence_sha256'])
