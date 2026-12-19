"""Minimal offline M08-A/B/C/D. No free-form advertising claims."""
from types import MappingProxyType

from ..registry import check, digest, unique, validate

# Only the synthetic sample vocabulary. No approved retail copy.
EXAMPLES = MappingProxyType({
    ('structure','双格袋身'): ('双格设计','小物分开放'),
    ('function','分区收纳'): ('分区收纳','分类放，取用好找'),
    ('materials','棉布'): ('棉布袋身','按面料选款'),
    ('color','黑色'): ('黑色款','按颜色选款'),
})


def extract(points, source):
    rows = []
    for name in unique(points):
        value = source['facts'].get(name)
        check(type(value) is str and (name,value) in EXAMPLES, 'CLAIM_UNSUPPORTED')
        rows.append(dict(field=name,value=value,ref=source['evidence']['master'],
                         field_sha256=digest(value)))
    check(rows,'EMPTY_CLAIMS')
    return rows


def translate(rows):
    return [dict(row,feature=feature,benefit=benefit,status='DRAFT')
            for row in rows for feature,benefit in [EXAMPLES[row['field'],row['value']]]]


def write(rows):
    return dict(headline=rows[0]['feature'],subheadline=rows[0]['benefit'],
                copy_content=' · '.join([r['feature'] for r in rows[1:]]) or rows[0]['feature'])


def verify(rows, text, source):
    check(rows and text==write(rows), 'COPY_CHANGED')
    for row in rows:
        name = row['field']
        value = source['facts'].get(name)
        ev = source['evidence']
        check(row['ref']==ev['master'] and row['value']==value
              and row['field_sha256']==digest(value)==ev['fact_hashes'].get(name)
              and (row['feature'],row['benefit'])==EXAMPLES.get((name,value)), 'CLAIM_EVIDENCE')


def run(x, prior):
    validate(x['layout'],dict.fromkeys('font font_size color position alignment line_spacing layer_requirements'.split(),'str'))
    scene = prior['M01']['task']['scenario']
    rows = translate(extract(x['points'],prior['M02']))
    if scene in ('material','function'):
        check(rows[0]['field']=={'material':'materials','function':'function'}[scene],'CLAIM_SCOPE')
    check(scene!='multi' or len(rows)>=2,'MULTI_POINTS')
    text = write(rows)
    verify(rows,text,prior['M02'])
    return dict(copy=dict(x['layout'],**text),claims=rows)
