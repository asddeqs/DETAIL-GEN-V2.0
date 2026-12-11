"""Read-only candidate checks; fixtures never enter run_c03 or an engine.

Arguments are repository, original development evidence, output JSON paths.
This script does not start a browser, invoke a pipeline, or create a PNG.
"""
import ast
import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

repo, development, output = map(Path, sys.argv[1:])
sys.path.insert(0, str(repo / '02_代码骨架/src'))
from ecommerce_visual.production.candidates import main_c03 as c03
from ecommerce_visual.production.candidates.main_edge61_contract import Edge61Error
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity

BASE = '76eabb2404981a03d3fbb9d4322ffaebf81a31da'
COMMIT = '357647fba5025df51625b4b5d8fb09a84574b16c'
PATHS = [
    '.gitattributes',
    '02_代码骨架/src/ecommerce_visual/adapters/legacy/main/c03_browser_render.py',
    '02_代码骨架/src/ecommerce_visual/production/candidates/main_c03.py',
    '02_代码骨架/tests/adapter/test_main_c03.py',
]
checks = []
def check(name, condition):
    checks.append({'id': name, 'pass': bool(condition)})
    if not condition:
        raise RuntimeError('INDEPENDENT_CHECK_FAILED: ' + name)
def digest(data):
    return hashlib.sha256(data).hexdigest()
def git(*args):
    return subprocess.check_output(['git', *args], cwd=repo)
def write(path, value):
    payload = (json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2) + '\n').encode()
    path.write_bytes(payload)
    return digest(payload)

check('fixed_commit_and_clean_worktree', git('rev-parse', 'HEAD').decode().strip() == COMMIT and not git('status', '--porcelain'))
changed = git('diff', '--name-only', '-z', BASE, COMMIT).decode().split('\0')[:-1]
check('exact_four_implementation_paths', set(p for p in changed if not p.startswith('03_交付产物/MAIN_C03_IMPLEMENTATION/')) == set(PATHS))
for path in PATHS:
    check('working_bytes_match_commit:' + path, (repo/path).read_bytes() == git('show', COMMIT + ':' + path))
before = git('show', BASE + ':.gitattributes')
after = (repo/'.gitattributes').read_bytes()
suffix = after[len(before):].decode()
rules = [row for row in suffix.splitlines() if row.strip() and not row.startswith('#')]
check('attributes_append_only_three_rules', after.startswith(before) and rules == ['"' + p + '" -text' for p in PATHS[1:]])

renderer = c03.RENDERER.read_bytes()
c01 = (repo/'02_代码骨架/engines/main_gen_edge61_c01/modules/browser_render.py').read_bytes()
original = c01.replace(b'profile_id="G2-06-A-EDGE61-C01"', b'profile_id="G2-06-A-R02"').replace(b'158.0.4370.61', b'158.0.4370.45').replace(b'a650903e4105d1524e5e71aa19a38879699a803e9393bb60be5a5238c5ed85bd', b'7b8f341751a1b3ccf73858cf5a5813616976b849748ea3ac6fc796cd93516c0f')
check('comparison_origin_matches_frozen_original_pin', digest(original) == c03.ORIGINAL_PINS['modules/browser_render.py'])
old, new = ast.parse(original), ast.parse(renderer)
functions = lambda tree: {n.name: ast.dump(n) for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
old_funcs, new_funcs = functions(old), functions(new)
unchanged = ('_sha','_digest','_require','_immutable','_box','_overlap','_geometry','_svg_structure','_verify_dom','_inputs','_take_samples','_frame','_load_resources','render_composition')
check('all_14_mature_functions_unchanged', all(old_funcs[n] == new_funcs[n] for n in unchanged))
launch = lambda tree: [ast.dump(n) for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'launch_persistent_context']
check('launch_call_identical_including_chromium_sandbox_true', len(launch(new)) == 1 and launch(old) == launch(new))
old_profile = c03.source_profile(original)
profile = c03.profile_values()
check('exact_three_profile_deltas_only', {k for k in profile if profile[k] != old_profile[k]} == {'profile_id','browser_version','browser_sha256'})
check('worker_compiles_without_execution', compile(c03.WORKER, '<C03_WORKER_NOT_EXECUTED>', 'exec') is not None)
runner_tree = ast.parse(Path(c03.__file__).read_bytes())
calls = [n for n in ast.walk(runner_tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'run_worker']
check('single_native_job_call_observation_none', len(calls) == 1 and any(k.arg == 'observation' and isinstance(k.value, ast.Constant) and k.value.value is None for k in calls[0].keywords))
check('no_c02_runtime_or_reconciliation_calls', not any(isinstance(n, ast.Call) and ((isinstance(n.func, ast.Name) and n.func.id in {'process_edge61','load_contract'}) or (isinstance(n.func, ast.Attribute) and n.func.attr in {'create','reconcile','reset'})) for n in ast.walk(runner_tree)))

package = repo/'03_交付产物/MAIN_C03_IMPLEMENTATION'
normal = json.loads((package/'NORMAL_TEST_RESULT.json').read_bytes())
optimized = json.loads((package/'OPTIMIZED_TEST_RESULT.json').read_bytes())
raw_hashes = {}
for label, data, filename in (('normal', normal, 'final2_normal.json'), ('optimized', optimized, 'final2_optimized.json')):
    r = data['result']
    check('recorded_' + label + '_37_success_no_skips', r['tests_run'] == 37 and r['success'] is True and not r['errors'] and not r['failures'] and not r['skipped'])
    check('recorded_' + label + '_source_pins_stable', r['source_pins_before'] == r['source_pins_after'] == {p:digest((repo/p).read_bytes()) for p in PATHS})
    raw_hashes[label] = digest((development/filename).read_bytes())
    check('raw_' + label + '_evidence_sha_matches_public_reference', raw_hashes[label] == data['raw_sha256'])
check('recorded_normal_and_optimized_same_37_test_ids', normal['result']['test_ids'] == optimized['result']['test_ids'] and len(set(normal['result']['test_ids'])) == 37 and normal['result']['optimized'] == 0 and optimized['result']['optimized'] == 1)

# Deliberately synthetic admission-only fixtures. No real asset, state store,
# grant authority or environment binding is supplied. Never call run_c03.
identity = TaskIdentity('TEST_ONLY_PRODUCT','INDEPENDENT_C03_TASK','INDEPENDENT_C03_RUN','MAIN','MAIN-01')
with tempfile.TemporaryDirectory(prefix='pure-fixtures-', dir=output.parent) as fixture:
    root = Path(fixture)
    review = {'decision':'REVIEW_PASS','engine_id':c03.ENGINE_ID,'code_commit':COMMIT,'runner_sha256':digest(Path(c03.__file__).read_bytes()),'renderer_sha256':digest(renderer),'TEST_ONLY_SCHEMA_NOT_APPROVAL':True}
    review_path = root/'schema_review.json'
    grant_path = root/'schema_grant.json'
    review_sha = write(review_path, review)
    now = datetime.now(timezone.utc)
    grant = {'schema':'main-c03-technical-run/1','engine_id':c03.ENGINE_ID,'scope':'ONE_MAIN01_TECHNICAL_POSTPROCESS','approved':True,'allow_browser':True,'allow_real_engine':True,'allow_png':True,'allow_production':False,'max_runs':1,'max_retries':0,'identity':identity.to_dict(),'command_line_sandbox_audit':c03.ASSURANCE,'not_before':(now-timedelta(seconds=1)).isoformat(),'expires_at':(now+timedelta(minutes=10)).isoformat(),'runner_sha256':review['runner_sha256'],'renderer_sha256':review['renderer_sha256'],'code_commit':COMMIT,'source_pins':c03.source_pins(digest(renderer)),'profile':profile,'profile_sha256':digest(c03.canonical(profile)),'interpreter_sha256':'a'*64,'dependency_lock_sha256':'b'*64,'request_sha256':'c'*64,'technical_asset_approval':{'ref':'TEST_ONLY_SCHEMA','sha256':'d'*64},'independent_review':{'path':str(review_path),'sha256':review_sha},'TEST_ONLY_SCHEMA_NEVER_PASSED_TO_RUNTIME':True}
    def reject(name, candidate, code):
        pin = write(grant_path, candidate)
        try:
            c03._authorize(grant_path, pin, identity)
        except Edge61Error as exc:
            check(name, exc.code == code)
        else:
            check(name, False)
    for field in ('code_commit','runner_sha256','renderer_sha256'):
        changed_review = copy.deepcopy(review)
        changed_review[field] = '0' * len(review[field])
        g = copy.deepcopy(grant)
        g['independent_review']['sha256'] = write(review_path, changed_review)
        reject('review_' + field + '_mismatch_rejected', g, 'INDEPENDENT_REVIEW_REQUIRED')
    write(review_path, review)
    g = copy.deepcopy(grant); g['source_pins']['api.py'] = '0'*64
    reject('grant_source_map_tamper_rejected', g, 'SOURCE_SHA_MISMATCH')
    g = copy.deepcopy(grant); g['profile']['sandbox'] = 1
    reject('profile_boolean_type_substitution_rejected', g, 'PROFILE_MISMATCH')
    g = copy.deepcopy(grant); g['not_before']=(now+timedelta(minutes=1)).isoformat()
    reject('future_grant_rejected', g, 'INTEGRATION_NOT_AUTHORIZED')
    g = copy.deepcopy(grant); g['expires_at']=(now+timedelta(minutes=31)).isoformat()
    reject('grant_window_over_30_minutes_rejected', g, 'INTEGRATION_NOT_AUTHORIZED')
    g = copy.deepcopy(grant); g['request_sha256'] = 'z'*64
    reject('nonhex_request_sha_rejected', g, 'INTEGRATION_NOT_AUTHORIZED')
    pin = write(grant_path, grant)
    try:
        c03._authorize(grant_path, '0'*64, identity)
    except Edge61Error as exc:
        check('external_grant_sha_tamper_rejected', exc.code == 'PIN_MISMATCH')
    else:
        check('external_grant_sha_tamper_rejected', False)

write(output, {'scope':'INDEPENDENT_STATIC_AND_PURE_FUNCTION_CHECKS_ONLY','recorded_at':datetime.now(timezone.utc).isoformat(),'optimized':sys.flags.optimize,'interpreter_sha256':digest(Path(sys.executable).read_bytes()),'code_commit':COMMIT,'base_commit':BASE,'success':True,'checks':checks,'check_count':len(checks),'raw_development_evidence_sha256':raw_hashes,'renderer_sha256':digest(renderer),'runner_sha256':digest(Path(c03.__file__).read_bytes()),'browser_started':False,'engine_imported':False,'pipeline_invoked':False,'png_created':False,'state_store_opened':False,'native_job_repeated':False,'full_component_suite_repeated':False})
print(json.dumps({'success':True,'checks':len(checks),'optimized':sys.flags.optimize}))
