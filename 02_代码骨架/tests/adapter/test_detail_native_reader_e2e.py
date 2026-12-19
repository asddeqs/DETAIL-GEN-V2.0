"""02D-2D: explicit real API-to-V1 tests, observed by trace without replacing calls."""
import argparse
import hashlib
import importlib
import importlib.metadata
import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from datetime import datetime, timezone, timedelta

CODE = Path(__file__).resolve().parents[2]
PROJECT = CODE.parent
PINS = {
    'm01_data_R02.py': '9a8b111ff7f2d45f975e7d376cc15f6e35020849628e927218b2ca49da222296',
    'm01_photography_R02.py': 'f1ca218beaa7598133c7d0977a24d1491c1a92065ec4cf843d83d3b36a760d6e',
    'm01_photography.py': '95212a12b1d1c063c1a622b4d237b34b6abed66907d3d5f22828383aac5b5a03',
}
PRODUCTION = {
    'api.py': '00bcc4f4a444bb32d5b3c31aeb4b02376d2e2a657021866749a5dcc81301897b',
    'functions.py': 'f8802518fb3311b4134f086027a11d26d568fe916e304d71e6e2da712ce626f5',
    'src/ecommerce_visual/adapters/legacy/detail/adapter.py': 'ce6424a6e2737fa7d7dc4322f7c3b05b294efe58f5f9b7a0c432a43f9406e219',
    'src/ecommerce_visual/adapters/legacy/detail/native_read_bridge.py': '0092c1da50c31f70592bfea196ae16370adaf7e761797078cfb27f2d57f6ca1d',
}
VECTORS = [
    ('nested', '{"中文":{"items":[1,true,false,null,"文本"]}}'.encode(), 'value', {'中文': {'items': [1, True, False, None, '文本']}}),
    ('root_list', b'[1,"x",true,null]', 'value', [1, 'x', True, None]),
    ('root_string', b'"text"', 'value', 'text'),
    ('root_integer', b'42', 'value', 42),
    ('root_float', b'1.25', 'value', 1.25),
    ('root_bool', b'true', 'value', True),
    ('root_null', b'null', 'value', None),
    ('exponent', b'1e999', 'inf', None),
    ('bom', b'\xef\xbb\xbf{"bom":true}', 'value', {'bom': True}),
    ('duplicate', b'{"x":1,"x":2}', 'duplicate', None),
    ('nested_duplicate', b'{"outer":{"x":1,"x":2}}', 'duplicate', None),
    ('nan', b'NaN', 'constant', None),
    ('infinity', b'Infinity', 'constant', None),
    ('negative_infinity', b'-Infinity', 'constant', None),
    ('invalid_utf8', b'{"x":"\xff"}', 'UnicodeDecodeError', None),
    ('syntax', b'{"x":}', 'JSONDecodeError', None),
    ('missing', None, 'missing', None),
]
GATES = {
    'missing_source': 'SOURCE_UNVERIFIED: m01_data_R02.py',
    'wrong_sha': 'SOURCE_SHA_MISMATCH: m01_data_R02.py',
    'bytecode': 'UNVERIFIED_BYTECODE_CACHE: m01_data_R02.py',
    'cache_conflict': 'MODULE_CACHE_CONFLICT: m01_photography',
}
RUN = None


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)


def normalized(path):
    return os.path.normcase(os.path.abspath(path))


def describe_error(error):
    cause = error.__cause__
    return {'type': type(error).__module__ + '.' + type(error).__qualname__, 'message': str(error),
            'object_id': id(error), 'cause': None if cause is None else {
                'type': type(cause).__module__ + '.' + type(cause).__qualname__,
                'message': str(cause), 'object_id': id(cause)}}


class Experiment:
    def __init__(self, source, evidence, scenario):
        self.source, self.root, self.scenario = source, evidence, scenario
        self.mode = 'optimized' if sys.flags.optimize else 'normal'
        self.rows, self.checkpoints, self.imports, self.children = [], [], [], []
        self.active = None
        self.started = now()
        self.clock = time.monotonic()
        self.environment = {'python': sys.executable, 'version': sys.version, 'pid': os.getpid(),
                            'python_sha256': sha(Path(sys.executable)), 'optimize': sys.flags.optimize,
                            'bytecode_disabled': sys.dont_write_bytecode, 'isolated': sys.flags.isolated,
                            'command': list(sys.orig_argv), 'bootstrap_paths': [str(CODE), str(CODE / 'src')]}
        if not sys.dont_write_bytecode or sys.flags.isolated or sys.version_info[:3] != (3, 14, 7):
            raise RuntimeError('APPROVED_PYTHON_3_14_7_WITH_B_WITHOUT_I_REQUIRED')
        self.environment['pillow_metadata'] = importlib.metadata.version('Pillow')
        if self.environment['pillow_metadata'] != '12.3.0':
            raise RuntimeError('PILLOW_ENVIRONMENT_CHANGED')
        for relative, pin in PRODUCTION.items():
            if sha(CODE / relative) != pin:
                raise RuntimeError('APPROVED_PRODUCTION_SHA_MISMATCH: ' + relative)
        raw_sources = {name: (source / name).read_bytes() for name in PINS}
        if {name: hashlib.sha256(raw).hexdigest() for name, raw in raw_sources.items()} != PINS:
            raise RuntimeError('SOURCE_SHA_MISMATCH_STOP_WITHOUT_SUBSTITUTION')
        self.root.mkdir(parents=True, exist_ok=False)
        for name in ('native', 'fixtures/valid', 'fixtures/invalid', 'fixtures/missing', 'work', 'reports'):
            (self.root / name).mkdir(parents=True, exist_ok=False)
        if scenario == 'suite':
            (self.root / 'gates').mkdir()
        self.copies = []
        for name, raw in raw_sources.items():
            if scenario == 'missing_source' and name == 'm01_data_R02.py':
                self.copies.append({'name': name, 'source_sha256': PINS[name], 'copy': 'INTENTIONALLY_ABSENT'})
                continue
            target = self.root / 'native' / name
            target.write_bytes(raw)
            if sha(target) != PINS[name]:
                raise RuntimeError('COPY_SHA_MISMATCH: ' + name)
            self.copies.append({'name': name, 'source': str(source / name), 'copy': str(target),
                                'source_sha256': PINS[name], 'copied_sha256': sha(target)})
        if scenario == 'wrong_sha':
            file = self.root / 'native/m01_data_R02.py'
            file.write_bytes(file.read_bytes() + b'\n# deliberate negative SHA fixture\n')
        if scenario == 'bytecode':
            cache = Path(importlib.util.cache_from_source(str(self.root / 'native/m01_data_R02.py')))
            cache.parent.mkdir()
            cache.write_bytes(b'DECLARED_NEGATIVE_CACHE_NOT_EXECUTABLE')
        self.fixture_paths = {}
        for name, raw, kind, _ in VECTORS:
            section = 'missing' if raw is None else ('valid' if kind in ('value', 'inf') else 'invalid')
            target = self.root / 'fixtures' / section / (name + '.json')
            self.fixture_paths[name] = target
            if raw is not None:
                target.write_bytes(raw)
        self.protected = {str(source / name): 'V1_SOURCE/' + name for name in PINS}
        for folder in (PROJECT / '01_项目骨架', CODE):
            for file in sorted(folder.rglob('*')):
                if file.is_file():
                    self.protected[str(file)] = 'V2/' + file.relative_to(PROJECT).as_posix()
        for file in PROJECT.iterdir():
            if file.is_file():
                self.protected[str(file)] = 'V2/' + file.name
        self.baseline = self.snapshot()
        self.checkpoint('preparation_complete')
        self.paths = {
            (normalized(CODE / 'api.py'), 'read_detail_native'): 'API',
            (normalized(CODE / 'functions.py'), 'read_detail_native'): 'Functions',
            (normalized(CODE / 'src/ecommerce_visual/adapters/legacy/detail/adapter.py'), 'read_native_json'): 'Adapter',
            (normalized(CODE / 'src/ecommerce_visual/adapters/legacy/detail/native_read_bridge.py'), 'read_native'): 'Bridge',
            (normalized(self.root / 'native/m01_data_R02.py'), 'read'): 'V1',
            (normalized(CODE / 'api.py'), '_native_result'): 'Envelope',
        }
        self.native_paths = {normalized(self.root / 'native' / name): name for name in PINS}
        self.production_paths = {normalized(CODE / relative) for relative in PRODUCTION}
        self.read_model_path = normalized(CODE / 'src/ecommerce_visual/adapters/legacy/detail/read_model.py')
        self.previous_trace = sys.gettrace()

    def snapshot(self):
        files = {key: {'path': path, 'sha256': sha(Path(path)), 'bytes': Path(path).stat().st_size}
                 for path, key in self.protected.items()}
        directories = []
        allowed = {'native', 'fixtures', 'work', 'reports', 'gates'}
        if any(path.name not in allowed for path in self.root.iterdir()):
            raise AssertionError('UNDECLARED_TOP_LEVEL_ARTIFACT')
        for path in sorted(self.root.rglob('*')):
            relative = path.relative_to(self.root)
            if relative.parts[0] in ('reports', 'gates'):
                continue
            if path.is_symlink():
                raise AssertionError('UNDECLARED_SYMLINK: ' + str(path))
            if path.is_file():
                files['EVIDENCE/' + relative.as_posix()] = {
                    'path': str(path), 'sha256': sha(path), 'bytes': path.stat().st_size}
            elif path.is_dir():
                directories.append(relative.as_posix())
        return {'files': files, 'directories': directories}

    def checkpoint(self, label):
        snapshot = self.snapshot()
        unchanged = snapshot == self.baseline
        self.checkpoints.append({'label': label, 'time': now(), 'unchanged': unchanged, 'snapshot': snapshot})
        if not unchanged:
            raise AssertionError('FILE_OR_DIRECTORY_CHANGE_STOP: ' + label)

    def trace(self, frame, event, arg):
        file, name = normalized(frame.f_code.co_filename), frame.f_code.co_name
        label = self.paths.get((file, name))
        if label:
            if self.active is not None:
                if event == 'call' and label != 'Envelope':
                    self.active['route'].append(label)
                elif event == 'return':
                    self.active['returns'][label] = arg
                    if label == 'V1':
                        self.checkpoint('after_real_read_' + self.active['case'])
                elif event == 'exception':
                    self.active['exceptions'].append((label, arg[1], arg[1].__cause__, str(arg[1])))
            return self.trace
        if file in self.native_paths:
            if event == 'call' and name not in ('<module>', 'DataError', 'read', 'pairs', 'require', '<lambda>', '<genexpr>'):
                raise AssertionError('FORBIDDEN_NATIVE_FUNCTION: ' + name)
            if name == '<module>':
                if event == 'return':
                    module_name = Path(self.native_paths[file]).stem
                    module = sys.modules[module_name]
                    actual = Path(module.__file__).resolve(strict=True)
                    if actual != self.root / 'native' / self.native_paths[file]:
                        raise AssertionError('ACTUAL_IMPORT_ORIGIN_MISMATCH')
                    current = frame.f_back
                    via_bridge = False
                    while current is not None:
                        if (normalized(current.f_code.co_filename), current.f_code.co_name) in self.paths:
                            via_bridge = via_bridge or self.paths[(normalized(current.f_code.co_filename), current.f_code.co_name)] == 'Bridge'
                        current = current.f_back
                    if self.scenario == 'suite' and not via_bridge:
                        raise AssertionError('NATIVE_IMPORT_DID_NOT_ORIGINATE_IN_BRIDGE')
                    self.imports.append({'module': module_name, 'file': str(actual),
                                         'sha256': sha(actual), 'via_real_bridge': via_bridge})
                    self.checkpoint('after_module_import_' + module_name)
                return self.trace
        if event == 'call':
            if self.active is not None and frame.f_code is json.loads.__code__:
                self.active['json_loads_calls'] += 1
            forbidden = (file == self.read_model_path or (file in self.production_paths and (
                name.startswith('inspect_') or name in ('verify_migrated_source', 'map_detail_inspection',
                                                       '_read', '_read_ref', 'read_document'))))
            if forbidden:
                raise AssertionError('D6_FORBIDDEN_CALL: ' + name)
        return None

    def start_observing(self):
        sys.settrace(self.trace)
        from PIL import Image
        import PIL
        self.environment['pillow'] = {'version': PIL.__version__, 'pil_file': PIL.__file__,
                                      'image_file': Image.__file__, 'core_file': Image.core.__file__,
                                      'file_sha256': {str(path): sha(Path(path)) for path in (
                                          PIL.__file__, Image.__file__, Image.core.__file__)}}
        if PIL.__version__ != '12.3.0':
            raise RuntimeError('ACTUAL_PILLOW_VERSION_CHANGED')
        self.checkpoint('after_pillow_import')
        self.checkpoint('before_native_import')

    def invoke(self, case, digest=None):
        self.active = {'case': case, 'route': [], 'returns': {}, 'exceptions': [], 'json_loads_calls': 0}
        return api.read_detail_native(
            production_line='DETAIL', roots={'WORKSPACE_ROOT': self.root / 'fixtures'},
            native_source_root=self.root / 'native', logical_root='WORKSPACE_ROOT',
            relative_path=self.fixture_paths[case].relative_to(self.root / 'fixtures').as_posix(), sha256=digest)

    def route_evidence(self, expected_route, error=None):
        if self.active['route'] != expected_route:
            raise AssertionError('CALL_CHAIN_MISMATCH: ' + repr(self.active['route']))
        identity = {}
        if error is not None:
            for layer in expected_route:
                identity[layer] = any(name == layer and observed is error and cause is error.__cause__
                                      and message == str(error)
                                      for name, observed, cause, message in self.active['exceptions'])
            if not all(identity.values()):
                raise AssertionError('EXCEPTION_OBJECT_IDENTITY_CHANGED')
        return {'route': self.active['route'], 'exception_identity_by_layer': identity,
                'json_loads_calls': self.active['json_loads_calls']}

    def semantic(self, test, index):
        case, raw, kind, expected = VECTORS[index]
        row = {'case': case, 'mode': self.mode, 'status': 'ERROR', 'input': str(self.fixture_paths[case])}
        self.rows.append(row)
        digest = hashlib.sha256(raw).hexdigest() if raw is not None and index % 2 == 0 else None
        row['sha256_requested'] = digest
        try:
            if kind == 'missing':
                try:
                    self.invoke(case, digest)
                except FileNotFoundError as error:
                    test.assertIs(type(error), FileNotFoundError)
                    test.assertIsNone(error.__cause__)
                    test.assertIn(self.fixture_paths[case].name, str(error))
                    row['exception'] = describe_error(error)
                    row.update(self.route_evidence(['API', 'Functions', 'Adapter'], error))
                else:
                    test.fail('Missing file unexpectedly succeeded')
            elif kind not in ('value', 'inf'):
                reader = sys.modules['m01_data_R02']
                try:
                    self.invoke(case, digest)
                except reader.DataError as error:
                    test.assertIs(type(error), reader.DataError)
                    row['exception'] = describe_error(error)
                    if kind == 'duplicate':
                        test.assertEqual(str(error), 'Duplicate JSON key: x')
                        test.assertIsNone(error.__cause__)
                    elif kind == 'constant':
                        test.assertEqual(str(error), 'Non-finite JSON')
                        test.assertIsNone(error.__cause__)
                    else:
                        cause_type = {'UnicodeDecodeError': UnicodeDecodeError, 'JSONDecodeError': json.JSONDecodeError}[kind]
                        test.assertIs(type(error.__cause__), cause_type)
                        test.assertEqual(str(error), 'JSON_READ: ' + str(self.fixture_paths[case]))
                        test.assertEqual(str(error.__cause__), {
                            'UnicodeDecodeError': "'utf-8' codec can't decode byte 0xff in position 6: invalid start byte",
                            'JSONDecodeError': 'Expecting value: line 1 column 6 (char 5)',
                        }[kind])
                    row.update(self.route_evidence(['API', 'Functions', 'Adapter', 'Bridge', 'V1'], error))
                else:
                    test.fail('Invalid JSON unexpectedly succeeded')
            else:
                result = self.invoke(case, digest)
                test.assertEqual(set(result), {'native_read', 'authority_status', 'production_authorized'})
                native = result['native_read']
                test.assertEqual(set(native), {'status', 'logical_root', 'relative_path', 'value', 'value_type', 'native_execution'})
                test.assertEqual(native['status'], 'NATIVE_READ_EXECUTED')
                test.assertIs(native['native_execution'], True)
                test.assertEqual(native['logical_root'], 'WORKSPACE_ROOT')
                test.assertEqual(native['relative_path'], self.fixture_paths[case].relative_to(self.root / 'fixtures').as_posix())
                test.assertEqual(result['authority_status'], 'BLOCKED_AUTHORITY_UNVERIFIED')
                test.assertIs(result['production_authorized'], False)
                value = native['value']
                test.assertEqual(native['value_type'], type(value).__name__)
                if kind == 'inf':
                    test.assertIs(type(value), float)
                    test.assertTrue(math.isinf(value) and value > 0)
                    observed = {'type': 'float', 'is_positive_inf': True, 'repr': repr(value)}
                else:
                    test.assertIs(type(value), type(expected))
                    test.assertEqual(value, expected)
                    if case == 'nested':
                        test.assertEqual([type(x) for x in value['中文']['items']], [int, bool, bool, type(None), str])
                    observed = {'type': type(value).__name__, 'value': value}
                row['return'] = observed
                row['value_identity_by_layer'] = {}
                for layer in ('V1', 'Bridge', 'Adapter', 'Functions'):
                    test.assertIs(self.active['returns'][layer], value)
                    row['value_identity_by_layer'][layer] = id(self.active['returns'][layer])
                test.assertIs(self.active['returns']['API'], result)
                test.assertIs(self.active['returns']['Envelope']['native_read']['value'], value)
                row['api_value_object_id'] = id(value)
                row.update(self.route_evidence(['API', 'Functions', 'Adapter', 'Bridge', 'V1']))
            test.assertEqual(self.active['json_loads_calls'], 0 if kind in ('missing', 'UnicodeDecodeError') else 1)
            test.assertFalse(self.fixture_paths['missing'].exists())
            row['status'] = 'PASS'
        finally:
            self.checkpoint('after_api_case_' + case)
            self.active = None

    def gate(self, test):
        if self.scenario == 'cache_conflict':
            previous = sys.path[:]
            try:
                sys.path.insert(0, str(self.root / 'native'))
                module = importlib.import_module('m01_photography')
            finally:
                sys.path[:] = previous
            self.environment['external_preload'] = {'module': module.__name__, 'file': module.__file__,
                                                    'sha256': sha(Path(module.__file__)),
                                                    'note': 'Real same-directory module, not owned by bridge; no Reader call'}
            self.checkpoint('after_real_external_cache_preload')
        row = {'case': self.scenario, 'mode': self.mode, 'status': 'ERROR'}
        self.rows.append(row)
        try:
            try:
                self.invoke('nested')
            except NativeReadBlocked as error:
                test.assertIs(type(error), NativeReadBlocked)
                test.assertIn(GATES[self.scenario], error.report['blockers'])
                test.assertIsNone(error.__cause__)
                test.assertEqual(error.report['native_read_calls'], 0)
                test.assertFalse(error.report['eligible_for_native_execution'])
                row.update(exception=describe_error(error), bridge_report=error.report)
                row.update(self.route_evidence(['API', 'Functions', 'Adapter', 'Bridge'], error))
                test.assertEqual(self.active['json_loads_calls'], 0)
                test.assertNotIn('m01_data_R02', sys.modules)
                row['status'] = 'PASS'
            else:
                test.fail('Blocked Reader incorrectly returned success')
        finally:
            self.checkpoint('after_gate_' + self.scenario)
            self.active = None

    def run_children(self):
        for scenario in GATES:
            target = self.root / 'gates' / scenario
            flags = ['-B'] + (['-O'] if sys.flags.optimize else [])
            command = [sys.executable, *flags, str(Path(__file__).resolve()), '--source', str(self.source),
                       '--evidence', str(target), '--scenario', scenario]
            started = now()
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            stdout, stderr = process.communicate(timeout=60)
            log = stdout + stderr
            (target / 'reports/process.log').write_bytes(log)
            child = json.loads((target / 'reports/result.json').read_text(encoding='utf-8'))
            self.children.append({'scenario': scenario, 'command': command, 'pid': process.pid,
                                  'started_at': started, 'ended_at': now(), 'exit_code': process.returncode,
                                  'log_sha256': hashlib.sha256(log).hexdigest(), 'result': child})
            if process.returncode or child['status'] != 'PASS':
                raise AssertionError('CHILD_GATE_FAILED_STOP: ' + scenario)


class Semantics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if RUN is None:
            raise unittest.SkipTest('Explicit --source and new --evidence required; no automatic V1 discovery')


def semantic_method(index):
    def test(self):
        RUN.semantic(self, index)
    return test


for _index, (_name, _, _, _) in enumerate(VECTORS):
    setattr(Semantics, 'test_%02d_%s' % (_index + 1, _name), semantic_method(_index))


class Gate(unittest.TestCase):
    def test_real_api_bridge_blocker(self):
        if RUN is None:
            self.skipTest('Explicit scenario process required')
        RUN.gate(self)


def main():
    global RUN, api, NativeReadBlocked
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--scenario', choices=['suite', *GATES], default='suite')
    args = parser.parse_args()
    # Standalone test bootstrap only; never changes system/Python environment or production code.
    sys.path[:0] = [str(CODE), str(CODE / 'src')]
    RUN = Experiment(args.source.resolve(strict=True), args.evidence.resolve(), args.scenario)
    import api as api_module
    from ecommerce_visual.adapters.legacy.detail.native_read_bridge import NativeReadBlocked as Blocked, SOURCE_PINS
    api, NativeReadBlocked = api_module, Blocked
    if dict(SOURCE_PINS) != PINS:
        raise RuntimeError('CURRENT_BRIDGE_PINS_DIFFER')
    previous_cwd = Path.cwd()
    os.chdir(RUN.root / 'work')
    result = None
    status = 'ERROR'
    try:
        RUN.start_observing()
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(Semantics if args.scenario == 'suite' else Gate)
        result = unittest.TextTestRunner(verbosity=2, failfast=True).run(suite)
        status = 'PASS' if result.wasSuccessful() else 'FAIL'
        if status == 'PASS' and args.scenario == 'suite':
            if len(RUN.imports) != 3 or not all(row['via_real_bridge'] for row in RUN.imports):
                raise AssertionError('THREE_BRIDGE_NATIVE_IMPORTS_REQUIRED')
            RUN.run_children()
        return 0 if status == 'PASS' else 1
    finally:
        sys.settrace(RUN.previous_trace)
        error = sys.exception()
        if error is not None:
            status = 'ERROR'
        try:
            RUN.checkpoint('run_finally')
        except (AssertionError, OSError) as final_error:
            status = 'ERROR'
            error = final_error
            raise
        finally:
            report = {'status': status, 'mode': RUN.mode, 'scenario': RUN.scenario,
                      'environment': RUN.environment, 'started_at': RUN.started, 'ended_at': now(),
                      'duration_seconds': time.monotonic() - RUN.clock, 'source_root': str(RUN.source),
                      'copies': RUN.copies, 'baseline': RUN.baseline, 'imports': RUN.imports,
                      'cases': RUN.rows, 'children': RUN.children,
                      'tests': None if result is None else {'total': result.testsRun,
                          'PASS': result.testsRun - len(result.failures) - len(result.errors) - len(result.skipped),
                          'FAIL': len(result.failures), 'ERROR': len(result.errors), 'SKIP': len(result.skipped)},
                      'unhandled_error': None if error is None else describe_error(error),
                      'pillow_missing_simulation': {'status': 'NOT_TESTED',
                          'reason': 'No uninstall, environment replacement, or isolated mode hiding user Pillow'},
                      'other_static_blockers_not_executed': ['PILLOW_DEPENDENCY_MISSING', 'NATIVE_IMPORT_FAILED',
                          'SOURCE_OUTSIDE_CANDIDATE_ROOT (reported as SOURCE_UNVERIFIED/reason)',
                          'IMPORT_ORIGIN_MISMATCH', 'NATIVE_DEPENDENCY_IDENTITY_MISMATCH']}
            save(RUN.root / 'reports/result.json', report)
            save(RUN.root / 'reports/checkpoints.json', RUN.checkpoints)
            own_reports = {'result.json', 'checkpoints.json'}
            if set(f.name for f in (RUN.root / 'reports').iterdir()) != own_reports:
                raise AssertionError('UNDECLARED_REPORT_FILE')
            manifest = [{'path': f.relative_to(RUN.root).as_posix(), 'bytes': f.stat().st_size, 'sha256': sha(f)}
                        for f in sorted(RUN.root.rglob('*')) if f.is_file()]
            save(RUN.root / 'reports/manifest.json', {'self_excluded': 'reports/manifest.json', 'files': manifest})
            os.chdir(previous_cwd)


if __name__ == '__main__':
    raise SystemExit(main())
