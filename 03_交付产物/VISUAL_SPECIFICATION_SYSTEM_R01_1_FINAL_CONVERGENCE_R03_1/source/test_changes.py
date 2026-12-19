"""Synthetic R01.1 authority, mutation and restoration probes."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
import unittest

from change_rules import (Sandbox, conflict_check, delta, digest, ABSENT, START,
                          ISO, KEY, COUNT, POS, LIGHT, COLOR, GROUPS)


def before(version):
    tape = Sandbox()
    for _ in range(2, version):
        tape.commit(tape.propose())
    return tape, tape.propose()


def change_value(tape, proposal, key, value):
    # Mimic a caller updating the declared fields and event values together.
    proposal['snapshot']['parameters'][key]['parameter_value'] = value
    proposal.update(delta(tape.read()['snapshot'], proposal['snapshot']))


def service(tape, proposal):
    # Test-only access. No evidence argument is accepted by commit().
    return tape._service[proposal['authorization_ref']]


class RevisionTests(unittest.TestCase):
    def refused(self, tape, draft, why):
        old = tape.history()
        with self.assertRaisesRegex(ValueError, why):
            tape.commit(draft)
        self.assertEqual(old, tape.history())
        self.assertEqual(tape.audit(old), old[-1]['content_sha256'])
        self.assertEqual(tape.diagnostics[-1]['parent_version'], len(old))
        self.assertEqual(tape.diagnostics[-1]['request'], draft)

    def test_VC01_hard_authorized(self):
        tape, p = before(6)
        new = tape.commit(p)
        self.assertEqual(new['changed_parameters'], [POS])
        renew = new['synthetic_evidence']['authorization']['hard_renewals'][POS]
        self.assertEqual(renew['original'], tape.read(5)['snapshot']['parameters'][POS])
        self.assertEqual(renew['new']['parameter_value'], '居中')
        self.assertEqual(renew['new']['constraint_level'], 'HARD')

    def test_VC01_scope_broadened_despite_consistent_event(self):
        tape, p = before(3)
        change_value(tape, p, COLOR, '炭黑')
        self.refused(tape, p, 'SCOPE')

    def test_VC01_scope_reduced(self):
        tape, p = before(4)
        p['snapshot']['parameters'][COLOR] = tape.read()['snapshot']['parameters'][COLOR]
        p.update(delta(tape.read()['snapshot'], p['snapshot']))
        self.refused(tape, p, 'SCOPE')

    def test_VC01_soft_direction_and_basis(self):
        tape, p = before(4)
        new = tape.commit(p)
        basis = new['synthetic_evidence']['authorization']['soft_basis'][COLOR]
        self.assertEqual(basis['original']['parameter_value'], '浅灰')
        self.assertEqual(basis['permitted']['parameter_value'], '米白')
        self.assertEqual(basis['reason'], new['modification_reason'])

    def test_VC01_conflicting_effective_levels(self):
        for a, b in [('HARD', 'SOFT'), ('HARD', 'VARIABLE'), ('SOFT', 'VARIABLE')]:
            with self.subTest(a=a, b=b):
                def row(level, value):
                    return dict(path=ISO, target='SIM-C2', value=value, unit=None, level=level)
                with self.assertRaisesRegex(ValueError, 'CONFLICT:camera.iso'):
                    conflict_check([row(a, 100), row(b, 800)])
                conflict_check([row(a, 800), row(b, 800)])

    def test_VC01_clock_expired(self):
        tape, p = before(2)
        tape._clock = START + timedelta(days=1)
        self.refused(tape, p, 'EXPIRED')

    def test_VC01_wrong_actor(self):
        tape, p = before(2)
        tape._actor = 'OTHER'
        self.refused(tape, p, 'IDENTITY')

    def test_VC01_delete_authorization(self):
        tape, p = before(6)
        del tape._service[p['authorization_ref']]
        self.refused(tape, p, 'MISSING_AUTH')

    def test_VC01_caller_cannot_self_authorize(self):
        tape, p = before(2)
        for key in ('authorized', 'approved', 'actor_role', 'approval_id',
                    'modification_scope', 'confirmed_requirements', 'changed_fields'):
            with self.subTest(key=key):
                self.refused(tape, dict(p, **{key: True}), 'AUDIT')

    def test_VC01_blank_renewal_and_wrong_target(self):
        tape, p = before(6)
        auth = service(tape, p)['authorization']
        hard = auth['hard_renewals'][POS]
        saved = hard['evidence_ref']
        hard['evidence_ref'] = '   '
        self.refused(tape, p, 'AUTH_BINDING')
        hard['evidence_ref'] = saved
        hard['new']['applicability']['target_id'] = 'PRODUCT'
        self.refused(tape, p, 'AUTH_BINDING')

    def test_VC01_missing_renewal(self):
        tape, p = before(6)
        service(tape, p)['authorization']['hard_renewals'].clear()
        self.refused(tape, p, 'AUTH_BINDING')

    def test_VC01_both_downgrades_denied(self):
        tape, _ = before(6)
        for weaker in ('SOFT', 'VARIABLE'):
            p = tape.propose()
            p['snapshot']['parameters'][POS]['constraint_level'] = weaker
            p.update(delta(tape.read()['snapshot'], p['snapshot']))
            self.refused(tape, p, 'HARD')

    def test_VC01_soft_basis_missing(self):
        tape, p = before(4)
        service(tape, p)['authorization']['soft_basis'].clear()
        self.refused(tape, p, 'AUTH_BINDING')

    def test_VC02_confirmed_list_cannot_be_emptied_on_main_light(self):
        tape, p = before(3)
        p['snapshot']['confirmed_requirements'].clear()
        self.refused(tape, p, 'PROTECTED:confirmed_requirements')
        self.assertEqual(tape.read()['snapshot']['confirmed_requirements'], [COUNT, POS])

    def test_VC02_delete_hard_and_change_version(self):
        tape, p = before(2)
        del p['snapshot']['parameters'][COUNT]
        self.refused(tape, p, 'HARD')
        p = tape.propose()
        p['snapshot']['spec_version'] = 'R01.2'
        self.refused(tape, p, 'PROTECTED:spec_version')

    def test_VC02_deletion_reports_and_legitimate_add_remove(self):
        tape, p = before(3)
        del p['snapshot']['parameters'][COLOR]
        p.update(delta(tape.read()['snapshot'], p['snapshot']))
        self.refused(tape, p, 'SCOPE')
        tape, p = before(10)
        self.assertEqual(tape.commit(p)['after_values'][COLOR], ABSENT)
        self.assertEqual(tape.commit(tape.propose())['before_values'][COLOR], ABSENT)

    def test_VC02_new_reference_cannot_replace_hard_or_clear_locks(self):
        tape, p = before(5)
        change_value(tape, p, COUNT, 3)
        self.refused(tape, p, 'SCOPE')
        p = tape.propose()
        p['snapshot']['confirmed_requirements'] = []
        self.refused(tape, p, 'PROTECTED:confirmed_requirements')

    def test_VC02_A_plus_A(self):
        tape, p = before(5)
        p['snapshot']['references'] = tape.read()['snapshot']['references'] * 2
        self.refused(tape, p, 'DUPLICATE_ID')

    def test_VC03_group_reviews(self):
        tape, p = before(4)
        pre = service(tape, p)['precheck']
        self.assertEqual(set(pre['groups']), set(GROUPS))
        self.assertEqual(pre['groups']['camera']['affected'], [])
        self.assertIn(COLOR, pre['groups']['color']['affected'])
        del pre['groups']['camera']
        self.refused(tape, p, 'RECHECK')

    def test_VC03_wrong_review_target(self):
        tape, p = before(4)
        service(tape, p)['precheck']['groups']['lighting']['version'] = 3
        self.refused(tape, p, 'RECHECK')

    def test_VC03_unknown_event(self):
        tape, p = before(4)
        p['event'] = 'STYLE_WITHOUT_REVIEW'
        self.refused(tape, p, 'UNKNOWN_ACTION')

    def test_VC03_fact_instruction_in_style_text(self):
        tape, p = before(4)
        change_value(tape, p, COLOR, '米白且将商品改红并修改结构')
        self.refused(tape, p, 'OUTSIDE_PLAN')

    def test_VC03_wrong_fact_receipt(self):
        tape, p = before(4)
        service(tape, p)['precheck']['fact_refs'] = ['OTHER']
        self.refused(tape, p, 'FACT_CHECK')

    def test_VC05_restore_unused_configuration(self):
        tape, p = before(8)
        old = tape.history()
        new = tape.commit(p)
        self.assertEqual((new['version'], new['parent_version'], new['restore_from']), (8, 7, 6))
        self.assertEqual(new['snapshot'], tape.read(6)['snapshot'])
        self.assertEqual(new['changed_parameters'], [])
        self.assertTrue(tape.read(7)['snapshot']['defaults'])
        self.assertEqual(tape.history()[:-1], old)
        self.assertNotEqual(new['authorization_ref'], tape.read(6)['authorization_ref'])

    def test_VC05_restore_across_images(self):
        tape, p = before(9)
        old = tape.history()
        new = tape.commit(p)
        self.assertEqual((new['parent_version'], new['restore_from']), (8, 2))
        self.assertEqual(new['snapshot'], tape.read(2)['snapshot'])
        self.assertIn(POS, new['synthetic_evidence']['authorization']['hard_renewals'])
        self.assertNotEqual(new['reference_versions'], tape.read(8)['reference_versions'])
        self.assertEqual(tape.history()[:-1], old)
        self.assertEqual(new['synthetic_evidence']['precheck']['version'], 9)

    def test_VC05_wrong_restore_source_and_action(self):
        tape, p = before(8)
        self.refused(tape, dict(p, restore_from=0), 'UNKNOWN_VERSION')
        self.refused(tape, dict(p, restore_from=2), 'RESTORE_TARGET')
        self.refused(tape, dict(p, event='CONFIG'), 'RESTORE_ACTION')
        self.refused(tape, dict(p, restore_from=7), 'RESTORE_SOURCE')

    def test_VC05_old_grant_and_recheck_refused(self):
        tape, p = before(9)
        old = tape.read(2)['synthetic_evidence']
        service(tape, p)['precheck'] = old['precheck']
        self.refused(tape, p, 'RECHECK')
        tape._service[p['authorization_ref']] = old
        self.refused(tape, p, 'AUTH_SCOPE')

    def test_VC05_restore_revoked(self):
        tape, p = before(9)
        service(tape, p)['authorization']['revoked'] = True
        self.refused(tape, p, 'REVOKED')

    def test_VC05_stale_observation_receipt(self):
        tape, p = before(9)
        service(tape, p)['precheck']['observation'] = tape.read(2)['synthetic_evidence']['precheck']['observation']
        self.refused(tape, p, 'RECHECK')

    def test_VC06_pending_or_self_confirmed(self):
        tape, p = before(2)
        self.refused(tape, dict(p, approval_status='CONFIRMED'), 'SELF_APPROVAL')
        service(tape, p)['confirmations'][0]['status'] = 'PENDING'
        self.refused(tape, p, 'NOT_CONFIRMED')

    def test_VC06_confirmed_conflict(self):
        tape, p = before(6)
        grants = service(tape, p)['confirmations']
        grants.append(dict(grants[0], subject_sha256='0'*64))
        self.refused(tape, p, 'CONFIRMATION_CONFLICT')

    def test_VC06_missing_event_wrong_time_and_reuse(self):
        tape, p = before(6)
        self.refused(tape, {}, 'AUDIT')
        self.refused(tape, dict(p, modification_reason=''), 'OUTSIDE_PLAN')
        self.refused(tape, dict(p, created_at=START.isoformat()), 'CHRONOLOGY')
        self.refused(tape, dict(p, version=3), 'VERSION')
        self.refused(tape, dict(p, parent_version=3), 'STALE_PARENT')

    def test_VC06_adjacent_rewrites_and_read_copies(self):
        tape, _ = before(4)
        records = tape.history()
        records[0]['snapshot']['parameters'][ISO]['parameter_value'] = 200
        records[1]['before_values'][ISO]['parameter_value'] = 200
        for idx, row in enumerate(records):
            if idx:
                row['parent_sha256'] = records[idx - 1]['content_sha256']
            del row['content_sha256']
            row['content_sha256'] = digest(row)
        with self.assertRaisesRegex(ValueError, 'HISTORY'):
            tape.audit(records)
        with self.assertRaisesRegex(ValueError, 'MISSING_RECORD'):
            tape.audit(records[:1])
        self.assertEqual(tape.read(1)['snapshot']['parameters'][ISO]['parameter_value'], 100)

    def test_VC06_same_parent_serialized(self):
        tape, p = before(2)

        def attempt(_):
            try:
                return tape.commit(p)['version']
            except ValueError as exc:
                return str(exc)

        with ThreadPoolExecutor(2) as workers:
            results = list(workers.map(attempt, range(2)))
        self.assertCountEqual(results, [2, 'STALE_PARENT'])
        self.assertEqual(len(tape.history()), 2)


def mode_test(version, mode, keys, test):
    def check(self):
        tape, p = before(version)
        self.assertEqual(p['event'], mode)
        old = tape.history()
        if test == 'positive':
            new = tape.commit(p)
            self.assertEqual(new['changed_parameters'], sorted(keys))
            self.assertEqual(tape.history()[:-1], old)
            a, b = old[-1]['snapshot'], new['snapshot']
            for field in ('confirmed_requirements', 'fact_refs', 'context', 'spec_version', 'defaults'):
                self.assertEqual(a[field], b[field])
            for key in a['parameters'].keys() - set(keys):
                self.assertEqual(a['parameters'][key], b['parameters'][key])
            if mode == 'REFERENCE':
                self.assertEqual([v['reference_versions'][0]['reference_id'] for v in (old[-1], new)],
                                 ['A', 'B'])
            else:
                self.assertEqual(a['references'], b['references'])
            if mode == 'SINGLE':
                self.assertEqual([s['parameters'][ISO]['parameter_value'] for s in (a, b)], [100, 800])
            if mode == 'LOCAL':
                self.assertEqual([s['parameters'][KEY]['parameter_value'] for s in (a, b)], ['左前方', '右前方'])
            new.clear()
            self.assertEqual(tape.read()['version'], version)
        elif test == 'unauthorized':
            p['snapshot']['fact_refs'] = ['FAKE']
            self.refused(tape, p, 'PROTECTED:fact_refs')
        elif test == 'malformed':
            del p['before_values']
            self.refused(tape, p, 'AUDIT')
        else:
            service(tape, p)['authorization']['revoked'] = True
            self.refused(tape, p, 'REVOKED')
    return check


for _version, _mode, _keys in [(2, 'SINGLE', [ISO]), (3, 'LOCAL', [KEY]),
                               (4, 'STYLE', [COLOR, 'composition.background', 'lighting.color_temperature']),
                               (5, 'REFERENCE', [LIGHT])]:
    for _test in ('positive', 'unauthorized', 'malformed', 'revoked'):
        _id = 'VC03' if _mode == 'STYLE' else 'VC02'
        setattr(RevisionTests, f'test_{_id}_{_mode}_{_test}', mode_test(_version, _mode, _keys, _test))


def binding_test(field, invalid):
    def check(self):
        tape, p = before(3)
        service(tape, p)['authorization'][field] = invalid
        self.refused(tape, p, 'AUTH_BINDING|IDENTITY|REVOKED')
    return check


for _field, _bad in [('scope', [COLOR]), ('version', 1), ('issuer', 'CALLER'),
                     ('active', False), ('original_confirmation', '0'*64),
                     ('object', {'task_id': 'WRONG'}), ('parent_sha256', '0'*64)]:
    setattr(RevisionTests, 'test_VC01_binding_' + _field, binding_test(_field, _bad))


if __name__ == '__main__':
    unittest.main()
