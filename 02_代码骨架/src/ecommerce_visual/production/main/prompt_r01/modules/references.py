from ..registry import check, validate, unique
from ...reference_roles import ROLES


def run(x, prior):
    facts = prior['M02']
    rows = []
    seen = {}
    for row in x['references']:
        validate(row, dict(asset_id='str',role='str',inherit='list',sha256='str'))
        key, role = row['asset_id'], row['role']
        scope = row['inherit']
        check(role in ROLES and scope and set(scope)<=set(ROLES[role]), 'REFERENCE_SCOPE')
        check(len(row['sha256'])==64 and all(c in '0123456789abcdef' for c in row['sha256']), 'ASSET_SHA')
        if role == 'product':
            check(facts['evidence']['assets'].get(key)==row['sha256'], 'PRODUCT_REFERENCE')
        item = dict(row, inherit=unique(scope))
        check(key not in seen or seen[key]==item, 'REFERENCE_COLLISION')
        if key not in seen:
            rows.append(item)
            seen[key] = item
    check({r['asset_id'] for r in rows if r['role']=='product'}==set(facts['evidence']['assets']), 'EVIDENCE_COVERAGE')
    return dict(references=rows)
