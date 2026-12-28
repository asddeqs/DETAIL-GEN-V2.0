from pathlib import Path
import sys,unittest,importlib.util,json,time
repo=Path(sys.argv[1]);ev=Path(sys.argv[2]);mode=sys.argv[3]
sys.path.insert(0,str(repo/'02_代码骨架/src'))
def module(rel):
 spec=importlib.util.spec_from_file_location(Path(rel).stem,repo/rel);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
new=module('02_代码骨架/tests/adapter/test_main_edge61_p1p2.py')
old=module('02_代码骨架/tests/adapter/test_main_edge61_contract.py')
oldgate=module('02_代码骨架/tests/integration/test_main_edge61_pipeline.py')
suites={'p1p2_targeted':unittest.defaultTestLoader.loadTestsFromModule(new)}
regression=unittest.TestSuite()
for name in unittest.defaultTestLoader.getTestCaseNames(old.ContractBoundaryTests):
 if name!='test_current_browser_file_identity_readonly_not_browser_launch':regression.addTest(old.ContractBoundaryTests(name))
regression.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(old.NativeJobBoundaryTests))
regression.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(oldgate.CurrentDevelopmentGrantDenialTests))
suites['e1_dependency_regression']=regression
if len(sys.argv)>4 and sys.argv[4]=='targeted_only':suites.pop('e1_dependency_regression')
summaries={};success=True
for kind,suite in suites.items():
 start=time.monotonic();r=unittest.TextTestRunner(verbosity=2).run(suite)
 summaries[kind]={'tests_run':r.testsRun,'failures':len(r.failures),'errors':len(r.errors),'skipped':len(r.skipped),'success':r.wasSuccessful(),'elapsed_seconds':time.monotonic()-start}
 success=success and r.wasSuccessful()
(ev/(mode+'_summary.json')).write_text(json.dumps({'mode':mode,'python':sys.version,'suites':summaries,'success':success,'scope':'BOUNDARY_ONLY_NO_BROWSER_NO_ENGINE_NO_PNG'},indent=2),encoding='utf-8')
(ev/(mode+'_job_samples.local.json')).write_text(json.dumps(new.SAMPLES,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'mode':mode,'suites':summaries,'success':success}))
raise SystemExit(0 if success else 1)
