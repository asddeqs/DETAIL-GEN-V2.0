import binding_rules as br
import profile_rules as pf
from .task_run_port import identity, require, sha, digest


def snapshot(t, product, request, style, tick):
    profile=pf.profile('MAIN')
    require(identity(request)==identity(t) and request['selected_profile']==profile['profile_id']
            and request['profile_sha256']==digest(profile),'VISUAL_SCOPE')
    ref=request['reference_refs'][0]
    require(len(request['reference_refs'])==1 and ref['role']=='STYLE_LIGHT'
            and ref['status']=='SYNTHETIC_ACTIVE' and ref['task_id']==t['task_id']
            and ref['sha256']==sha(style) and ref['start']<=tick<ref['end'],'REFERENCE_SCOPE')
    f=product['verified_facts']
    ctx={k:t[k] for k in ('task_id','product_id','production_line','image_slot_id')}
    facts=dict(scope=ctx,status='SYNTHETIC_VERIFIED',source_ref=product['snapshot_sha256'],
               material=f['materials'],**{k:f[k] for k in (
                   'structure','color','size','sku_spec','package_quantity','function')})
    book=br.Ledger(ctx,request['initial'],facts=facts,policy=request['policy'],
                   reference_assets={ref['id']:style})
    changes=request['requested_visual_changes']
    # Ledger review is a host-only synthetic operation. No grants for protected modifications.
    if changes:
        req=book.review(changes,reason=request['reason'])
        row=(book.commit if request['decision']=='SIM_CONFIRMED' else book.submit)(req,tick=tick)
    else:
        row=book.read()
    require(request['decision']=='SIM_CONFIRMED','PENDING')
    current=br.select_current([row])
    br.verify_snapshot(current)
    require(facts==current['facts'],'FACT_DRIFT')
    binds=current['bindings']
    links={k:b['soft_reference'] for k,b in binds.items() if b['constraint_level']=='SOFT'}
    require(all(name==ref['id'] and binds[k]['soft_reference_sha256']==ref['sha256']
                for k,name in links.items()),'SOFT_EVIDENCE')
    v=dict(**identity(t),visual_snapshot_ref=t['visual_snapshot_ref'],visual_spec_version='R03.1',
           profile_id=profile['profile_id'],profile_version=br.PROFILE_VERSION,version=row['version'],
           parameter_values=book.pairs(row),parameter_sources={k:b['authorization_ref'] for k,b in binds.items()},
           constraint_levels={k:b['constraint_level'] for k,b in binds.items()},
           requiredness={k:b['resolved_requiredness'] for k,b in binds.items()},
           value_states={k:b['value_state'] for k,b in binds.items()},
           measurement_basis_refs={k:b['measurement_scope'] for k,b in binds.items()},
           reference_image_refs=links,reference_image_sha256={ref['id']:ref['sha256']},
           native_content_sha256=row['content_sha256'],event=row['event'],
           product_snapshot_sha256=product['snapshot_sha256'],production_status='BLOCKED')
    return dict(v,snapshot_sha256=digest(v)),book
