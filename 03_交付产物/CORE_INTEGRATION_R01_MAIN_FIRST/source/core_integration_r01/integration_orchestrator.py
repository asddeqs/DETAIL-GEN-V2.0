"""Straight-line CORE contract experiment with an optional synthetic MAIN handoff."""
from . import task_run_port as tr, product_port, asset_port, constraint_port, visual_spec_port
from . import template_port, prompt_compiler_port, main_engine_port, qa_port, delivery_port


def production_gate(context):
    return dict(status='BLOCKED',blockers=tr.BLOCKERS,main_calls=0,task_created=False)


def run_offline(host, *, measurement='NATIVE', main_handoff=None):
    t=host.task
    calls=[]
    out=dict(scope=tr.MODE,production=production_gate(t),calls=calls,packet={})
    packet=out['packet']
    def requested():
        return tr.digest([host.brief,host.visual,host.template,host.request,host.evidence,
                          host.asset_request,host.permit,host.profile,host.roots,host.technical_only])
    stage='TASK'
    try:
        tr.task(t)
        input_pin=requested()
        tr.require(measurement in ('NATIVE','CONTRACT_FIXTURE'),'INVALID_MODE')
        tr.require(t.get('execution_state')!='UNKNOWN_EXECUTION','UNKNOWN_EXECUTION')
        tr.require(t.get('execution_state')=='TEST_ONLY','NO_DISPATCH')
        def step(name):
            nonlocal stage
            stage=name
            calls.append(name)
        def product():
            return product_port.read_product(t,host.repo,host.request,host.evidence)
        def asset():
            return asset_port.read_asset(t,host.assets,host.asset_request,host.permit,host.tick)
        step('PRODUCT')
        p=packet['product']=product()
        tr.require(not p['unresolved_fields'],'PRODUCT_FACT_BLOCKED')
        step('ASSET')
        a,data=asset()
        packet['asset']=a
        step('PRODUCT_CONSTRAINT_'+measurement)
        if measurement=='NATIVE':
            out['native_constraint']=constraint_port.native_review(t,host.repo,host.binding,p,
                host.review_ref,host.proposal,host.pins)
            raise tr.Blocked('NATIVE_MAIN_REFERENCE_NOT_APPROVED')
        review=host.contract_observation(p,a)
        step('VISUAL')
        v,book=visual_spec_port.snapshot(t,p,host.visual,host.style,host.tick)
        packet['visual']=v
        step('SCOPE_AND_REFERENCE')
        c=packet['constraint']=constraint_port.result(t,p,a,v,review)
        step('TEMPLATE')
        def template():
            return template_port.inspect(t,host.adapter,host.template,a)
        m=packet['template']=template()
        step('COMPILER')
        packet['prompt']=prompt_compiler_port.compile_main(t,p,a,c,v,m,host.brief)
        if main_handoff is not None:
            step('ORDER_BINDING')
            main_handoff.bind_order(t, packet, host)
        step('FREEZE')
        packet['request']=dict(**tr.identity(t),sha256=input_pin)
        frozen=tr.freeze(t,packet)
        out['frozen_sha256']=frozen.sha256
        def refresh():
            tr.verify(t,packet,frozen)
            tr.require(input_pin==requested(),'REQUEST_CHANGED')
            ref=host.visual['reference_refs'][0]
            tr.require(ref['start']<=host.tick<ref['end'],'REFERENCE_EXPIRED')
            book.advance_tick(host.tick)
            book.effective()
            tr.require(book.read()['content_sha256']==v['native_content_sha256'] and
                       p==product() and a==asset()[0] and m==template() and
                       v['reference_image_sha256'][host.visual['reference_refs'][0]['id']]==tr.sha(host.style),
                       'SOURCE_CHANGED')
        host.after_freeze(packet,frozen)
        refresh()
        if main_handoff is None:
            step('MAIN_CONTRACT_FIXTURE')
            receipt=main_engine_port.synthetic_handoff(t,packet,frozen,data,host)
        else:
            step('MAIN_SCHEDULER_HANDOFF')
            receipt=main_handoff.render(t,packet,frozen,host)
        out['receipt']=receipt
        host.before_qa()
        step('QA')
        qa,binding=qa_port.assess(t,packet,frozen,receipt,host.path,host.reports,host.technical_only)
        out.update(qa=qa,report=binding[0])
        tr.require(qa['qa_status']=='PASS','QA_NOT_PASS')
        host.after_qa(qa)
        refresh()
        qa_port.recheck(t,packet,frozen,receipt,qa,binding)
        step('DELIVERY_FIXTURE')
        out.update(delivery_port.deliver_fixture(t,packet,frozen,receipt,qa,binding,host))
        out['status']='SYNTHETIC_PACKAGE_ONLY'
    except Exception as exc:
        out.update(status='UNKNOWN_EXECUTION' if str(exc)=='UNKNOWN_EXECUTION' else 'BLOCKED',
                   failed_stage=stage,reason=str(exc),error_type=type(exc).__name__,
                   upstream_code=getattr(exc,'code',None),cause=repr(exc.__cause__))
    return out
