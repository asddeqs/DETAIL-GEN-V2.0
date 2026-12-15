"""Offline R01.1 revision contract. Synthetic records only, no service access."""
from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
import json
from threading import RLock

from param_rules import validate
from ref_rules import manifest, quality, verify_reference_change, verify_active, claim, PROFILE

ISO = 'camera.iso'
KEY = 'lighting.key_light_direction'
LIGHT = 'lighting.light_quality'
TEMP = 'lighting.color_temperature'
FILL = 'lighting.fill_light_direction'
COUNT = 'composition.subject_count'
POS = 'composition.subject_position'
SCENE = 'composition.background'
COLOR = 'color.background_color'
GROUPS = ('camera', 'lighting', 'composition', 'color')
START = datetime.fromisoformat('2026-12-12T09:00:00+08:00')
SIM = 'SYNTHETIC_ONLY'
ABSENT = {'absent': True}


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(',', ':'),
                      allow_nan=False).encode('utf-8')


def digest(obj):
    return sha256(encode(obj)).hexdigest()


def require(ok, code):
    if not ok:
        raise ValueError(code)


def same(a, b):
    # JSON type strict equality, including 1 vs true.
    return encode(a) == encode(b)


def conflict_check(claims):
    """Check simultaneously effective instructions, never unused alternatives."""
    from binding_rules import check_effective_claims
    check_effective_claims(claims, 'CHANGE')


def delta(before, after):
    # A missing member is a delete or add, never an ordinary null.
    p, q = before['parameters'], after['parameters']
    paths = sorted(k for k in p.keys() | q.keys()
                   if k not in p or k not in q or not same(p[k], q[k]))
    return dict(changed_parameters=paths,
                before_values={k: p.get(k, ABSENT) for k in paths},
                after_values={k: q.get(k, ABSENT) for k in paths})


def observation(source):
    # Share the synthetic photo and observation value, never the v04/v05 grant.
    return dict(claim(source + '-LIGHT'), evidence_ref='SIM-VIS-01-' + source + '-LIGHT')


def parameter(context, key, value, level, source):
    if key == LIGHT:
        return observation(source)
    target = {KEY: 'KEY', FILL: 'FILL', TEMP: 'KEY', POS: 'PERSON', COUNT: 'PERSON'}
    return dict(parameter_id=key.split('.')[1], parameter_value=value,
                parameter_unit='K' if key == TEMP else None, constraint_level=level,
                evidence_status='DECLARED',
                evidence_ref=source, source_type='USER',
                profile_id='CAROUSEL_VISUAL_PROFILE', profile_version=claim('A-LIGHT')['profile_version'],
                applicability=dict(context, target_id=target.get(key, 'FRAME')), default_status='NONE')


def initial():
    context = dict(task_id='SIM-TASK', product_id='SIM-P1',
                   production_line='CAROUSEL', image_slot_id='SIM-C2')
    source = manifest('A')
    fields = [(ISO, 100, 'VARIABLE'), (KEY, '左前方', 'VARIABLE'),
              (LIGHT, quality('A'), 'SOFT'), (TEMP, '5000', 'SOFT'),
              (FILL, '右下方', 'VARIABLE'), (COUNT, 1, 'HARD'), (POS, '靠左', 'HARD'),
              (SCENE, '力量训练室', 'SOFT'), (COLOR, '浅灰', 'SOFT')]
    return dict(spec_version='R01.1', context=context,
                confirmed_requirements=[COUNT, POS],
                fact_refs=['SIM-FACT-P1'], references=[source], defaults={},
                parameters={k: parameter(context, k, v, level,
                                         'A' if k == LIGHT else 'SIM-USER-1')
                            for k, v, level in fields})


def fixture_target(version, parent, lookup):
    """Independent, prewritten synthetic change plans. No input from proposal."""
    result = deepcopy(parent)
    rows = result['parameters']

    def set_value(k, value, evidence=None):
        level = rows[k]['constraint_level'] if k in rows else 'SOFT'
        rows[k] = parameter(result['context'], k, value, level, evidence or 'SIM-USER-' + str(version))

    mode, source, reason = None, None, None
    if version == 2:
        mode, reason = 'SINGLE', '只调本图感光度'
        set_value(ISO, 800)
    elif version == 3:
        mode, reason = 'LOCAL', '仅改变主光方向'
        set_value(KEY, '右前方')
    elif version == 4:
        mode, reason = 'STYLE', '从美式力量摄影调整到居家自然光'
        set_value(TEMP, '4800')
        set_value(SCENE, '居家客厅')
        set_value(COLOR, '米白')
    elif version == 5:
        mode, reason = 'REFERENCE', '以图 B 重新核对光质'
        result['references'] = [manifest('B')]
        set_value(LIGHT, quality('B'), 'B')
    elif version == 6:
        mode, reason = 'SINGLE', '模拟负责人重新确认人物位置'
        set_value(POS, '居中')
    elif version == 7:
        mode, reason = 'CONFIG', '增加未生效的备用感光度'
        result['defaults'] = {ISO: dict(value=400, unit=None, status='NOT_USED',
                                      profile_version=claim('A-LIGHT')['profile_version'], evidence_ref='SIM-CONFIG-7')}
    elif version in (8, 9):
        mode, source = 'RESTORE', (6 if version == 8 else 2)
        reason = '复用历史内容并重新核验'
        result = lookup(source)['snapshot']
    elif version == 10:
        mode, reason = 'LOCAL', '授权撤回可选背景色'
        del rows[COLOR]
    elif version == 11:
        mode, reason = 'LOCAL', '授权增加背景色'
        set_value(COLOR, '暖灰')
    elif version == 12:
        mode, reason = 'SINGLE', '根据场景调整背景色'
        set_value(COLOR, '深灰')
    else:
        raise ValueError('NO_FIXTURE')
    return mode, source, reason, result


def bound_reviews(before, after, version, groups):
    def part(s, group):
        return {k: v for k, v in s['parameters'].items() if k.startswith(group + '.')}
    return {g: dict(version=version, before=digest(part(before, g)), after=digest(part(after, g)),
                    affected=[k for k in delta(before, after)['changed_parameters'] if k.startswith(g + '.')])
            for g in groups}


def lock_evidence(s):
    return {key: s['parameters'][key] for key in s['confirmed_requirements']}


def build_event(parent, target, mode, version, reason, restore, authority_id):
    before = parent['snapshot'] if parent else {**target, 'parameters': {}, 'references': []}
    return dict(specification_id='SIM-VIS-01', version=version,
                parent_version=parent['version'] if parent else None,
                parent_sha256=parent['content_sha256'] if parent else None,
                source_type=SIM, event=mode,
                reference_versions=[{k: r[k] for k in ('reference_id', 'version', 'file_sha256')}
                                    for r in target['references']],
                modification_reason=reason, authorization_ref=authority_id,
                created_at=(START + timedelta(minutes=version)).isoformat(),
                restore_from=restore, approval_status='PENDING',
                snapshot=target, **delta(before, target))


def seal(event, receipts):
    out = deepcopy(event)
    out.update(approval_status='CONFIRMED', synthetic_evidence=deepcopy(receipts))
    out['content_sha256'] = digest(out)
    return out


def make_fixture(parent, lookup):
    """Simulate the trusted side with its own prescribed target and review data."""
    version = parent['version'] + 1
    old = parent['snapshot']
    mode, source, reason, target = fixture_target(version, old, lookup)
    ref = f'SIM-AUTH-{version}'
    proposal = build_event(parent, target, mode, version, reason, source, ref)
    scope = proposal['changed_parameters']
    hard = sorted(set(scope) & set(old['confirmed_requirements']))
    soft = {k: dict(original=lookup(1)['snapshot']['parameters'].get(k),
                    reason=reason, permitted=proposal['after_values'][k])
            for k in scope if old['parameters'].get(k, target['parameters'].get(k))['constraint_level'] == 'SOFT'}
    auth = dict(ref=ref, source=SIM, subject='SIM-EDITOR', issuer='SIM-OWNER',
                issued_at=START.isoformat(), expires_at=(START+timedelta(days=1)).isoformat(),
                active=True, revoked=False, parent_sha256=parent['content_sha256'],
                original_confirmation=digest(lock_evidence(old)),
                hard_renewals={k: dict(evidence_ref=f'SIM-RECONFIRM-{version}-{k}',
                                        original=old['parameters'][k], new=target['parameters'][k]) for k in hard},
                soft_basis=soft, object=target['context'], event=mode, scope=scope,
                target_sha256=digest(target), version=version, request_sha256=digest(proposal))
    groups = GROUPS if mode in ('STYLE', 'RESTORE') else sorted({k.split('.')[0] for k in scope})
    reviews = {g: dict(**row, outcome='CONFIRMED', review_ref=f'SIM-CHECK-{version}-{g}')
               for g, row in bound_reviews(old, target, version, groups).items()}
    decision = dict(source=SIM, issuer='SIM-OWNER', status='CONFIRMED', version=version,
                    subject_sha256=digest(proposal), authorization_ref=ref)
    precheck = dict(source=SIM, issuer='SIM-PRECHECK', status='CONFIRMED', version=version,
                    observation=dict(specification_id='SIM-VIS-01', version=version,
                                     row=target['parameters'][LIGHT], locator='SYNTHETIC:full-frame',
                                     reference=proposal['reference_versions'][0]),
                    subject_sha256=digest(proposal), fact_refs=target['fact_refs'], groups=reviews)
    return deepcopy(proposal), deepcopy(dict(authorization=auth, precheck=precheck, confirmations=[decision]))


def verify_edit(proposal, planned, parent, historic):
    require(type(proposal) is dict and proposal.keys() == planned.keys(), 'AUDIT')
    require(proposal['approval_status'] == 'PENDING', 'SELF_APPROVAL')
    require(proposal['event'] in ('SINGLE', 'LOCAL', 'REFERENCE', 'STYLE', 'CONFIG', 'RESTORE'),
            'UNKNOWN_ACTION')
    require(proposal['parent_version'] == parent['version']
            and proposal['parent_sha256'] == parent['content_sha256'], 'STALE_PARENT')
    require(type(proposal['version']) is int and proposal['version'] == parent['version'] + 1,
            'VERSION')
    require(proposal['created_at'] > parent['created_at'], 'CHRONOLOGY')
    require(type(proposal['authorization_ref']) is str and proposal['authorization_ref'].strip(),
            'MISSING_AUTH')
    old, new = parent['snapshot'], proposal['snapshot']
    require(new.keys() == old.keys(), 'SNAPSHOT')
    for name in ('context', 'spec_version', 'confirmed_requirements', 'fact_refs'):
        require(same(new[name], old[name]), 'PROTECTED:' + name)
    require(new['confirmed_requirements'], 'CONFIRMATIONS')
    for name in old['confirmed_requirements']:
        require(name in new['parameters'] and new['parameters'][name]['constraint_level'] == 'HARD',
                'HARD:' + name)
    for k, p in new['parameters'].items():
        require(p['parameter_id'] == k.split('.')[1], 'IDENTITY')
        validate(k, p['parameter_value'], p['parameter_unit'])
    changes = delta(old, new)
    for k, v in changes.items():
        require(same(proposal[k], v), 'DIFF:' + k)
    require(same(changes['changed_parameters'], planned['changed_parameters']), 'SCOPE')
    action = proposal['event']
    if action == 'SINGLE':
        require(len(changes['changed_parameters']) == 1, 'SINGLE')
    if action == 'RESTORE':
        source = proposal['restore_from']
        require(type(source) is int and source < parent['version'], 'RESTORE_SOURCE')
        require(same(new, historic(source)['snapshot']), 'RESTORE_TARGET')
    else:
        require(proposal['restore_from'] is None, 'RESTORE_ACTION')
    if action not in ('CONFIG', 'RESTORE'):
        require(same(old['defaults'], new['defaults']), 'CONFIG')
    ids = [r['reference_id'] for r in old['references']]
    target_ids = [r['reference_id'] for r in planned['snapshot']['references']]
    if action == 'REFERENCE' or not same(old['references'], new['references']):
        require(action in ('REFERENCE', 'RESTORE'), 'REFERENCE_SCOPE')
        verify_reference_change(old['references'], new['references'], ids, target_ids)
    else:
        verify_active(new['references'], target_ids, task_id=old['context']['task_id'], profile=PROFILE)
    require(same(new['parameters'][LIGHT], observation(target_ids[0])), 'REFERENCE_OBSERVATION')
    # No request-supplied field, including provenance and optional settings, is exempt.
    require(same(proposal, planned), 'OUTSIDE_PLAN')


def verify_receipts(proposal, receipts, issued, actor, at):
    auth = receipts['authorization']
    require(actor == auth['subject'] == 'SIM-EDITOR' and auth['issuer'] == 'SIM-OWNER'
            and auth['source'] == SIM, 'IDENTITY')
    require(auth['active'] is True and auth['revoked'] is False, 'REVOKED')
    require(datetime.fromisoformat(auth['issued_at']) <= at < datetime.fromisoformat(auth['expires_at']),
            'EXPIRED')
    require(auth['ref'] == proposal['authorization_ref'] and auth['request_sha256'] == digest(proposal)
            and auth['target_sha256'] == digest(proposal['snapshot']), 'AUTH_SCOPE')
    require(same(auth, issued['authorization']), 'AUTH_BINDING')
    confirmations = receipts['confirmations']
    require(len(confirmations) == 1, 'CONFIRMATION_CONFLICT')
    require(same(confirmations, issued['confirmations']), 'NOT_CONFIRMED')
    pre = receipts['precheck']
    require(pre['fact_refs'] == proposal['snapshot']['fact_refs'], 'FACT_CHECK')
    require(same(pre, issued['precheck']), 'RECHECK')
    require(same(receipts, issued), 'EVIDENCE')


class Sandbox:
    """Sequential synthetic timeline. Trust fixtures live outside all submit arguments."""

    def __init__(self):
        self._lock = RLock()
        start = build_event(None, initial(), 'INITIAL', 1, '模拟基线', None, 'SIM-INITIAL')
        verify_active(start['snapshot']['references'], ['A'])
        root = seal(start, {'origin': SIM, 'observation': dict(specification_id='SIM-VIS-01',
                    version=1, row=observation('A'), locator='SYNTHETIC:full-frame',
                    reference=start['reference_versions'][0])})
        self._log = ((encode(root), root['content_sha256']),)
        self.diagnostics = []
        # Only the fixture harness may simulate service-side changes to this state.
        self._service = {}
        self._actor = 'SIM-EDITOR'
        self._clock = START

    def read(self, version=None):
        with self._lock:
            if version is None:
                version = len(self._log)
            require(type(version) is int and 1 <= version <= len(self._log), 'UNKNOWN_VERSION')
            return json.loads(self._log[version-1][0])

    def history(self):
        with self._lock:
            return [json.loads(raw) for raw, _ in self._log]

    def audit(self, records):
        with self._lock:
            require(len(records) == len(self._log), 'MISSING_RECORD')
            previous = None
            for i, (row, (raw, anchor)) in enumerate(zip(records, self._log), 1):
                require(row.get('version') == i and row.get('parent_sha256') == previous, 'CHAIN')
                require(digest({k: v for k, v in row.items() if k != 'content_sha256'})
                        == row.get('content_sha256') == anchor and encode(row) == raw, 'HISTORY')
                previous = anchor
            return previous

    def propose(self):
        with self._lock:
            draft, receipts = make_fixture(self.read(), self.read)
            self._service.setdefault(draft['authorization_ref'], receipts)
            return draft

    def commit(self, proposal):
        with self._lock:
            try:
                self.audit(self.history())
                current = self.read()
                plan, issued = make_fixture(current, self.read)
                draft = deepcopy(proposal)
                verify_edit(draft, plan, current, self.read)
                ref = plan['authorization_ref']
                require(ref in self._service, 'MISSING_AUTH')
                receipts = deepcopy(self._service[ref])
                at = max(self._clock, datetime.fromisoformat(plan['created_at']))
                verify_receipts(draft, receipts, issued, self._actor, at)
                new = seal(draft, receipts)
                payload = encode(new)
            except (KeyError, TypeError, IndexError, AttributeError, ValueError, OverflowError) as exc:
                error = str(exc) if isinstance(exc, ValueError) else 'MALFORMED'
                self.diagnostics.append(dict(reason=error, parent_version=len(self._log),
                                             request=deepcopy(proposal)))
                raise ValueError(error) from exc
            self._log += ((payload, new['content_sha256']),)
            return json.loads(payload)
