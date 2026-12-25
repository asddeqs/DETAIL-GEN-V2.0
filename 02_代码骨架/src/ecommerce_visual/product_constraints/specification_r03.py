"""LOCK-05: adapt the fixed SKU gate; add only the advertised claims."""
from dataclasses import asdict

from ecommerce_visual.product_facts.task_facts_r03 import TaskFactRequirements
from ecommerce_visual.repositories.product.sku_source import canonical
from .evidence import compare, decision, finish, get, label, pointer


def _measurement(value):
    fields = {'size_or_spec', 'definition', 'value', 'unit', 'method', 'load'}
    return (type(value) is dict and set(value) == fields
            and all(label(value[k]) for k in fields - {'value'})
            and type(value['value']) in (int, float) and value['value'] > 0
            and value['unit'] in ('mm', 'cm') and value['load'] in ('REST', 'STRETCHED'))


def evaluate(view, context, task, reference, gate_ref, master, measurement, proposal):
    gate = TaskFactRequirements(frozenset([gate_ref]))
    result = gate.evaluate(view, task, sku_id=context['sku_id'], review_ref=gate_ref)
    row = decision(context, task, 'LOCK-05', asdict(gate_ref))
    row['gate'] = result
    row['block_reasons'].extend(k + ':' + code for k, code in result['blockers'].items())
    if result['decision'] != 'FACT_REQUIREMENTS_MET' and not row['block_reasons']:
        row['block_reasons'].append('SKU_GATE_REJECTED')
    size = task == 'SIZE_COMPARISON'
    advertised = {'size_or_spec', 'measurement'} if size else {'pieces_per_sales_unit', 'sales_spec'}
    if type(proposal) is not dict or set(proposal) != advertised:
        row['block_reasons'].append('SPEC_CLAIMS_INCOMPLETE')
    # SKU_SINGLE may meet the count-only gate without a label. A sales claim may not.
    for key in dict.fromkeys([*result['required'], *sorted(advertised - {'measurement'})]):
        fact = result['facts'][key]
        row['facts'].append(dict(fact, required=True, evidence_reference=fact['evidence_ref'],
                                 evidence_sha256=gate_ref.sha256 if fact['evidence_ref'] else None))
        if fact['fact_status'] != 'VERIFIED':
            row['block_reasons'].append(key + ':' + fact['fact_status'])
        elif key in advertised and canonical(proposal.get(key) if type(proposal) is dict else None) != canonical(fact['raw_value']):
            row['block_reasons'].append(key + ':CLAIM_CONFLICT')
    if size:
        path = ('measurements', context['sku_id'])
        item = compare(row, pointer(*path), get(master, *path), measurement,
                       get(proposal, 'measurement'), context['master_ref'], _measurement)
        item.update(evidence_reference=reference, evidence_sha256=reference['sha256'])
        sizing = result['facts']['size_or_spec']
        if (item['fact_status'] == sizing['fact_status'] == 'VERIFIED'
                and item['raw']['size_or_spec'] != sizing['raw_value']):
            item['fact_status'] = 'CONFLICT'
            row['block_reasons'].append('MEASUREMENT_SIZE_CONFLICT')
    row['block_reasons'] = list(dict.fromkeys(row['block_reasons']))
    return finish(row)
