from pathlib import Path
from .task_run_port import identity, require, sha, MODE


def read_asset(t, repo, request, permit, tick):
    require(request['requested_task_id']==t['task_id'] and
            request['requested_product_id']==t['product_id'] and
            [request['asset_id']]==t['asset_refs'] and
            request['usage_scope']=='PRODUCT_REFERENCE','ASSET_REQUEST')
    r=repo.inspect_file(request['asset_id'],expected_product_id=t['product_id'],
                        expected_sku_id=t['sku'],verify_sha=True)
    require(r['status']=='OK' and r['integrity']['status']=='MATCH','ASSET_INTEGRITY')
    a=r['records'][0]
    require(a['asset_type']=='REAL_PRODUCT_PHOTO' and a['category']=='PRODUCT_ASSET'
            and a['version']==request['asset_version'],'ASSET_ROLE_VERSION')
    require(permit['mode']==MODE and permit['request']==request and permit['run_id']==t['run_id']
            and permit['status']=='SYNTHETIC_ACTIVE' and permit['start']<=tick<permit['end']
            and a['usage_permission']=='APPROVED' and request['usage_scope'] in a['usage_scope']
            and a['status'] in ('CANDIDATE','APPROVED') and a['source']=='synthetic','ASSET_PERMISSION')
    path=Path(r['file']['resolved_path'])
    data=path.read_bytes()
    require(data and sha(data)==a['sha256']==permit['sha256'],'ASSET_BYTES')
    return dict(**identity(t),asset_id=a['asset_id'],asset_version=a['version'],
        asset_role='PRODUCT_REFERENCE',asset_sha256=sha(data),source_ref=dict(source=a['source'],refs=a['source_refs'],registry_id=r['registry_id'],asset_id=a['asset_id'],version=a['version']),
        controlled_ref=dict(registry_id=r['registry_id'],root=a['resource_root'],
                            relative_path=a['relative_path'],provenance=a['provenance']),
        usage_scope=request['usage_scope'],approval_status=permit['status'],
        validation_status='MATCH',native_authorization=r['authorization'],
        production_status='BLOCKED',permission_ref=permit['ref']),data
