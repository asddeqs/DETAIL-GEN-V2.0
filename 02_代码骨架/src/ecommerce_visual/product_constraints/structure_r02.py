"""LOCK-02. Compare structured synthetic claims with source-bound component evidence.

No image inference, production authorization, default review pin or visual threshold.
"""
from dataclasses import asdict, dataclass
from unicodedata import category

from ecommerce_visual.product_facts import core_r09_5 as core
from ecommerce_visual.repositories.product.reader import SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical

VERSION = 'pc02-structure/1.1.0-candidate'
PROFILE = 'synthetic-structure-review/1'
MODE = 'SYNTHETIC_TEST_ONLY'
_FIELDS = ('component_id', 'component_name', 'component_status', 'quantity',
           'position', 'connection', 'depends_on')
_LINKS = ('connection', 'depends_on')
_MISSING = object()
_UNKNOWN = frozenset(('unknown', 'missing', 'unverified', 'conflict', 'not_provided',
                      'not_applicable', '未知', '未提供', '不适用'))
_VARIANCES = frozenset(('NORMAL_PERSPECTIVE', 'NORMAL_DEFORMATION', 'MINOR_TEXTURE',
                        'MINOR_EDGE', 'NONCRITICAL_UNMEASURED', 'PHOTOGRAPHIC_ONLY'))


def _label(value):
    return (type(value) is str and value == value.strip() and bool(value)
            and value.casefold() not in _UNKNOWN
            and not any(category(c) in ('Cc', 'Cf', 'Cs') for c in value))


def _pointer(key):
    return '/structure/components/' + key.replace('~', '~0').replace('/', '~1')


def _na(value):
    return (type(value) is dict and set(value) == {'status', 'basis'}
            and value['status'] == 'NOT_APPLICABLE' and _label(value['basis']))


def _valid(name, value):
    if name == 'quantity':
        return type(value) is int and value > 0
    if name in _LINKS:
        return (type(value) is list and all(map(_label, value))
                and len(value) == len(set(value)))
    if name == 'component_status':
        return value == 'PRESENT'
    return _label(value)


def _same(name, left, right):
    if name in _LINKS and type(left) is list and type(right) is list:
        return sorted(left) == sorted(right)
    return canonical(left) == canonical(right)


def _status(name, raw, proof):
    # A missing declaration, an unreviewed one and a contradicted one differ.
    if raw is _MISSING:
        return 'NOT_PROVIDED'
    if proof is _MISSING:
        return 'UNVERIFIED'
    # Only two independently valid declarations can contradict one another.
    raw_na, proof_na = _na(raw), _na(proof)
    if not (raw_na or _valid(name, raw)) or not (proof_na or _valid(name, proof)):
        return 'UNVERIFIED'
    if raw_na or proof_na:
        return 'NOT_APPLICABLE' if raw_na and proof_na and raw == proof else 'CONFLICT'
    return 'VERIFIED' if _same(name, raw, proof) else 'CONFLICT'


def _fact(name, source, review, pointer):
    raw, proof = source.get(name, _MISSING), review.get(name, _MISSING)
    return dict(source_field=pointer, provided=raw is not _MISSING,
                reviewed=proof is not _MISSING, raw=source.get(name),
                evidence_value=review.get(name), status=_status(name, raw, proof))


def _problem(report, level, code, part=None, field=None, *, stop=True):
    report['issues'].append(dict(severity=level, reason=code, component_id=part,
                                 attribute=field, blocking=stop))


def _layout(value):
    return (type(value) is dict and set(value) <= {'product_type', 'components'}
            and type(value.get('components')) is dict and bool(value['components'])
            and all(_label(k) and type(v) is dict and set(v).issubset(_FIELDS)
                    for k, v in value['components'].items()))


def _compare(report, source, proof, proposed, critical, variations):
    parts = source['components']
    reviewed = proof['components']
    claims = proposed['components']
    kind = _fact('product_type', source, proof, '/structure/product_type')
    report['product_type'] = kind
    if kind['status'] != 'VERIFIED':
        _problem(report, 'L1', 'TYPE_EVIDENCE_REQUIRED', field='product_type')
    elif not _label(proposed.get('product_type')):
        _problem(report, 'L1', 'TYPE_UNVERIFIED', field='product_type')
    elif proposed['product_type'] != kind['raw']:
        _problem(report, 'L1', 'TYPE_CONFLICT', field='product_type')

    # The plan may not shrink the component inventory or change criticality.
    for key in sorted(set(parts) | set(reviewed) | set(critical) | set(claims)):
        original = parts.get(key, {})
        evidence = reviewed.get(key, {})
        claim = claims.get(key)
        row = dict(product_id=report['product_id'], sku_id=report['sku_id'],
                   entry_id=key, critical=critical.get(key),
                   source_reference=report['master_ref'],
                   evidence_sha256=report['review_ref']['sha256'],
                   review_reference=report['review_ref'], proposed=claim,
                   **{k: original.get(k) for k in _FIELDS})
        report['components'].append(row)
        fields = row['fields'] = {n: _fact(n, original, evidence, _pointer(key)+'/'+n)
                                  for n in _FIELDS}
        if key not in parts:
            row['verification_status'] = 'MISSING'
            _problem(report, 'L1', 'NO_SOURCE_COMPONENT', key)
            continue
        if critical.get(key) is None:
            _problem(report, 'L1', 'CRITICALITY_UNVERIFIED', key)
        if any(_label(x.get('component_id')) and x['component_id'] != key
               for x in (original, evidence)):
            fields['component_id']['status'] = 'CONFLICT'
        if claim is None:
            _problem(report, 'L1', 'COMPONENT_OMITTED', key)
        for name, field in fields.items():
            state = field['status']
            if state == 'NOT_APPLICABLE' and name not in (*_LINKS, 'position'):
                _problem(report, 'L1', 'REQUIRED_NOT_APPLICABLE', key, name)
                continue
            if state not in ('VERIFIED', 'NOT_APPLICABLE'):
                _problem(report, 'L1', 'EVIDENCE_' + state, key, name)
                continue
            raw = field['raw']
            if name in _LINKS and state == 'VERIFIED':
                for target in raw:
                    if target == key or target not in parts:
                        field['status'] = 'CONFLICT'
                        _problem(report, 'L1', 'INVALID_TARGET', key, name)
                    elif target not in claims:
                        _problem(report, 'L1', 'MISSING_TARGET', key, name)
            if claim is None:
                continue
            value = claim.get(name)
            if state == 'NOT_APPLICABLE':
                if name in claim and not _same(name, raw, value):
                    _problem(report, 'L1', 'NOT_APPLICABLE_CONFLICT', key, name)
            elif name == 'component_status' and value == 'ABSENT':
                _problem(report, 'L1', 'COMPONENT_ABSENT', key, name)
            elif name == 'quantity' and type(value) is int and value == 0:
                _problem(report, 'L1', 'QUANTITY_CONFLICT', key, name)
            elif not _valid(name, value):
                # Occlusion/unknown is not proof of a zero count or an absent part.
                _problem(report, 'L1', 'CLAIM_UNVERIFIED', key, name)
            elif not _same(name, raw, value):
                _problem(report, 'L1', name.upper() + '_CONFLICT', key, name)
        states = {item['status'] for item in fields.values()}
        row['verification_status'] = next((s for s in ('CONFLICT','NOT_PROVIDED','UNVERIFIED')
                                           if s in states), 'VERIFIED')
        if 'CONFLICT' not in states and any(fields[n]['status']=='NOT_APPLICABLE' for n in _FIELDS
               if n not in (*_LINKS, 'position')):
            row['verification_status'] = 'NOT_APPLICABLE'

    for key, flags in variations.items():
        if key not in parts or type(flags) is not list:
            _problem(report, 'L1', 'INVALID_VARIATION_SCOPE', key)
            continue
        for flag in flags:
            if type(flag) is not str or flag not in _VARIANCES:
                _problem(report, 'L1', 'UNSUPPORTED_VARIATION', key)
            elif flag in ('MINOR_EDGE', 'NONCRITICAL_UNMEASURED') and critical.get(key) is not False:
                _problem(report, 'L1', 'CRITICALITY_DOWNGRADE', key)
            else:
                _problem(report, 'L3' if flag=='PHOTOGRAPHIC_ONLY' else 'L2',
                         flag, key, stop=False)


@dataclass(frozen=True)
class StructureLock:
    """Test-only review references fixed by the fixture, never by a proposal."""
    synthetic_review_pins: frozenset[SourceRef] = frozenset()

    def __post_init__(self):
        if type(self.synthetic_review_pins) is not frozenset or not all(
                type(r) is SourceRef and r.version == PROFILE for r in self.synthetic_review_pins):
            raise ValueError('Expected fixed synthetic structure review references')

    def evaluate(self, view, *, product_id, sku_id, master_ref, task_scope,
                 review_ref, proposal, variations=None):
        result = dict(version=VERSION, mode=MODE, production_ready=False,
                      generation_authorized=False, numeric_thresholds='DISABLED',
                      decision='BLOCKED', components=[], issues=[],
                      product_id=product_id, sku_id=sku_id)
        if type(view) is not core.ProductFactView:
            _problem(result, 'L0', 'LIVE_VIEW_REQUIRED')
            return result
        try:
            view.identity_lock.verify(product_id=product_id, sku_id=sku_id,
                                      master_ref=master_ref, task_scope=task_scope)
            source = view.source
            context = source.to_dict()['context']
            result.update(context, source_digest=source.digest)
            if type(review_ref) is not SourceRef or review_ref not in self.synthetic_review_pins:
                _problem(result, 'L0', 'REVIEW_NOT_PINNED')
                return result
            result['review_ref'] = asdict(review_ref)
            reader = core._source_state(source).binding.context.reader
            reviewed_bytes = reader.read_verified(review_ref, expected_version=PROFILE).raw
            record = strict_json(reviewed_bytes)
            # P1 verifies the pinned reference version and bytes, not the JSON version.
            if (type(record) is not dict or record.get('version') != review_ref.version
                    or record.get('mode') != MODE
                    or record.get('source_digest') != source.digest
                    or record.get('context') != context):
                _problem(result, 'L0', 'REVIEW_BINDING_MISMATCH')
                return result

            # Read only the original master already bound and rechecked by PC01.
            source_tree = strict_json(source.original_bytes()).get('structure')
            review_tree = record.get('structure')
            critical = record.get('criticality')
            if source_tree is None:
                result['verification_status'] = 'MISSING'
                _problem(result, 'L1', 'STRUCTURE_SOURCE_MISSING')
                return result
            if (not _layout(source_tree) or not _layout(review_tree)
                    or type(critical) is not dict
                    or not all(_label(k) and type(v) is bool for k, v in critical.items())):
                _problem(result, 'L1', 'STRUCTURE_EVIDENCE_INCOMPLETE')
                return result
            if not _layout(proposal) or (variations is not None and type(variations) is not dict):
                _problem(result, 'L1', 'INVALID_PROPOSAL')
                return result
            # Detach the input. Callers cannot submit review status or criticality.
            claim = strict_json(canonical(proposal))
            cues = strict_json(canonical(variations or {}))
            result.update(proposal=claim, variations=cues)
            _compare(result, source_tree, review_tree, claim, critical, cues)
            if reader.read_verified(review_ref, expected_version=PROFILE).raw != reviewed_bytes:
                _problem(result, 'L0', 'REVIEW_CHANGED')
            view.verify_current()
        except (ValueError, TypeError, OSError, RecursionError) as exc:
            _problem(result, 'L0', getattr(exc, 'code', 'INVALID_INPUT_OR_SOURCE'))
            result['error'] = dict(type=type(exc).__name__, message=str(exc))
            return result
        if not any(i['blocking'] for i in result['issues']):
            result['decision'] = 'STRUCTURE_REQUIREMENTS_MET'
        return result
