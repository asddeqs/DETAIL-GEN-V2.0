"""Synthetic version-to-handoff consistency checks. Never transmits any record."""
from copy import deepcopy
import unittest
import change_rules as revisions
import handoff_rules as handoff
from param_rules import validate
from profile_rules import catalog, require, same, BASE_FILE, PROFILE_VERSION, profile
from ref_rules import verify_active


def reviewed_values(book, entry):
    # A trusted immutable log is an independent input, not part of the proposed row.
    book.audit(book.history())
    require(same(entry,book.read()) and entry['approval_status']=='CONFIRMED','NOT_CURRENT')
    evidence = entry['synthetic_evidence']
    approval = evidence['confirmations'][0]
    check = evidence['precheck']
    require(check['subject_sha256']==approval['subject_sha256'] and
            check['version']==approval['version']==entry['version'],'RECHECK')
    snap = entry['snapshot']
    require(snap['fact_refs']==check['fact_refs'] and
            snap['context']==evidence['authorization']['object'],'SCOPE')
    verify_active(snap['references'], [v['reference_id'] for v in entry['reference_versions']])
    fields = set(catalog(BASE_FILE)['parameter_fields'])
    rules = profile(snap['context']['production_line'])
    rows = []
    for path, value in snap['parameters'].items():
        require(set(value)==fields and path in rules['inherited_parameters']
                and value['profile_version']==PROFILE_VERSION and
                value['profile_id']==rules['profile_id'],'INSTANCE')
        target = value['applicability']['target_id']
        require(value['applicability']==dict(snap['context'],target_id=target),'TARGET')
        validate(path, value['parameter_value'], value['parameter_unit'])
        rows.append(handoff.item(path,target,value['parameter_value'],value['parameter_unit'],
                    'variable',value['constraint_level'],value['evidence_status'],value['evidence_ref']))
    handoff.check_claims(rows,'PRECHECK')
    return rows


class LinkedChecks(unittest.TestCase):
    def test_VI01_actual_fixture_revisions_and_history(self):
        book = revisions.Sandbox()
        for i in range(2,13):
            parent = book.read()
            candidate = book.propose()
            with self.assertRaisesRegex(ValueError,'NOT_CURRENT'):
                reviewed_values(book,candidate)
            accepted = book.commit(candidate)
            rows = reviewed_values(book,accepted)
            self.assertEqual(len(rows),len(accepted['snapshot']['parameters']))
            with self.assertRaisesRegex(ValueError,'NOT_CURRENT'):
                reviewed_values(book,parent)
            stale = deepcopy(accepted)
            stale['synthetic_evidence']['precheck']['version'] = i-1
            with self.assertRaisesRegex(ValueError,'NOT_CURRENT'):
                reviewed_values(book,stale)

    def test_VI02_linked_permission_and_evidence(self):
        book = revisions.Sandbox()
        for i in range(2,6):
            accepted = book.commit(book.propose())
            rows = reviewed_values(book,accepted)
            for row in rows:
                p = accepted['snapshot']['parameters'][row['path']]
                self.assertEqual((row['constraint_level'],row['target'],row['evidence_status'],row['evidence_ref']),
                    (p['constraint_level'],p['applicability']['target_id'],p['evidence_status'],p['evidence_ref']))
            with self.assertRaisesRegex(ValueError,'EXPANDED:CONFLICT'):
                handoff.check_claims(rows+[dict(next(x for x in rows if x['path']=='camera.iso'),
                                               value=100,origin='fixed')],'EXPANDED')
