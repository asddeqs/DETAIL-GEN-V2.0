"""Synthetic reference receipts. The original canvas and the SOFT reference are distinct."""
from hashlib import sha256
from pathlib import Path
import json
import re

# Pinned independently of caller policy. The fixture comes from the archived audit.
CATALOG_SHA256 = '2aacadf18bbe89b2039c8beeca742240b8adcbac84f0c0cf6aa5540bd3e6aa49'


def reference_catalog(assets):
    raw = Path(__file__).with_name('soft_sources.json').read_bytes()
    if sha256(raw).hexdigest() != CATALOG_SHA256:
        raise ValueError('REFERENCE_CATALOG')
    payload = json.loads(raw)
    records = {}
    for row in payload['images']:
        content = bytes.fromhex(row['hex'])
        if sha256(content).hexdigest() != row['sha256']:
            raise ValueError('REFERENCE_BYTES')
        records[row['id']] = row['sha256']
    if assets is not None:
        if type(assets) is not dict:
            raise ValueError('REFERENCE_MAP')
        for name, content in assets.items():
            if type(name) is not str or not name.strip() or type(content) is not bytes or not content:
                raise ValueError('REFERENCE_BYTES')
            actual = sha256(content).hexdigest()
            if records.setdefault(name,actual) != actual:
                raise ValueError('REFERENCE_ID_CONFLICT')
    return records, frozenset(payload['directions'])


def bind_references(policy, assets):
    records, directions = reference_catalog(assets)
    bound = {}
    for key, rule in policy.items():
        if rule.get('level') != 'SOFT':
            if 'reference_sha256' in rule:
                raise ValueError('REFERENCE_LEVEL')
            continue
        name = rule.get('reference')
        if type(name) is not str or not name.strip():
            raise ValueError('SOFT_REFERENCE')
        if 'reference_sha256' in rule:
            expected = rule['reference_sha256']
            if type(expected) is not str or not re.fullmatch('[0-9a-f]{64}',expected):
                raise ValueError('REFERENCE_SHA')
            if name not in records or expected != records[name]:
                raise ValueError('REFERENCE_SHA_MISMATCH')
        if name not in records and name not in directions:
            raise ValueError('REFERENCE_BYTES_REQUIRED')
        bound[key] = dict(reference=name,reference_sha256=records.get(name),
                          reference_kind='IMAGE' if name in records else 'DIRECTION_ONLY')
    return bound
