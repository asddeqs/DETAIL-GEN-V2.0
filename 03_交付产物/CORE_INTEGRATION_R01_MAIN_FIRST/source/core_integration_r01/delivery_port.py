from pathlib import Path
from ecommerce_visual.delivery.engine_r01 import DeliveryProfile, prepare_delivery, commit_delivery, inspect_delivery
from ecommerce_visual.delivery.engine_r01.profiles import TECHNICAL_RULES
from .task_run_port import require, identity, sha, encoded, digest, MODE
from .qa_port import recheck


def deliver_fixture(t,packet,frozen,receipt,qa,binding,fixture):
    """Only disposable technical test packages. Never supply production authorization."""
    recheck(t,packet,frozen,receipt,qa,binding)
    require(fixture.mode==MODE and qa['qa_scope']=='SYNTHETIC_FILE_ONLY','NO_PRODUCTION')
    report,qctx,items,profile=binding
    trace=dict(**identity(t),mode=MODE,frozen_sha256=frozen.sha256,authorization_ref=t['authorization_ref'],
        product_ref=packet['product']['snapshot_sha256'],fact_sources=packet['product']['fact_sources'],
        asset_refs=[packet['asset']],constraint_ref=packet['constraint']['result_sha256'],
        visual_snapshot_ref=t['visual_snapshot_ref'],visual_sha256=packet['visual']['snapshot_sha256'],
        visual_version=packet['visual']['version'],reference_image_sha256=packet['visual']['reference_image_sha256'],
        template_ref=t['template_ref'],template_version=packet['template']['template_version'],
        template_sha256=packet['template']['template_sha256'],prompt_ref=t['prompt_ref'],
        prompt_sha256=packet['prompt']['prompt_sha256'],prompt_version=packet['prompt']['prompt_profile_version'],
        output_ref=receipt['output_ref'],output_sha256=receipt['output_sha256'],
        main=receipt,qa_ref=qa['qa_id'],production_status='BLOCKED')
    doc=fixture.path.with_name('trace.json')
    with doc.open('xb') as out:
        out.write(encoded(trace))
    ctx=dict(**identity(t),sku_ids=[],delivery_version='v001',expected_assets=[],
             document_approvals={'TRACE':fixture.document_grant(digest(trace))},
             qa_bindings={qa['qa_id']:dict(context=qctx,profile_sha256=report['qa_profile']['sha256'])})
    assets=[]
    for key,role,file in [('SYNTH-OUT','IMAGE',fixture.path),('TRACE','DOCUMENT',doc)]:
        item=dict(asset_id=key,slot_id=t['image_slot_id'],sku_id=None,sequence=1,role=role)
        assets.append(dict(**item,**identity(t),source_path=str(file)))
        ctx['expected_assets'].append(dict(**item,extension=file.suffix,
            expected_sha256=receipt['output_sha256'] if role=='IMAGE' else digest(trace)))
    policy=DeliveryProfile(str(fixture.output),(str(fixture.path.parent),),
              required_qa_rules={k:TECHNICAL_RULES for k in ('MAIN','CAROUSEL','SKU','DETAIL')})
    plan=prepare_delivery(ctx,assets,[report],policy)
    require(plan['delivery_status']=='PREPARED','PREPARE '+str(plan['errors']))
    plan['authorization']=fixture.test_grant(plan)
    recheck(t,packet,frozen,receipt,qa,binding)
    committed=commit_delivery(plan)
    require(committed['delivery_status']=='COMMITTED','COMMIT '+str(committed.get('errors')))
    final=inspect_delivery(plan)
    require(final['delivery_status']=='COMMITTED' and final['task_id']==t['task_id']
            and final['product_id']==t['product_id'] and not final['publication_authorized'],'INSPECT_FAILED')
    root=Path(plan['target_directory'])
    result=dict(**identity(t),delivery_id=plan['delivery_id'],output_ref=receipt['output_ref'],
        output_sha256=receipt['output_sha256'],qa_ref=qa['qa_id'],trace_sha256=digest(trace),
        manifest_sha256=sha((root/'MANIFEST/manifest.json').read_bytes()),
        package_sha256=sha((root/'package.zip').read_bytes()),delivery_status='SYNTHETIC_PACKAGE_ONLY',
        production_status='BLOCKED')
    require(result['package_sha256']==final['zip_sha256'],'PACKAGE_SHA')
    return dict(trace=trace,delivery=result,native_receipt=final)
