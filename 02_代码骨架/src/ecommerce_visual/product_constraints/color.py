"""LOCK-04: documentary colors only. No comparison of rendered pixel colors."""
from .evidence import compare, decision, finish, get, pointer, zones


def evaluate(context, task, reference, master, sku, evidence, proposal):
    row = decision(context, task, 'LOCK-04', reference)
    keys = {'base', 'zones'}
    if context['sku_id'] is not None:
        keys.add('sku')
    for data in (evidence, proposal):
        if type(data) is not dict or data.keys() - keys:
            row['block_reasons'].append('COLOR_SCOPE_INVALID')
    source = context['master_ref']
    base = compare(row, '/color', get(master, 'color'), get(evidence, 'base'),
                   get(proposal, 'base'), source)
    if 'sku' in keys:
        ref = sku['source'] if sku else None
        shade = compare(row, sku['field_sources']['color']['pointer'] if sku else '/sku/color',
                        get(sku, 'color'), get(evidence, 'sku'), get(proposal, 'sku'), ref)
        if base['fact_status'] == shade['fact_status'] == 'VERIFIED' and base['raw'] != shade['raw']:
            shade['fact_status'] = 'CONFLICT'
            row['block_reasons'].append('SKU_COLOR_CONFLICT')
    for part, layer, proof, claim in zones(row, master, get(evidence, 'zones'),
                                           get(proposal, 'zones')):
        path = ('component_colors', part, layer)
        compare(row, pointer(*path), get(master, *path), proof, claim, source)
    return finish(row)
