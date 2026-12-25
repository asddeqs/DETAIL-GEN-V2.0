from ..registry import check, digest
from ecommerce_visual.entrypoints.main_product_facts import REQUIRED_FACTS, _valid_value


def run(x, prior):
    t = prior['M01']['task']
    binding = x['product']
    row = binding['master']
    check(row['snapshot_sha256']==digest({k:v for k,v in row.items() if k!='snapshot_sha256'}),
          'PRODUCT_DRIFT')
    check(all(row[k]==t[k] for k in ('product_id','production_line','task_id','image_slot_id'))
          and row['validation_status']=='VERIFIED_SYNTHETIC' and not row['unresolved_fields']
          and row['production_status']=='BLOCKED', 'PRODUCT_SCOPE')
    facts = row['verified_facts']
    sku_id = t.get('sku_id')
    check(_valid_value('sku_spec', facts.get('sku_spec'), sku_id)
          and binding['assets'] and binding['gate'], 'SKU_EVIDENCE')
    required = set(REQUIRED_FACTS)
    if sku_id is None:
        required.remove('sku_spec')
        # An explicit null from the product-level intake denotes absence,
        # not an unverified product fact or a SKU claim in the prompt.
        facts = {key: value for key, value in facts.items() if key != 'sku_spec'}
    check(required <= facts.keys(), 'MISSING_FACT')
    check(all(row['fact_states'].get(k)=='VERIFIED' and v not in ('',None,[],{})
              for k,v in facts.items()), 'UNVERIFIED')
    check(isinstance(facts['key_structures'],list), 'STRUCTURE')
    output = dict(facts)
    # The native product structure is textual. Keep structured source evidence separately.
    if type(output['structure']) is not str:
        from ..registry import encode
        output['structure'] = encode(output['structure'])
    return dict(facts=output, evidence=dict(snapshot=row['snapshot_sha256'], run_id=row['run_id'],
           master=row['source_sha256'], sources=row['fact_sources'], assets=binding['assets'],
           gate=binding['gate'], fact_hashes={k:digest(v) for k,v in facts.items()}))
