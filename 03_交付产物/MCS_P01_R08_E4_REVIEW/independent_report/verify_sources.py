from pathlib import Path
import sys,subprocess,hashlib,json,re
repo=Path(sys.argv[1]);ev=Path(sys.argv[2]);original=Path(sys.argv[3]);E1='3be27dfdc057b73b15e40bd438677919409daf8e';E3='ce0596c2f0b8c3b38b48e2d145a7d412afe8825e';parent='429a13ac862dcb8cae73104fb417b02290ad95d7'
def git(*args):return subprocess.check_output(['git',*args],cwd=repo)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def out(name,obj):(ev/name).write_text(json.dumps(obj,indent=2,ensure_ascii=False),encoding='utf-8')
engine='02_代码骨架/engines/main_gen_edge61_c01/';candidate='02_代码骨架/src/ecommerce_visual/production/candidates/'
m=json.loads((repo/engine/'compatibility_manifest.json').read_text('utf-8'))
rows=[]
for name,pin in m['original_source_pins'].items():
 rel=engine+name;b=(repo/rel).read_bytes();o=(original/name).read_bytes();before=git('show',E1+':'+rel)
 rows.append({'path':rel,'e3_sha256':sha(b),'e1_blob_sha256':sha(before),'original_sha256':sha(o),'original_manifest_sha256':pin,'original_matches':sha(o)==pin,'e3_matches_source_pin':sha(b)==m['source_pins'][name],'e3_same_as_e1':b==before})
protected=['02_代码骨架/src/ecommerce_visual/adapters/legacy/main/'+x for x in ['runtime_binding.py','postprocess_bridge.py','source_pins.py']]+[candidate+'mcs_identity.py',engine+'profile.json']
pr=[]
for rel in protected:
 b=(repo/rel).read_bytes();before=git('show',E1+':'+rel);after=git('show',E3+':'+rel)
 pr.append({'path':rel,'working_sha256':sha(b),'e1_blob_sha256':sha(before),'e3_blob_sha256':sha(after),'git_blobs_equal':before==after,'checkout_equals_blob_or_eol_only':b.replace(b'\r\n',b'\n')==after.replace(b'\r\n',b'\n')})
adapters=[{'path':candidate+n,'sha256':sha((repo/candidate/n).read_bytes()),'manifest_sha256':pin,'matches':sha((repo/candidate/n).read_bytes())==pin} for n,pin in m['adapter_pins'].items()]
changed=git('diff','--name-only','-z',parent,E3).decode('utf-8').strip('\0').split('\0')
allowed={'.gitattributes',engine+'compatibility_manifest.json',candidate+'main_edge61_state.py',candidate+'main_edge61_supervisor.py',candidate+'main_edge61_contract.py',candidate+'main_edge61_bridge.py','02_代码骨架/tests/adapter/test_main_edge61_p1p2.py'}
allowed_diff=all(x in allowed or x.startswith('03_交付产物/MCS_P01_R08_E3_FIX/') for x in changed)
status=git('status','--porcelain').decode();head=git('rev-parse','HEAD').decode().strip();tree=git('rev-parse',E3+'^{tree}').decode().strip()
checksums=[]
for line in (repo/'03_交付产物/MCS_P01_R08_E3_FIX/SHA256SUMS.txt').read_text('utf-8').splitlines():
 h,rel=line.split('  ',1);actual=sha((repo/rel).read_bytes());checksums.append({'path':rel,'expected_sha256':h,'actual_sha256':actual,'matches':h==actual})
logs=[]
for mode in ['normal_final','optimized_final','normal_p1p2_final','optimized_p1p2_final']:
 base=repo/'03_交付产物/MCS_P01_R08_E3_FIX';summary=json.loads((base/(mode+'_summary.json')).read_text('utf-8'));log=(base/(mode+'.log')).read_text('utf-8');names=re.findall(r'^(test_\S+).*?\.\.\. (ok|FAIL|ERROR|skipped.*?)$',log,re.M)
 logs.append({'resource_ref':'E3_DELIVERY/'+mode,'summary':summary,'logged_test_count':len(names),'logged_ok_count':sum(x[1]=='ok' for x in names),'reported_count':sum(x['tests_run'] for x in summary['suites'].values()),'counts_match':len(names)==sum(x['tests_run'] for x in summary['suites'].values()),'sha256':sha((base/(mode+'.log')).read_bytes())})
result={'fixed_commit':E3,'head':head,'tree':tree,'worktree_clean':not status,'status':status,'original_eight_and_candidate':rows,'protected':pr,'adapter_pin_checks':adapters,'changed_paths_vs_e2':changed,'only_allowed_diff':allowed_diff,'delivery_checksums':checksums,'historical_test_evidence':logs,'manifest_sha256':sha((repo/engine/'compatibility_manifest.json').read_bytes())}
result['success']=head==E3 and not status and allowed_diff and all(x['original_matches'] and x['e3_matches_source_pin'] and x['e3_same_as_e1'] for x in rows) and all(x['git_blobs_equal'] and x['checkout_equals_blob_or_eol_only'] for x in pr) and all(x['matches'] for x in adapters+checksums) and all(x['counts_match'] for x in logs)
out('source_and_test_verification.json',result)
print(json.dumps({k:result[k] for k in ['head','tree','worktree_clean','only_allowed_diff','manifest_sha256','success']},indent=2));print('original_source_count',len(rows),'protected_count',len(pr),'checksum_count',len(checksums));print('historical_logs',[(x['resource_ref'],x['logged_ok_count'],x['counts_match']) for x in logs]);sys.exit(0 if result['success'] else 1)
