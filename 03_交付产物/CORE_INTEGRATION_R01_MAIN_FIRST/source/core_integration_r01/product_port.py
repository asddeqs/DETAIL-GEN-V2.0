from .task_run_port import identity, require, digest, sha, MODE

# Independent host observations, never derived from a prompt or from a default.
FIELDS=('structure','materials','color','component_colors','function','appearance',
        'proportion','logo_position','key_structures')


def read_product(t, repo, request, evidence):
    require(request['requested_task_id']==t['task_id'] and request['production_line']=='MAIN'
            and request['requested_scope']=='PRODUCT_FACTS' and request['product_id']==t['product_id']
            and request['product_version']==t['product_version'],'PRODUCT_REQUEST')
    row=repo.get(t['product_id'],expected_snapshot_id=evidence['snapshot_id'],
                 task_scope=dict(task_id=t['task_id'],run_id=t['run_id']))
    require(row['status']=='OK','PRODUCT_MISSING')
    p=row['product']
    data=p['source_payload']
    actual=sha(p['source_raw'])
    require(data['id']==p['product_id']==t['product_id'] and
            data['version']==p['master_ref']['version']==t['product_version'] and
            actual==p['master_ref']['sha256']==evidence['source_sha256'],'PRODUCT_BINDING')
    sku=repo.resolve_sku(t['product_id'],t['sku'],expected_snapshot_id=row['snapshot_id'])
    require(sku['sku_id']==t['sku'] and sku['product_id']==t['product_id'] and
            sku['product_master_ref']==p['master_ref'] and
            sku['authority_state']=='PINNED_SYNTHETIC_EVIDENCE_ONLY' and
            sku['source']['sha256']==evidence['sku_sha256'],'SKU_AUTHORITY')
    actual_facts={**data,'package_quantity':sku['packaging'],'size':sku['size_or_spec'],
                  'sku_spec':sku['sku_id']}
    levels={}
    for key in (*FIELDS,'package_quantity','size','sku_spec'):
        expected=evidence['facts'].get(key)
        levels[key]=('MISSING' if actual_facts.get(key) in (None,'',[],{}) else
                     'UNVERIFIED' if not expected or evidence.get('mode')!=MODE else
                     'CONFLICTED' if digest(actual_facts[key])!=expected else 'VERIFIED')
    if sku['color']!=data.get('color'):
        levels['color']='CONFLICTED'
    unresolved=[k for k,v in levels.items() if v!='VERIFIED']
    result=dict(**identity(t),product_version=data['version'],fact_states=levels,
        verified_facts={k:actual_facts[k] for k in levels if k not in unresolved},
        source_sha256=actual,repository_snapshot=row['snapshot_id'],sku_bindings=[sku],
        fact_sources=[p['master_ref'],sku['source']],unresolved_fields=unresolved,
        validation_status='BLOCKED' if unresolved else 'VERIFIED_SYNTHETIC',
        native_authorization=p['authorization'],production_status='BLOCKED')
    return dict(result,snapshot_sha256=digest(result))
