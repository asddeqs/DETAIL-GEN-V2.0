"""Read-only fixed-commit and existing evidence audit; output contains no private paths."""
import hashlib,json,subprocess,sys
from pathlib import Path

repo,rawroot,original,out=map(Path,sys.argv[1:5])
delivery=repo/'03_交付产物/MCS_P01_R08_G2_IMPLEMENTATION'
engine=repo/'02_代码骨架/engines/main_gen_edge61_c02'
def h(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(p.read_bytes())
def git(*args):return subprocess.check_output(['git','-C',str(repo),*args])
commit='9bebc107e53e3354e4c0e82ee18eaf54f92e051a'
base='2b12687aa6168eafec5dc7b751ee1f831e966cf6'
rows=read(delivery/'SOURCE_DIFF_AND_PROTECTION.json')['changes']
actual=git('diff','--name-only','-z',base,commit).decode().split('\0')[:-1]
approved=[r['path'] for r in read(repo/'03_交付产物/MCS_P01_R08_G1_PROCESS_OBSERVER_DESIGN/MINIMUM_CHANGESET_PROPOSED.json')['files']]
implementation=[p for p in actual if not p.startswith('03_交付产物/MCS_P01_R08_G2_IMPLEMENTATION/')]
checks={'fixed_head':git('rev-parse','HEAD').decode().strip()==commit,
        'worktree_clean_before':not git('status','--porcelain').strip(),
        'exact_17_scope':set(implementation)==set(approved) and len(implementation)==17,
        'delivery_after_hashes_match':all(h((repo/r['path']).read_bytes())==r['after_sha256'] for r in rows),
        'implementation_worktree_equals_fixed_commit':all((repo/p).read_bytes()==git('show',commit+':'+p) for p in approved),
        'c01_unchanged_since_e3':not git('diff','ce0596c2f0b8c3b38b48e2d145a7d412afe8825e',commit,'--','02_代码骨架/engines/main_gen_edge61_c01').strip()}
manifest=read(engine/'compatibility_manifest.json')
checks['manifest_sha256']=h((engine/'compatibility_manifest.json').read_bytes())
checks['original_source_matches_pins']=all(h((original/p).read_bytes())==v for p,v in manifest['original_source_pins'].items())
checks['c01_source_matches_pins']=all(h((engine.parent/'main_gen_edge61_c01'/p).read_bytes())==v for p,v in manifest['c01_source_pins'].items())
checks['c02_source_matches_pins']=all(h((engine/p).read_bytes())==v for p,v in manifest['source_pins'].items())
checks['profile_field_count']=len(read(engine/'profile.json'))
checks['profile_bytes_unchanged']=(engine/'profile.json').read_bytes()==(engine.parent/'main_gen_edge61_c01/profile.json').read_bytes()
oldroot=engine.parent/'main_gen_edge61_c01'
old=(oldroot/'functions.py').read_bytes();new=(engine/'functions.py').read_bytes()
new=new.replace(b'profile, output_root, process_observer):',b'profile, output_root):')
new=new.replace(b'render_composition(composition, profile=bound_profile, process_observer=process_observer)',b'render_composition(composition, profile=bound_profile)')
checks['independent_functions_inverse_byte_match']=new==old
old=(oldroot/'modules/browser_render.py').read_bytes();new=(engine/'modules/browser_render.py').read_bytes()
new=new[:new.index(b'# C02_OBSERVER_CLIENT_BEGIN')]+old[old.index(b'def _processes('):old.index(b'def _sandbox(')]+new[new.index(b'def _sandbox('):]
pairs=[(b'async def _cleanup(context, runtime, profile_path, owned, process_observer):',b'async def _cleanup(context, runtime, profile_path, owned):'),
 (b'_processes(process_observer,timeout=1.5,phase="cleanup")',b'_processes(timeout=1.5)'),
 (b'async def _render(composition, profile, raw, resources, protected, process_observer):',b'async def _render(composition, profile, raw, resources, protected):'),
 (b'_processes(process_observer,timeout=min(2,max(0,min(deadline,stage_deadline)-time.monotonic())))',b'_processes()'),
 (b'_cleanup(context, runtime, profile_path, owned, process_observer)',b'_cleanup(context, runtime, profile_path, owned)'),
 (b'def render_composition(composition: CompositionResult, *, profile: RenderProfile, process_observer: ProcessObserver)',b'def render_composition(composition: CompositionResult, *, profile: RenderProfile)'),
 (b'    require(type(process_observer) is ProcessObserver,"OBSERVER_BINDING_INVALID","Parent-bound observer required")\n',b''),
 (b'_render(composition, profile, raw, resources, protected, process_observer)',b'_render(composition, profile, raw, resources, protected)')]
for a,b in pairs:new=new.replace(a,b)
checks['independent_renderer_inverse_byte_match']=new==old
checks['protected_state_identity_adapter_blobs_unchanged']=not git('diff','ce0596c2f0b8c3b38b48e2d145a7d412afe8825e',commit,'--',
    '02_代码骨架/src/ecommerce_visual/production/candidates/main_edge61_state.py',
    '02_代码骨架/src/ecommerce_visual/production/candidates/mcs_identity.py',
    '02_代码骨架/src/ecommerce_visual/adapters/legacy/main').strip()
sys.path.insert(0,str(repo/'02_代码骨架/src'))
from ecommerce_visual.production.candidates.main_edge61_contract import load_contract,Edge61Error
contract,data=load_contract(engine,manifest_sha256='15aa8a1fccc6d1f091b9288e1a67ba9099ee3fb383aa8361b2c42dab162373ac',
                            approval_path=delivery/'OWNER_DEVELOPMENT_AUTHORIZATION.json')
checks['independent_read_only_contract_load_fixed_external_pin']=data['manifest']['engine_id']=='MAIN-GEN-EDGE61-C02'
try:
    load_contract(engine,manifest_sha256='0'*64,approval_path=delivery/'OWNER_DEVELOPMENT_AUTHORIZATION.json')
    checks['wrong_external_manifest_pin_rejected']=False
except Edge61Error as exc:checks['wrong_external_manifest_pin_rejected']=exc.code=='PIN_MISMATCH'
history=read(delivery/'ITERATION_HISTORY.json')
evidence=[]
for it in history['iterations']:
    source=it['source'];raw=(rawroot/source).read_bytes();r=json.loads(raw);pub=read(delivery/'test_evidence'/source)
    evidence.append({'source':source,'sha256':h(raw),'raw_sha_matches_history':h(raw)==it['raw_sha256'],
        'raw_sha_matches_public_wrapper':h(raw)==pub['raw_sha256'],
        'tests_run':r['tests_run'],'success':r['success'],'optimize':r.get('optimize'),
        'manifest_sha256':r.get('manifest_sha256'),'skipped':r.get('skipped'),
        'failure_test_ids':[x[0] for x in r.get('failures',[])]+[x[0] for x in r.get('errors',[])],
        'cold_count':sum(x['kind']=='COLD' for x in r.get('performance',[])),
        'hot_count':sum(x['kind']=='HOT' for x in r.get('performance',[]))})

def compare(raw,pub,issues,path=''):
    if isinstance(raw,dict) and isinstance(pub,dict):
        for k,v in raw.items():
            if k in pub:compare(v,pub[k],issues,path+'/'+k)
            elif k+'_redacted' in pub:
                d=pub[k+'_redacted'];encoded=(v if isinstance(v,str) else json.dumps(v,ensure_ascii=False)).encode('utf-8')
                if isinstance(v,str) and isinstance(d,dict) and 'sha256' in d:
                    if h(encoded)!=d['sha256'] or len(encoded)!=d['encoded_byte_count']:issues.append(path+'/'+k+': redacted hash mismatch')
            else:issues.append(path+'/'+k+': absent')
    elif isinstance(raw,list) and isinstance(pub,list):
        if len(raw)!=len(pub):issues.append(path+': length mismatch')
        else:
            for i,(a,b) in enumerate(zip(raw,pub)):compare(a,b,issues,path+'/'+str(i))
    elif raw!=pub:
        if isinstance(raw,str) and raw.replace(str(repo),'REPO')==pub:issues.append(path+': repository path redaction verified')
        else:issues.append(path+': other transformed value')

comparisons={}
for name in ('accepted_normal_all.json','accepted_optimized_all.json','final_normal_all.json','normal_regression.json'):
    issues=[];compare(read(rawroot/name),read(delivery/'test_evidence'/name)['result'],issues)
    comparisons[name]={'differences_count':len(issues),'differences_first_12':issues[:12]}

performance={}
required={'job_id','worker_pid','worker_create_time','descendant_processes','job_members','exit_status',
          'cleanup_started_at','cleanup_finished_at','cleanup_result','cleanup_errors','manual_reconciliation_required'}
for mode in ('normal','optimized'):
    r=read(rawroot/f'accepted_{mode}_all.json');p=r['performance'];cold=[x for x in p if x['kind']=='COLD'];hot=[x for x in p if x['kind']=='HOT']
    cold_snaps=[s for x in cold for s in x['audit']['observer']['snapshots']]
    hot_snaps=[x['timing'] for x in hot]
    performance[mode]={'cold':len(cold),'hot':len(hot),'cold_distinct_job_ids':len({x['audit']['job_id'] for x in cold}),
        'hot_distinct_job_ids':len({x['job_id'] for x in hot}),
        'ready_min':min(x['audit']['observer']['timing']['ready_seconds'] for x in cold),
        'ready_max':max(x['audit']['observer']['timing']['ready_seconds'] for x in cold),
        'hot_full_rpc_max':max(x['client']['rpc_client_seconds'] for x in hot),
        'snapshots_within_phase_budgets':all(s['ok'] and s['total_seconds'] <= (1.5 if s['phase']=='cleanup' else 2) for s in cold_snaps+hot_snaps),
        'client_rpc_within_phase_budgets':all(s['ok'] and s['rpc_client_seconds'] <= (1.5 if s['phase']=='cleanup' else 2) for s in [s for x in cold for s in x['client']['client_evidence']]+[x['client'] for x in hot]),
        'job_audit_count':len(r['job_audits']),'all_job_audits_have_11_fields':all(required<=x.keys() for x in r['job_audits'])}
normal=read(rawroot/'accepted_normal_all.json');optimized=read(rawroot/'accepted_optimized_all.json')
checks['same_55_test_ids_normal_optimized']=normal['test_ids']==optimized['test_ids'] and len(normal['test_ids'])==55
nreg=read(rawroot/'final_normal_regression.json');oreg=read(rawroot/'final_optimized_regression.json')
checks['same_56_regression_ids_normal_optimized']=nreg['test_ids']==oreg['test_ids'] and len(nreg['test_ids'])==56
early=read(rawroot/'final_normal_all.json')
fail_samples=[x for x in early['performance'] if x.get('error')]
early_summary=[{'kind':x['kind'],'sample':x['sample'],'error_code':x['error'].split(':')[0],
                'ready_attempt_seconds':x['evidence']['supervision']['observer']['timing'].get('ready_attempt_seconds'),
                'worker_resumed':x['evidence']['supervision']['worker_resumed'],
                'cleanup_result':x['evidence']['supervision']['cleanup_result']} for x in fail_samples]
result={'fixed_commit_checks':checks,'existing_evidence_files':evidence,'sanitized_comparisons':comparisons,
        'independent_performance_recalculation':performance,'retained_early_failed_samples':early_summary,
        'worktree_clean_after':not git('status','--porcelain').strip()}
out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(result,ensure_ascii=True))
