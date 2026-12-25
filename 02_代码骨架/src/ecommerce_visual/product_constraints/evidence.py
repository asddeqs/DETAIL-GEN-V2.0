"""Shared comparison and detached decision records for synthetic PC02 inputs."""
from unicodedata import category

from ecommerce_visual.repositories.product.sku_source import canonical

ABSENT = object()
STATES = ('CONFLICT', 'MISSING', 'NOT_PROVIDED', 'UNVERIFIED', 'NOT_APPLICABLE', 'VERIFIED')
_PLACEHOLDERS = frozenset({'unknown', '未知', '未提供', '不适用', 'null',
                           *(s.casefold().replace('_', '') for s in STATES)})


def label(value):
    if type(value) is not str or not value or value != value.strip():
        return False
    # Fold only for rejecting reserved markers. Compare and report the original label.
    token = ''.join(c for c in value.casefold() if c not in '_-' and not c.isspace())
    return (bool(token) and token not in _PLACEHOLDERS
            and not any(category(c) in ('Cc', 'Cf', 'Cs') for c in value))


def na(value):
    return (type(value) is dict and set(value) == {'status', 'basis'}
            and value['status'] == 'NOT_APPLICABLE' and label(value['basis']))


def pointer(*keys):
    return ''.join('/' + key.replace('~', '~0').replace('/', '~1') for key in keys)


def get(obj, *path):
    for key in path:
        if obj is ABSENT:
            return ABSENT
        if type(obj) is not dict:
            return None
        obj = obj.get(key, ABSENT)
    return obj


def state(raw, proof, valid):
    if raw is ABSENT:
        return 'NOT_PROVIDED'
    if not (na(raw) or valid(raw)) or not (na(proof) or valid(proof)):
        return 'UNVERIFIED'
    if canonical(raw) != canonical(proof):
        return 'CONFLICT'
    return 'NOT_APPLICABLE' if na(raw) else 'VERIFIED'


def decision(context, task, lock, reference):
    return dict(product_id=context['product_id'], sku_id=context['sku_id'], task_type=task,
                lock_id=lock, fact_status='UNVERIFIED', evidence_reference=reference,
                evidence_sha256=reference['sha256'] if reference else None, facts=[],
                decision='BLOCKED', block_reasons=[], production_ready=False,
                generation_authorized=False, numeric_thresholds='DISABLED')


def finish(row, default='UNVERIFIED'):
    states = {f['fact_status'] for f in row['facts'] if f['required']}
    row['fact_status'] = next((s for s in STATES if s in states), default)
    if row['fact_status'] != 'VERIFIED' and not row['block_reasons']:
        row['block_reasons'].append(row['fact_status'])
    if not row['block_reasons']:
        row['decision'] = 'LOCK_REQUIREMENTS_MET'
    return row


def compare(row, path, raw, proof, claim, source, valid=label, *, required=True):
    status = state(raw, proof, valid) if source else 'MISSING'
    item = dict(attribute=path, source_reference=source,
                source_sha256=source['sha256'] if source else None,
                evidence_reference=row['evidence_reference'], evidence_sha256=row['evidence_sha256'],
                required=required, fact_status=status)
    for key, value in [('raw', raw), ('review', proof), ('claim', claim)]:
        item[key + '_present'] = value is not ABSENT
        item[key] = value if value is not ABSENT else None
    row['facts'].append(item)
    if required:
        if status != 'VERIFIED':
            row['block_reasons'].append(path + ':' + status)
        elif not valid(claim):
            row['block_reasons'].append(path + ':CLAIM_UNVERIFIED')
        elif canonical(claim) != canonical(raw):
            row['block_reasons'].append(path + ':CLAIM_CONFLICT')
    return item


def zones(row, master, evidence, proposal):
    """The pinned map fixes the minimum component/layer set. No inference by name."""
    if not isinstance(evidence, dict) or not evidence:
        row['block_reasons'].append('REQUIRED_ZONE_MAP_MISSING')
        return
    if type(proposal) is not dict:
        row['block_reasons'].append('ZONE_CLAIM_MISSING')
        proposal = {}
    if proposal.keys() - evidence.keys():
        row['block_reasons'].append('UNREVIEWED_COMPONENT')
    for part, layers in evidence.items():
        component = get(master, 'structure', 'components', part)
        if (not label(part) or get(component, 'component_id') != part
                or get(component, 'component_status') != 'PRESENT'):
            row['block_reasons'].append('COMPONENT_BINDING_INVALID:' + part)
        if type(layers) is not dict or not layers:
            row['block_reasons'].append('LAYER_BINDING_MISSING:' + part)
            continue
        proposed = proposal.get(part, {})
        if type(proposed) is not dict or proposed.keys() - layers.keys():
            row['block_reasons'].append('INVALID_LAYER_CLAIM:' + part)
        for layer, proof in layers.items():
            if not label(layer):
                row['block_reasons'].append('INVALID_LAYER:' + part)
            yield part, layer, proof, get(proposed, layer)
