"""C03-only boundaries. No browser, real pipeline call, PNG creation or old Run."""
import ast
import copy
from datetime import datetime,timedelta,timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

from ecommerce_visual.production.candidates import main_c03 as c03
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.production.candidates.main_edge61_state import RunStateStore
from ecommerce_visual.production.candidates.main_edge61_supervisor import run_worker
from ecommerce_visual.production.candidates.main_edge61_bridge import _with_run_gate,_with_job_evidence,read_worker_reply,verify_png
from ecommerce_visual.production.candidates.main_edge61_contract import Edge61Error

REPO=Path(__file__).resolve().parents[3]
SAMPLES=[]
REQUIRED={'job_id','worker_pid','worker_create_time','descendant_processes','job_members','exit_status','cleanup_started_at','cleanup_finished_at','cleanup_result','cleanup_errors','manual_reconciliation_required'}

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,x):p.write_bytes((json.dumps(x,ensure_ascii=False,indent=2)+'\n').encode('utf-8'));return sha(p)


def _r109_source():
    # Preserve tests of the superseded pool packet format as historical
    # controls. R11BoundaryTests extracts the new handle protocol from HEAD.
    return subprocess.check_output(['git','show',
        'f88b170a751dde1e7d62b54124cc8c6c99d448a4:' + c03.RENDERER.relative_to(REPO).as_posix()],
        cwd=REPO).decode('utf-8')


class C03Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='c03-boundary-');self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.output=self.root/'output';self.output.mkdir()
        self.identity=TaskIdentity('TEST_ONLY_PRODUCT','C03_TEST_ONLY_TASK','C03_TEST_ONLY_RUN','MAIN','MAIN-01')
        self.photo={'relative_path':'templates/main/MAIN-01.svg','object_id':'mg-main-01-photo'}
        self.config={'root_bindings':{},'registered_identities':[self.photo],'font_bindings':[],'approved_text_by_identity':[],'output_root':str(self.output)}
        self.inputs={'identity':self.identity,'expected_product_id':'TEST_ONLY_PRODUCT','pipeline_config':self.config,'photo_identity':self.photo,
            'image_bytes':b'TEST_ONLY_NOT_AN_IMAGE','image_sha256':hashlib.sha256(b'TEST_ONLY_NOT_AN_IMAGE').hexdigest(),'texts':[],'filename':'TEST_ONLY.png'}
    def error(self,code,fn):
        with self.assertRaises(Edge61Error) as e:fn()
        self.assertEqual(e.exception.code,code);return e.exception
    def digest(self):
        return c03.request_digest(original_root=self.root/'original',runtime_root=self.root/'runtime',temp_root=self.root/'main-c03-temp',
            python=sys.executable,dependency_lock_path=self.root/'lock',**self.inputs)


class AdmissionTests(C03Fixture):
    def grant(self):
        profile=c03.profile_values();now=datetime.now(timezone.utc)
        review={'decision':'REVIEW_PASS','engine_id':c03.ENGINE_ID,'runner_sha256':sha(Path(c03.__file__)),
                'renderer_sha256':sha(c03.RENDERER),'code_commit':'e'*40,'TEST_ONLY_SCHEMA_NOT_APPROVAL':True}
        rp=self.root/'review.json';rh=write(rp,review)
        return {'schema':'main-c03-technical-run/1','engine_id':c03.ENGINE_ID,'scope':'ONE_MAIN01_TECHNICAL_POSTPROCESS','approved':True,
            'allow_browser':True,'allow_real_engine':True,'allow_png':True,'allow_production':False,'max_runs':1,'max_retries':0,
            'identity':self.identity.to_dict(),'command_line_sandbox_audit':c03.ASSURANCE,
            'not_before':(now-timedelta(seconds=2)).isoformat(),'expires_at':(now+timedelta(minutes=10)).isoformat(),
            'runner_sha256':sha(Path(c03.__file__)),'renderer_sha256':sha(c03.RENDERER),'code_commit':'e'*40,'source_pins':c03.source_pins(sha(c03.RENDERER)),
            'profile':profile,'profile_sha256':hashlib.sha256(c03.canonical(profile)).hexdigest(),
            'interpreter_sha256':'a'*64,'dependency_lock_sha256':'b'*64,'request_sha256':'c'*64,
            'technical_asset_approval':{'ref':'TEST_ONLY_SCHEMA','sha256':'d'*64},'independent_review':{'path':str(rp),'sha256':rh},
            'TEST_ONLY_SCHEMA_NEVER_PASSED_TO_RUNTIME':True}
    def check(self,g):
        p=self.root/'grant.json';h=write(p,g);return c03._authorize(p,h,self.identity)
    def test_missing_grant_no_execution(self):
        self.error('INTEGRATION_NOT_AUTHORIZED',lambda:c03.run_c03(original_root='unused',runtime_root='unused',python='unused',
            dependency_lock_path='unused',technical_approval_path='unused',temp_root='unused',state_store=None,**self.inputs))
        self.assertEqual(list(self.output.iterdir()),[])
    def test_schema_only_admission_no_worker_or_asset(self):
        g,p,pins=self.check(self.grant());self.assertEqual(len(p),36);self.assertEqual(len(pins),8)
    def test_expired_grant(self):
        g=self.grant();g['expires_at']=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
        self.error('INTEGRATION_NOT_AUTHORIZED',lambda:self.check(g))
    def test_production_forbidden(self):
        g=self.grant();g['allow_production']=True;self.error('INTEGRATION_NOT_AUTHORIZED',lambda:self.check(g))
    def test_retry_forbidden(self):
        g=self.grant();g['max_retries']=1;self.error('INTEGRATION_NOT_AUTHORIZED',lambda:self.check(g))
    def test_integer_not_boolean_grant(self):
        g=self.grant();g['approved']=1;self.error('INTEGRATION_NOT_AUTHORIZED',lambda:self.check(g))
    def test_wrong_task(self):
        g=self.grant();g['identity']['run_id']='OTHER_RUN';self.error('INTEGRATION_NOT_AUTHORIZED',lambda:self.check(g))
    def test_renderer_sha(self):
        g=self.grant();g['renderer_sha256']='0'*64;self.error('C03_RENDERER_CHANGED',lambda:self.check(g))
    def test_profile_cannot_disable_sandbox(self):
        g=self.grant();g['profile']['sandbox']=False;self.error('PROFILE_MISMATCH',lambda:self.check(g))
    def test_profile_missing_field(self):
        g=self.grant();g['profile'].pop('width');self.error('PROFILE_MISMATCH',lambda:self.check(g))
    def test_missing_review(self):
        g=self.grant();g['independent_review']={};self.error('INDEPENDENT_REVIEW_REQUIRED',lambda:self.check(g))
    def test_changed_review_rejected(self):
        g=self.grant();Path(g['independent_review']['path']).write_text('{}')
        self.error('PIN_MISMATCH',lambda:self.check(g))
    def test_wrong_product_rejected(self):
        self.inputs['expected_product_id']='OTHER';self.error('PRODUCT_MISMATCH',self.digest)
    def test_wrong_image_sha_rejected(self):
        self.inputs['image_sha256']='0'*64;self.error('IMAGE_SHA_MISMATCH',self.digest)
    def test_existing_target_not_overwritten(self):
        p=self.output/self.inputs['filename'];p.write_bytes(b'KEEP')
        self.error('OUTPUT_EXISTS',self.digest);self.assertEqual(p.read_bytes(),b'KEEP')
    def test_request_hash_changes_with_text(self):
        a=self.digest()[0];self.inputs['texts']=[{'identity':self.photo,'text':'TEST_ONLY_TEXT'}]
        self.assertNotEqual(a,self.digest()[0])


class SourceAssemblyTests(C03Fixture):
    def original(self):
        # Reuse already-frozen seven identical bytes; restore only the three
        # profile literals in C01 browser to recreate the trusted ORIGINAL pin.
        root=self.root/'original';shutil.copytree(REPO/'02_代码骨架/engines/main_gen_edge61_c01',root)
        (root/'profile.json').unlink();(root/'compatibility_manifest.json').unlink()
        b=(root/'modules/browser_render.py').read_bytes()
        for old,new in [(b'profile_id="G2-06-A-EDGE61-C01"',b'profile_id="G2-06-A-R02"'),
            (b'browser_version="158.0.4370.61"',b'browser_version="158.0.4370.45"'),
            (b'a650903e4105d1524e5e71aa19a38879699a803e9393bb60be5a5238c5ed85bd',b'7b8f341751a1b3ccf73858cf5a5813616976b849748ea3ac6fc796cd93516c0f')]:b=b.replace(old,new)
        (root/'modules/browser_render.py').write_bytes(b)
        return root
    def test_assembled_seven_original_bytes(self):
        orig=self.original();root,pins=c03.prepare_runtime(orig,self.root/'runtime',renderer_sha256=sha(c03.RENDERER))
        self.assertEqual(len(list(root.rglob('*.py'))),8)
        for name in c03.FILES:
            self.assertEqual(sha(root/name),pins[name])
            if name!='modules/browser_render.py':self.assertEqual((root/name).read_bytes(),(orig/name).read_bytes())
    def test_original_never_overwritten(self):
        orig=self.original();before={x:sha(orig/x) for x in c03.FILES}
        self.error('C03_PATH_OVERLAP',lambda:c03.prepare_runtime(orig,orig/'copy',renderer_sha256=sha(c03.RENDERER)))
        self.assertEqual(before,{x:sha(orig/x) for x in c03.FILES})
    def test_original_extra_records_not_copied_or_executed(self):
        orig=self.original();extra=orig/'UNSELECTED.py';extra.write_text('raise RuntimeError("MUST_NOT_RUN")')
        root,pins=c03.prepare_runtime(orig,self.root/'runtime',renderer_sha256=sha(c03.RENDERER))
        self.assertFalse((root/'UNSELECTED.py').exists());self.assertEqual(len(list(root.rglob('*.py'))),8)
        self.assertTrue(extra.is_file())
    def test_source_sha_mismatch(self):
        orig=self.original();(orig/'api.py').write_bytes(b'CORRUPT')
        self.error('SOURCE_SHA_MISMATCH',lambda:c03.prepare_runtime(orig,self.root/'runtime',renderer_sha256=sha(c03.RENDERER)))
    def test_existing_partial_snapshot_not_repaired(self):
        orig=self.original();dest=self.root/'runtime';dest.mkdir();(dest/'KEEP').write_text('KEEP')
        self.error('SOURCE_SET_INVALID',lambda:c03.prepare_runtime(orig,dest,renderer_sha256=sha(c03.RENDERER)))
        self.assertEqual((dest/'KEEP').read_text(),'KEEP')
    def test_extra_import_shadow_rejected(self):
        root,pins=c03.prepare_runtime(self.original(),self.root/'runtime',renderer_sha256=sha(c03.RENDERER))
        (root/'modules/__init__.py').write_text('raise RuntimeError("MUST_NOT_IMPORT")')
        self.error('SOURCE_SET_INVALID',lambda:c03.verify_runtime(root,pins))
    def test_import_origin_only_no_pipeline(self):
        root,pins=c03.prepare_runtime(self.original(),self.root/'runtime',renderer_sha256=sha(c03.RENDERER))
        code='import sys,json;from pathlib import Path;sys.path.insert(0,sys.argv[1]);import api,functions,modules.browser_render as r;print(json.dumps([str(Path(x.__file__).resolve().relative_to(Path(sys.argv[1]))) for x in (api,functions,r)]))'
        result=subprocess.run([sys.executable,'-I','-B',*(['-O'] if sys.flags.optimize else []),'-c',code,str(root)],capture_output=True,text=True,timeout=10,check=True)
        self.assertEqual(len(json.loads(result.stdout)),3)
    def test_renderer_mature_algorithms_unchanged(self):
        old=ast.parse((REPO/'02_代码骨架/engines/main_gen_edge61_c01/modules/browser_render.py').read_bytes())
        new=ast.parse(c03.RENDERER.read_bytes())
        o={x.name:ast.dump(x) for x in old.body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef))}
        n={x.name:ast.dump(x) for x in new.body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef))}
        # Only the resource lookup in _inputs changed after the frozen R09.3 boundary.
        prior=ast.parse(_r093_source())
        self.assertEqual(o['_inputs'], ast.dump(next(f for f in prior.body if getattr(f,'name','')=='_inputs')))
        # The original paired transfer is pinned through R10.1. R10.5 is checked separately below.
        prior_pair = next(f for f in ast.parse(_r101_source()).body if getattr(f,'name','')=='_take_samples')
        self.assertEqual(o['_take_samples'], ast.dump(prior_pair))
        for name in ('_geometry','_box','_overlap'):
            self.assertEqual(o[name],n[name])
        baseline = ast.parse(_r109_source())
        for name in ('_photo_alpha','_expected_alpha','_png_structure',
                     '_svg_structure','_compact_expected_dom','_diagnostic_json_summary'):
            self.assertEqual(ast.dump(next(x for x in baseline.body if getattr(x,'name','')==name)),n[name])
        # Compare the PNG guard after removing additive clock and diagnostic calls.
        png = copy.deepcopy(next(x for x in new.body if getattr(x,'name','')=='_check_screenshot'))
        self.assertEqual(png.args.kwonlyargs.pop().arg,'check')
        png.args.kw_defaults.pop()
        events = [x for x in ast.walk(png) if isinstance(x, ast.Call)
                  and ast.unparse(x.func) == 'diagnostics.event' and x.args
                  and isinstance(x.args[0], ast.Constant) and x.args[0].value == 'png.check']
        self.assertEqual(len(events), 1)
        rows = [entry for entry in events[0].keywords if entry.arg == 'checks']
        self.assertEqual([ast.unparse(entry.value) for entry in rows],
                         ['_png_capture_rows(info, capture_sha256)'])
        events[0].keywords.remove(rows[0])
        decode_block = next(x for x in ast.walk(png) if isinstance(x, ast.With))
        expected_decode = ast.parse("""\
image.load()
info['decode_status'] = 'LOADED'
try:
    check()
except TimeoutError:
    info['post_decode_budget'] = 'EXPIRED'
    raise
else:
    info['post_decode_budget'] = 'WITHIN_BUDGET'
""").body
        self.assertEqual([ast.dump(x) for x in decode_block.body[:3]],
                         [ast.dump(x) for x in expected_decode])
        del decode_block.body[1:3]
        metadata = next(x.value for x in decode_block.body if isinstance(x, ast.Expr)
                        and isinstance(x.value, ast.Call) and ast.unparse(x.value.func) == 'info.update')
        metadata.keywords.insert(0, ast.keyword(arg='decode_status', value=ast.Constant(value='LOADED')))
        for node in ast.walk(png):
            if isinstance(getattr(node,'body',None),list):
                node.body[:] = [x for x in node.body if ast.unparse(x) != 'check()']
        self.assertEqual(ast.dump(png),ast.dump(next(x for x in baseline.body
                         if getattr(x,'name','')=='_check_screenshot')))
        def profile(tree):
            return next(x for x in tree.body if isinstance(x, ast.Assign)
                        and x.targets[0].id == '_PROFILE')

        # Compare against R10.9 plus the exact Edge 159 candidate identity.
        expected_profile = copy.deepcopy(profile(baseline))
        edge_159 = {
            'browser_version': '159.0.4402.55',
            'browser_sha256': '16a60fd58dc3af1437acd28130f0b14e5bdeffb270ab2bebf2be5b40cdf7ff43',
        }
        for field in expected_profile.value.keywords:
            if field.arg in edge_159:
                field.value = ast.Constant(value=edge_159[field.arg])
        self.assertEqual(ast.dump(profile(new)), ast.dump(expected_profile))
        self.assertNotIn('_processes',n);self.assertNotIn('_sandbox',n)
    def test_launch_call_and_sandbox_unchanged(self):
        def call(p):return [ast.dump(x) for x in ast.walk(ast.parse(p.read_bytes())) if isinstance(x,ast.Call) and isinstance(x.func,ast.Attribute) and x.func.attr=='launch_persistent_context']
        self.assertEqual(call(c03.RENDERER),call(REPO/'02_代码骨架/engines/main_gen_edge61_c01/modules/browser_render.py'))
        tree=ast.parse(Path(c03.__file__).read_bytes());calls=[x for x in ast.walk(tree) if isinstance(x,ast.Call) and isinstance(x.func,ast.Name) and x.func.id=='run_worker']
        self.assertEqual(len(calls),1);self.assertTrue(any(k.arg=='observation' and isinstance(k.value,ast.Constant) and k.value.value is None for k in calls[0].keywords))


class PersistentAndJobTests(C03Fixture):
    def store(self):
        return RunStateStore.create(self.root/'TEST_ONLY.sqlite',anchor_path=self.root/'TEST_ONLY.anchor',store_id='C03_TEST_ONLY_STORE')
    def test_persistent_unknown_blocks_retry(self):
        store=self.store();target=self.output/'artifact.dat'
        def failed(ticket):raise RuntimeError('TEST_ONLY_LOST_RECEIPT')
        self.error('UNKNOWN_EXECUTION',lambda:_with_run_gate(store,self.identity,'a'*64,target,failed))
        fresh=RunStateStore(store.path,anchor_path=store.anchor_path,expected_anchor_sha256=store.expected_anchor_sha256)
        self.assertEqual(fresh.read(self.identity)['state'],'UNKNOWN_EXECUTION')
        self.error('RUN_RECONCILIATION_REQUIRED',lambda:fresh.reserve(self.identity,'a'*64,target))
    def test_running_is_persisted_before_operation(self):
        store=self.store()
        def op(ticket):
            self.assertEqual(store.read(self.identity)['state'],'RUNNING');return {'TEST_ONLY':True}
        result=_with_run_gate(store,self.identity,'a'*64,self.output/'artifact.dat',op)
        self.assertEqual(result['execution_state'],'COMPLETED')
    @unittest.skipUnless(os.name=='nt','Native Job required')
    def test_native_job_without_observer_no_engine(self):
        r=run_worker([sys.executable,'-I','-B','-c','import sys,json;json.load(sys.stdin);print("TEST_ONLY")'],{},cwd=self.root,observation=None)
        SAMPLES.append(r.supervision);self.assertTrue(r.job_empty_verified);self.assertEqual(r.returncode,0)
        self.assertNotIn('observer',r.supervision);self.assertTrue(REQUIRED<=r.supervision.keys())
    @unittest.skipUnless(os.name=='nt','Native Job required')
    def test_worker_failure_retains_job_and_unknown(self):
        store=self.store();target=self.output/'artifact.dat'
        def op(ticket):
            r=run_worker([sys.executable,'-I','-B','-c','raise RuntimeError("TEST_ONLY_FAILURE")'],{},cwd=self.root,
                observation=None,audit_sink=lambda a:store.record_job_audit(ticket,a))
            SAMPLES.append(r.supervision)
            return _with_job_evidence(r,target,lambda a:{'MUST_NOT_PASS':True})
        e=self.error('UNKNOWN_EXECUTION',lambda:_with_run_gate(store,self.identity,'a'*64,target,op))
        self.assertEqual(store.read(self.identity)['state'],'UNKNOWN_EXECUTION');self.assertTrue(REQUIRED<=SAMPLES[-1].keys())
    @unittest.skipUnless(os.name=='nt','Native Job required')
    def test_timeout_only_owns_its_job(self):
        external=subprocess.Popen([sys.executable,'-I','-B','-c','import time;time.sleep(15)'],creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            r=run_worker([sys.executable,'-I','-B','-c','import time;time.sleep(15)'],{},cwd=self.root,timeout=.25,cleanup_timeout=.5,observation=None)
            SAMPLES.append(r.supervision);self.assertEqual(r.reason,'TIMEOUT');self.assertTrue(r.job_empty_verified)
            self.assertIsNone(external.poll());self.assertNotIn(external.pid,[x['pid'] for x in r.owned_processes])
        finally:external.terminate();external.wait(timeout=5) # Owned TEST_ONLY handle; no global PID kill.
    def test_owned_temp_removal(self):
        p=self.root/'main-c03-temp';p.mkdir();(p/'TEST_ONLY.txt').write_text('TEST_ONLY');s=p.stat()
        c03._remove_owned_temp(p,(s.st_dev,s.st_ino));self.assertFalse(p.exists())
    def test_wrong_temp_identity_retained(self):
        p=self.root/'main-c03-temp';p.mkdir()
        self.error('C03_TEMP_CHANGED',lambda:c03._remove_owned_temp(p,(0,0)));self.assertTrue(p.is_dir())
    def test_temp_parent_traversal_rejected(self):
        self.error('C03_PATH_INVALID',lambda:c03._local(self.root/'a'/'..'/'b'))


def _test_chunk(kind, data):
    return len(data).to_bytes(4,'big') + kind + data + zlib.crc32(kind+data).to_bytes(4,'big')


def png_fixture(width=800,height=800,*,color_type=6):
    # Inert token for the original diagnostics tests, never a decodable PNG.
    header = struct.pack('>IIBBBBB',width,height,8,color_type,0,0,0)
    return (b'\x89PNG\r\n\x1a\n' + _test_chunk(b'IHDR',header)
            + _test_chunk(b'IDAT',b'TEST_ONLY_NOT_DECODED') + _test_chunk(b'IEND',b''))


class IdatStreamTests(unittest.TestCase):
    """Real zlib on isolated chunks. No PNG signature, image encoder or output file."""

    @classmethod
    def setUpClass(cls):
        tree = ast.parse(c03.RENDERER.read_bytes())
        body = [n for n in tree.body if getattr(n, 'name', '') == '_png_structure']
        cls.code = compile(ast.Module(body=body, type_ignores=[]), '<IDAT only>', 'exec')
        cls.streams = {}
        for mode in ('RGB','RGBA'):
            # Nonzero pixel data also detects a filter read at the wrong offset.
            rows = b''.join(bytes([y % 5]) + b'\xff'*(800*len(mode)) for y in range(800))
            cls.streams[mode] = (rows, zlib.compress(rows))

    def check(self, mode, parts, *, depth=8, interlace=0, width=800, backend=zlib):
        import re
        ns = dict(re=re, zlib=backend)
        exec(self.code, ns)
        header = struct.pack('>IIBBBBB', width, 800, depth, 2 if mode=='RGB' else 6, 0, 0, interlace)
        data = b'TESTONLY' + _test_chunk(b'IHDR', header) + parts + _test_chunk(b'IEND', b'')
        return ns['_png_structure'](data, mode)

    def test_r093_plain_rgb_and_rgba(self):
        for mode, (_, stream) in self.streams.items():
            with self.subTest(mode=mode):
                self.assertTrue(self.check(mode, _test_chunk(b'IDAT',stream)))

    def test_r093_multi_idat_arbitrary_boundaries(self):
        for mode, (_, stream) in self.streams.items():
            with self.subTest(mode=mode):
                # Split inside zlib header, compressed body and Adler trailer.
                parts = [stream[:1], b'', stream[1:37], stream[37:-3], stream[-3:-1], stream[-1:]]
                self.assertTrue(self.check(mode, b''.join(_test_chunk(b'IDAT',p) for p in parts)))
                gap = _test_chunk(b'IDAT',stream[:37]) + _test_chunk(b'tEXt',b'key\0msg')
                self.assertFalse(self.check(mode, gap + _test_chunk(b'IDAT',stream[37:])))

    def test_r093_missing_or_wrong_adler(self):
        for mode, (_, stream) in self.streams.items():
            for n in (1, 2, 3, 4):
                with self.subTest(mode=mode, missing=n):
                    self.assertFalse(self.check(mode, _test_chunk(b'IDAT',stream[:-n])))
            damaged = stream[:-1] + bytes([stream[-1]^1])
            # Recompute the outer CRC, so this fails on the inner checksum.
            self.assertFalse(self.check(mode, _test_chunk(b'IDAT',damaged)))

    def test_r093_cut_deflate_or_missing_final_block(self):
        for mode, (raw, stream) in self.streams.items():
            obj = zlib.compressobj()
            open_stream = obj.compress(raw) + obj.flush(zlib.Z_SYNC_FLUSH)
            probe = zlib.decompressobj()
            self.assertEqual(probe.decompress(open_stream), raw)
            self.assertFalse(probe.eof)
            for block in (stream[:len(stream)//2], stream[:-5], open_stream):
                with self.subTest(mode=mode, length=len(block)):
                    self.assertFalse(self.check(mode, _test_chunk(b'IDAT',block)))

    def test_r093_truncated_chunk_and_wrong_crc(self):
        for mode, (_, stream) in self.streams.items():
            block = _test_chunk(b'IDAT',stream)
            with self.subTest(mode=mode):
                self.assertFalse(self.check(mode, block[:-30]))
                self.assertFalse(self.check(mode, block[:-1] + bytes([block[-1]^1])))

    def test_r093_no_trailing_or_second_stream(self):
        for mode, (_, stream) in self.streams.items():
            for trailing in (b'\0', stream):
                with self.subTest(mode=mode, extra=len(trailing)):
                    self.assertFalse(self.check(mode, _test_chunk(b'IDAT',stream+trailing)))
                    self.assertFalse(self.check(mode, _test_chunk(b'IDAT',stream)+_test_chunk(b'IDAT',trailing)))

    def test_r093_invalid_and_empty_streams(self):
        for mode in self.streams:
            for bad in (b'', b'not zlib', zlib.compress(b'')):
                with self.subTest(mode=mode, size=len(bad)):
                    self.assertFalse(self.check(mode, _test_chunk(b'IDAT',bad)))

    def test_r093_short_long_and_wrong_dimensions(self):
        for mode, (raw, stream) in self.streams.items():
            stride = len(raw)//800
            for changed in (raw[:-1], raw+b'\0', raw[:-stride], raw+raw[:stride],
                            (b'\0'*(1+799*len(mode)))*800):
                with self.subTest(mode=mode, length=len(changed)):
                    self.assertFalse(self.check(mode, _test_chunk(b'IDAT',zlib.compress(changed))))
            self.assertFalse(self.check(mode, _test_chunk(b'IDAT',stream), width=799))

    def test_r093_illegal_filter_at_last_row(self):
        for mode, (raw, _) in self.streams.items():
            start = 799*(1+800*len(mode))
            bad = raw[:start] + b'\x05' + raw[start+1:]
            with self.subTest(mode=mode):
                self.assertFalse(self.check(mode, _test_chunk(b'IDAT',zlib.compress(bad))))

    def test_r093_adam7_and_depth_accounting(self):
        dims = [(100,100),(100,100),(200,100),(200,200),(400,200),(400,400),(800,400)]
        for mode, depth in (('RGB',8), ('RGB',16), ('RGBA',8)):
            step = len(mode)*depth//8
            raw = b''.join((b'\x04'+b'\xff'*(w*step))*h for w,h in dims)
            with self.subTest(mode=mode, depth=depth):
                chunk = _test_chunk(b'IDAT', zlib.compress(raw))
                self.assertTrue(self.check(mode, chunk, depth=depth, interlace=1))
                self.assertFalse(self.check(mode, chunk, depth=depth))
                self.assertFalse(self.check(mode, chunk, depth=depth, interlace=2))
        wide = _test_chunk(b'IDAT',zlib.compress((b'\0'+b'\xff'*4800)*800))
        self.assertTrue(self.check('RGB',wide,depth=16))
        self.assertFalse(self.check('RGB',wide,depth=8))
        self.assertFalse(self.check('RGBA',wide,depth=16))

    def test_r093_bounded_inflate_and_trailer_only_chunk(self):
        from types import SimpleNamespace
        calls = []
        class Meter:
            def __init__(self):
                self.real = zlib.decompressobj()
            def __getattr__(self, name):
                return getattr(self.real, name)
            def decompress(self, data, max_length=0):
                calls.append((len(data), max_length))
                return self.real.decompress(data, max_length)
        backend = SimpleNamespace(crc32=zlib.crc32, error=zlib.error, decompressobj=Meter)
        for mode, (raw, stream) in self.streams.items():
            with self.subTest(mode=mode):
                calls.clear()
                chunks = _test_chunk(b'IDAT',stream[:-4]) + _test_chunk(b'IDAT',stream[-4:])
                self.assertTrue(self.check(mode, chunks, backend=backend))
                self.assertEqual([limit for _,limit in calls], [len(raw)+1,1])
                calls.clear()
                overflow = zlib.compress(bytes(4*len(raw)))
                self.assertFalse(self.check(mode, _test_chunk(b'IDAT',overflow), backend=backend))
                self.assertEqual(calls, [(len(overflow),len(raw)+1)])
                calls.clear()
                large = zlib.compress(raw, level=0)
                self.assertTrue(self.check(mode, _test_chunk(b'IDAT',large), backend=backend))
                self.assertGreater(len(calls), 1)
                self.assertTrue(all(size <= 65536 and 0 < limit <= len(raw)+1 for size,limit in calls))


class PngGuardTests(unittest.TestCase):
    def check(self,data,*,disk_sha=None,dimensions=(800,800)):
        class MemoryOnly:
            def is_file(self):return True
            def is_symlink(self):return False
            def read_bytes(self):return data
        h=hashlib.sha256(data).hexdigest()
        result={'disk_sha256':disk_sha or h,'memory_sha256':h,'output_sha256':h,'byte_count':len(data),
                'render_evidence':{'png_sha256':h},'width':dimensions[0],'height':dimensions[1],'png_decode_verified':True}
        # Decoder is NOT being tested here; true is an explicit fixture input.
        return verify_png(MemoryOnly(),result,{'width':800,'height':800})
    def test_sha_mismatch_rejected(self):
        with self.assertRaises(Edge61Error) as e:self.check(png_fixture(),disk_sha='0'*64)
        self.assertEqual(e.exception.code,'OUTPUT_SHA_MISMATCH')
    def test_wrong_dimensions_rejected(self):
        with self.assertRaises(Edge61Error) as e:self.check(png_fixture(400,800),dimensions=(400,800))
        self.assertEqual(e.exception.code,'PNG_INVALID')
    def test_incomplete_png_rejected(self):
        with self.assertRaises(Edge61Error) as e:self.check(png_fixture()[:-3])
        self.assertEqual(e.exception.code,'PNG_INVALID')
    def test_crc_corruption_rejected(self):
        x=bytearray(png_fixture());x[20]^=1
        with self.assertRaises(Edge61Error) as e:self.check(bytes(x))
        self.assertEqual(e.exception.code,'PNG_INVALID')


def _r08_source():
    return subprocess.check_output(['git', 'show',
        '5c344daf7f1a040e5a793d749242d5c3ba833de2:' + c03.RENDERER.relative_to(REPO).as_posix()],
        cwd=REPO).decode('utf-8')


def _r08_3_source():
    return subprocess.check_output(['git', 'show',
        '0bcce69a2532e1e0c0278c09df4e58a6ae2575a0:' + c03.RENDERER.relative_to(REPO).as_posix()],
        cwd=REPO).decode('utf-8')


def _r101_source():
    return subprocess.check_output(['git', 'show',
        '7cafc8fb0d0fc4652d59ae98967f1b91273a4edf:' + c03.RENDERER.relative_to(REPO).as_posix()],
        cwd=REPO).decode('utf-8')


def _r093_source():
    return subprocess.check_output(['git', 'show',
        '4669c1a23d075e9767dcf12faa3b572920eb46b3:' + c03.RENDERER.relative_to(REPO).as_posix()],
        cwd=REPO).decode('utf-8')


class ScreenshotDiagnosticTests(unittest.TestCase):
    """Offline decoded Pillow fixtures and inert byte tokens. No capture or PNG encoder."""

    @classmethod
    def setUpClass(cls):
        from io import BytesIO
        from PIL import ImageFile
        import base64, re, time
        cls.previous = _r08_source()
        cls.current = c03.RENDERER.read_bytes().decode('utf-8')
        # Run the original four statements as the oracle with the same test inputs.
        old = ast.parse(cls.previous)
        render = next(n for n in old.body if getattr(n, 'name', '') == '_render')
        body = next(n.body for n in render.body if isinstance(n, ast.Try))
        first = next(i for i, n in enumerate(body) if ast.unparse(n).startswith('_require(png.startswith'))
        original = ast.parse('def original(png): pass').body[0]
        original.body = body[first:first + 2]
        keep = {'_require', '_sha', '_DocumentTrace', '_check_screenshot', '_png_capture_rows',
                '_expected_alpha', '_index_resources', '_photo_alpha', '_png_structure'}
        selected = [n for n in ast.parse(cls.current).body if getattr(n, 'name', '') in keep]
        cls.code = compile(ast.Module(body=selected+[original], type_ignores=[]), '<PNG checks>', 'exec')
        cls.helpers = dict(BytesIO=BytesIO, hashlib=hashlib, os=os, time=time, json=json, sys=sys,
                           base64=base64, re=re, zlib=zlib, ImageFile=ImageFile)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.retained = self.root / 'c03-rejected-screenshot.bin'

    def compare(self, data, decoder, *, fill_log=False, bad_sink=False, expected_alpha=bytes(800*800),
                capture_sha256=None, same_as_before=True, raster_fixture=False, budget_check=lambda: None):
        ns = dict(self.helpers, Image=decoder)
        if raster_fixture:
            # Pair the existing simulated Image.open with unframed test rows.
            # Only the inert marker is mapped, before real bounded inflation.
            # IdatStreamTests always supply their own streams without this adapter.
            from types import SimpleNamespace
            class TokenInflater:
                def __init__(self):
                    self.real = zlib.decompressobj()
                def __getattr__(self, name):
                    return getattr(self.real, name)
                def decompress(self, marker, limit):
                    if bytes(marker) != b'TEST_ONLY_NOT_DECODED':
                        raise AssertionError('Unexpected raster token')
                    width, height = struct.unpack_from('>II',data,16)
                    stride = 1 + width * (3 if data[25]==2 else 4)
                    return self.real.decompress(zlib.compress(bytes(stride*height)), limit)
            ns['zlib'] = SimpleNamespace(crc32=zlib.crc32, error=zlib.error, decompressobj=TokenInflater)
        exec(self.code, ns)
        records = []
        def sink(event):
            records.append(event)
            if bad_sink:
                raise OSError('TEST_ONLY_SINK')
        trace = ns['_DocumentTrace'](sink=sink)
        if fill_log:
            for _ in range(128):
                trace.event('test-only')
        def outcome(fn, *args):
            try:
                fn(*args)
            except Exception as exc:
                return type(exc), str(exc)
            return None
        baseline = outcome(ns['original'], data) if same_as_before else None
        def validate():
            ns['_check_screenshot'](data, trace, self.root, expected_alpha=expected_alpha, check=budget_check,
                capture_sha256=hashlib.sha256(data).hexdigest() if capture_sha256 is None else capture_sha256)
        actual = outcome(validate)
        if same_as_before:
            self.assertEqual(actual, baseline)
        events = [e for e in records if e['event'].startswith('png.')]
        self.assertEqual([e['event'] for e in events],
                         ['png.check'] + (['png.retention'] if actual else []))
        info = events[0]
        self.assertEqual(info['screenshot_bytes'], len(data))
        self.assertEqual(info['screenshot_sha256'], hashlib.sha256(data).hexdigest())
        self.assertNotIn('TEST_ONLY_NOT_DECODED', json.dumps(events))
        self.assertNotIn(str(self.root), json.dumps(events))
        if actual is None:
            self.assertFalse(self.retained.exists())
        elif events[-1]['verified']:
            self.assertEqual(self.retained.read_bytes(), data)
        print('PNG_TEST_ONLY='+json.dumps(dict(case=self._testMethodName, fixture=True,
              outcome=actual[0].__name__ if actual else 'accepted', events=events)))
        return info, actual, events[-1]

    def decoded(self, flags, *, fmt='PNG', mode='RGBA', size=(800,800), empty=False, **kwargs):
        from PIL import Image
        from types import SimpleNamespace
        # Explicit fixture format. Only the Pillow raster operations are real.
        # png_fixture() is intentionally undecodable, never represented as a screenshot.
        data = png_fixture(*size, color_type=2 if mode == 'RGB' else 6)
        def open_fixture(stream):
            self.assertEqual(stream.getvalue(), data)
            obj = Image.new(mode, size, 0 if empty else 'white')
            obj.format = fmt
            return obj
        # The old RGB rejection cases still require transparency, independently of the result.
        expected = bytes(800*800) if empty or not flags[2] else b'\xff' * (800*800)
        info, result, last = self.compare(data, SimpleNamespace(open=open_fixture), raster_fixture=True,
                                          expected_alpha=expected, **kwargs)
        self.assertEqual(result, None if all(flags) else (ValueError, 'PNG_INVALID'))
        self.assertEqual(info['decode_status'], 'LOADED')
        self.assertEqual((info['format'], info['size'], info['mode'], info['bands']),
                         (fmt, size, mode, tuple(mode)))
        self.assertEqual(info['bbox'], None if empty else (0,0,*size))
        self.assertEqual(tuple(info[k] for k in ('format_ok','size_ok','alpha_ok')), flags)
        self.assertTrue(info['header_ok'] and info['iend_ok'])
        return last

    def test_rgba_accepted(self):
        self.decoded((True, True, True))

    def test_rgb_rejected_when_alpha_required(self):
        self.assertTrue(self.decoded((True, True, False), mode='RGB')['verified'])

    def test_size_only_rejected(self):
        self.decoded((True, False, True), size=(800,799))

    def test_format_only_rejected(self):
        self.decoded((False, True, True), fmt='TIFF')

    def test_all_failed_flags_present_even_after_first_failure(self):
        self.decoded((False, False, False), fmt='JPEG', mode='RGB', size=(400,400))

    def test_matrix_reports_wrong_dimensions_and_missing_alpha_together(self):
        from PIL import Image
        data = self.helpers['BytesIO']()
        Image.new('RGB', (799, 800)).save(data, format='PNG')
        info, error, _ = self.compare(data.getvalue(), Image)
        self.assertEqual(error, (ValueError, 'PNG_INVALID'))
        rows = {row['check']: row for row in info['checks']}
        self.assertEqual(rows['dimensions'], dict(check='dimensions', phase='CAPTURE',
                         expected=[800, 800], actual=[799, 800], status='FAIL', reason='PNG_DIMENSIONS_MISMATCH'))
        self.assertEqual(rows['alpha_channel']['status'], 'FAIL')
        self.assertEqual(rows['alpha_channel']['reason'], 'PNG_ALPHA_CHANNEL_MISSING')
        self.assertEqual(rows['alpha_pixels']['status'], 'NOT_CHECKED')
        self.assertEqual(rows['alpha_pixels']['reason'], 'SIZE_OR_MODE_MISMATCH')

    def test_matrix_allows_rgb_for_opaque_reference(self):
        from PIL import Image
        data = self.helpers['BytesIO']()
        Image.new('RGB', (800, 800)).save(data, format='PNG')
        info, error, _ = self.compare(data.getvalue(), Image, expected_alpha=b'\xff' * (800*800),
                                      same_as_before=False)
        self.assertIsNone(error)
        rows = {row['check']: row for row in info['checks']}
        self.assertEqual(rows['decode']['status'], 'PASS')
        self.assertEqual(rows['post_decode_budget']['status'], 'PASS')
        self.assertEqual(rows['dimensions']['status'], 'PASS')
        self.assertEqual(rows['alpha_channel']['expected'], 'OPTIONAL')
        self.assertEqual(rows['alpha_channel']['status'], 'PASS')
        self.assertEqual(rows['alpha_pixels']['status'], 'PASS')

    def check_decode_timeout(self, deadline_check, decode_status, budget_status, budget_reason):
        from PIL import Image
        data = self.helpers['BytesIO']()
        Image.new('RGB', (800, 800)).save(data, format='PNG')
        calls = 0

        def check():
            nonlocal calls
            calls += 1
            if calls == deadline_check:
                raise TimeoutError('TEST_ONLY_DEADLINE')

        info, error, retention = self.compare(
            data.getvalue(), Image, expected_alpha=b'\xff' * (800 * 800),
            same_as_before=False, budget_check=check)
        self.assertEqual(error, (TimeoutError, 'TEST_ONLY_DEADLINE'))
        self.assertEqual(calls, deadline_check)
        self.assertTrue(retention['verified'])
        rows = {row['check']: row for row in info['checks']}
        self.assertEqual(rows['decode']['status'], decode_status)
        self.assertNotEqual(rows['decode']['reason'], 'PNG_DECODE_FAILED')
        self.assertEqual(rows['post_decode_budget']['status'], budget_status)
        self.assertEqual(rows['post_decode_budget']['reason'], budget_reason)
        self.assertEqual(rows['dimensions']['status'], 'NOT_CHECKED')

    def test_matrix_timeout_before_decode(self):
        self.check_decode_timeout(2, 'NOT_CHECKED', 'NOT_CHECKED', 'DECODE_OR_PRIOR_CHECK_INCOMPLETE')

    def test_matrix_timeout_after_successful_decode(self):
        self.check_decode_timeout(3, 'PASS', 'FAIL', 'PNG_POST_DECODE_BUDGET_EXPIRED')

    def test_matrix_keeps_header_failure_and_unchecked_dimensions_separate(self):
        from PIL import Image
        info, error, _ = self.compare(b'', Image)
        self.assertEqual(error, (ValueError, 'PNG_INVALID'))
        rows = {row['check']: row for row in info['checks']}
        self.assertEqual(rows['png_header']['status'], 'FAIL')
        self.assertEqual(rows['decode']['status'], 'NOT_CHECKED')
        self.assertEqual(rows['dimensions']['status'], 'NOT_CHECKED')
        self.assertIsNone(rows['dimensions']['actual'])

    def test_empty_bbox_is_not_a_new_rejection(self):
        self.decoded((True, True, True), empty=True)

    def test_empty_bytes_have_no_invented_properties(self):
        from PIL import Image
        row, error, last = self.compare(b'', Image)
        self.assertEqual(error, (ValueError,'PNG_INVALID'))
        self.assertEqual(row['decode_status'], 'NOT_ATTEMPTED')
        self.assertFalse(row['header_ok'])
        self.assertFalse(row['iend_ok'])
        for k in ('format','size','mode','bands','bbox','format_ok','size_ok','alpha_ok'):
            self.assertIsNone(row[k])

    def test_incomplete_iend_keeps_original_failure(self):
        from PIL import Image
        row, error, last = self.compare(png_fixture()[:-1], Image)
        self.assertTrue(row['header_ok'])
        self.assertFalse(row['iend_ok'])
        self.assertEqual(error, (ValueError,'PNG_INVALID'))
        self.assertTrue(last['verified'])

    def test_real_decoder_error_preserved(self):
        from PIL import Image
        row, error, last = self.compare(png_fixture(), Image)
        self.assertTrue(issubclass(error[0], OSError))
        self.assertEqual(row['decode_status'], 'FAILED')
        rows = {item['check']: item for item in row['checks']}
        self.assertEqual(rows['decode']['status'], 'FAIL')
        self.assertEqual(rows['decode']['reason'], 'PNG_DECODE_FAILED')
        self.assertEqual(rows['post_decode_budget']['status'], 'NOT_CHECKED')
        self.assertEqual(rows['dimensions']['status'], 'NOT_CHECKED')
        self.assertIsNone(row['alpha_ok'])
        self.assertTrue(last['verified'])

    def test_existing_diagnostic_never_overwritten(self):
        self.retained.write_bytes(b'KEEP')
        last = self.decoded((True, True, False), mode='RGB')
        self.assertFalse(last['verified'])
        self.assertEqual(last['error'], 'FileExistsError')
        self.assertEqual(self.retained.read_bytes(), b'KEEP')

    def test_optional_bbox_failure_keeps_all_checks(self):
        from types import SimpleNamespace
        class Raster:
            format, mode, size = 'PNG', 'RGB', (800, 800)
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def load(self): pass
            def getbands(self): return ('R','G','B')
            def getbbox(self): raise OSError('TEST_ONLY_PRIVATE_DATA')
        row, error, last = self.compare(png_fixture(color_type=2), SimpleNamespace(open=lambda stream: Raster()),
                                        raster_fixture=True)
        self.assertEqual(error, (ValueError, 'PNG_INVALID'))
        self.assertEqual(row['bbox_error'], 'OSError')
        self.assertFalse(row['alpha_ok'])
        self.assertNotIn('PRIVATE_DATA', json.dumps(row))

    def test_log_saturation_still_records_failure(self):
        self.decoded((True, False, False), mode='RGB', size=(16,16), fill_log=True)

    def test_sink_failure_preserves_original_error(self):
        self.decoded((True, True, False), mode='RGB', bad_sink=True)

    def alpha_from_input(self, photo, *, width="800", pin=None, policy="PRESERVE_ALPHA"):
        """A separate pre-capture source fixture. No screenshot is passed here."""
        from types import SimpleNamespace
        import base64
        src = b'independent test-only input'
        identity = SimpleNamespace(object_id='mg-main-01-photo', template_sha256=
            'fba74134f4cc62cffe98116b6fbe5089c81d8c54ef0f4d1c8e7ae7b3df42b488')
        composition = SimpleNamespace(photo_identity=identity, image_sha256=pin or hashlib.sha256(src).hexdigest())
        profile = SimpleNamespace(width=800, height=800, device_scale_factor=1, background_policy=policy)
        attrs = dict(id=identity.object_id, x="0", y="0", width=width, height="800",
                     preserveAspectRatio="xMidYMid meet", href='data:image/png;base64,'+base64.b64encode(src).decode())
        node = ['element', 'svg', 'image', [['', k, v] for k, v in attrs.items()], []]
        dom = ['element', 'svg', 'svg', [], [['element', 'svg', 'g', [], [node]]]]
        def decode(stream):
            self.assertEqual(stream.read(), src)
            return photo
        from PIL import Image
        ns = dict(self.helpers, Image=SimpleNamespace(open=decode, Resampling=Image.Resampling,
                                                      frombytes=Image.frombytes))
        exec(self.code, ns)
        verified = ns['_index_resources']('href="' + attrs['href'] + '"')
        def repeated(*args, **kwargs):
            self.fail('Alpha reference must reuse the exact verified input')
        ns.update(base64=SimpleNamespace(b64decode=repeated), _sha=repeated)
        return ns['_expected_alpha'](composition, profile, dom, verified)

    def contract(self, source, captured, *, accept, error='PNG_INVALID', payload=None, **kwargs):
        from types import SimpleNamespace
        expected = self.alpha_from_input(source)
        if payload is None:
            payload = png_fixture(color_type=2 if captured.mode=='RGB' else 6)
        def decode(stream):
            self.assertEqual(stream.read(), payload)
            captured.format = 'PNG'
            return captured
        info, result, last = self.compare(payload, SimpleNamespace(open=decode), raster_fixture=True,
                                          same_as_before=False,
                                          expected_alpha=expected, **kwargs)
        self.assertEqual(result, None if accept else (ValueError, error))
        if not accept:
            self.assertTrue(last['verified'])
        return info

    def test_r09_rgb_opaque_photo(self):
        from PIL import Image
        info = self.contract(Image.new('RGB', (1254,1254)), Image.new('RGB', (800,800)), accept=True)
        self.assertFalse(info['alpha_ok'])
        self.assertFalse(info['alpha_required'])
        self.assertTrue(info['alpha_preserved'] and info['structure_ok'] and info['sha_ok'])

    def test_r09_rgba_opaque_output(self):
        from PIL import Image
        info = self.contract(Image.new('RGB', (800,800)), Image.new('RGBA', (800,800), 'white'), accept=True)
        self.assertTrue(info['alpha_ok'] and info['alpha_preserved'])
        self.assertFalse(info['alpha_required'])

    def test_r09_unused_opaque_source_alpha_allows_rgb(self):
        from PIL import Image
        self.contract(Image.new('RGBA', (800,800), 'white'), Image.new('RGB', (800,800)), accept=True)

    def test_r09_fully_transparent(self):
        from PIL import Image
        info = self.contract(Image.new('RGBA', (800,800)), Image.new('RGBA', (800,800)), accept=True)
        self.assertTrue(info['alpha_required'] and info['alpha_preserved'])
        self.assertIsNone(info['bbox'])

    def test_r09_partial_transparency_preserved(self):
        from PIL import Image
        src = Image.new('RGBA', (800,800), 'white')
        out = Image.new('RGBA', (800,800), 'white')
        src.putpixel((30,17), (0,0,0,96))
        out.putpixel((30,17), (8,9,10,96))
        info = self.contract(src, out, accept=True)
        self.assertTrue(info['alpha_required'])
        self.assertEqual(info['actual_alpha_sha256'], info['expected_alpha_sha256'])

    def test_r09_single_transparent_pixel_lost_to_rgb(self):
        from PIL import Image
        src = Image.new('RGBA', (800,800), 'white')
        src.putpixel((799,799), (0,0,0,254))
        info = self.contract(src, Image.new('RGB', (800,800)), accept=False)
        self.assertTrue(info['mode_ok'] and info['structure_ok'] and info['alpha_required'])
        self.assertFalse(info['alpha_preserved'])

    def test_r09_transparent_background_filled_opaque(self):
        from PIL import Image
        info = self.contract(Image.new('RGBA', (800,800)), Image.new('RGBA', (800,800), 'white'), accept=False)
        self.assertTrue(info['alpha_ok'] and info['alpha_required'])
        self.assertFalse(info['alpha_preserved'])

    def test_r09_alpha_moved_same_histogram(self):
        from PIL import Image
        src = Image.new('RGBA', (800,800), 'white')
        out = Image.new('RGBA', (800,800), 'white')
        src.putpixel((1,3), (0,0,0,0))
        out.putpixel((3,1), (0,0,0,0))
        info = self.contract(src, out, accept=False)
        self.assertNotEqual(info['actual_alpha_sha256'], info['expected_alpha_sha256'])

    def test_r09_some_transparency_remains_but_one_region_lost(self):
        from PIL import Image
        src = Image.new('RGBA', (800,800), (0,0,0,88))
        out = Image.new('RGBA', (800,800), (0,0,0,88))
        out.putpixel((400,400), (0,0,0,255))
        self.assertFalse(self.contract(src, out, accept=False)['alpha_preserved'])

    def test_r09_hidden_color_key_not_treated_as_opaque_rgb(self):
        from PIL import Image
        src = Image.new('RGB', (800,800), 'white')
        src.info['transparency'] = (0,0,0)
        src.putpixel((10,15), (0,0,0))
        self.assertTrue(self.contract(src, Image.new('RGB', (800,800)), accept=False)['alpha_required'])

    def test_r09_palette_alpha_positions(self):
        from PIL import Image
        photo = Image.new('P', (800,800))
        photo.info['transparency'] = bytes([255, 85])
        photo.putpixel((7,23), 1)
        mask = self.alpha_from_input(photo)
        self.assertEqual(mask[23*800+7], 85)
        self.assertEqual(mask.count(255), len(mask)-1)

    def test_r09_invalid_reference_rejected_before_capture(self):
        from PIL import Image
        for changes, reason in [({'width':'799'}, 'ALPHA_UNVERIFIED'),
                                ({'policy':'FLATTEN'}, 'ALPHA_UNVERIFIED'),
                                ({'pin':'0'*64}, 'IMAGE_SHA_MISMATCH')]:
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, reason):
                self.alpha_from_input(Image.new('RGB', (800,800)), **changes)

    def test_r09_scaled_uniform_opacity(self):
        from PIL import Image
        self.contract(Image.new('RGBA', (16,16), (0,0,0,115)),
                      Image.new('RGBA', (800,800), (8,9,10,115)), accept=True)

    def test_r09_downscaling_cannot_silently_erase_transparency(self):
        from PIL import Image
        photo = Image.new('RGBA', (1600,1600), 'white')
        photo.putpixel((12,14), (0,0,0,254))
        with self.assertRaisesRegex(ValueError, 'ALPHA_UNVERIFIED'):
            self.alpha_from_input(photo)

    def test_r093_single_input_points_at_native_resolution(self):
        from PIL import Image
        for value in (254, 128, 0):
            with self.subTest(alpha=value):
                photo = Image.new('RGBA', (800,800), 'white')
                photo.putpixel((12,14), (0,0,0,value))
                reference = self.alpha_from_input(photo)
                self.assertEqual(reference[14*800+12], value)
                self.assertEqual(reference.count(255), 639999)

    def test_r093_separate_points_native_resolution(self):
        from PIL import Image
        src = Image.new('RGBA', (800,800), 'white')
        for x, y, value in ((12,14,254), (401,73,128), (704,671,0)):
            src.putpixel((x,y), (0,0,0,value))
        actual = src.copy()
        info = self.contract(src, actual, accept=True)
        self.assertEqual(info['actual_alpha_sha256'], info['expected_alpha_sha256'])

    def test_r093_one_weak_point_missing_others_preserved(self):
        from PIL import Image
        src = Image.new('RGBA', (800,800), 'white')
        for x, y, value in ((12,14,254), (401,73,128), (704,671,0)):
            src.putpixel((x,y), (0,0,0,value))
        actual = src.copy()
        actual.putpixel((12,14), (0,0,0,255))
        info = self.contract(src, actual, accept=False)
        self.assertTrue(info['mode_ok'] and info['structure_ok'] and info['sha_ok'])
        self.assertFalse(info['alpha_preserved'])

    def test_r093_f01_local_loss_with_surviving_region(self):
        from PIL import Image
        # Exact R09.2 counterexample: the strong point survives downsampling,
        # but adding the distant weak point produces exactly the same projection.
        photo = Image.new('RGBA', (1600,1600), 'white')
        photo.putpixel((1408,1342), (0,0,0,0))
        strong = photo.getchannel('A').resize((800,800), Image.Resampling.BILINEAR)
        photo.putpixel((12,14), (0,0,0,254))
        both = photo.getchannel('A').resize((800,800), Image.Resampling.BILINEAR)
        self.assertLess(both.getextrema()[0], 255)
        self.assertEqual(strong.tobytes(), both.tobytes())
        with self.assertRaisesRegex(ValueError, 'ALPHA_UNVERIFIED'):
            self.alpha_from_input(photo)

    def test_r093_nonuniform_scaling_fails_closed(self):
        from PIL import Image
        for side in (400, 1600):
            for values in ((254,), (128,), (0,), (254,128,0)):
                with self.subTest(side=side, points=values):
                    photo = Image.new('RGBA', (side,side), 'white')
                    for i, value in enumerate(values):
                        photo.putpixel((3+110*i, 4+70*i), (0,0,0,value))
                    with self.assertRaisesRegex(ValueError, 'ALPHA_UNVERIFIED'):
                        self.alpha_from_input(photo)

    def test_r093_uniform_scale_reference_comes_from_source(self):
        from PIL import Image
        for mode, value in [('RGB',255), ('RGBA',255), ('RGBA',254), ('RGBA',128), ('RGBA',0)]:
            with self.subTest(mode=mode, alpha=value):
                photo = Image.new(mode, (960,960), 'white' if mode == 'RGB' else (2,3,4,value))
                self.assertEqual(self.alpha_from_input(photo), bytes((value,))*640000)

    def test_r093_signature_checked_before_decoding(self):
        from PIL import Image
        token = b'TESTONLY' + png_fixture()[8:]
        row, error, _ = self.compare(token, Image, same_as_before=False)
        self.assertEqual(error, (ValueError, 'PNG_INVALID'))
        self.assertFalse(row['header_ok'])
        self.assertEqual(row['decode_status'], 'NOT_ATTEMPTED')

    def test_r093_bad_stream_blocks_even_if_raster_load_succeeds(self):
        from PIL import Image
        from types import SimpleNamespace
        def load_fixture(stream):
            image = Image.new('RGBA', (800,800), 'white')
            image.format = 'PNG'
            return image
        row, error, last = self.compare(png_fixture(), SimpleNamespace(open=load_fixture),
                                        expected_alpha=b'\xff'*640000, same_as_before=False)
        self.assertEqual(error, (ValueError, 'PNG_INVALID'))
        self.assertEqual(row['decode_status'], 'LOADED')
        self.assertTrue(row['sha_ok'] and row['alpha_preserved'] and last['verified'])
        self.assertFalse(row['structure_ok'])

    def test_r09_no_rounded_high_depth_alpha(self):
        from PIL import Image
        ns = dict(self.helpers, Image=Image)
        exec(self.code, ns)
        with self.assertRaisesRegex(ValueError, 'ALPHA_UNVERIFIED'):
            ns['_photo_alpha'](Image.new('RGBA', (1,1), 'white'), (800,800), 16)

    def test_r09_missing_independent_alpha_never_defaults_to_opaque(self):
        from PIL import Image
        row, error, _ = self.compare(png_fixture(color_type=2), Image,
                                     expected_alpha=None, same_as_before=False)
        self.assertEqual(error, (ValueError, 'ALPHA_UNVERIFIED'))
        self.assertEqual(row['decode_status'], 'NOT_ATTEMPTED')

    def test_r09_bad_capture_sha(self):
        from PIL import Image
        info = self.contract(Image.new('RGB', (800,800)), Image.new('RGB', (800,800)),
                             capture_sha256='0'*64, accept=False, error='OUTPUT_SHA_MISMATCH')
        self.assertFalse(info['sha_ok'])

    def test_r09_corrupt_crc_rejected_before_publication(self):
        from PIL import Image
        data = bytearray(png_fixture())
        data[-13] ^= 1
        info = self.contract(Image.new('RGB', (800,800)), Image.new('RGBA', (800,800), 'white'),
                             payload=bytes(data), accept=False)
        self.assertTrue(info['alpha_preserved'])
        self.assertFalse(info['structure_ok'])

    def test_r09_extra_iend_rejected(self):
        from PIL import Image
        data = png_fixture()
        info = self.contract(Image.new('RGB', (800,800)), Image.new('RGBA', (800,800), 'white'),
                             payload=data+data[-12:], accept=False)
        self.assertFalse(info['structure_ok'])

    def test_r09_other_modes_not_admitted(self):
        from PIL import Image
        info = self.contract(Image.new('RGB', (800,800)), Image.new('LA', (800,800), (0,255)), accept=False)
        self.assertFalse(info['mode_ok'])

    def test_r09_only_output_contract_changed(self):
        old, new = _r08_3_source(), _r093_source()
        def unchanged(s):
            return s[:s.index('def _check_screenshot(')] + s[s.index('async def _render('):]
        stripped = new[:new.index('def _photo_alpha(')] + new[new.index('async def _render('):]
        stripped = stripped.replace('import zlib\n', '').replace('from PIL import Image, ImageFile', 'from PIL import Image')
        stripped = stripped.replace('        expected_alpha = _expected_alpha(composition, profile, expected_dom)\n', '')
        stripped = stripped.replace('        capture_sha256 = _sha(png)\n', '')
        stripped = stripped.replace('temp_root,\n                          expected_alpha=expected_alpha, capture_sha256=capture_sha256)', 'temp_root)')
        self.assertEqual(stripped, unchanged(old))
        self.assertLess(new.index('expected_alpha = _expected_alpha('), new.index('png = await budget(page.screenshot('))
        for op in ('.convert(', '.putalpha(', '.save('):
            self.assertNotIn(op, new[new.index('def _photo_alpha('):new.index('async def _render(')])

    def test_only_png_boundary_and_critical_log_slots_changed(self):
        a = self.previous.index('        _require(png.startswith(')
        b = self.previous.index('        result = (png, frames, post, browser_info)', a)
        expected = self.previous[:a] + '        _check_screenshot(png, diagnostics, temp_root)\n' + self.previous[b:]
        expected = expected.replace('and name != "diagnostics.end":',
            'and name not in ("diagnostics.end", "png.check", "png.retention"):')
        historical = _r08_3_source()
        start = historical.index('def _check_screenshot(')
        end = historical.index('async def _render(', start)
        self.assertEqual(historical[:start]+historical[end:], expected)
        self.assertEqual([n.name for n in ast.parse(historical[start:end]).body], ['_check_screenshot'])


def _r04_1_renderer():
    # Frozen historical comparison, plus a separate cab6cb1 -> R06 delta test.
    return ast.parse(subprocess.check_output(['git', 'show',
        'cab6cb1e37626eb7b1061092cab16e5323e76620:' + c03.RENDERER.relative_to(REPO).as_posix()], cwd=REPO))


def _r06_renderer():
    return ast.parse(subprocess.check_output(['git', 'show',
        '121eb5a9080e2cf3a832f6148b0a46cf1405a077:' + c03.RENDERER.relative_to(REPO).as_posix()], cwd=REPO))


class DocumentDiagnosticTests(unittest.TestCase):
    """Pure diagnostics/fake events only. No browser/renderer/pipeline execution."""
    def setUp(self):
        import asyncio, math, re, time
        from playwright.async_api import TimeoutError as PlaywrightTimeoutError
        tree=ast.parse(c03.RENDERER.read_bytes())
        self.tree=tree
        selected=[]
        for node in tree.body:
            if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id in ('_INSTALL_PREFIX','_INSTALL_STEPS') for t in node.targets):
                selected.append(node)
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and (node.name in ('_sha','_require','_send_svg') or node.name.startswith('_diagnostic_')):
                selected.append(node)
            if isinstance(node,ast.ClassDef) and node.name=='_DocumentTrace':selected.append(node)
        self.ns=dict(asyncio=asyncio,math=math,re=re,time=time,hashlib=hashlib,json=json,sys=sys,PlaywrightTimeoutError=PlaywrightTimeoutError)
        exec(compile(ast.Module(body=selected,type_ignores=[]),'<C03_R03_HELPERS_ONLY>','exec'),self.ns)
        self.records=[];self.trace=self.ns['_DocumentTrace'](sink=self.records.append)
    def marker(self,step='start',at=1,**extra):
        row=dict(step=step,at_ms=at,ready_state='complete',body_present=True);row.update(extra)
        return type('ConsoleFixture',(),{'type':'debug','text':'C03_INSTALL_MARKER='+json.dumps(row)})()
    def run_async(self,fn):
        import asyncio
        return asyncio.run(fn() if callable(fn) else fn)
    def test_semantic_parameter_size_and_sha(self):
        payload=['TEST_ONLY_SVG',['text','技术']]
        raw=json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
        result=self.ns['_diagnostic_json_summary'](payload)
        self.assertEqual(result['semantic_json_utf8_bytes'],len(raw));self.assertEqual(result['semantic_json_sha256'],hashlib.sha256(raw).hexdigest())
        self.assertEqual(result['format'],'SEMANTIC_JSON_NOT_WIRE_PAYLOAD')
    def test_parameter_contents_never_emitted(self):
        private='C:\\PRIVATE_ACCOUNT\\secret.ttf data:font/ttf;base64,PRIVATE_FONT'
        self.trace.parameters(private,['text',private],len(private.encode()),hashlib.sha256(private.encode()).hexdigest())
        logged=json.dumps(self.records);self.assertNotIn(private,logged);self.assertNotIn('PRIVATE_FONT',logged)
        self.assertIsNone(self.records[0]['protocol_transfer_ms']);self.assertIsNone(self.records[0]['execution_context_wait_ms'])
    def test_parameter_summary_error_is_diagnostic_only(self):
        self.trace.parameters('TEST_ONLY',float('nan'),9,hashlib.sha256(b'TEST_ONLY').hexdigest())
        self.assertEqual(self.records[-1]['event'],'exception')
    def test_install_marker_ready_state_and_delta(self):
        self.trace.console(self.marker(at=10));self.trace.console(self.marker('parse.begin',at=12))
        markers=[r for r in self.records if r['event']=='install.marker']
        self.assertEqual(markers[-1]['browser_delta_ms'],2);self.assertEqual(markers[-1]['ready_state'],'complete')
        self.assertTrue(markers[-1]['body_present'])
    def test_console_raw_payload_is_hashed(self):
        text='C:\\PRIVATE_ACCOUNT\\image.png data:image/png;base64,PRIVATE_IMAGE'
        self.trace.console(type('Fixture',(),{'text':text,'type':'error'})())
        self.assertNotIn(text,json.dumps(self.records));self.assertEqual(self.records[0]['text_sha256'],hashlib.sha256(text.encode()).hexdigest())
    def test_marker_unknown_fields_not_forwarded(self):
        self.trace.console(self.marker(private_path='DO_NOT_LOG'))
        self.assertFalse(any(r['event']=='install.marker' for r in self.records));self.assertNotIn('DO_NOT_LOG',json.dumps(self.records))
    def test_marker_unknown_step_rejected(self):
        self.trace.console(self.marker(step='PRIVATE_CONTENT'))
        self.assertFalse(any(r['event']=='install.marker' for r in self.records))
    def test_marker_nonfinite_timestamp_rejected(self):
        self.trace.console(self.marker(at=float('inf')))
        self.assertIsNone(self.trace.last_js_at)
    def test_marker_clock_regression_rejected(self):
        self.trace.console(self.marker(at=10));self.trace.console(self.marker('parse.begin',at=9))
        self.assertEqual(self.trace.last_step,'start')
    def test_marker_invalid_ready_state_rejected(self):
        self.trace.console(self.marker(ready_state='PRIVATE_PATH'))
        self.assertIsNone(self.trace.last_ready_state)
    def test_oversized_console_marker_not_parsed(self):
        msg=self.marker();msg.text+=' '*600
        self.trace.console(msg);self.assertIsNone(self.trace.last_step)
    def test_bounded_events_keep_final_summary(self):
        for _ in range(300):self.trace.event('TEST_ONLY')
        self.trace.finish();self.assertEqual(len(self.records),129)
        self.assertEqual(self.records[-1]['event'],'diagnostics.end');self.assertEqual(self.records[-1]['dropped_events'],172)
    def test_sink_failure_does_not_mask_original(self):
        def fail(row):raise OSError('TEST_ONLY_SINK_FAILURE')
        trace=self.ns['_DocumentTrace'](sink=fail)
        trace.failure('TEST_ONLY',ValueError('TEST_ONLY_ORIGINAL'));trace.finish()
        self.assertGreater(trace.sink_errors,0)
    def test_observe_success_and_host_duration(self):
        import time
        async def scenario():
            async def op():return 'TEST_ONLY'
            return await self.trace.observe(op(),'TEST_ONLY',deadline=time.monotonic()+1)
        self.assertEqual(self.run_async(scenario),'TEST_ONLY')
        self.assertEqual(self.records[-1]['status'],'RETURNED');self.assertGreaterEqual(self.records[-1]['duration_ms'],0)
    def test_original_exception_object_and_cause_preserved(self):
        import time
        primary=ValueError('PRIVATE_PATH C:\\PRIVATE_ACCOUNT');cause=RuntimeError('TEST_ONLY_CAUSE');primary.__cause__=cause
        async def scenario():
            async def op():raise primary
            with self.assertRaises(ValueError) as caught:
                await self.trace.observe(op(),'TEST_ONLY',deadline=time.monotonic()+1)
            self.assertIs(caught.exception,primary);self.assertIs(caught.exception.__cause__,cause)
        self.run_async(scenario());self.assertNotIn('PRIVATE_ACCOUNT',json.dumps(self.records))
    def test_timeout_chain_and_no_late_page_probe(self):
        import asyncio,time
        calls=[]
        async def scenario():
            async def op():calls.append('entered');await asyncio.sleep(1)
            with self.assertRaises(TimeoutError):await self.trace.observe(op(),'INSTALL',deadline=time.monotonic()+.01)
        self.run_async(scenario());self.trace.finish()
        chain=next(r['chain'] for r in self.records if r['event']=='exception')
        self.assertTrue(any(x['timeout'] for x in chain));self.assertTrue(any(x['cancelled'] for x in chain));self.assertEqual(calls,['entered'])
    def test_cancelled_error_preserved(self):
        import asyncio,time
        primary=asyncio.CancelledError('PRIVATE_CANCEL_REASON')
        async def scenario():
            async def op():raise primary
            with self.assertRaises(asyncio.CancelledError) as caught:
                await self.trace.observe(op(),'TEST_ONLY',deadline=time.monotonic()+1)
            self.assertIs(caught.exception,primary)
        self.run_async(scenario());self.assertNotIn('PRIVATE_CANCEL_REASON',json.dumps(self.records))
        self.assertTrue(next(r for r in self.records if r['event']=='exception')['chain'][0]['cancelled'])
    def test_expired_deadline_does_not_run_operation(self):
        import time
        calls=[]
        async def scenario():
            async def op():calls.append('MUST_NOT_RUN')
            with self.assertRaises(TimeoutError):await self.trace.observe(op(),'INSTALL',deadline=time.monotonic()-1)
        self.run_async(scenario());self.assertEqual(calls,[])
    def test_event_handlers_have_no_page_evaluate(self):
        class PageEventsOnly:
            def __init__(self):self.handlers={}
            def on(self,name,handler):self.handlers[name]=handler
            def remove_listener(self,name,handler):self.assert_handler=name;self.handlers.pop(name)
        page=PageEventsOnly();self.trace.attach(page)
        self.assertEqual(set(page.handlers),{'console','pageerror','framenavigated','close','crash'})
        page.handlers['pageerror'](RuntimeError('C:\\PRIVATE_ACCOUNT\\private.png'))
        page.handlers['framenavigated'](object());page.handlers['close']();page.handlers['crash']()
        self.trace.finish();self.assertEqual(page.handlers,{})
        self.assertNotIn('PRIVATE_ACCOUNT',json.dumps(self.records))
    def test_diagnostics_do_not_change_install_semantics(self):
        def literal(path):
            tree=ast.parse(path.read_bytes())
            return next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='_INSTALL' for t in n.targets))
        old=literal(REPO/'02_代码骨架/engines/main_gen_edge61_c01/modules/browser_render.py')
        new=literal(c03.RENDERER)
        stripped='\n'.join(line for line in new.splitlines() if not line.lstrip().startswith(('const mark=step=>','at_ms:performance.now()',"mark('")))
        # Remove just the R08 transport preamble. The DOM comparison is still R06.
        stripped = stripped.replace('([parts, expected, sourceSHA])=>{', '([source, expected])=>{').replace(
            " const source=parts.join('');\n if(resourceSHA(new TextEncoder().encode(source))!==sourceSHA)throw Error('COMPOSITION_MISMATCH');\n", "")

        start = stripped.index(' // Keep INSTALL synchronous')
        end = stripped.index(' window.__mutations=0;', start)
        comparison = " if(JSON.stringify(window.__svgSignature(root))!==JSON.stringify(expected))throw Error('DOM_MISMATCH');\n"
        self.assertIn('compact(signature(root))', stripped[start:end])
        self.assertIn("if(JSON.stringify(actual)!==JSON.stringify(expected))throw Error('DOM_MISMATCH');", stripped[start:end])
        self.assertEqual(stripped[:start].replace('const signature=function','window.__svgSignature=function')+comparison+stripped[end:],old)
        for step in self.ns['_INSTALL_STEPS']:self.assertIn("mark('"+step+"')",new)
    def test_no_extra_evaluate_probe_or_algorithm_change(self):
        tree=ast.parse(c03.RENDERER.read_bytes())
        render=next(x for x in tree.body if isinstance(x,ast.AsyncFunctionDef) and x.name=='_render')
        evaluates=[x for x in ast.walk(render) if isinstance(x,ast.Call) and isinstance(x.func,ast.Attribute) and x.func.attr=='evaluate']
        self.assertEqual(len(evaluates),3) # Existing INSTALL and two mutation-count checks.
        self.assertFalse(any(isinstance(x,ast.Attribute) and x.attr=='wait_for_timeout' for x in ast.walk(tree)))
        trace=next(x for x in tree.body if isinstance(x,ast.ClassDef) and x.name=='_DocumentTrace')
        self.assertFalse(any(isinstance(x,ast.Attribute) and x.attr in ('evaluate','new_cdp_session','create_task') for x in ast.walk(trace)))

    def test_known_page_error_code_is_readable_without_payload(self):
        self.trace.failure('pageerror',RuntimeError('DOM_MISMATCH C:\\PRIVATE_ACCOUNT\\image.png'))
        self.assertEqual(self.records[0]['chain'][0]['known_error'],'DOM_MISMATCH')
        self.assertNotIn('PRIVATE_ACCOUNT',json.dumps(self.records))
    def test_csp_console_category_without_private_url(self):
        text='Content Security Policy blocked C:\\PRIVATE_ACCOUNT\\image.png'
        self.trace.console(type('Fixture',(),{'text':text,'type':'error'})())
        self.assertEqual(self.records[0]['known_error'],'CSP_REPORTED')
        self.assertNotIn('PRIVATE_ACCOUNT',json.dumps(self.records))

    def test_r04_1_builtin_timeout_identity_and_source(self):
        exc=TimeoutError('TEST_ONLY_BUILTIN_TIMEOUT')
        row=self.trace.error_summary(exc)[0]
        self.assertTrue(row['timeout']);self.assertFalse(row['cancelled'])
        self.assertEqual(row['timeout_source'],'PYTHON_BUILTIN')
        self.assertEqual(row['type'],'TimeoutError');self.assertEqual(row['type_module'],'builtins')
        self.assertEqual(row['message_sha256'],hashlib.sha256(str(exc).encode()).hexdigest())

    def test_r04_1_real_playwright_timeout_identity_and_source(self):
        from playwright.async_api import TimeoutError as ActualPlaywrightTimeoutError
        exc=ActualPlaywrightTimeoutError('Page.set_content: Timeout 10000ms exceeded.')
        self.assertIs(self.ns['PlaywrightTimeoutError'],ActualPlaywrightTimeoutError)
        row=self.trace.error_summary(exc)[0]
        self.assertTrue(row['timeout']);self.assertFalse(row['cancelled'])
        self.assertEqual(row['timeout_source'],'PLAYWRIGHT')
        self.assertEqual(row['type'],type(exc).__name__);self.assertEqual(row['type_module'],type(exc).__module__)
        self.assertEqual(row['message_sha256'],hashlib.sha256(str(exc).encode()).hexdigest())

    def test_r04_1_exception_name_or_message_is_not_type_evidence(self):
        impostor=type('TimeoutError',(Exception,),{})
        for exc in (Exception('TimeoutError EXECUTION_TIMEOUT'),RuntimeError('Timeout 10000ms exceeded.'),impostor('TEST_ONLY')):
            with self.subTest(actual_type=type(exc)):
                row=self.trace.error_summary(exc)[0]
                self.assertFalse(row['timeout']);self.assertIsNone(row['timeout_source'])
                self.assertEqual(row['type_module'],type(exc).__module__)

    def test_r04_1_cancelled_error_remains_cancellation(self):
        import asyncio
        exc=asyncio.CancelledError('TEST_ONLY_CANCEL')
        row=self.trace.error_summary(exc)[0]
        self.assertTrue(row['cancelled']);self.assertFalse(row['timeout'])
        self.assertIsNone(row['timeout_source']);self.assertEqual(row['type_module'],type(exc).__module__)

    def test_r04_1_mixed_cause_chain_keeps_order_and_categories(self):
        import asyncio
        from playwright.async_api import TimeoutError as ActualPlaywrightTimeoutError
        cancel=asyncio.CancelledError('TEST_ONLY_CANCEL')
        inner=TimeoutError('TEST_ONLY_BUILTIN');inner.__cause__=cancel
        outer=ActualPlaywrightTimeoutError('TEST_ONLY_PLAYWRIGHT');outer.__cause__=inner
        rows=self.trace.error_summary(outer)
        self.assertEqual([x['timeout_source'] for x in rows],['PLAYWRIGHT','PYTHON_BUILTIN',None])
        self.assertEqual([x['cancelled'] for x in rows],[False,False,True])
        self.assertEqual([x['message_sha256'] for x in rows],[hashlib.sha256(str(x).encode()).hexdigest() for x in (outer,inner,cancel)])
        self.assertIs(outer.__cause__,inner);self.assertIs(inner.__cause__,cancel)

    def test_r04_1_original_playwright_traceback_and_object_survive(self):
        import time,traceback
        from playwright.async_api import TimeoutError as ActualPlaywrightTimeoutError
        primary=ActualPlaywrightTimeoutError('TEST_ONLY_ORIGINAL_TIMEOUT')
        # Capture the traceback inside the except block: assertRaises clears it.
        async def capture():
            async def original_raise_site():raise primary
            try:await self.trace.observe(original_raise_site(),'TEST_ONLY',deadline=time.monotonic()+1)
            except ActualPlaywrightTimeoutError as exc:
                self.assertIs(exc,primary);tb=exc.__traceback__
                self.assertIn('original_raise_site',[f.name for f in traceback.extract_tb(tb)])
                summary=self.trace.error_summary(exc)
                self.assertIs(exc.__traceback__,tb);self.assertTrue(summary[0]['timeout'])
                return True
            return False
        self.assertTrue(self.run_async(capture))

    def test_r04_1_original_renderer_finally_keeps_timeout_on_cleanup_failure(self):
        from playwright.async_api import TimeoutError as ActualPlaywrightTimeoutError
        tree=ast.parse(c03.RENDERER.read_bytes())
        render=next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='_render')
        original_try=next(n for n in render.body if isinstance(n,ast.Try) and n.finalbody)
        # Execute only the unchanged finally AST, with a failing cleanup fixture.
        # No renderer body, page, browser, profile, pipeline or PNG is executed.
        wrapper=ast.parse('async def cleanup_boundary(primary):\n    pass').body[0]
        wrapper.body=copy.deepcopy(original_try.finalbody)+[ast.Raise(exc=ast.Name(id='primary',ctx=ast.Load()),cause=None)]
        import asyncio, time
        namespace=dict(asyncio=asyncio, time=time, profile=type('Limits',(),{'cleanup_timeout_ms':5000}),
                       diagnostics=self.trace,context=None,runtime=None,profile_path=None,
                       RenderExecutionError=type('RenderExecutionErrorFixture',(RuntimeError,),{}))
        async def failed_cleanup(*args):raise RuntimeError('TEST_ONLY_CLEANUP_FAILURE')
        namespace['_cleanup']=failed_cleanup
        exec(compile(ast.fix_missing_locations(ast.Module(body=[wrapper],type_ignores=[])),
                     '<UNCHANGED_RENDERER_FINALLY_ONLY>','exec'),namespace)
        for timeout_type in (TimeoutError,ActualPlaywrightTimeoutError):
            with self.subTest(timeout_type=timeout_type):
                primary=timeout_type('TEST_ONLY_ORIGINAL_TIMEOUT')
                async def scenario():
                    try:await namespace['cleanup_boundary'](primary)
                    except timeout_type as exc:
                        self.assertIs(exc,primary)
                        self.assertTrue(any('TEST_ONLY_CLEANUP_FAILURE' in note for note in exc.__notes__))
                        self.assertTrue(self.trace.error_summary(exc)[0]['timeout'])
                        return True
                    return False
                self.assertTrue(self.run_async(scenario))

    def test_r04_1_only_exception_summary_and_import_changed(self):
        before=ast.parse(subprocess.check_output(['git','show','efc03c27ab51479892e907c392547277eb76f949:'+
            '02_代码骨架/src/ecommerce_visual/adapters/legacy/main/c03_browser_render.py'],cwd=REPO))
        after=_r04_1_renderer()
        def functions(tree):return {n.name:ast.dump(n) for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
        self.assertEqual(functions(before),functions(after)) # Includes entire _render, budgets, resources and cleanup.
        self.assertEqual([ast.dump(n) for n in before.body if isinstance(n,ast.Assign)],
                         [ast.dump(n) for n in after.body if isinstance(n,ast.Assign)]) # Includes Profile and INSTALL.
        def trace_methods(tree):
            c=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='_DocumentTrace')
            return {n.name:ast.dump(n) for n in c.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name!='error_summary'}
        self.assertEqual(trace_methods(before),trace_methods(after))


    def _transfer_boundary(self, *, failure=None, wrong_ack=False, stall=False, on_install=None,
                           declaration='<?xml version="1.0" encoding="utf-8"?>'):
        # Only the actual document budget and transport statements, never _render.
        import asyncio
        from types import SimpleNamespace
        render = next(n for n in self.tree.body if getattr(n, 'name', '') == '_render')
        budget = next(n for n in render.body if getattr(n, 'name', '') == 'budget')
        body = next(n.body for n in render.body if isinstance(n, ast.Try))
        start = next(i for i,n in enumerate(body) if ast.unparse(n).startswith('source_bytes ='))
        stop = next(i for i,n in enumerate(body) if getattr(n,'name','')=='read')
        fragment = ast.parse("""async def boundary(page, svg, compact_expected_dom, diagnostics, profile, raw, composition):
    stage = 'document'
    stage_start = preparation_started = time.monotonic()
    deadline = stage_deadline = stage_start + profile.document_timeout_ms / 1000
""").body[0]
        check = next(n for n in render.body if getattr(n,'name','')=='check')
        fragment.body.extend([check, budget, *body[start:stop]])
        self.ns['_INSTALL'] = next(ast.literal_eval(n.value) for n in self.tree.body
                                   if isinstance(n, ast.Assign) and n.targets[0].id == '_INSTALL')
        exec(compile(ast.Module(body=[fragment],type_ignores=[]), '<R08_TRANSFER>', 'exec'), self.ns)
        trace, marker = self.trace, self.marker
        class Parts:
            async def evaluate(self, expr, value):
                calls.append('push')
                if failure is not None:
                    raise failure
                if stall:
                    await asyncio.Event().wait()
                chunks.append(value)
                return 1 if wrong_ack else len(chunks)
            async def dispose(self):
                calls.append('dispose')
        class Page:
            async def evaluate_handle(self, expr, value):
                calls.append('initial')
                chunks.append(value)
                return handle
            async def evaluate(self, expr, args):
                calls.append('install')
                if on_install:
                    raise on_install
                self.received = (expr, args)
                trace.console(marker())
        self.calls = calls = []
        self.chunks = chunks = []
        self.handle = handle = Parts()
        self.page = Page()
        self.svg = 'a' * (2097152-1) + '图😀' + 'b' * 2097152
        self.expected = ['text', '技术']
        profile = SimpleNamespace(document_timeout_ms=500 if stall else 10000)
        raw = declaration + self.svg
        composition = SimpleNamespace(svg_bytes=raw.encode(), svg_sha256=hashlib.sha256(raw.encode()).hexdigest())
        self.run_async(self.ns['boundary'](self.page, self.svg, self.expected, trace, profile, raw, composition))

    def test_r101_exact_json_bytes(self):
        from types import SimpleNamespace
        encoded = ''.join(map(chr, range(32))) + '"\\/\u2028\u2029中文😀'
        inserted = 'data:font/ttf;base64,YWJj' + encoded
        for svg in ('', encoded, inserted, inserted * 20, 'data:image/png;base64,AA==\n"\\'):
            expected = [{'字': encoded, 'a': [False, None, 0.5]}, ['text', 'e\u0301']]
            canonical = json.dumps([svg, expected], ensure_ascii=False, allow_nan=False,
                                   sort_keys=True, separators=(',', ':')).encode()
            received = bytearray()
            sink = SimpleNamespace(update=received.extend, hexdigest=lambda: hashlib.sha256(received).hexdigest())
            self.ns['hashlib'] = SimpleNamespace(sha256=lambda: sink)
            result = self.ns['_diagnostic_json_summary']([memoryview(svg.encode()), expected])
            self.assertEqual(received, canonical)
            self.assertEqual(result['semantic_json_sha256'], hashlib.sha256(canonical).hexdigest())
            self.assertEqual(result['semantic_json_utf8_bytes'], len(canonical))

    def test_r101_no_declaration_uses_verified_sha(self):
        calls = []
        self.ns['_sha'] = lambda data: calls.append(len(data)) or hashlib.sha256(data).hexdigest()
        self._transfer_boundary(declaration='')
        self.assertNotIn(len(self.svg.encode()), calls)
        self.assertEqual(self.page.received[1][2], hashlib.sha256(self.svg.encode()).hexdigest())

    def test_r101_distinct_utf8_source_and_parameter_sha(self):
        self._transfer_boundary(declaration='\u2003<?xml version="1.0"?>')
        record = next(r for r in self.records if r['event'] == 'parameters')
        raw = json.dumps([self.svg, self.expected], ensure_ascii=False, separators=(',', ':')).encode()
        self.assertEqual(record['source_sha256'], hashlib.sha256(self.svg.encode()).hexdigest())
        self.assertEqual(record['semantic_json_sha256'], hashlib.sha256(raw).hexdigest())
        self.assertNotEqual(record['source_sha256'], record['semantic_json_sha256'])

    def test_r101_document_and_protected_paths(self):
        before, after = ast.parse(_r093_source()), ast.parse(_r101_source())
        def protected(tree):
            # The entire browser/JS, DOM, frame, alpha algorithm, IDAT and PNG checks stay frozen.
            changed = {'_diagnostic_json_summary','_index_resources','_inputs','_render',
                       '_compact_expected_dom','_expected_alpha'}
            return [ast.dump(n) for n in tree.body if getattr(n,'name',None) not in changed]
        self.assertEqual(protected(before), protected(after))
        def renderer(tree):
            f = copy.deepcopy(next(n for n in tree.body if getattr(n,'name','') == '_render'))
            body = next(n.body for n in f.body if isinstance(n, ast.Try))
            at = next(i for i,n in enumerate(body) if ast.unparse(n).startswith('compact_expected_dom ='))
            end = next(i for i,n in enumerate(body) if ast.unparse(n).startswith('parts = await budget('))
            del body[at:end]
            if f.args.args[3].arg == 'verified':
                f.args.args[3].arg = 'resources'
                self.assertEqual(ast.unparse(body[0]),'expected_alpha = _expected_alpha(composition, profile, expected_dom, verified)')
                body[0].value.args.pop()
                self.assertEqual(ast.unparse(body[1]), 'resources = {digest for _, digest in verified.values()}')
                del body[1]
            return ast.dump(f)
        self.assertEqual(renderer(before), renderer(after))
        def without_lookup(tree, name, start, stop):
            fn = copy.deepcopy(next(n for n in tree.body if getattr(n,'name','') == name))
            i = next(i for i,n in enumerate(fn.body) if ast.unparse(n).startswith(start))
            j = next(i for i,n in enumerate(fn.body) if ast.unparse(n).startswith(stop))
            del fn.body[i:j]
            if name == '_inputs':
                k = next(i for i,n in enumerate(fn.body) if ast.unparse(n).startswith('href ='))
                self.assertIn('composition.image_sha256', ast.unparse(fn.body.pop(k+1)))
                fn.body[-1].value.elts[1].id = 'resources'
            elif fn.args.args[-1].arg == 'verified':
                fn.args.args.pop()
            return ast.dump(fn)
        for name, start, stop in (('_inputs', ('allowed_resources =','verified ='), 'bindings,'),
                                  ('_expected_alpha', ('data =','entry ='), 'with Image.open')):
            self.assertEqual(without_lookup(before,name,start,stop),
                             without_lookup(after,name,start,stop))

    def test_r08_exact_transfer_reference_sha_and_first_marker(self):
        self._transfer_boundary()
        self.assertEqual(self.calls, ['initial', 'push', 'push', 'install'])  # handle lives through postcheck
        self.assertEqual(list(map(len,self.chunks)), [2097152,2097152,1])
        self.assertEqual(''.join(self.chunks), self.svg)
        source = self.svg.encode()
        digest = hashlib.sha256(source).hexdigest()
        self.assertEqual(self.page.received, (self.ns['_INSTALL'], [self.handle, self.expected, digest]))
        params = next(r for r in self.records if r['event']=='parameters')
        self.assertEqual((params['source_utf8_bytes'],params['source_sha256']), (len(source),digest))
        limits = [r for r in self.records if r['event']=='budget']
        self.assertEqual([r['limit_ms'] for r in limits], [10000]*2)
        self.assertEqual([r['remaining_ms'] for r in limits], sorted((r['remaining_ms'] for r in limits),reverse=True))
        a,b = [r['elapsed_ms'] for r in self.records if r['event']=='await.begin']
        first = next(r['elapsed_ms'] for r in self.records if r['event']=='install.marker' and r['step']=='start')
        self.assertTrue(a <= b <= first <= self.records[-1]['elapsed_ms'])
        self.assertIsNone(params['protocol_transfer_ms'])
        print('R08_METRICS='+json.dumps(dict(scope='PYTHON_IN_MEMORY_FIXTURE', transfer_to_marker_ms=first-a,
              last_evaluate_to_marker_ms=first-b, events=self.records)))

    def test_r08_context_lost_mid_transfer(self):
        error = RuntimeError('Execution context was destroyed')
        with self.assertRaises(RuntimeError) as caught:
            self._transfer_boundary(failure=error)
        self.assertIs(caught.exception, error)
        self.assertEqual(self.calls, ['initial','push'])
        self.assertEqual(self.records[-1]['status'],'FAILED')

    def test_r08_invalid_append_ack(self):
        with self.assertRaisesRegex(ValueError, 'COMPOSITION_MISMATCH'):
            self._transfer_boundary(wrong_ack=True)
        self.assertEqual(self.calls, ['initial','push'])

    def test_r08_transfer_deadline_cancels_pending_push(self):
        with self.assertRaises(TimeoutError):
            self._transfer_boundary(stall=True)
        self.assertEqual(self.calls, ['initial','push'])
        self.assertTrue(self.records[-2]['chain'][0]['timeout'])
        self.assertTrue(self.records[-2]['chain'][1]['cancelled'])

    def test_r08_install_cancelled_no_followup_rpc(self):
        import asyncio
        with self.assertRaises(asyncio.CancelledError):
            self._transfer_boundary(on_install=asyncio.CancelledError())
        self.assertEqual(self.calls, ['initial','push','push','install'])
        self.assertEqual(self.records[-1]['status'],'CANCELLED')

    def test_r08_only_document_transfer_changed(self):
        before, after = _r06_renderer(), ast.parse(_r08_source())
        def named(tree, name):
            return next(n for n in tree.body if getattr(n,'name','') == name)
        def install(tree):
            return next(n for n in tree.body if isinstance(n,ast.Assign) and n.targets[0].id=='_INSTALL')
        old, new = install(before), install(after)
        key = " mark('parse.begin');"
        self.assertEqual(new.value.value.split(key,1)[1],old.value.value.split(key,1)[1])
        new.value = old.value
        after.body.remove(named(after,'_send_svg'))
        for tree in (before, after):
            trace = named(tree,'_DocumentTrace')
            trace.body.remove(named(trace,'parameters'))
            body = next(n.body for n in named(tree,'_render').body if isinstance(n,ast.Try))
            a = next(i for i,n in enumerate(body) if "part='compact_expected_dom'" in ast.unparse(n))
            b = next(i for i,n in enumerate(body) if ast.unparse(n).startswith('await budget(_verify_dom('))
            if tree is after:
                self.assertEqual([ast.literal_eval(k.value) for n in body[a+1:b] for k in ast.walk(n)
                                  if isinstance(k,ast.keyword) and k.arg=='label'],
                                 ['document.svg_transfer','document.install_evaluate','document.svg_release'])
            del body[a+1:b]
        self.assertEqual(ast.dump(before),ast.dump(after))


class InstallResourceTests(unittest.TestCase):
    """Run the literal INSTALL in bundled Node with in-memory DOM fixtures, never a browser."""
    @classmethod
    def setUpClass(cls):
        import base64, re, playwright
        from xml.dom import Node, minidom
        cls.node = Path(playwright.__file__).parent / 'driver' / ('node.exe' if os.name == 'nt' else 'node')
        tree = ast.parse(c03.RENDERER.read_bytes())
        sender = next(n for n in tree.body if getattr(n, 'name', '') == '_send_svg')
        cls.initial, cls.push = [ast.literal_eval(n.args[0]) for n in ast.walk(sender)
                                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                                and n.func.attr in ('evaluate_handle', 'evaluate')]
        cls.install = next(ast.literal_eval(n.value) for n in tree.body
                           if isinstance(n, ast.Assign) and n.targets[0].id == '_INSTALL')
        names = {'_sha', '_require', '_svg_structure', '_index_resources', '_compact_expected_dom', '_diagnostic_json_summary'}
        helpers = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
        cls.ns = dict(hashlib=hashlib, base64=base64, re=re, minidom=minidom, Node=Node, json=json)
        exec(compile(ast.Module(body=helpers+[sender], type_ignores=[]), '<INSTALL helpers>', 'exec'), cls.ns)

    def setUp(self):
        self.prepare([b'abc', bytes(range(256)), b'photo', b'logo'])

    def prepare(self, resources):
        from types import SimpleNamespace as Record
        self.encoded = [self.ns['base64'].b64encode(x).decode('ascii') for x in resources]
        self.pins = [hashlib.sha256(x).hexdigest() for x in resources]
        font, bold, photo, logo = self.encoded
        self.svg = ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:x="http://www.w3.org/1999/xlink">'
                    f'<image id="photo" href="data:image/jpeg;base64,{photo}"/>'
                    f'<image id="logo" x:href="data:image/png;base64,{logo}"/>'
                    '<text id="title">技术 &amp; 验证</text><!--keep--><style>'
                    f'a:url(data:font/ttf;base64,{font});b:url(data:font/ttf;base64,{bold})'
                    '</style></svg>')
        self.composition = Record(photo_identity=Record(object_id='photo'), image_sha256=self.pins[2],
            font_bindings=[(i, Record(font_sha256=self.pins[i])) for i in (0, 1, 0)])
        self.full = self.ns['_svg_structure'](self.svg.encode())
        self.verified = self.ns['_index_resources'](self.svg)
        self.expected = self.ns['_compact_expected_dom'](self.full, self.composition, self.verified)

    def check_install(self, source, expected=None, *, reject=False, damaged=None):
        # Only the DOM interfaces are fixtures. Parse the actual XML separately
        # from the trusted expectation and execute the candidate JS unchanged.
        actual = self.ns['_svg_structure'](source.encode())
        script = r"""
const [tree,expected,chunks,sha]=JSON.parse(require('fs').readFileSync(0,'utf8'));
const initial=""" + self.initial + r""",push=""" + self.push + r""";
const parts=initial(chunks[0]);
for(let i=1;i<chunks.length;i++)if(push(parts,chunks[i])!==i+1)throw Error('bad append');
function node(n){
  if(n[0]==='comment')return {nodeType:8,data:n[1]};
  if(n[0]==='text')return {nodeType:3,data:n[1]};
  return {nodeType:1,namespaceURI:n[1],localName:n[2],
    attributes:n[3].map(([namespaceURI,localName,value])=>({namespaceURI,localName,value})),
    childNodes:n[4].map(node)};
}
let appended=false,error=null;
const marks=[],window={},document={readyState:'complete',body:{append(){appended=true;}},
  fonts:{addEventListener(){}},importNode:n=>n};
class MutationObserver{observe(){}}
class DOMParser{parseFromString(s){
  if(require('crypto').createHash('sha256').update(s).digest('hex')!==sha)throw Error('wrong source at parser');
  return {documentElement:node(tree),querySelector:()=>null};
}}
const times={};
console.debug=s=>{const m=JSON.parse(s.split('=')[1]);marks.push(m.step);times[m.step]=m.at_ms;};
const install=""" + self.install + r""";
try{install([parts,expected,sha]);}catch(e){error=e.message;}
process.stdout.write(JSON.stringify({error,appended,marks,times}));
"""
        chunks = damaged if damaged is not None else [source[i:i+2097152] for i in range(0, len(source), 2097152)]
        payload = json.dumps([actual, self.expected if expected is None else expected,
                              chunks, hashlib.sha256(source.encode()).hexdigest()]).encode()
        result = subprocess.run([self.node, '-e', script], input=payload, capture_output=True,
                                check=True, timeout=20)
        row = json.loads(result.stdout)
        if damaged is not None:
            self.assertEqual(row['error'], 'COMPOSITION_MISMATCH')
            self.assertEqual(row['marks'], ['start'])
            self.assertFalse(row['appended'])
            return
        if len(source) > 2097152:
            print('R08_METRICS='+json.dumps(dict(scope='NODE_DOM_FIXTURE', chunks=len(chunks),
                                                 browser_ms=None, js_markers_ms=row['times'])))
        self.assertEqual(row['error'], 'DOM_MISMATCH' if reject else None)
        self.assertEqual(row['appended'], not reject)
        if reject:
            self.assertNotIn('signature_compare.end', row['marks'])
        else:
            self.assertEqual(row['marks'][-1], 'complete')
        return row['marks']

    def test_r101_paired_preparation(self):
        """Identical inert bytes. Time only Python helpers, never a page, pipeline or output."""
        import base64, time
        from types import SimpleNamespace
        self.prepare([bytes([i])*n for i,n in enumerate((8261128,8158996,2029178,70), 1)])
        # Match the approved character and UTF-8 counts per chunk, without copying assets.
        svg = self.svg.replace('技术 &amp; 验证','x'*18 + '图'*19 + 'é').replace(';b:url', ';图é b:url')
        padding = 24611069 - len(svg)
        svg = svg.replace('<image', '<!--图图图' + 'x'*(padding-10) + '--><image', 1)
        raw = '<?xml version="1.0" encoding="utf-8"?>' + svg
        payload = raw.encode()
        import asyncio
        chunks = []
        async def initial(expr, value):
            self.assertEqual(expr, self.initial)
            chunks.append(value)
            return handle
        async def push(expr, value):
            self.assertEqual(expr, self.push)
            chunks.append(value)
            return len(chunks)
        handle = SimpleNamespace(evaluate=push)
        page = SimpleNamespace(evaluate_handle=initial)
        self.assertIs(asyncio.run(self.ns['_send_svg'](page,svg,lambda:None)),handle)
        self.assertEqual(''.join(chunks),svg)
        lengths = [(len(s),len(s.encode())) for s in chunks]
        del chunks
        self.assertEqual([a for a,b in lengths],[2097152]*11+[1542397])
        self.assertEqual([b-a for a,b in lengths],[6,39,0,0,0,0,3,0,0,0,0,0])
        self.composition.svg_bytes = payload
        self.composition.svg_sha256 = hashlib.sha256(payload).hexdigest()
        href = 'data:image/jpeg;base64,' + self.encoded[2]

        def probe(source):
            tree = ast.parse(source)
            funcs = {n.name:n for n in tree.body if isinstance(n,(ast.FunctionDef, ast.AsyncFunctionDef))}
            current = '_index_resources' in funcs
            names = ('_require','_index_resources','_svg_structure','_compact_expected_dom','_diagnostic_json_summary')
            helpers = [funcs[k] for k in names if k in funcs]
            def section(body, start, end):
                i = next(i for i,n in enumerate(body) if ast.unparse(n).startswith(start))
                j = next(j for j in range(i+1,len(body)) if ast.unparse(body[j]).startswith(end))
                return body[i:j]
            def code(nodes):
                return compile(ast.Module(body=nodes,type_ignores=[]),'<offline preparation>','exec')
            inputs = funcs['_inputs'].body
            # Extract just the resource checks. No actual _inputs, _render, Pillow or Edge.
            index = code(section(inputs, ('verified =','allowed_resources ='), 'bindings,')
                         + section(inputs, 'photo = nodes', 'metadata ='))
            alpha = code(section(funcs['_expected_alpha'].body, ('entry =','data ='), 'with Image.open'))
            body = next(n.body for n in funcs['_render'].body if isinstance(n, ast.Try))
            source_sha = code(section(body, 'source_bytes =', 'diagnostics.event('))
            metrics = dict(decodes=0, resource_sha=0)
            def decode(*args, **kwargs):
                metrics['decodes'] += 1
                return base64.b64decode(*args, **kwargs)
            def digest(data):
                metrics['resource_sha'] += 1
                return hashlib.sha256(data).hexdigest()
            ns = dict(self.ns, raw=raw, svg=svg, composition=self.composition,
                      nodes={'photo':SimpleNamespace(attrib={'href':href})},
                      base64=SimpleNamespace(b64decode=decode,b64encode=base64.b64encode), _sha=digest)
            exec(code(helpers), ns)
            clock = time.perf_counter_ns
            t0 = clock()
            exec(index,ns)
            t1 = clock()
            full = ns['_svg_structure'](payload)
            t2 = clock()
            ns['photo'] = {'href':href}
            exec(alpha,ns)
            t3 = clock()
            compact = ns['_compact_expected_dom'](full,self.composition,*([ns['verified']] if current else []))
            if current:
                ns['verified'].clear()
            t4 = clock()
            ns['_sha'] = self.ns['_sha']
            exec(source_sha,ns)
            t5 = clock()
            summary = ns['_diagnostic_json_summary']([ns['source_bytes'] if current else svg,compact])
            t6 = clock()
            for key,x,y in (('index',t0,t1),('expected_dom',t1,t2),('alpha_binding',t2,t3),
                            ('compact',t3,t4),('svg_sha',t4,t5),('summary',t5,t6),
                            ('pre_transfer_python',t3,t6),('all_measured',t0,t6)):
                metrics[key+'_ms'] = round((y-x)/1e6,3)
            self.assertEqual(ns['source_size'],24611117)
            return (ns['source_sha'],summary),metrics

        old, new = _r093_source(), c03.RENDERER.read_text(encoding='utf-8')
        reference = None
        for tag,source in (('base',old),('candidate',new),('candidate',new),('base',old)):
            result,metrics = probe(source)
            if reference is None:
                reference = result
            self.assertEqual(result,reference)
            self.assertEqual((metrics['decodes'],metrics['resource_sha']), (10,10) if tag=='base' else (4,4))
            print('R101_OFFLINE='+json.dumps(dict(version=tag, **metrics, source_sha=result[0],
                                                   **result[1], segments=lengths)))

    def test_r101_same_content_once_per_call(self):
        from types import SimpleNamespace
        import base64
        decoded, hashed = [], []
        def decode(value, *, validate):
            self.assertTrue(validate)
            decoded.append(value)
            return base64.b64decode(value, validate=validate)
        ns = dict(self.ns, base64=SimpleNamespace(b64decode=decode, b64encode=base64.b64encode))
        ns['_sha'] = lambda data: hashed.append(data) or hashlib.sha256(data).hexdigest()
        selected = [n for n in ast.parse(c03.RENDERER.read_bytes()).body
                    if getattr(n,'name','') in ('_index_resources','_compact_expected_dom')]
        exec(compile(ast.Module(body=selected,type_ignores=[]), '<R101 index>', 'exec'), ns)
        # Same bytes in two MIME contexts, and a repeated exact URI.
        href = 'data:image/jpeg;base64,' + self.encoded[2]
        raw = self.svg + f'<image href="{href}"/><image href="{href.replace("jpeg","png")}"/>'
        for count in (1, 2):
            verified = ns['_index_resources'](raw)
            self.assertIs(verified[href], verified[href.replace("jpeg","png")])
            self.assertEqual(ns['_compact_expected_dom'](self.full, self.composition, verified), self.expected)
            self.assertCountEqual(decoded, self.encoded * count)
            self.assertCountEqual([hashlib.sha256(x).hexdigest() for x in hashed], self.pins * count)

    def test_r101_fail_closed_on_resource_change(self):
        for old, new in [('image/jpeg','image/png'), ('font/ttf','image/jpeg'),
                         *[(s, 'z' + s[1:]) for s in self.encoded]]:
            with self.subTest(resource=old):
                changed = self.ns['_svg_structure'](self.svg.replace(old, new).encode())
                with self.assertRaisesRegex(ValueError, 'DOM_MISMATCH'):
                    self.ns['_compact_expected_dom'](changed, self.composition, self.verified)
        with self.assertRaisesRegex(ValueError, 'DOM_MISMATCH'):
            self.ns['_index_resources'](self.svg.replace('bG9nbw==','bG9nbx=='))

    def test_r101_no_resource_substitution_by_position(self):
        for a,b,reason in ((0,1,'FONT_NOT_VERIFIED'), (2,3,'COMPOSITION_MISMATCH')):
            left,right = self.encoded[a],self.encoded[b]
            value = self.svg.replace(left, '#swap#').replace(right,left).replace('#swap#',right)
            dom = self.ns['_svg_structure'](value.encode())
            with self.assertRaisesRegex(ValueError, reason):
                self.ns['_compact_expected_dom'](dom, self.composition, self.ns['_index_resources'](value))

    def test_r08_fragment_damage_rejected_before_parser(self):
        a, b = self.svg[:50], self.svg[50:]
        for parts in ([a], [b, a], [a, b, b], [a, b[:-1]+'!']):
            with self.subTest(parts=len(parts)):
                self.check_install(self.svg, damaged=parts)

    def test_font_references_in_css_and_original_tree_retained(self):
        self.assertEqual(self.full, self.ns['_svg_structure'](self.svg.encode()))
        css = self.expected[4][-1][4][0][1]
        self.assertEqual(css[1], ['sha256', 3, self.pins[0]])
        self.assertEqual(css[3], ['sha256', 256, self.pins[1]])
        self.check_install(self.svg)

    def test_image_and_template_logo_at_original_attribute_positions(self):
        for index in (0, 1):
            attrs = self.expected[4][index][3]
            ref = next(a[2] for a in attrs if a[1] == 'href')
            self.assertEqual(ref[1], ['sha256', 5-index, self.pins[index+2]])
        self.check_install(self.svg)

    def test_python_rejects_unbound_font(self):
        self.composition.font_bindings[1][1].font_sha256 = '0'*64
        with self.assertRaisesRegex(ValueError, 'FONT_NOT_VERIFIED'):
            self.ns['_compact_expected_dom'](self.full, self.composition, self.verified)

    def test_python_rejects_unbound_photo(self):
        self.composition.image_sha256 = '0'*64
        with self.assertRaisesRegex(ValueError, 'COMPOSITION_MISMATCH'):
            self.ns['_compact_expected_dom'](self.full, self.composition, self.verified)

    def wrong_pin(self, index):
        previous = json.dumps(self.expected)
        changed = previous.replace(self.pins[index], '0'*64)
        self.assertNotEqual(previous, changed)
        self.check_install(self.svg, json.loads(changed), reject=True)

    def test_browser_js_wrong_font_sha(self):
        self.wrong_pin(0)

    def test_browser_js_wrong_image_sha(self):
        self.wrong_pin(2)

    def test_resource_missing(self):
        self.check_install(self.svg.replace(self.encoded[1], ''), reject=True)

    def test_same_length_resource_replacement(self):
        for encoded in self.encoded:
            with self.subTest(length=len(encoded)):
                other = ('A' if encoded[0] != 'A' else 'B') + encoded[1:]
                self.check_install(self.svg.replace(encoded, other), reject=True)

    def test_resource_order(self):
        a, b = self.encoded[:2]
        self.check_install(self.svg.replace(a, '#swap#').replace(b, a).replace('#swap#', b), reject=True)

    def test_noncanonical_padding_bits(self):
        # Same decoded bytes under a permissive decoder.
        self.check_install(self.svg.replace('bG9nbw==', 'bG9nbx=='), reject=True)

    def test_same_bytes_different_mime(self):
        self.check_install(self.svg.replace('image/jpeg', 'image/png'), reject=True)

    def test_attribute_changed(self):
        self.check_install(self.svg.replace('id="title"', 'id="other"'), reject=True)

    def test_namespace_changed(self):
        self.check_install(self.svg.replace('/1999/xlink', '/1999/other'), reject=True)

    def test_text_changed(self):
        self.check_install(self.svg.replace('技术', '改动'), reject=True)

    def test_css_outside_resource_changed(self):
        self.check_install(self.svg.replace('a:url', 'c:url'), reject=True)

    def test_nodes_reordered(self):
        piece = '<!--keep-->'
        changed = self.svg.replace(piece, '').replace('<text', piece+'<text')
        self.check_install(changed, reject=True)

    def test_sha_padding_boundaries(self):
        for start in (54, 62, 118):
            with self.subTest(start=start):
                self.prepare([bytes(range(n)) for n in range(start, start+4)])
                self.check_install(self.svg)

    def test_large_inert_payload(self):
        import time
        # R04.2 byte lengths only. No real font/image, PNG or business content.
        self.prepare([bytes([i])*size for i, size in enumerate((8261128, 8158996, 2029178, 70), 1)])
        t0 = time.perf_counter()
        full = self.ns['_svg_structure'](self.svg.encode())
        t1 = time.perf_counter()
        compact = self.ns['_compact_expected_dom'](full, self.composition, self.verified)
        t2 = time.perf_counter()
        metrics = {'scope':'OFFLINE_SYNTHETIC_SAME_RESOURCE_LENGTHS', 'svg_bytes':len(self.svg.encode()),
                   'full_dom_prepare_ms':(t1-t0)*1000, 'extra_compaction_ms':(t2-t1)*1000,
                   'playwright_ms':None, 'wire_bytes':None}
        for name, tree in [('before', full), ('after', compact)]:
            serialized = json.dumps(tree, ensure_ascii=False, separators=(',', ':')).encode()
            start = time.perf_counter()
            summary = self.ns['_diagnostic_json_summary']([self.svg, tree])
            summary_ms = (time.perf_counter()-start)*1000
            duplicate = sum(len(s)*serialized.count(s.encode()) for s in self.encoded)
            self.assertEqual(duplicate, sum(map(len, self.encoded)) if name=='before' else 0)
            metrics[name] = dict(summary, dom_bytes=len(serialized), base64_duplicate_bytes=duplicate,
                                 summary_ms=summary_ms)
        self.assertLess(metrics['after']['semantic_json_utf8_bytes'],
                        metrics['before']['semantic_json_utf8_bytes']*0.51)
        metrics['fixture_markers'] = self.check_install(self.svg, compact)
        self.assertIn('resource_sha.end', metrics['fixture_markers'])
        print('R06_METRICS='+json.dumps(metrics))

    def test_renderer_delta_only_install_boundary(self):
        old = _r04_1_renderer()
        new = _r06_renderer()
        def render(tree):
            return next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name=='_render')
        before, after = render(old), render(new)
        body = next(n.body for n in after.body if isinstance(n, ast.Try))
        i = next(i for i,n in enumerate(body) if ast.unparse(n).startswith('diagnostics.parameters('))
        self.assertEqual(ast.unparse(body[i]), 'diagnostics.parameters(svg, compact_expected_dom)')
        self.assertEqual(ast.unparse(body[i-2]), 'compact_expected_dom = _compact_expected_dom(expected_dom, composition)')
        self.assertEqual(ast.unparse(body[i-3]), 'preparation_started = time.monotonic()')
        self.assertTrue(ast.unparse(body[i-1]).startswith("diagnostics.event('python.prepare', part='compact_expected_dom'"))
        self.assertIn('page.evaluate(_INSTALL, [svg, compact_expected_dom])', ast.unparse(body[i+1]))
        for n in body[i:i+2]:
            for child in ast.walk(n):
                if isinstance(child, ast.Name) and child.id=='compact_expected_dom':
                    child.id = 'expected_dom'
        del body[i-3:i]
        self.assertEqual(ast.dump(before), ast.dump(after))
        def unchanged(tree):
            return [ast.dump(n) for n in tree.body
                    if not (isinstance(n, ast.FunctionDef) and n.name=='_compact_expected_dom')
                    and not (isinstance(n, ast.Assign) and n.targets[0].id in ('_INSTALL','_INSTALL_STEPS'))]
        self.assertEqual(unchanged(old), unchanged(new))


class StabilityPairTests(unittest.TestCase):
    """R10.5–R10.9 historical wire-format controls, separate from the R11 candidate."""

    @classmethod
    def setUpClass(cls):
        import asyncio, base64, math, playwright, re, time
        from dataclasses import dataclass, fields, is_dataclass
        from playwright.async_api import TimeoutError as PlaywrightTimeoutError
        from types import SimpleNamespace
        from xml.dom import Node, minidom
        cls.node = Path(playwright.__file__).parent / 'driver' / ('node.exe' if os.name == 'nt' else 'node')
        cls.before = ast.parse(_r101_source())
        cls.tree = ast.parse(_r109_source())

        @dataclass(frozen=True)
        class Usage:
            family_name: str
            postscript_name: str
            is_custom_font: bool
            glyph_count: int

        def named(tree, name):
            return next(n for n in tree.body if getattr(n, 'name', '') == name)
        def literal(tree, name):
            return next(ast.literal_eval(n.value) for n in tree.body
                        if isinstance(n, ast.Assign) and n.targets[0].id == name)
        def script(tree):
            take = named(tree, '_take_samples')
            expr = next(n.args[0] for n in ast.walk(take) if isinstance(n, ast.Call)
                        and isinstance(n.func, ast.Attribute) and n.func.attr == 'evaluate')
            return eval(compile(ast.Expression(expr), '<RAF expression>', 'eval'),
                        {'_SAMPLE': literal(tree, '_SAMPLE')})
        cls.js, cls.old_js = script(cls.tree), script(cls.before)
        install = literal(cls.tree, '_INSTALL')
        cls.signature = install[install.index('window.__svgSignature='):install.index(" mark('import.begin')")]
        cls.ns = dict(asyncio=asyncio, base64=base64, re=re, hashlib=hashlib, json=json,
                      time=time, math=math, PlaywrightTimeoutError=PlaywrightTimeoutError,
                      fields=fields, is_dataclass=is_dataclass,
                      minidom=minidom, Node=Node, PlatformFontUsage=Usage,
                      BrowserFrameEvidence=lambda *r:r, BrowserTextEvidence=lambda *r:r,
                      _SAMPLE=literal(cls.tree,'_SAMPLE'))
        names = ('_sha','_require','_digest','_immutable','_geometry','_box','_overlap','_frame','_take_samples',
                 '_svg_structure','_index_resources','_compact_expected_dom','_DocumentTrace',
                 '_diagnostic_json_summary','_diagnostic_error_code')
        render = named(cls.tree, '_render')
        body = next(n.body for n in render.body if isinstance(n, ast.Try))
        start = next(i for i,n in enumerate(body) if ast.unparse(n) == "stage = 'stability'")
        stop = next(i for i,n in enumerate(body) if ast.unparse(n) == "stage = 'screenshot'")
        boundary = ast.parse("""async def boundary(page, cdp, composition, expected_dom, resources, diagnostics, profile):
    protected = ()
    budget_stage = 'resources'
    deadline = time.monotonic() + 60
    stage_deadline = time.monotonic() + 15
""").body[0]
        boundary.body += [named(render, 'budget'), *body[start:stop], ast.parse('return frames').body[0]]
        exec(compile(ast.Module(body=[named(cls.tree,n) for n in names]+[boundary],type_ignores=[]),
                     '<PAIR ONLY>', 'exec'), cls.ns)
        cls.profile = SimpleNamespace(stability_timeout_ms=5000)
        cls.r1061 = subprocess.check_output(['git','show',
            'f90fc584b7451e58e04f37b76a8016f7fd326c4e:' + c03.RENDERER.relative_to(REPO).as_posix()],
            cwd=REPO).decode('utf-8')
        base = ast.parse(cls.r1061)
        original = named(base, '_verify_dom')
        cls.verify_js = ast.literal_eval(original.body[0].value.value.args[0])
        cls.post_ns = dict(cls.ns, _INSTALL=install)
        read_script = next(n for n in cls.tree.body if isinstance(n,ast.Assign)
                           and n.targets[0].id == '_POST_READ')
        post_fn = named(cls.tree, '_read_post_dom')
        exec(compile(ast.Module(body=[read_script,post_fn,original],type_ignores=[]),
                     '<POST READ ONLY>', 'exec'), cls.post_ns)
        for tree, label in ((base, 'pre_change'), (cls.tree, 'post_change')):
            render = named(tree, '_render')
            body = next(n.body for n in render.body if isinstance(n, ast.Try))
            start = next(i for i,n in enumerate(body) if ast.unparse(n) == "stage = 'postcheck'")
            stop = next(i for i,n in enumerate(body) if ast.unparse(n).startswith('_check_screenshot('))
            fn = ast.parse("""async def replay(page, cdp, composition, expected_dom, compact_expected_dom,
                                     diagnostics, profile, frames):
    protected = ()
    deadline = time.monotonic() + 60
    budget_stage = "screenshot"
    stage_deadline = time.monotonic() + 10
""").body[0]
            fn.name = label
            fn.body += [named(render, 'budget'), *body[start:stop], ast.parse('return post').body[0]]
            exec(compile(ast.Module(body=[fn],type_ignores=[]), '<POSTCHECK ONLY>', 'exec'), cls.post_ns)

    def setUp(self):
        self.inputs((6, 9, 12, 7))

    def inputs(self, sizes, *, alias_mime=None):
        import base64
        from dataclasses import dataclass
        from types import SimpleNamespace as Row

        @dataclass(frozen=True)
        class Identity:
            object_id: str

        # Synthetic bytes only, no font/image files or encoders.
        blobs = [bytes([i]) * size for i,size in enumerate(sizes, 1)]
        if alias_mime:
            blobs[3] = blobs[2]
        a,b,p,logo = [base64.b64encode(blob).decode() for blob in blobs]
        self.sha = [hashlib.sha256(blob).hexdigest() for blob in blobs]
        self.photo = 'data:image/jpeg;base64,' + p
        logo_uri = 'data:' + (alias_mime or 'image/png') + ';base64,' + logo
        logo_id = ' id="logo"' if alias_mime=='image/jpeg' else ''
        svg = ('<svg xmlns="http://www.w3.org/2000/svg">'
               f'<style>url(data:font/ttf;base64,{a}) url(data:font/ttf;base64,{b})</style>'
               f'<image id="photo" href="{self.photo}"/><image href="{logo_uri}"{logo_id}/>'
               '<text id="title">A</text><text id="note">B</text><text id="label">C</text></svg>')
        ids = tuple(map(Identity, ('title','note','label')))
        self.comp = Row(text_identities=ids, photo_identity=Identity('photo'), image_sha256=self.sha[2],
            font_bindings=[(i, Row(font_sha256=self.sha[j%2], weight=400, family='F', font_object_id='PS'))
                           for j,i in enumerate(ids)],
            text_sha256_by_identity=[(i,hashlib.sha256(t.encode()).hexdigest()) for i,t in zip(ids,'ABC')],
            measurements=[Row(template_identity=i,allowed_box=(0,0,800,800)) for i in ids])
        self.svg = svg
        self.expected = self.ns['_svg_structure'](svg.encode())
        verified = self.ns['_index_resources'](svg)
        self.compact_expected = self.ns['_compact_expected_dom'](self.expected, self.comp, verified)
        self.approved = {digest for _,digest in verified.values()}
        self.events, self.calls = [], []

    def _node_prelude(self):
        return r"""
const [tree,ids,pins,change]=JSON.parse(require('fs').readFileSync(0,'utf8'));
const window={__renderEvents:[],__decodedImages:{get(){return {naturalWidth:800,naturalHeight:800}}}};
""" + self.signature + r"""
const innerWidth=800,innerHeight=800,devicePixelRatio=1;
const matrix={a:1,b:0,c:0,d:1,e:0,f:0,inverse(){return this},multiply(){return this}};
class DOMPoint{constructor(x,y){this.x=x;this.y=y}matrixTransform(){return this}}
function node(n){
  if(n[0]==='text')return {nodeType:3,data:n[1]};
  return {nodeType:1,namespaceURI:n[1],localName:n[2],attributes:n[3].map(([namespaceURI,localName,value])=>
    ({namespaceURI,localName,value})),childNodes:n[4].map(node),getScreenCTM:()=>matrix,
    getBBox(){return {x:this.x,y:10,width:10,height:12}},
    getBoundingClientRect(){return {left:this.x,right:this.x+10,top:10,bottom:22}},
    getComputedTextLength:()=>8,get textContent(){return this.childNodes[0].data}};
}
const root=node(tree), [style,photo,logo,...texts]=root.childNodes;
photo.id=photo.attributes.find(a=>a.localName==='id').value;
photo.x=0;photo.href={baseVal:photo.attributes.find(a=>a.localName==='href').value};
texts.forEach((n,i)=>{n.x=20*i;n.pin=pins[i%2]});
const fonts=[];fonts.status='loaded';
const document={fonts,querySelector:s=>s==='svg'?root:photo,getElementById:id=>texts[ids.indexOf(id)]};
const getComputedStyle=n=>({fontFamily:'MGFont_'+n.pin,fontWeight:'400',fontSynthesis:'none',
  display:'block',visibility:'visible',opacity:'1'});
let raf=0;
function requestAnimationFrame(cb){
  raf++;
  if(raf===2){
    if(change==='pending')return;
    if(change==='node')root.childNodes.push(node(['text','new']));
    if(change==='order')root.childNodes.reverse();
    if(change==='text')texts[0].childNodes[0].data='Z';
    if(change==='font')style.childNodes[0].data=style.childNodes[0].data.replace('base64,A','base64,B');
    if(change==='image')photo.attributes.find(a=>a.localName==='href').value=photo.href.baseVal=
        photo.href.baseVal.replace('base64,A','base64,B');
    if(change==='logo')logo.attributes[0].value=photo.href.baseVal;
    if(change==='uri')photo.href.baseVal=logo.attributes[0].value;
    if(change==='position')photo.x++;
    if(change==='geometry')texts[2].x++;
  }
  queueMicrotask(cb);
}
"""

    def capture(self, change='', *, baseline=False, blocked=False):
        # A controlled RAF queue mutates the live nodes between callbacks.
        script = self._node_prelude() + """const take=""" + (self.old_js if baseline else self.js) + r""";
const start=performance.now();
take(ids).then(result=>{
  const js=performance.now()-start, data=JSON.stringify(result);
  process.stdout.write(JSON.stringify([raf,js,performance.now()-start-js,Buffer.byteLength(data)])+'\n'+data);
}).catch(e=>{console.error(e);process.exitCode=1});
"""
        inp = json.dumps([self.expected,[i.object_id for i in self.comp.text_identities],
                          self.sha,change]).encode()
        out = subprocess.run([self.node,'-e',script],input=inp,capture_output=True,timeout=25)
        self.assertEqual(out.returncode, 0, out.stderr[:300])
        if blocked:
            self.assertEqual(out.stdout,b'')
            return
        head,packet = out.stdout.split(b'\n',1)
        raf,js_ms,encode_ms,n = json.loads(head)
        self.assertEqual((raf,n),(2,len(packet)))
        self.metrics = dict(raf=raf,node_pair_ms=js_ms,node_json_encode_ms=encode_ms,json_bytes=n)
        return json.loads(packet)

    def verify(self, packet, *, bad_font=False, stall=None):
        import asyncio
        from types import SimpleNamespace as Row
        async def evaluate(expr, ids):
            self.assertEqual(expr,self.js)
            self.assertEqual(ids,['title','note','label'])
            if stall=='raf':
                await asyncio.Event().wait()
            return packet
        async def send(method, args=None):
            self.calls.append(method)
            if stall=='cdp':
                await asyncio.Event().wait()
            if method=='DOM.getDocument':
                return {'root':{'nodeId':100}}
            if method=='DOM.querySelector':
                self.assertEqual(args['nodeId'],100)
                return {'nodeId':101}
            self.assertEqual(method,'CSS.getPlatformFontsForNode')
            return {'fonts':[dict(familyName='F',postScriptName='PS',
                                  isCustomFont=not (bad_font and len(self.calls)>7),glyphCount=1)]}
        trace = self.ns['_DocumentTrace'](sink=self.events.append)
        profile = Row(stability_timeout_ms=25) if stall else self.profile
        return asyncio.run(self.ns['boundary'](Row(evaluate=evaluate), Row(send=send), self.comp,
                                                self.expected,self.approved,trace,profile))

    def _photo_pair(self, *, alias_mime='image/png'):
        # R10.6 control: 12 x 0x03, JPEG photo at 2 and PNG logo at 3.
        self.inputs((6,9,12,7), alias_mime=alias_mime)
        rows,pool = self.capture()
        self.assertEqual(pool[2],self.photo)
        self.assertEqual([r['uri']['parts'] for r in rows],[['',2,'']]*2)
        self.assertEqual([r['photoId'] for r in rows],['photo','photo'])
        if alias_mime == 'image/png':
            self.assertEqual((len(pool),len(self.approved)),(4,3))
            self.assertEqual(pool[3],self.photo.replace('image/jpeg','image/png'))
            self.assertEqual(self.sha[2],self.sha[3])
        return rows,pool

    def _reject_photo(self, packet):
        with self.assertRaisesRegex(ValueError,'^DOM_MISMATCH$'):
            self.verify(packet)
        self.assertEqual(self.calls,[])  # Before either frame's CDP verification.

    def test_r1061_correct_photo_and_same_sha_logo(self):
        packet = self._photo_pair()
        first,second = self.verify(packet)
        self.assertEqual(first,second)
        self.assertEqual(first[2],self.sha[2])
        self.assertEqual(len(self.calls),14)

    def test_r1061_first_ref_only(self):
        rows,pool = self._photo_pair()
        rows[0]['uri']['parts'][1] = 3
        self._reject_photo((rows,pool))

    def test_r1061_second_ref_only(self):
        rows,pool = self._photo_pair()
        rows[1]['uri']['parts'][1] = 3
        self._reject_photo((rows,pool))

    def test_r1061_both_different_sha(self):
        rows,pool = self.capture()
        self.assertNotEqual(self.sha[2],self.sha[3])
        for row in rows:
            row['uri']['parts'][1] = 3
        self._reject_photo((rows,pool))

    def test_r1061_review_both_same_sha_wrong_mime(self):
        rows,pool = self._photo_pair()
        for row in rows:
            self.assertEqual(row['dom'][4][1][3][0][2]['parts'],['',2,''])
            self.assertEqual(row['dom'][4][2][3][0][2]['parts'],['',3,''])
            row['uri']['parts'][1] = 3
        self._reject_photo((rows,pool))

    def test_r1061_both_same_uri_wrong_role(self):
        rows,pool = self._photo_pair(alias_mime='image/jpeg')
        self.assertEqual(len(pool),3)
        for row in rows:
            self.assertEqual(row['dom'][4][2][3][0][2]['parts'],['',2,''])
            row['photoId'] = 'logo'
        self._reject_photo((rows,pool))

    def test_r1061_synced_wrong_dom_and_ref(self):
        for wrong_ref in (False,True):
            with self.subTest(wrong_ref=wrong_ref):
                rows,pool = self._photo_pair()
                for row in rows:
                    row['dom'][4][1][3][0][2]['parts'][1] = 3
                    if wrong_ref:
                        row['uri']['parts'][1] = 3
                self._reject_photo((rows,pool))

    def test_r1061_shared_uri_correct_identity(self):
        packet = self._photo_pair(alias_mime='image/jpeg')
        self.assertEqual(len(packet[1]),3)
        first,second = self.verify(packet)
        self.assertEqual(first,second)
        self.assertEqual(first[0],self.ns['_digest'](self.expected))

    def test_r1061_missing_or_ambiguous_photo(self):
        for change in ('missing_id','other_id','duplicate_node','duplicate_href','missing_href'):
            with self.subTest(change=change):
                rows,pool = self._photo_pair()
                node = rows[1]['dom'][4][1]
                if change=='missing_id':
                    del rows[1]['photoId']
                elif change=='other_id':
                    node[3][1][2]='other'
                elif change=='duplicate_node':
                    rows[1]['dom'][4].append(copy.deepcopy(node))
                elif change=='duplicate_href':
                    node[3].append(['http://www.w3.org/1999/xlink','href',{'parts':['',2,'']}])
                else:
                    del node[3][0]
                self._reject_photo((rows,pool))

    def test_r105_two_raf_full_independent_evidence(self):
        packet = self.capture()
        self.assertEqual(len(packet[1]),4)
        self.assertNotIn('base64,',json.dumps(packet[0]))
        first,second = self.verify(packet)
        self.assertEqual(first,second)
        self.assertIsNot(first,second)
        self.assertEqual(first[0],self.ns['_digest'](self.expected))
        self.assertEqual(first[2],self.sha[2])
        self.assertEqual(self.calls,(['DOM.getDocument']+['DOM.querySelector','CSS.getPlatformFontsForNode']*3)*2)
        self.assertNotIn('base64,',json.dumps(self.events))
        self.assertEqual(self.events[0]['limit_ms'],5000)

    def test_r105_second_node_or_order(self):
        for change in ('node','order','logo'):
            with self.subTest(change=change),self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):
                self.verify(self.capture(change))

    def test_r105_text(self):
        with self.assertRaisesRegex(ValueError,'TEXT_SHA_MISMATCH'):
            self.verify(self.capture('text'))

    def test_r105_second_font(self):
        with self.assertRaisesRegex(ValueError,'COMPOSITION_MISMATCH'):
            self.verify(self.capture('font'))

    def test_r105_second_photo(self):
        with self.assertRaisesRegex(ValueError,'COMPOSITION_MISMATCH'):
            self.verify(self.capture('image'))

    def test_r105_photo_reference_only(self):
        with self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):
            self.verify(self.capture('uri'))

    def test_r105_photo_position(self):
        with self.assertRaisesRegex(ValueError,'LAYOUT_UNSTABLE'):
            self.verify(self.capture('position'))

    def test_r105_text_geometry(self):
        with self.assertRaisesRegex(ValueError,'LAYOUT_UNSTABLE'):
            self.verify(self.capture('geometry'))
        self.assertFalse(next(row for row in self.events if row['event']=='stability.compare')['equal'])

    def test_r105_wrong_independent_source_sha(self):
        packet = self.capture()
        self.approved.remove(self.sha[0])
        with self.assertRaisesRegex(ValueError,'COMPOSITION_MISMATCH'):
            self.verify(packet)

    def test_r105_missing_or_invalid_reference(self):
        original = self.capture()
        for ref in (None, -1, True, 4, '2'):
            packet = copy.deepcopy(original)
            packet[0][1]['uri']['parts'][1] = ref
            with self.subTest(ref=ref),self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):
                self.verify(packet)
        original[1].pop()
        with self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):
            self.verify(original)

    def test_r105_missing_reference_and_raw_bypass(self):
        original = self.capture()
        for case in ('missing', 'bad_parts', 'raw', 'unused', 'duplicate'):
            rows,pool = copy.deepcopy(original)
            if case == 'missing':
                del rows[1]['uri']
            elif case == 'bad_parts':
                rows[1]['uri'] = {'parts':None}
            elif case == 'raw':
                rows[1]['dom'] = self.expected
            elif case == 'unused':
                pool.append(pool[2].replace('image/jpeg','image/png'))
            else:
                pool.append(pool[0])
            with self.subTest(case=case),self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):
                self.verify([rows,pool])

    def test_r105_same_bytes_wrong_image_mime(self):
        packet = self.capture()
        packet[1][2] = packet[1][2].replace('image/jpeg','image/png')
        with self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):
            self.verify(packet)

    def test_r105_first_or_second_approved_ref_swap(self):
        for i in (0,1):
            packet = self.capture()
            parts = packet[0][i]['dom'][4][0][4][0][1]['parts']
            parts[1],parts[3] = parts[3],parts[1]
            with self.subTest(frame=i),self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):
                self.verify(packet)

    def test_r105_two_equal_but_wrong_frames(self):
        packet = self.capture()
        packet[1][0],packet[1][1] = packet[1][1],packet[1][0]
        with self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):
            self.verify(packet)

    def test_r105_unfinished_second_raf_no_sample(self):
        self.capture('pending',blocked=True)
        with self.assertRaises(TimeoutError):
            self.verify(None,stall='raf')
        self.assertFalse(self.calls)
        self.assertEqual(self.events[-1]['status'],'FAILED')

    def test_r105_pair_deadline_in_first_cdp_no_retry(self):
        with self.assertRaises(TimeoutError):
            self.verify(self.capture(),stall='cdp')
        self.assertEqual(self.calls,['DOM.getDocument'])
        self.assertEqual(self.events[-1]['status'],'FAILED')

    def test_r105_platform_font_checked_again(self):
        with self.assertRaisesRegex(ValueError,'FONT_NOT_VERIFIED'):
            self.verify(self.capture(),bad_font=True)
        self.assertEqual(self.calls.count('CSS.getPlatformFontsForNode'),4)

    def test_r105_only_stability_boundary_changed(self):
        def frozen(tree, *, baseline=False):
            tree = copy.deepcopy(tree)
            tree.body = [f for f in tree.body if getattr(f,'name','') != '_take_samples']
            sample = next(n for n in tree.body if isinstance(n,ast.Assign) and n.targets[0].id=='_SAMPLE')
            if baseline:
                # Require precisely the sampled photo's id in addition to the original fields.
                sample.value.value = sample.value.value.replace(
                    'photoBox:box(photo),size:', 'photoBox:box(photo),photoId:photo.id,size:', 1)
            sample.value.value = sample.value.value.replace('(ids, signature = window.__svgSignature)', 'ids').replace(
                'dom:signature(root)', 'dom:window.__svgSignature(root)')
            render = next(f for f in tree.body if getattr(f,'name','') == '_render')
            body = next(n.body for n in render.body if isinstance(n,ast.Try))
            first = next(i for i,n in enumerate(body) if ast.unparse(n)=="stage = 'stability'")
            last = next(i for i,n in enumerate(body) if ast.unparse(n)=="stage = 'screenshot'")
            del body[first+1:last]
            return ast.dump(tree)
        # Isolate the R10.5/6.1 change. R10.9 checks all subsequent non-postcheck bytes separately.
        self.assertEqual(frozen(self.before, baseline=True),frozen(ast.parse(self.r1061)))
        self.assertEqual(self.js.count('requestAnimationFrame('),2)
        self.assertNotIn('setTimeout',self.js)

    def test_r105_offline_size_and_timing(self):
        import time
        def size(value):
            return len(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode())
        self.inputs((8261128,8158996,2029178,70))
        before = self.capture(baseline=True)
        base = dict(self.metrics,frame_json_bytes=list(map(size,before)))
        packet = self.capture()
        frames,pool = packet
        self.assertEqual(len(pool),4)
        self.assertNotIn('base64,',json.dumps(frames))
        started = time.perf_counter()
        self.verify(packet)
        host_ms = (time.perf_counter()-started)*1000
        for actual,original in zip(frames,before):
            self.assertEqual(actual,original)
        samples = next(e for e in self.events if e['event']=='stability.samples')
        compare = next(e for e in self.events if e['event']=='stability.compare')
        self.assertEqual(samples['pool_json_bytes'],size(pool))
        self.assertEqual(samples['shared_base64_bytes'],24599172)
        self.assertEqual(samples['duplicate_base64_bytes'],30010316)
        self.assertLess(self.metrics['json_bytes'],base['json_bytes']/2)
        self.assertTrue(compare['equal'])
        print('R105_OFFLINE='+json.dumps(dict(scope='NODE_FIXTURE_AND_PYTHON_BOUNDARY_ONLY',
              baseline=base,candidate=self.metrics,host_replay_ms=host_ms,
              frames_json_bytes=samples['frame_json_bytes'],pool_json_bytes=samples['pool_json_bytes'],
              shared_base64_bytes=samples['shared_base64_bytes'],removed_base64_bytes=samples['duplicate_base64_bytes'],
              dom_signature_ms=samples['dom_signature_ms'],evidence_compare_ms=compare['comparison_ms'],
              offline_frame_check_ms=compare['frame_check_ms'],offline_pair_ms=self.events[-1]['duration_ms'],
              playwright_transport_ms=None,real_stability_ms=None)))

    def post_packet(self, change='', *, phase='final'):
        # Exercise both actual postcheck scripts against the same offline DOM.
        # Keep a pre-change reference to compare return sizes and frame evidence.
        script = self._node_prelude() + r"""
const sample=""" + self.ns['_SAMPLE'] + r""", verify=""" + self.verify_js + r""";
const read=""" + self.post_ns['_POST_READ'] + r""";
const size=x=>Buffer.byteLength(JSON.stringify(x));
const clock=()=>performance.now();
const start=clock(), before=[sample(ids),verify(ids)], oldEnd=clock();
const [when,mutation]=change.split(':');
function mutate(){
  const href=photo.attributes.find(a=>a.localName==='href');
  switch(mutation){
    case 'node':root.childNodes.push(node(['text','new']));break;
    case 'order':root.childNodes.reverse();break;
    case 'text':texts[0].childNodes[0].data='Z';break;
    case 'attr':photo.attributes.push({namespaceURI:'',localName:'x',value:'1'});break;
    case 'ns':photo.namespaceURI='urn:modified';break;
    case 'xlink':href.namespaceURI='http://www.w3.org/1999/xlink';break;
    case 'font':style.childNodes[0].data=style.childNodes[0].data.replace('base64,A','base64,B');break;
    case 'photo':photo.href.baseVal=href.value=href.value.replace('base64,A','base64,B');break;
    case 'alias':photo.href.baseVal=logo.attributes[0].value;break;
    case 'role':photo.id='logo';break;
    case 'moved':photo.x++;break;
  }
}
if(when==='frame')mutate();
const postStart=clock(), first=read([ids,true]);
if(when==='final')mutate();
const last=read([ids,false]), postEnd=clock();
const sizes=()=>[before.map(size),[first,last].map(size)];
const [oldBytes,newBytes]=sizes();
process.stdout.write(JSON.stringify({before,now:[first,last],oldBytes,
                                     jsReadsMs:[oldEnd-start,postEnd-postStart],
                                     newBytes}));
"""
        args = [self.expected,[i.object_id for i in self.comp.text_identities],self.sha,phase+':'+change]
        result = subprocess.run([self.node,'-e',script],input=json.dumps(args).encode(),
                                capture_output=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr[:300])
        return json.loads(result.stdout)

    def post_replay(self, packet, *, count=0, error=None, expire=False, baseline=False):
        import asyncio, time
        from types import SimpleNamespace as Row
        ns = self.post_ns
        ids = [i.object_id for i in self.comp.text_identities]
        self.events, self.calls, self.reads = [], [], []
        self.counter_ms = None
        async def evaluate(expr, args=None):
            if 'new Promise(r=>requestAnimationFrame(r))' in expr:
                self.reads.append('raf')
                return
            if expr == 'window.__mutations':
                t = time.perf_counter()
                self.reads.append('mutations')
                if error is not None:
                    raise error
                self.counter_ms = (time.perf_counter()-t)*1000
                return count
            if baseline:
                self.assertEqual(args,ids)
                self.assertIn(expr,(self.ns['_SAMPLE'],self.verify_js))
                return packet['before'][int(expr==self.verify_js)]
            self.assertEqual(expr,ns['_POST_READ'])
            self.assertEqual(args[0],ids)
            self.reads.append('frame' if args[1] else 'final')
            return copy.deepcopy(packet['now'][0 if args[1] else 1])

        async def send(method, args=None):
            self.calls.append(method)
            if method=='DOM.getDocument':
                return {'root':{'nodeId':100}}
            if method=='DOM.querySelector':
                return {'nodeId':101}
            self.assertEqual(method,'CSS.getPlatformFontsForNode')
            return {'fonts':[dict(familyName='F',postScriptName='PS',isCustomFont=True,glyphCount=1)]}

        def sink(event):
            self.events.append(event)
            if expire and event['event']=='await.end' and event['label']=='postcheck.verify_dom':
                # Consume only the fixture's remaining budget after the second read.
                time.sleep(.05)
        async def run():
            page,cdp = Row(evaluate=evaluate),Row(send=send)
            previous = await ns['_frame'](page,cdp,self.comp,(),packet['before'][0],self.expected)
            self.calls.clear()
            profile = Row(postcheck_timeout_ms=35 if expire else 5000)
            fn = ns['pre_change' if baseline else 'post_change']
            start = time.monotonic()
            actual = await fn(page,cdp,self.comp,self.expected,self.compact_expected,
                              ns['_DocumentTrace'](sink=sink),profile,(previous,previous))
            self.replay_ms = (time.monotonic()-start)*1000
            self.assertEqual(actual,previous)
            return actual
        return asyncio.run(run())

    def test_r109_fresh_independent_reads_and_fonts(self):
        packet = self.post_packet()
        self.post_replay(packet)
        self.assertEqual(self.reads,['raf','frame','final','mutations'])
        self.assertEqual(self.calls,['DOM.getDocument']+
                         ['DOM.querySelector','CSS.getPlatformFontsForNode']*3)
        self.assertEqual([e['kind'] for e in self.events if e['event']=='postcheck.sample'],
                         ['frame','verify_dom'])
        self.assertEqual(self.events[-1]['mutations'],0)
        self.assertGreater(self.events[-1]['remaining_ms'],0)
        self.assertNotIn('base64,',json.dumps(self.events))
        for row in packet['now']:
            self.assertEqual(row['uri'],['data:image/jpeg;base64,',['sha256',12,self.sha[2]],''])
            self.assertNotRegex(json.dumps(row),r'base64,[A-Za-z0-9+/]')

    def changed_after_shot(self, change):
        for phase in ('frame','final'):
            with self.subTest(phase=phase,change=change):
                packet = self.post_packet(change,phase=phase)
                with self.assertRaisesRegex(ValueError,'^DOM_MISMATCH$'):
                    self.post_replay(packet)
                self.assertEqual(self.reads,['raf','frame']+(['final'] if phase=='final' else []))

    def test_r109_node_and_order(self):
        self.changed_after_shot('node')
        self.changed_after_shot('order')

    def test_r109_text(self):
        self.changed_after_shot('text')
        packet = self.post_packet()
        packet['now'][1]['texts'][0][1] = 'Z'
        with self.assertRaisesRegex(ValueError,'TEXT_SHA_MISMATCH'):
            self.post_replay(packet)

    def test_r109_attribute(self):
        self.changed_after_shot('attr')

    def test_r109_xml_namespaces(self):
        self.changed_after_shot('ns')
        self.changed_after_shot('xlink')

    def test_r109_photo_bytes(self):
        self.changed_after_shot('photo')

    def test_r109_font_bytes(self):
        self.changed_after_shot('font')

    def test_r109_wrong_href_same_sha_different_mime(self):
        self.inputs((6,9,12,7),alias_mime='image/png')
        self.assertEqual(self.sha[2],self.sha[3])
        self.changed_after_shot('alias')

    def test_r109_same_uri_wrong_node(self):
        self.inputs((6,9,12,7),alias_mime='image/jpeg')
        self.post_replay(self.post_packet())
        self.changed_after_shot('role')

    def test_r109_geometry_after_capture(self):
        with self.assertRaisesRegex(ValueError,'STATE_CHANGED_DURING_CAPTURE'):
            self.post_replay(self.post_packet('moved',phase='frame'))

    def test_r109_independent_sha_and_slot(self):
        packet = self.post_packet()
        for i in [0,1]:
            for change in ('digest','size','missing','uri','swap'):
                with self.subTest(phase=i,change=change):
                    copy_ = copy.deepcopy(packet)
                    row = copy_['now'][i]
                    nodes = row['dom'][4]
                    attr = nodes[1][3][0]
                    self.assertEqual(attr[1],'href')
                    self.assertEqual(attr[2][1],['sha256',12,self.sha[2]])
                    if change=='digest':attr[2][1][2]='0'*64
                    if change=='size':attr[2][1][1]+=1
                    if change=='missing':nodes[1][3].pop(0)
                    if change=='uri':row['uri'][1][2]=self.sha[3]
                    if change=='swap':attr[2]=row['uri']=nodes[2][3][0][2]
                    with self.assertRaisesRegex(ValueError,'^DOM_MISMATCH$'):
                        self.post_replay(copy_)

    def test_r109_reference_is_run_local(self):
        packet = self.post_packet()
        self.post_replay(packet)
        self.inputs((6,9,15,7))
        replaced = self.post_packet()
        replaced['now'] = packet['now']
        with self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):
            self.post_replay(replaced)
        self.post_replay(self.post_packet())

    def test_r109_transient_mutations_and_invalid_counter(self):
        packet = self.post_packet()
        for value in (1,7,None,False,'0',-1):
            with self.subTest(count=value),self.assertRaisesRegex(ValueError,'STATE_CHANGED_DURING_CAPTURE'):
                self.post_replay(packet,count=value)
            self.assertEqual(self.reads[-1],'mutations')

    def test_r109_mutation_read_errors_and_cancellation(self):
        import asyncio
        from playwright.async_api import TimeoutError as PlaywrightTimeoutError
        packet = self.post_packet()
        for error in (RuntimeError('read failed'),PlaywrightTimeoutError('protocol'),
                      asyncio.CancelledError('cancelled')):
            with self.subTest(error=type(error).__name__),self.assertRaises(type(error)) as caught:
                self.post_replay(packet,error=error)
            self.assertIs(caught.exception,error)
            self.assertEqual(self.reads.count('mutations'),1)

    def test_r109_mutation_zero_budget_blocks_without_rpc(self):
        with self.assertRaises(TimeoutError):
            self.post_replay(self.post_packet(),expire=True)
        self.assertEqual(self.reads,['raf','frame','final'])
        budget = [e for e in self.events if e['event']=='budget']
        self.assertEqual((budget[-1]['label'],budget[-1]['remaining_ms']),('postcheck.mutations',0))
        self.assertTrue(all(e['limit_ms']==35 for e in budget))

    def test_r109_unchanged_outside_postcheck(self):
        def protected(s):
            a = s.index('        stage = "postcheck"')
            b = s.index('        _check_screenshot(png, diagnostics',a)
            return s[:a]+s[b:]
        actual = _r109_source()
        start = actual.index('# Reuse INSTALL')
        end = actual.index('async def _take_samples(',start)
        self.assertEqual(protected(self.r1061),protected(actual[:start]+actual[end:]))
        self.assertEqual([n.name for n in ast.parse(actual[start:end]).body if hasattr(n,'name')],
                         ['_read_post_dom'])

    def test_r109_offline_payload_and_timing(self):
        self.inputs((8261128,8158996,2029178,70))
        packet = self.post_packet()
        old = self.post_replay(packet,baseline=True)
        old_ms,old_counter = self.replay_ms,self.counter_ms
        self.assertEqual(old,self.post_replay(packet))
        self.assertNotRegex(json.dumps(packet['now']),r'base64,[A-Za-z0-9+/]')
        self.assertEqual(sum(e['semantic_json_bytes'] for e in self.events if e['event']=='postcheck.sample'),
                         sum(packet['newBytes']))
        self.assertGreater(sum(packet['oldBytes'])-sum(packet['newBytes']),24590000)
        # Direct Python checks over the old return values, separate from the replay clock.
        import re, time
        def payload(row):
            return sum(map(len,re.findall(r'base64,([A-Za-z0-9+/=]+)',json.dumps(row))))
        raw = packet['before'][0]
        started = time.perf_counter()
        self.assertEqual(raw['dom'],self.expected)
        self.assertEqual(packet['before'][1]['structure'],self.expected)
        compared = time.perf_counter()
        self.assertEqual(raw['uri'],self.photo)
        self.assertEqual(self.ns['_sha'](self.ns['base64'].b64decode(
            raw['uri'].split(',',1)[1],validate=True)),self.comp.image_sha256)
        checked = time.perf_counter()
        self.assertEqual(list(map(payload,packet['before'])),[27304744,24599172])
        self.assertEqual(list(map(payload,packet['now'])),[0,0])
        result = dict(scope='OFFLINE_NODE_SYNTHETIC_AND_PYTHON_REPLAY',before=packet['oldBytes'],
                      after=packet['newBytes'],js_read_ms=packet['jsReadsMs'],
                      old_compare_ms=(compared-started)*1000,old_uri_check_ms=(checked-compared)*1000,
                      fixture_counter_ms=[old_counter,self.counter_ms],baseline_host_margin_ms=5000-old_ms,
                      baseline_host_ms=old_ms,host_ms=self.replay_ms,
                      host_margin_ms=self.events[-1]['remaining_ms'],events=self.events,
                      browser_postcheck_ms=None,browser_mutation_ms=None,browser_remaining_ms=None)
        print('R109_OFFLINE='+json.dumps(result))


class R11BoundaryTests(unittest.TestCase):
    """Execute the candidate JS in bundled Node on inert trees, then replay
    the compact rows in the actual stage statements. No launch or PNG output.
    """
    inputs = StabilityPairTests.inputs
    _node_prelude = StabilityPairTests._node_prelude

    @classmethod
    def setUpClass(cls):
        import asyncio, base64, math, re, time, playwright
        from dataclasses import dataclass, fields, is_dataclass, asdict
        from xml.dom import minidom, Node
        from types import SimpleNamespace as Row
        from playwright.async_api import TimeoutError as PlaywrightTimeoutError
        cls.node = Path(playwright.__file__).parent/'driver'/('node.exe' if os.name=='nt' else 'node')
        cls.signature = ''  # This harness runs INSTALL, which owns the signature.
        tree = ast.parse(c03.RENDERER.read_bytes())
        names = {'_DocumentTrace','_require','_sha','_digest','_immutable','_geometry','_box',
                 '_overlap','_svg_structure','_compact_expected_dom','_index_resources',
                 '_photo_reference','_read_sample','_frame','_send_svg','_load_resources',
                 '_cleanup','_diagnostic_json_summary','_diagnostic_error_code'}
        constants = {'_INSTALL','_INSTALL_PREFIX','_INSTALL_STEPS','_SAMPLE','_READ','_PROFILE'}
        pieces = [n for n in tree.body if getattr(n,'name','') in names or
                  (isinstance(n,ast.Assign) and n.targets[0].id in constants)]
        render = next(n for n in tree.body if getattr(n,'name','')=='_render')
        block = next(n for n in render.body if isinstance(n,ast.Try))
        body = block.body
        helpers = [n for n in render.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))]
        first = next(i for i,n in enumerate(body) if ast.unparse(n).startswith("enter('document'"))
        last = next(i for i,n in enumerate(body) if ast.unparse(n).startswith('result = RenderedPngResult'))
        # Exclude startup, renderer entry, real screenshot validator and result construction.
        fn = ast.parse("""async def replay(page, context, composition, expected_dom, raw, profile, diagnostics):
    deadline = time.monotonic()+60
    stage, stage_start, stage_deadline = 'launch', time.monotonic(), deadline
    verified = _index_resources(raw)
    text_pins = {i.object_id:(t,h) for (i,h),t in zip(composition.text_sha256_by_identity,'ABC')}
    protected = ()
    temp_root = expected_alpha = None
""").body[0]
        fn.body += [n for n in helpers if n.name in ('check','finish_stage','enter','budget')]
        fn.body += body[first:last] + ast.parse("finish_stage()\nreturn frames, post").body
        startup = ast.parse("""async def acquisition(profile,diagnostics,async_playwright,profile_path):
    deadline = time.monotonic()+60
    stage, stage_start, stage_deadline = 'prepare', time.monotonic(), deadline
    runtime = context = None
    try:
        enter("launch", profile.launch_timeout_ms)
        await budget(start_driver,"launch.driver")
        await budget(open_context,"launch.context")
    finally:
        await _cleanup(context,runtime,profile_path)
""").body[0]
        startup.body[-1:-1] = helpers

        @dataclass(frozen=True)
        class Usage:
            family_name: str
            postscript_name: str
            is_custom_font: bool
            glyph_count: int

        cls.base = dict(asyncio=asyncio, base64=base64, re=re, math=math, hashlib=hashlib,
                        json=json, sys=sys, Node=Node, minidom=minidom, time=time,
                        fields=fields, is_dataclass=is_dataclass, asdict=asdict,
                        PlatformFontUsage=Usage, PlaywrightTimeoutError=PlaywrightTimeoutError,
                        BrowserFrameEvidence=lambda *r:r, BrowserTextEvidence=lambda *r:r)
        cls.offline = compile(ast.Module(body=pieces+[fn,startup],type_ignores=[]),
                              '<R11 OFFLINE BOUNDARIES>', 'exec')
        exec(cls.offline, cls.base)
        cls.load_js = ast.literal_eval(next(n for n in pieces if getattr(n,'name','')=='_load_resources')
                                       .body[0].value.value.args[0])
        cls.profile = Row(**cls.base['_PROFILE'])

    def setUp(self):
        self.ns = self.base.copy()
        self.inputs((6,9,12,7))
        self.records = []

    def packet(self, change='', *, reject=None):
        # Only the XML parser and DOM interfaces below are fixtures. Both
        # INSTALL and each fresh reader run from the candidate source.
        source = self.svg
        if len(source)>2000000:
            pad = 24611069 - len(source)
            source = source.replace('<svg ', '<svg pad="' + '图'*24 + 'x'*(pad-31) + '" ', 1)
            self.assertEqual((len(source),len(source.encode())),(24611069,24611117))
        self.svg = source
        self.expected = self.ns['_svg_structure'](source.encode())
        verified = self.ns['_index_resources'](source)
        compact = self.ns['_compact_expected_dom'](self.expected,self.comp,verified)
        self.compact_expected = compact
        prelude = self._node_prelude().replace('[tree,ids,pins,change]',
                                               '[tree,ids,pins,change,src,expected,digest]')
        script = prelude + """
const install=""" + self.ns['_INSTALL'] + """;
const read=""" + self.ns['_READ'] + """;
const load=""" + self.load_js + r""";
const get=document.getElementById;
document.getElementById=id=>id==='photo'?photo:get(id);
document.querySelectorAll=s=>s==='text'?texts:[photo,logo];
document.importNode=n=>n;
document.body={append(n){n.parentNode=this;n.isConnected=true}};
root.contains=n=>root.childNodes.includes(n);
const href=n=>n.attributes.find(a=>a.localName==='href');
logo.href={baseVal:href(logo).value};
fonts.load=async()=>[{status:'loaded'}];fonts.addEventListener=()=>{};
class Image{async decode(){
   if(change==='decode-swap')photo.href.baseVal=logo.href.baseVal;
   this.naturalWidth=800;this.naturalHeight=800
}}
class DOMParser{parseFromString(s){
 if(s!==src)throw Error('source');
 return {documentElement:root,querySelector:()=>null}
}}
// A refresh can pass without an outstanding callback. A host round-trip
// between two requests would skip the transient layout on refresh #2.
const schedule=requestAnimationFrame, refreshes=[];
let tick=0;
function refresh(armed){
  tick++;
  if(change==='bounce')texts[2].x=tick===2?41:40;
  refreshes.push([tick,armed,texts[2].x]);
}
requestAnimationFrame=cb=>schedule(()=>{
  refresh(true);
  cb(change==='same-tick'?10:tick*16);
  if(change==='bounce' && raf===1)queueMicrotask(()=>{if(raf===1)refresh(false)});
});
let observe;
class MutationObserver{constructor(cb){observe=cb}observe(){}}
let decoded=0;
const decode=Uint8Array.fromBase64.bind(Uint8Array);
Uint8Array.fromBase64=(...args)=>{decoded++;return decode(...args)};
const marks=[];console.debug=m=>marks.push(JSON.parse(m.split('=')[1]).step);
async function run(){
 const parts=[], chunk=2097152;
 for(let i=0;i<src.length;i+=chunk)parts.push(src.slice(i,i+chunk));
 const start=performance.now();
 install([parts,expected,digest]);
 const installed=performance.now()-start;
 const count=decoded;
 if(parts.length || !marks.includes('complete'))throw Error('no handle');
 const packets=[],ms=[];
 async function snap(kind){
   const at=performance.now();
   packets.push(await read(parts,[ids,kind]));
   ms.push(performance.now()-at);
 }
 if(change==='detached')root.isConnected=false;
 if(change==='outside')document.getElementById=id=>id==='title'?{}:id==='photo'?photo:get(id);
 if(change==='installed')texts[1].childNodes[0].data='X';
 await snap('dom');
 await load(parts);
 if(change==='loaded')photo.namespaceURI='wrong';
 if(change==='css')style.childNodes[0].data+=' ';
 if(change==='absent')photo.attributes.splice(photo.attributes.indexOf(href(photo)),1);
 if(change==='mime')photo.href.baseVal=href(photo).value=logo.href.baseVal;
 if(change==='forged')photo.href.baseVal=logo.href.baseVal;
 await snap('dom');
 if(change==='pending'){
   await Promise.race([snap('pair'),new Promise((_,reject)=>setImmediate(()=>reject(Error('RAF_PENDING'))))]);
 }else await snap('pair');
 await snap('dom');
 if(change==='moved')photo.x++;
 if(change==='root')document.querySelector=s=>s==='svg'?{...root}:photo;
 if(change==='same-role')photo.id='logo';
 if(change==='font-final')style.childNodes[0].data+='x';
 if(change==='transient'){photo.x++;observe([{}]);photo.x--}
 await snap('frame');
 if(change==='final')href(photo).namespaceURI='http://www.w3.org/1999/xlink';
 if(change==='final-order')root.childNodes.reverse();
 if(change==='photo-final')photo.href.baseVal=href(photo).value=photo.href.baseVal.replace('base64,A','base64,B');
 await snap('dom');
 return {packets,refreshes,raf,decoded,count,installed,ms,mutations:window.__mutations}
}
run().then(result=>process.stdout.write(JSON.stringify(result)))
.catch(e=>process.stdout.write(JSON.stringify({error:e.message})));
"""
        args = [self.expected,[i.object_id for i in self.comp.text_identities],self.sha,change,
                source, compact,hashlib.sha256(source.encode()).hexdigest()]
        result = subprocess.run([self.node,'-e',script],input=json.dumps(args).encode(),
                                capture_output=True,timeout=40,check=True)
        data = json.loads(result.stdout)
        if reject:
            self.assertEqual(data,{'error':reject},change)
            return
        self.assertNotIn('error',data, change)
        self.assertEqual(data['raf'],3)
        self.assertEqual(data['count'],len(set(self.sha)))
        self.assertEqual(data['decoded'],data['count'])
        for uri in verified:
            self.assertNotIn(uri,result.stdout.decode())
        return data

    def replay(self, data, *, expire='', read_error=None, bad_font=False, stall=False, stall_pair=False):
        import asyncio, base64, time
        from types import SimpleNamespace as Row
        shift = 0
        def advance(point):
            nonlocal shift
            if point == expire:
                shift += 60

        def sink(row):
            self.records.append(row)
            advance(row['event']+'_'+row.get('label',row.get('stage','')))

        counts = dict(decodes=0,encodes=0,resource_sha=0)
        def decode(*a,**kw):
            counts['decodes']+=1
            return base64.b64decode(*a,**kw)
        def encode(*a):
            counts['encodes']+=1
            return base64.b64encode(*a)
        def digest(raw):
            if raw==b'INERT_CAPTURE':
                advance('screenshot_sha')
            value = hashlib.sha256(raw).hexdigest()
            counts['resource_sha']+=int(value in self.sha)
            return value
        def validate(*a,**kw):
            self.calls.append('validate')
            self.assertEqual(kw['capture_sha256'],hashlib.sha256(b'INERT_CAPTURE').hexdigest())
            advance('png')
        ns = dict(self.ns, time=Row(monotonic=lambda:time.monotonic()+shift),
                  base64=Row(b64decode=decode,b64encode=encode), _sha=digest, _check_screenshot=validate)
        exec(self.offline,ns)
        ns['_sha']=digest
        chunks, kinds, mutations = [], [], []
        self.calls = []
        self.records = []
        self.counts, self.chunks = counts, chunks
        async def rpc(expr, value=None):
            if expr==self.load_js:
                self.calls.append('load')
                return
            if 'parts.push' in expr:
                chunks.append(value)
                return len(chunks)
            self.assertEqual(expr,ns['_READ'])
            kinds.append(value[1])
            self.calls.append('read.'+str(len(kinds)))
            advance(self.calls[-1])
            if stall_pair and value[1]=='pair':
                await asyncio.Event().wait()
            return data['packets'][len(kinds)-1]
        async def dispose():
            self.calls.append('release')
            advance('release')
        parts = Row(evaluate=rpc,dispose=dispose)
        async def initial(expr,value):
            self.calls.append('first')
            chunks.append(value)
            advance('first')
            return parts
        async def evaluate(expr,value=None):
            if expr==ns['_INSTALL']:
                handle,expect,pin = value
                self.assertIs(handle,parts)
                self.assertEqual(''.join(chunks),self.svg)
                self.assertEqual(pin,hashlib.sha256(self.svg.encode()).hexdigest())
                self.assertEqual(expect,self.compact_expected)
                self.calls.append('install')
                return
            self.assertEqual(expr,'window.__mutations')
            mutations.append(expr)
            self.calls.append('mutation.'+str(len(mutations)))
            if len(mutations)==1:
                return 0
            if read_error:
                raise read_error
            if stall:
                await asyncio.Event().wait()
            return data['mutations']
        async def empty(*a,**kw):pass
        async def screenshot(**kw):
            self.calls.append('capture')
            self.assertEqual(kw,dict(type='png',scale='css',omit_background=True,animations='allow',
                             clip=dict(x=0,y=0,width=800,height=800),timeout=10000))
            return b'INERT_CAPTURE'
        async def send(method, params=None):
            self.calls.append(method)
            advance(method)
            if method in ('DOM.enable','CSS.enable'):return
            if method=='DOM.getDocument':return {'root':{'nodeId':100}}
            if method=='DOM.querySelector':return {'nodeId':101}
            self.assertEqual(method,'CSS.getPlatformFontsForNode')
            return {'fonts':[dict(familyName='F',postScriptName='PS',glyphCount=1,
                             isCustomFont=not (bad_font and self.calls.count(method)==4))]}
        async def session(page):return Row(send=send)
        page = Row(set_content=empty,evaluate=evaluate,evaluate_handle=initial,screenshot=screenshot)
        trace = ns['_DocumentTrace'](sink=sink)
        self.comp.svg_bytes=self.svg.encode()
        self.comp.svg_sha256=hashlib.sha256(self.comp.svg_bytes).hexdigest()
        profile = Row(**{**vars(self.profile),'postcheck_timeout_ms':40}) if stall else self.profile
        frames, post = asyncio.run(ns['replay'](page,Row(new_cdp_session=session),self.comp,
                                  self.expected,self.svg,profile,trace))
        self.assertEqual(kinds,['dom','dom','pair','dom','frame','dom'])
        self.assertEqual([len(rows) for rows in data['packets']],[1,1,2,1,1,1])
        self.assertEqual(len(mutations),2)
        self.assertEqual(self.calls.count('capture'),1)
        self.assertLess(self.calls.index('capture'),self.calls.index('read.5'))
        self.assertLess(self.calls.index('read.6'),self.calls.index('mutation.2'))
        self.assertEqual(self.calls.count('DOM.getDocument'),3)
        self.assertEqual(self.calls.count('CSS.getPlatformFontsForNode'),9)
        self.assertEqual(frames,(post,post))
        self.assertEqual(post[0],self.ns['_digest'](self.expected))
        self.assertEqual(post[2],self.comp.image_sha256)
        self.assertEqual(self.calls[-1],'validate')
        for row in self.records:
            if 'remaining_ms' in row:self.assertGreater(row['remaining_ms'],0)
        return post

    def test_consecutive_pair_single_rpc(self):
        data=self.packet()
        self.assertEqual(self.profile.stable_consecutive_frames,2)
        self.assertEqual(data['refreshes'],[[1,True,40],[2,True,40],[3,True,40]])
        self.replay(data)
        self.assertEqual([r['kind'] for r in self.records if r['event']=='dom.samples'],
                         ['dom','dom','pair','dom','frame','dom'])

    def test_transient_second_refresh_cannot_be_skipped(self):
        data=self.packet('bounce')
        self.assertEqual(data['mutations'],0)
        self.assertEqual(data['refreshes'],[[1,True,40],[2,True,41],[3,True,40]])
        self.assertEqual([r['texts'][2]['bbox'][0] for r in data['packets'][2]],[40,41])
        with self.assertRaisesRegex(ValueError,'LAYOUT_UNSTABLE'):
            self.replay(data)
        self.assertNotIn('capture',self.calls)
        print('R11_2_RAF='+json.dumps(dict(refreshes=data['refreshes'],mutations=data['mutations'],
                                          rejected='LAYOUT_UNSTABLE',capture=False)))

    def test_invalid_pair_order_or_missing_sample(self):
        self.packet('same-tick',reject='LAYOUT_UNSTABLE')
        data=self.packet()
        for count in (0,1,3):
            malformed=copy.deepcopy(data)
            malformed['packets'][2]=[data['packets'][2][0]]*count
            with self.subTest(count=count),self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):
                self.replay(malformed)
            self.assertNotIn('capture',self.calls)

    def test_separate_matching_frame_replies_are_not_a_pair(self):
        data=self.packet()
        # Reproduce the old host-side 1st / 3rd refresh packets. Their
        # sampled positions match, but they have no common RAF transaction.
        first, third = data['packets'][2][0], data['packets'][4][0]
        self.assertEqual(first['texts'], third['texts'])
        data['packets'][2:3]=[[first],[third]]
        with self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):
            self.replay(data)
        self.assertNotIn('read.4',self.calls)
        self.assertNotIn('capture',self.calls)

    def test_second_raf_unfinished(self):
        self.packet('pending',reject='RAF_PENDING')
        self.assertEqual(self.profile.stability_timeout_ms,5000)
        with self.assertRaises(TimeoutError):
            self.replay(self.packet(),stall_pair=True)
        self.assertNotIn('capture',self.calls)
        self.assertNotIn('read.4',self.calls)

    def test_bound_text_cannot_disagree_with_live_text_content(self):
        data = self.packet()
        for i, group in enumerate(data['packets']):
            for j in range(len(group)):
                copy_data = copy.deepcopy(data)
                item = copy_data['packets'][i][j]['texts'][0]
                item['text' if isinstance(item,dict) else 1] = 'not the approved text'
                with self.subTest(i=i,j=j),self.assertRaisesRegex(ValueError,'TEXT_SHA_MISMATCH'):
                    self.replay(copy_data)

    def test_one_upload_and_fresh_samples(self):
        data = self.packet()
        self.replay(data)
        self.assertEqual(self.counts,dict(decodes=4,encodes=4,resource_sha=4))
        self.assertEqual(self.chunks,[self.svg])
        self.assertEqual([r['stage'] for r in self.records if r['event']=='stage.end'],
                         ['launch','document','resources','stability','screenshot','postcheck'])

    def test_second_run_revalidates(self):
        for _ in range(2):
            self.replay(self.packet())
            self.assertEqual(self.counts['decodes'],4)

    def test_same_sha_isolated_by_mime(self):
        self.inputs((6,9,12,7),alias_mime='image/png')
        self.replay(self.packet())
        self.assertEqual(self.counts['resource_sha'],3)
        with self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):
            self.replay(self.packet('mime'))

    def test_same_uri_different_owner(self):
        self.inputs((6,9,12,7),alias_mime='image/jpeg')
        self.replay(self.packet())
        self.packet('same-role',reject='DOM_MISMATCH')
        data=self.packet()
        for row in data['packets'][2]:row['photoId']='logo'
        with self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):self.replay(data)

    def test_original_href_slot_and_pin_each_read(self):
        data = self.packet()
        for i,rows in enumerate(data['packets']):
            for j in range(len(rows)):
                for key in ('photoId','uri','dom'):
                    changed = copy.deepcopy(data)
                    sample = changed['packets'][i][j]
                    if key=='uri':sample[key][1][2]='0'*64
                    elif key=='dom':sample[key][4].reverse()
                    else:sample[key]='logo'
                    with self.subTest(i=i,j=j,key=key),self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):
                        self.replay(changed)
        with self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):self.replay(self.packet('forged'))

    def test_independent_fresh_dom_at_each_phase(self):
        for point in ('installed','loaded','absent','final','final-order','node','order','text','logo'):
            with self.subTest(point=point),self.assertRaisesRegex(ValueError,'DOM_MISMATCH'):
                self.replay(self.packet(point))

    def test_pages_cannot_extend_resource_bindings(self):
        for point in ('css','font','font-final','photo-final','detached','root','outside'):
            with self.subTest(point=point):
                self.packet(point,reject='DOM_MISMATCH')
        self.packet('image',reject='COMPOSITION_MISMATCH')
        self.packet('decode-swap',reject='COMPOSITION_MISMATCH')

    def test_layout_and_platform_fonts(self):
        for point in ('geometry','position','moved'):
            with self.subTest(point=point),self.assertRaisesRegex(ValueError,'LAYOUT_UNSTABLE|STATE_CHANGED'):
                self.replay(self.packet(point))
        with self.assertRaisesRegex(ValueError,'FONT_NOT_VERIFIED'):
            self.replay(self.packet(),bad_font=True)

    def test_mutations_read_after_capture(self):
        data=self.packet('transient')
        self.assertEqual(data['mutations'],1)
        for count in (1,False,None,0.0,-1):
            with self.subTest(count=count),self.assertRaisesRegex(ValueError,'STATE_CHANGED'):
                self.replay(dict(data,mutations=count))
            self.assertNotIn('validate',self.calls)

    def test_mutation_exception_and_cancel(self):
        import asyncio
        data=self.packet()
        for error in (ValueError('read failure'),asyncio.CancelledError('cancel')):
            with self.assertRaises(type(error)) as result:self.replay(data,read_error=error)
            self.assertIs(result.exception,error)
            self.assertNotIn('validate',self.calls)
        with self.assertRaises(TimeoutError):self.replay(data,stall=True)
        self.assertNotIn('validate',self.calls)

    def test_zero_or_late_no_followup(self):
        data=self.packet()
        for point,forbidden in (
                ('budget_document.svg_transfer','first'),('await.begin_document.svg_transfer','first'),
                ('await.end_document.install_evaluate','read.1'),('read.1','load'),
                ('stage.end_document','load'),('DOM.getDocument','DOM.querySelector'),
                ('DOM.querySelector','CSS.getPlatformFontsForNode'),('screenshot_sha','read.5'),
                ('read.3','DOM.getDocument'),('read.6','release'),('release','mutation.2'),
                ('await.begin_postcheck.mutations','mutation.2'),
                ('postcheck.result_','validate'),('png',None),('stage.end_postcheck',None)):
            with self.subTest(point=point),self.assertRaises(TimeoutError):self.replay(data,expire=point)
            if forbidden is not None:self.assertNotIn(forbidden,self.calls)

    def test_expired_send_no_second_part(self):
        import asyncio
        from types import SimpleNamespace as Row
        sent=[]
        async def initial(*args):sent.append(1);return Row(evaluate=initial)
        def check():
            if sent:raise TimeoutError
        with self.assertRaises(TimeoutError):
            asyncio.run(self.ns['_send_svg'](Row(evaluate_handle=initial),'A'*2097153,check))
        self.assertEqual(sent,[1])

    def test_acquired_handles_survive_deadline(self):
        import asyncio
        from types import SimpleNamespace as Row
        for point in ('launch.driver','launch.context'):
            now=[0]
            calls=[]
            def sink(event):
                if event['event']=='await.end' and event['label']==point:now[0]=15
            async def close():calls.append('close')
            async def stop():calls.append('stop')
            async def launch(*args,**kwargs):return Row(close=close)
            async def start():return Row(stop=stop,chromium=Row(launch_persistent_context=launch))
            ns=dict(self.ns,time=Row(monotonic=lambda:now[0]))
            exec(self.offline,ns)
            with self.assertRaises(TimeoutError):
                asyncio.run(ns['acquisition'](self.profile,ns['_DocumentTrace'](sink=sink),
                                             lambda:Row(start=start),'TEST_ONLY'))
            self.assertEqual(calls,['stop'] if point=='launch.driver' else ['close','stop'])

    def test_cleanup_cancel_still_stops_driver(self):
        import asyncio
        from types import SimpleNamespace as Row
        calls=[]
        original=asyncio.CancelledError('close')
        async def close():raise original
        async def stop():calls.append('stop')
        with self.assertRaises(asyncio.CancelledError) as caught:
            asyncio.run(self.ns['_cleanup'](Row(close=close),Row(stop=stop),'TEST_ONLY'))
        self.assertIs(caught.exception,original)
        self.assertEqual(calls,['stop'])

    def test_guard_exact_uri_and_deadline(self):
        import asyncio
        from types import SimpleNamespace as Row
        render=next(n for n in ast.parse(c03.RENDERER.read_bytes()).body if getattr(n,'name','')=='_render')
        guard=next(n for n in ast.walk(render) if getattr(n,'name','')=='guard')
        calls=[]
        ns=dict(asyncio=asyncio,time=Row(monotonic=lambda:1),stage_deadline=2,
                resources=frozenset([self.photo]))
        exec(compile(ast.Module(body=[guard],type_ignores=[]),'<guard only>','exec'),ns)
        async def allow():calls.append('allowed')
        async def abort(reason):calls.append(reason)
        def check(uri):
            asyncio.run(ns['guard'](Row(request=Row(url=uri),continue_=allow,abort=abort)))
        check(self.photo)
        check(self.photo.replace('image/jpeg','image/png'))
        check('#unexpected')
        ns['stage_deadline']=1
        check(self.photo)
        self.assertEqual(calls,['allowed']+['blockedbyclient']*3)

    def test_cleanup_rejects_late_synchronous_stop(self):
        import asyncio
        from types import SimpleNamespace as Row
        now=[0]
        ns=dict(self.ns,time=Row(monotonic=lambda:now[0]))
        exec(self.offline,ns)
        calls=[]
        async def slow():
            calls.append('close')
            now[0]=5
        async def stop():calls.append('unexpected')
        errors=asyncio.run(ns['_cleanup'](Row(close=slow),Row(stop=stop),'TEST_ONLY'))
        self.assertEqual(calls,['close'])
        self.assertTrue(any('TimeoutError' in line for line in errors))

    def test_exact_deadline_and_late_log(self):
        import asyncio
        from types import SimpleNamespace as Row
        for expire in ('before','await.begin','await.end'):
            now=[1 if expire=='before' else 0]
            ns = dict(self.ns,time=Row(monotonic=lambda:now[0]))
            exec(self.offline,ns)
            calls=[]
            def sink(row):
                if row['event']==expire:now[0]=1
            async def operation():calls.append('ran')
            def factory():
                calls.append('made')
                return operation()
            trace=ns['_DocumentTrace'](sink=sink)
            with self.assertRaises(TimeoutError):
                asyncio.run(trace.observe(factory,'TEST',deadline=1))
            self.assertEqual(calls,['made','ran'] if expire=='await.end' else [])

    def previous_bytes(self):
        # Compare the exact f88b170 JS results for the SAME inert parsed tree.
        StabilityPairTests.setUpClass()
        old = StabilityPairTests()
        script = old._node_prelude() + """
const verify=""" + old.verify_js + """, take=""" + old.js + """, post=""" + old.post_ns['_POST_READ'] + r""";
const sizes=[], payloads=[];
function measure(data){
  const json=JSON.stringify(data);
  sizes.push(Buffer.byteLength(json));
  payloads.push([...json.matchAll(/;base64,([A-Za-z0-9+/]+={0,2})/g)].reduce((n,m)=>n+m[1].length,0));
}
async function run(){
  measure(verify(ids));measure(verify(ids));
  measure(await take(ids));
  measure(verify(ids));measure(post([ids,true]));measure(post([ids,false]));
  process.stdout.write(JSON.stringify({sizes,payloads}));
}
run().catch(e=>{console.error(e);process.exitCode=1});
"""
        args=[self.expected,[i.object_id for i in self.comp.text_identities],self.sha,'']
        output=subprocess.run([self.node,'-e',script],input=json.dumps(args).encode(),
                              capture_output=True,check=True,timeout=60)
        return json.loads(output.stdout)

    def test_same_volume_offline(self):
        import time, re
        self.inputs((8261128,8158996,2029178,70))
        data=self.packet()
        previous=self.previous_bytes()
        self.assertEqual(previous['payloads'],[24599172]*4+[0,0])
        start=time.monotonic()
        self.replay(data)
        def size(v):return len(json.dumps(v,separators=(',',':'),ensure_ascii=False).encode())
        rows = data['packets']
        self.assertEqual(len(self.chunks),12)
        self.assertEqual(''.join(self.chunks),self.svg)
        self.assertEqual(self.counts,dict(decodes=4,encodes=4,resource_sha=4))
        self.assertLess(sum(map(size,rows)),100000)
        self.assertFalse(re.search(r';base64,[A-Za-z0-9+/]',json.dumps(rows)))
        hits=[r["reuseHits"] for group in rows for r in group]
        self.assertEqual(hits,[5,12,17,22,27,32,37])
        print('R11_OFFLINE='+json.dumps(dict(scope='INERT_DOM_REPLAY_NO_BROWSER_NOT_WIRE',
            host_replay_ms=(time.monotonic()-start)*1000,svg_bytes=len(self.svg.encode()),
            chunks=[len(x.encode()) for x in self.chunks],node_install_ms=data['installed'],
            node_read_ms=data['ms'],node_decodes=data['decoded'],python=self.counts,
            previous=previous,read_reply_bytes=list(map(size,rows)),reuse_hits=hits,
            base64_returned=sum(len(body) for body in re.findall(
                r";base64,([A-Za-z0-9+/]+={0,2})",json.dumps(rows))),
            stage_records=[r for r in self.records if r['event']=='stage.end'],
            browser_ms=None,wire_bytes=None)))
