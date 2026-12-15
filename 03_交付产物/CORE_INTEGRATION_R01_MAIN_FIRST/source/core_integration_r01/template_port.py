from .task_run_port import identity, require, sha, digest


def inspect(t, adapter, request, asset):
    require(request['production_line']==t['production_line']=='MAIN' and
            request['requested_task_id']==t['task_id'] and
            request['image_slot_id']==t['image_slot_id'] and request['template_id']==t['template_ref'],
            'TEMPLATE_SCOPE')
    binding=dict(slot_id=request['photo_slot'],library_id='PRODUCT_ASSET',
                 asset_id=asset['asset_id'],version=asset['asset_version'],sha256=asset['asset_sha256'])
    result=adapter.inspect_template(request['template_id'],request['template_version'],
        context=dict(production_line='MAIN',module_scope=t['image_slot_id'],canvas_ratio=request['canvas'],
                     product_id=t['product_id'],sku_id=t['sku']),production=False,image_bindings=[binding])
    d=result['descriptor']
    require(result['status']=='OK' and sha(result['template_bytes'])==result['actual_sha256']
            ==request['template_sha256'] and digest(d)==request['descriptor_sha256'],'TEMPLATE_BYTES')
    require(d['status']=='APPROVED' and d['artifact_role']=='MASTER' and
            all(x=='APPROVED' for x in d['permissions'].values()) and
            all(x['license_status']=='APPROVED' for x in d['font_dependencies']) and
            len(d['image_slots'])==1 and d['image_slots'][0]['role']=='PRODUCT'
            and len(d['text_slots'])==1,'TEMPLATE_BINDINGS')
    return dict(**identity(t),template_ref=t['template_ref'],template_id=d['template_id'],
        template_version=d['version'],template_sha256=result['actual_sha256'],
        descriptor_sha256=digest(d),canvas_width=result['canvas']['width'],
        canvas_height=result['canvas']['height'],object_identities=d['image_slots']+d['text_slots'],
        font_bindings=d['font_dependencies'],image_bindings=[binding],template_status=d['status'],
        approval_status='SYNTHETIC_DESCRIPTOR_ONLY',production_status='BLOCKED')
