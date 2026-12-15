"""Run in a fresh interpreter, ordinary mode and -O. All outputs are test evidence."""
import sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from bootstrap import ROOT, reviewed
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import ExitStack
import json, inspect, sys, traceback, unittest, zipfile
import ref_rules
from ecommerce_visual.product_constraints.evaluator import ProductConstraintEvaluator
from core_integration_r01.integration_orchestrator import production_gate, run_offline
from core_integration_r01.task_run_port import digest, sha, MODE, identity
from core_integration_r01.product_port import read_product
from fixtures import Host

failed=0
dest=Path(sys.argv[1]).resolve()
dest.mkdir(parents=True,exist_ok=False)


def check(test,detail):
    if not test:
        raise AssertionError(str(detail)[:1300])


def case(name,fn,kind='INTEGRATION_CONTRACT_TEST'):
    global failed
    row=dict(test_id=name,scope=MODE,category=kind,runtime='REAL_RUNTIME_NOT_EXECUTED',
             dependency='P2_HISTORICAL_CONTROL' if reviewed else 'P2_CURRENT_BASELINE')
    try:
        row['result']=fn()
        row['status']='PASS'
    except Exception:
        failed+=1
        row.update(status='FAIL',error=traceback.format_exc())
    print(json.dumps(row,ensure_ascii=False),flush=True)


def scenario(name,expected,modify=None,*,native=False,pieces=1):
    def run():
        with TemporaryDirectory(prefix='syn-') as tmp:
            c=unittest.TestCase()
            try:
                h=Host(Path(tmp),c,pieces,omit_function=name=="missing")
                h.fault=name
                if modify:
                    modify(h)
                output=run_offline(h,measurement='NATIVE' if native else 'CONTRACT_FIXTURE')
                (dest/(name+'.json')).write_bytes(json.dumps(output,ensure_ascii=False,indent=1).encode())
                actual=output.get('failed_stage',output['status'])
                info=dict(expected=expected,actual=actual,reason=output.get('reason'),
                          calls=output['calls'],synthetic_handoffs=h.renders,production_calls=0)
                check(actual==expected,info)
                check(output['production']['status']=='BLOCKED','gate')
                if name in ('missing','unverified','conflicted'):
                    states=output['packet']['product']['fact_states']
                    check(name.upper() in states.values(),states)
                if name=='native':
                    check(output['upstream_code']==('SOURCE_READ_FAILED' if reviewed else 'DEPENDENCY_PIN_MISMATCH'),info)
                    if reviewed:
                        check('source_dependencies' in output['cause'],output['cause'])
                if 'MAIN_CONTRACT_FIXTURE' not in output['calls']:
                    check(not h.renders and not h.path.exists(),'called after rejection')
                if name=='overwrite':
                    check(h.path.read_bytes()==b'previous','old output changed')
                if name in ('unknown','previous_unknown'):
                    check(output['status']=='UNKNOWN_EXECUTION' and h.renders==int(name=='unknown'),info)
                if name=='default_qa':
                    check(output['qa']['qa_status']=='BLOCKED','missing mandatory capability')
                if expected!='SYNTHETIC_PACKAGE_ONLY':
                    check(not list(h.output.rglob('package.zip')),'published after failure')
                    return info
                pack=output['packet']
                for item in [*pack.values(),output['receipt'],output['qa'],output['delivery'],output['trace']]:
                    check(identity(item)==identity(h.task),'cross run')
                facts=pack['product']['verified_facts']
                check(facts['package_quantity']['sales_unit_label']==('PAIR' if pieces==2 else 'SINGLE'),'package')
                prompt=pack['prompt']
                native_out=prompt['native']
                check(len(native_out['slot_reports'])==len(prompt['slot_mapping'])==8 and
                      native_out['registry_status']=='SPECIFIED_NOT_ACTIVE' and
                      prompt['prompt_sha256']==sha(prompt['compiled_prompt'].encode()),'slots')
                check(all(k in prompt['compiled_prompt'] for k in pack['visual']['parameter_values']),'parameter loss')
                check('SLOT-PRODUCT_CONSTRAINT' in native_out['slot_inputs'] and
                      facts['package_quantity']['sales_unit_label'] in prompt['compiled_prompt'],'fact loss')
                if name=='variant':
                    check('Warm synthetic scene' in prompt['compiled_prompt'] and
                          pack['visual']['parameter_values']['camera.iso']==[400,None] and
                          pack['visual']['parameter_values']['camera.focal_length']==[85,'mm'] and
                          pack['visual']['parameter_values']['composition.product_occupancy']==[70,'%'],'variant')
                soft=pack['visual']['event']['soft_changes']['lighting.key_light_direction']
                check(soft['original_reference_sha256']==sha(h.style)==soft['new_reference_sha256'],'SOFT loss')
                check(output['qa']['visual_result']=='NOT_SUPPORTED' and output['qa']['file_integrity_result']=='PASS',
                      'QA scope')
                path=Path(output['native_receipt']['zip_path'])
                with zipfile.ZipFile(path) as archive:
                    body={n:archive.read(n) for n in archive.namelist()}
                check([sha(data) for n,data in body.items() if n.endswith('.png')]==[output['qa']['output_sha256']],
                      'PNG mismatch')
                check(digest(output['trace'])==output['delivery']['trace_sha256'] and
                      digest(output['trace']) in list(map(sha,body.values())),'trace missing')
                check(sha(body['MANIFEST/manifest.json'])==output['delivery']['manifest_sha256'],'manifest')
                if name=='happy':
                    (dest/'synthetic-package.zip').write_bytes(path.read_bytes())
                    (dest/'synthetic-file-test.png').write_bytes(h.path.read_bytes())
                return info
            finally:
                c.doCleanups()
    case(name,run)


scenario('native','PRODUCT_CONSTRAINT_NATIVE',native=True)
if reviewed:
    sys.exit(int(bool(failed)))


def shapes():
    shapes=json.loads((ROOT/'original_call_shape.json').read_bytes())
    for f in ['create_png_pipeline','render_and_save']:
        import ast
        n=next(n for n in ast.walk(ast.parse((ROOT/'fixtures.py').read_bytes()))
               if isinstance(n,ast.FunctionDef) and n.name==f)
        check(ast.unparse(n.args).removeprefix('self, ')==shapes[f]['signature'],f)
    return shapes


def gate():
    x=production_gate({})
    check(x['main_calls']==0 and 'TASK_RUN_PORT_NOT_FOUND' in x['blockers']
          and 'MAIN_R11_6_RUNTIME_NOT_RESTORED' in x['blockers'],x)
    return x


def references():
    try:
        ref_rules.verify_active([ref_rules.manifest('A')],['A'],task_id='SIM-MAIN-1',
                                profile='MAIN_VISUAL_PROFILE')
    except ValueError as exc:
        check(str(exc)=='WRONG_PROFILE',exc)
        return str(exc)
    raise AssertionError('unauthorized reference')


def no_view():
    response=ProductConstraintEvaluator().evaluate(None,product_id='P',sku_id='S1',
        master_ref=None,task_scope=None,task_type='MAIN',review_ref=None,proposal={})
    check(response['decision']=='BLOCKED' and 'LIVE_VIEW_REQUIRED' in response['block_reasons'],response)
    return response


for fn in [shapes,gate,references,no_view]:
    case(fn.__name__,fn,'COMPONENT_TEST')
scenario('happy','SYNTHETIC_PACKAGE_ONLY')
scenario('pair','SYNTHETIC_PACKAGE_ONLY',pieces=2)
def variant(h):
    changes=h.visual['requested_visual_changes']
    changes['camera.focal_length']=[85,'mm']
    changes['camera.iso']=[400,None]
    changes['composition.product_occupancy']=[70,'%']
    h.brief['slot_inputs']['SLOT-STYLE_CONFIRMATION']['exchange']['slot_payload']['style_name']='Warm synthetic scene'
    h.task['brief_sha256']=digest(h.brief)


scenario('variant','SYNTHETIC_PACKAGE_ONLY',variant)
scenario('line','TASK',lambda h:h.task.update(production_line='CAROUSEL'))
scenario('previous_unknown','TASK',lambda h:h.task.update(execution_state='UNKNOWN_EXECUTION'))
scenario('product','PRODUCT',lambda h:h.request.update(product_id='HX28'))
scenario('missing','PRODUCT')
scenario('product_version','PRODUCT',lambda h:h.request.update(product_version='R404'))
scenario('unverified','PRODUCT',lambda h:h.evidence['facts'].pop('color'))
scenario('conflicted','PRODUCT',lambda h:h.evidence['facts'].update(color='wrong'))
scenario('asset_version','ASSET',lambda h:h.asset_request.update(asset_version='R0'))
scenario('asset_role','ASSET',lambda h:h.asset_request.update(usage_scope='STYLE'))
scenario('asset_product','ASSET',lambda h:h.asset_request.update(requested_product_id='other'))
scenario('revoked','ASSET',lambda h:h.permit.update(status='REVOKED'))
scenario('expired','ASSET',lambda h:h.permit.update(end=2))
scenario('sha','ASSET',lambda h:h.photo.write_bytes(b'changed'))
scenario('pending','VISUAL',lambda h:h.visual.update(decision='PENDING'))
scenario('style','VISUAL',lambda h:setattr(h,'style',b'other'))
scenario('fact_edit','VISUAL',lambda h:h.visual['requested_visual_changes'].update({'facts.color':['red',None]}))
scenario('hard','SCOPE_AND_REFERENCE')
scenario('wrong_template','TEMPLATE',lambda h:h.template.update(production_line='CAROUSEL'))
scenario('template_version','TEMPLATE',lambda h:h.template.update(template_version='R2'))
scenario('template_sha','TEMPLATE',lambda h:h.template.update(template_sha256='0'*64))
scenario('prompt','COMPILER',lambda h:h.brief['task_context'].update(product_id='HX28'))
scenario('unmapped','COMPILER',lambda h:h.visual['requested_visual_changes'].update({'camera.aperture':['f/4',None]}))
for n in ['change','brief','expire','replace','template']:
    scenario(n,'FREEZE')
for n in ['unknown','overwrite','return']:
    scenario(n,'MAIN_CONTRACT_FIXTURE')
for n in ['dimensions','corrupt','changed_after_qa','qa_run']:
    scenario(n,'QA')
scenario('default_qa','QA',lambda h:setattr(h,'technical_only',False))
for n in ['no_grant','wrong_grant']:
    scenario(n,'DELIVERY_FIXTURE')
sys.exit(int(bool(failed)))
