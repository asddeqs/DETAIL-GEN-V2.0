"""R01.1 offline reference and evidence fixtures. No production trust or image analysis."""
import hashlib
import json
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROFILE = 'CAROUSEL_VISUAL_PROFILE'


def require(ok, code):
    if not ok:
        raise ValueError(code)


def _read(path, expected):
    data = (ROOT / path).read_bytes()
    require(hashlib.sha256(data).hexdigest() == expected, 'FIXTURE_CHANGED')
    return json.loads(data)


_LEDGER = _read('reference_fixtures/ledger.json',
                'bf5fb376fce5387e0dd9760d7c4e50c34d9e5afb68c38051f2254d8b80a19a7d')
_MATRIX = _read('REFERENCE_INHERITANCE_MATRIX.json',
                '73cdb53fd57650281f3d1925f37acf14614d9ee39560949667c879e4e0b08495')
_RULES = {row['parameter_path']: row for row in _MATRIX['parameters']}


def manifest(key):
    require(type(key) is str and key in _LEDGER['images'], 'UNKNOWN_REFERENCE')
    return deepcopy(_LEDGER['images'][key])


def claim(key):
    require(type(key) is str and key in _LEDGER['evidence'], 'EVIDENCE_NOT_FOUND')
    return deepcopy(_LEDGER['evidence'][key]['claim'])


def quality(key):
    return claim(key + '-LIGHT')['parameter_value']


def _verify_item(candidate, task_id, profile):
    require(type(candidate) is dict, 'REFERENCE_SHAPE')
    image = manifest(candidate.get('reference_id'))
    require(type(candidate.get('file_size')) is int and candidate == image, 'REFERENCE_MISMATCH')
    require(profile == image['applicable_profile'], 'WRONG_PROFILE')
    require(image['approval_status'] == 'SYNTHETIC_AUTHORIZED', 'REFERENCE_DENIED')
    require(type(task_id) is str, 'TASK_SCOPE')
    grant = _LEDGER['grants'].get(task_id, {}).get(image['reference_id'])
    require(grant == [image['file_sha256'], image['version'], image['reference_role']], 'TASK_SCOPE')
    # Read the fixture's known path only, never an arbitrary user-supplied path.
    path = ROOT / image['original_path_or_uri']
    try:
        require(path.resolve().parent == (ROOT / 'reference_fixtures').resolve()
                and not path.is_symlink(), 'PATH')
        data = path.read_bytes()
    except OSError as exc:
        raise ValueError('MISSING_MEDIA') from exc
    require(data and len(data) == image['file_size'], 'FILE_SIZE')
    require(hashlib.sha256(data).hexdigest() == image['file_sha256'], 'FILE_SHA')
    return image


def verify_active(images, expected, *, task_id='SIM-TASK', profile=PROFILE):
    require(type(images) is list and type(expected) is list and expected, 'REFERENCE_LIST')
    ids, digests, roles = [], set(), []
    for submitted in images:
        item = _verify_item(submitted, task_id, profile)
        require(item['reference_id'] not in ids, 'DUPLICATE_ID')
        require(item['file_sha256'] not in digests, 'DUPLICATE_CONTENT')
        ids.append(item['reference_id'])
        digests.add(item['file_sha256'])
        roles.append(item['reference_role'])
    require(len(ids) == len(expected), 'REFERENCE_COUNT')
    require(ids == expected, 'REFERENCE_ORDER_OR_ID')
    require(roles in (['LIGHT'], ['LIGHT', 'COMPOSITION']), 'REFERENCE_ROLE')
    return ids


def verify_reference_change(old, new, expected_old, expected_new, *,
                            task_id='SIM-TASK', profile=PROFILE):
    """expected_* come from the independent authorized plan, not the submitted change."""
    prior = verify_active(old, expected_old, task_id=task_id, profile=profile)
    current = verify_active(new, expected_new, task_id=task_id, profile=profile)
    # Only the light reference changes in these approved synthetic plans.
    require(old[0]['file_sha256'] != new[0]['file_sha256'], 'SAME_CONTENT')
    require((prior[0], current[0]) in (('A', 'B'), ('B', 'A'))
            and prior[1:] == current[1:], 'REPLACEMENT_PLAN')


def verify_claim(path, row, active_ids, *, revision='v04', effective=False, prior=None):
    """Check one selected target and its source. active_ids are from a verified reference set."""
    from param_rules import validate

    require(type(path) is str and path in _RULES, 'PARAMETER')
    rule = _RULES[path]
    require(rule['evidence_required'] != 'FACT_BINDING', 'FACT_READ_ONLY')
    require(type(row) is dict and row.keys() == claim('A-LIGHT').keys(), 'FIELDS')
    require(row['parameter_id'] == rule['parameter_id'], 'PARAMETER_ID')
    ctx = row['applicability']
    require(type(ctx) is dict and set(ctx) == set(_LEDGER['context']) | {'target_id'}
            and all(ctx[k] == v for k, v in _LEDGER['context'].items())
            and type(ctx['target_id']) is str and ctx['target_id'].strip()
            and row['profile_id'] == PROFILE and row['profile_version'] == _LEDGER['profile_version']
            and row['default_status'] == 'NONE', 'CLAIM_SCOPE')
    require(row['constraint_level'] in ('HARD', 'SOFT', 'VARIABLE'), 'LEVEL')
    state, ref = row['evidence_status'], row['evidence_ref']
    if state == 'UNSPECIFIED':
        require(all(row[k] is None for k in (
            'parameter_value', 'parameter_unit', 'source_type', 'evidence_ref')), 'INVENTED')
        require(not effective and row['constraint_level'] != 'HARD', 'NO_EVIDENCE')
        return
    require(state in ('OBSERVED', 'DECLARED', 'INFERRED'), 'EVIDENCE_STATUS')
    if state == 'OBSERVED':
        require(rule['reobserve'], 'NOT_FROM_APPEARANCE')
    require(type(ref) is str and ref.strip() and ref in _LEDGER['evidence'], 'EVIDENCE_NOT_FOUND')
    item = _LEDGER['evidence'][ref]
    require(item['path'] == path and revision in item['valid_revisions'], 'EVIDENCE_SCOPE')
    require(item['locator'].strip() and item['claim'] == row, 'EVIDENCE_MISMATCH')
    validate(path, row['parameter_value'], row['parameter_unit'])
    if state == 'DECLARED':
        require(row['source_type'] in ('USER', 'TASK'), 'DECLARATION_SOURCE')
        if prior is not None or 'confirmed_from' in item:
            require(type(prior) is dict and item.get('confirmed_from') == {
                'evidence_ref': prior.get('evidence_ref'), 'parent_version': 'v04',
                'revision': revision, 'claim': prior}, 'CONFIRMATION_LINEAGE')
            require(prior == claim('A-FOCAL') and prior['evidence_status'] == 'INFERRED',
                    'CONFIRMATION_SOURCE')
    else:
        source = item['reference_id']
        require(type(active_ids) is list and source in active_ids, 'OLD_REFERENCE')
        verify_active([manifest(key) for key in active_ids], active_ids, task_id=ctx['task_id'])
        image = _verify_item(manifest(source), ctx['task_id'], PROFILE)
        require((item['version'], item['file_sha256']) == (image['version'], image['file_sha256']),
                'REFERENCE_VERSION')
        require(row['constraint_level'] != 'HARD', 'NO_DECLARATION')
    if effective or row['constraint_level'] == 'HARD':
        require(state != 'INFERRED' and item['confirmation'] == 'SYNTHETIC_CONFIRMED',
                'CONFIRMATION_REQUIRED')


def _unknown(row):
    cleared = deepcopy(row)
    cleared.update(parameter_value=None, parameter_unit=None, evidence_status='UNSPECIFIED',
                   evidence_ref=None, source_type=None)
    return cleared


def replacement_fixture(confirm=False):
    """Compact v04-v05 synthetic replay with a grant for B and inherited declarations."""
    old = {_LEDGER['evidence'][k]['path']: claim(k) for k in
           ('A-LIGHT', 'A-FOCAL', 'USER-COUNT', 'USER-POS', 'TASK-BG')}
    new = deepcopy(old)
    new['lighting.light_quality'] = claim('B-LIGHT')
    new['camera.focal_length'] = (claim('USER-FOCAL') if confirm
                                  else _unknown(old['camera.focal_length']))
    return old, new


def replace_claims(old, new, old_images, new_images, *, include_composition=False):
    """Compare a submitted v04-v05 transition against this fixture's original v04."""
    suffix = ['C'] if include_composition else []
    verify_reference_change(old_images, new_images, ['A'] + suffix, ['B'] + suffix)
    baseline, _ = replacement_fixture()
    require(type(old) is dict and old == baseline and type(new) is dict
            and old.keys() == new.keys(), 'ORIGINAL_SET')
    report = {'parent_version': 'v04', 'version': 'v05', 'scope': 'SYNTHETIC_ONLY',
              'reason': '替换光质参考，保留用户要求', 'old': deepcopy(old_images),
              'new': deepcopy(new_images), 'affected': [], 'preserved_hard': [],
              'inherited_soft': [], 'reconfirm': [], 'reobserved': []}
    for path, before in old.items():
        after = new[path]
        require(type(after) is dict, 'FIELDS')
        verify_claim(path, before, ['A'] + suffix)
        if before['constraint_level'] == 'HARD':
            require(before == after, 'KEEP_HARD')
            report['preserved_hard'].append(path)
        elif before['evidence_status'] == 'DECLARED':
            require(before == after, 'KEEP_DECLARED')
            report['inherited_soft'].append(path)
        elif before['evidence_status'] == 'OBSERVED':
            require(after.get('evidence_status') == 'OBSERVED', 'REOBSERVE')
            report['reobserved'].append(path)
        elif before['evidence_status'] == 'INFERRED':
            report['reconfirm'].append(path)
            require(after == _unknown(before) or after.get('evidence_status') == 'DECLARED',
                    'STALE_ESTIMATE')
        promote = before['evidence_status'] == 'INFERRED' and after.get('evidence_status') == 'DECLARED'
        verify_claim(path, after, ['B'] + suffix, revision='v05', prior=before if promote else None,
                     effective=after.get('evidence_status') != 'UNSPECIFIED')
        if after != before:
            report['affected'].append(path)
    return report
