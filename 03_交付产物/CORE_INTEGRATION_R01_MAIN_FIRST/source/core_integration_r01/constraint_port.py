from ecommerce_visual.product_facts.core import ProductFactReader, FactField
from ecommerce_visual.product_constraints.evaluator import ProductConstraintEvaluator
from .task_run_port import identity, require, digest


def native_review(t, repo, binding, product, review_ref, proposal, pins):
    reader=ProductFactReader.open(repository=repo,device_binding=binding)
    view=reader.read(t['product_id'],fields=(FactField('product_id','/id'),),
        expected_snapshot_id=product['repository_snapshot'],sku_id=t['sku'])
    from ecommerce_visual.repositories.product.reader import SourceRef
    response=ProductConstraintEvaluator(pins).evaluate(view,product_id=t['product_id'],
        sku_id=t['sku'],master_ref=SourceRef(**product['fact_sources'][0]),task_scope=None,
        task_type='MAIN',review_ref=review_ref,proposal=proposal)
    require(response['decision']=='CONSTRAINT_REQUIREMENTS_MET' and
            response['fact_status']=='VERIFIED' and not response['block_reasons'],'PC02_BLOCKED')
    return response


def result(t,product,asset,visual,review):
    require(product['validation_status']=='VERIFIED_SYNTHETIC' and not product['unresolved_fields'],
            'PRODUCT_FACT_BLOCKED')
    require(review['snapshot_sha256']==product['snapshot_sha256'] and
            review['hard']=='MET' and identity(review)==identity(t),'HARD_OR_SCOPE')
    require(asset['asset_role']=='PRODUCT_REFERENCE' and asset['asset_sha256']==review['asset_sha256'],
            'REFERENCE_SCOPE')
    levels=visual['constraint_levels']
    result=dict(**identity(t),constraint_version=review['version'],hard_results=[review],
        soft_results=[k for k in levels if levels[k]=='SOFT'],
        variable_results=[k for k in levels if levels[k]=='VARIABLE'],blocked_items=[],
        warning_items=['SYNTHETIC_ONLY','PRODUCTION_BLOCKED'],
        evidence_refs=[product['snapshot_sha256'],asset['asset_sha256'],visual['snapshot_sha256']])
    return dict(result,result_sha256=digest(result))
