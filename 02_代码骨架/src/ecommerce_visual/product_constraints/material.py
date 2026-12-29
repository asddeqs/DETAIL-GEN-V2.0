"""LOCK-03: per component and layer, with separately evidenced composition."""
import json
import re

from .evidence import ABSENT, compare, decision, finish, get, label, na, pointer, zones


def _assembly(value):
    if type(value) is not dict or set(value) != {'relation', 'members'}:
        return False
    members = value['members']
    if (type(members) is not list or not all(map(label, members))
            or len(set(members)) != len(members)):
        return False
    if value['relation'] == 'SINGLE':
        return len(members) == 1
    return value['relation'] in ('BLEND', 'LAMINATE') and len(members) >= 2


_SCALE = 30
_WHOLE = 100 * 10**_SCALE
_NUMBER = re.compile(r'(0|[1-9][0-9]{0,2})(?:\.([0-9]{1,30}))?(?:[eE]([+-]?[0-9]{1,2}))?')


def _units(token):
    """Convert a positive JSON number to exact 10^-30 percentage units."""
    match = _NUMBER.fullmatch(token)
    if not match:
        return None
    integer, fraction, exponent = match.groups('')
    power = int(exponent or '0')
    places = len(fraction) - power
    if abs(power) > _SCALE or places > _SCALE:
        return None
    amount = int(integer + fraction) * 10**(_SCALE - places)
    return amount if 0 < amount <= _WHOLE else None


class _Number(str):
    """JSON number token, distinct from a quoted string."""


def _distribution(value):
    """Exact comparison key. Keep integer vs decimal notation distinct as in R01."""
    if type(value) is not dict or set(value) != {'basis', 'unit', 'percent'}:
        return None
    amounts = value['percent']
    if value['basis'] != 'LAYER_MASS' or value['unit'] != '%' or type(amounts) is not dict:
        return None
    total = 0
    parts = {}
    for member, number in amounts.items():
        if not label(member) or type(number) not in (_Number, int, float):
            return None
        token = str(number)
        units = _units(token)
        if units is None:
            return None
        parts[member] = (token.isdigit(), units)
        total += units
    return parts if total == _WHOLE else None


def _shares(value):
    return _distribution(value) is not None


def _ratio_fact(row, path, values, documents, source, required):
    # The reader has already validated the files. Only recover number lexemes here.
    exact = [get(doc, *path) for doc in documents] if documents else values
    keys = []
    tokens = {}
    originals = {}
    for name, value, original in zip(('raw', 'review', 'claim'), exact, values):
        originals[name] = None if original is ABSENT else original
        amounts = get(value, 'percent')
        if type(amounts) is dict:
            tokens[name] = {k: str(v) for k, v in amounts.items() if type(v) in (_Number, int, float)}
        if value is ABSENT or na(value):
            keys.append(value)
        else:
            keys.append(_distribution(value))
    item = compare(row, pointer(*path), *keys, source, lambda key: type(key) is dict and not na(key),
                   required=required)
    item.update(originals, percent_tokens=tokens)
    return item


def evaluate(context, task, reference, master, evidence, proposal):
    return _evaluate(context, task, reference, master, evidence, proposal, ())


def _evaluate(context, task, reference, master, evidence, proposal, ratio_bytes):
    documents = [json.loads(data, parse_int=_Number, parse_float=_Number) for data in ratio_bytes]
    row = decision(context, task, 'LOCK-03', reference)
    for part, layer, proof, claim in zones(row, master, evidence, proposal):
        path = ('materials', part, layer)
        raw = get(master, *path)
        allowed = {'category', 'assembly', 'shares'}
        if any(type(obj) is dict and obj.keys() - allowed for obj in (proof, claim)):
            row['block_reasons'].append(pointer(*path) + ':UNKNOWN_DECLARATION')
        for key, validator in [('category', label), ('assembly', _assembly)]:
            values = [get(obj, key) for obj in (raw, proof, claim)]
            compare(row, pointer(*path, key), *values, context['master_ref'], validator)
        values = [get(obj, 'shares') for obj in (raw, proof, claim)]
        required = any(v is not ABSENT for v in values[1:])
        item = _ratio_fact(row, (*path, 'shares'), values, documents, context['master_ref'], required)
        if required and item['fact_status'] == 'VERIFIED':
            assembly = get(raw, 'assembly')
            if _assembly(assembly) and set(values[0]['percent']) != set(assembly['members']):
                item['fact_status'] = 'CONFLICT'
                row['block_reasons'].append(item['attribute'] + ':ASSEMBLY_CONFLICT')
    return finish(row)
