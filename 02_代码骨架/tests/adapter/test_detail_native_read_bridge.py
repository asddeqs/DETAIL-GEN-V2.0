"""02D-1C real bridge tests; explicit CLI source and evidence roots."""
import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import shutil
import sys
import unittest

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
from ecommerce_visual.adapters.legacy.detail.native_read_bridge import NativeReadBlocked, NativeReadBridge, SOURCE_PINS

ROOT = None
REPORT = {'semantics': [], 'gates': [], 'tests': [], 'protection': []}
VECTORS = [
    ('nested', '{"中文":{"items":[1,true,false,null,"文本"]}}'.encode(), {'中文': {'items': [1, True, False, None, '文本']}}),
    ('duplicate', b'{"x":1,"x":2}', 'duplicate'),
    ('nested_duplicate', b'{"outer":{"x":1,"x":2}}', 'duplicate'),
    ('nan', b'NaN', 'constant'),
    ('infinity', b'Infinity', 'constant'),
    ('negative_infinity', b'-Infinity', 'constant'),
    ('exponent', b'1e999', 'inf'),
    ('bom', b'\xef\xbb\xbf{"bom":true}', {'bom': True}),
    ('invalid_utf8', b'{"x":"\xff"}', UnicodeDecodeError),
    ('syntax', b'{"x":}', json.JSONDecodeError),
    ('root_list', b'[1,"x",true,null]', [1, 'x', True, None]),
    ('root_string', b'"text"', 'text'),
    ('root_integer', b'42', 42),
    ('root_float', b'1.25', 1.25),
    ('root_bool', b'true', True),
    ('root_null', b'null', None),
    ('missing', None, FileNotFoundError),
]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def snapshot(root):
    return {p.relative_to(root).as_posix(): sha(p) for p in sorted(root.rglob('*')) if p.is_file()}

def error_record(error):
    cause = error.__cause__
    return {'type': type(error).__module__ + '.' + type(error).__qualname__, 'message': str(error),
            'cause': None if cause is None else {'type': type(cause).__module__ + '.' + type(cause).__qualname__, 'message': str(cause)}}

class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if ROOT is None:
            raise unittest.SkipTest('Explicit --source and --evidence required; no guessed V1 root')

    def setUp(self):
        self.bridge = NativeReadBridge(ROOT / 'native')
        self.before = snapshot(ROOT)
        self.search_path = sys.path[:]
        self.bytecode = sys.dont_write_bytecode

    def tearDown(self):
        after = snapshot(ROOT)
        REPORT['protection'].append({'test': self.id(), 'before': self.before, 'after': after, 'unchanged': after == self.before})
        self.assertEqual(after, self.before, 'Unexpected file creation or SHA change')
        self.assertEqual(sys.path, self.search_path)
        self.assertEqual(sys.dont_write_bytecode, self.bytecode)

class NativeReaderSemanticTests(BridgeTests):
    def semantic(self, index):
        name, _, expected = VECTORS[index]
        path = ROOT / 'inputs' / (name + '.json')
        row = {'case': name, 'input': str(path), 'status': 'FAIL'}
        REPORT['semantics'].append(row)
        expects_error = expected in ('duplicate', 'constant') if isinstance(expected, str) else isinstance(expected, type)
        if expects_error:
            with self.assertRaises(Exception) as caught:
                self.bridge.read_native(path)
            error = caught.exception
            row['exception'] = error_record(error)
            self.assertIs(type(error), sys.modules['m01_data_R02'].DataError)
            if expected == 'duplicate':
                self.assertEqual(str(error), 'Duplicate JSON key: x')
                self.assertIsNone(error.__cause__)
            elif expected == 'constant':
                self.assertEqual(str(error), 'Non-finite JSON')
                self.assertIsNone(error.__cause__)
            else:
                self.assertEqual(str(error), 'JSON_READ: ' + str(path))
                self.assertIs(type(error.__cause__), expected)
            self.assertNotIsInstance(error, NativeReadBlocked)
        else:
            value = self.bridge.read_native(path)
            row.update(exception=None, return_type=type(value).__name__)
            row['return'] = repr(value) if expected == 'inf' else value
            if expected == 'inf':
                self.assertIs(type(value), float)
                self.assertTrue(math.isinf(value) and value > 0)
            else:
                self.assertIs(type(value), type(expected))
                self.assertEqual(value, expected)
                if name == 'nested':
                    self.assertEqual([type(x) for x in value['中文']['items']], [int, bool, bool, type(None), str])
        self.assertEqual(self.bridge.preflight()['native_read_calls'], 1)
        self.assertFalse((ROOT / 'inputs' / 'missing.json').exists())
        row['status'] = 'PASS'

def semantic_test(index):
    def test(self):
        self.semantic(index)
    return test

for _index, (_name, _, _) in enumerate(VECTORS):
    setattr(NativeReaderSemanticTests, 'test_' + _name, semantic_test(_index))

class NativeBridgeGateTests(BridgeTests):
    def blocked(self, root, token):
        bridge = NativeReadBridge(root)
        with self.assertRaises(NativeReadBlocked) as caught:
            bridge.read_native(ROOT / 'inputs' / 'nested.json')
        report = caught.exception.report
        self.assertTrue(any(token in reason for reason in report['blockers']), report)
        self.assertEqual(report['native_read_calls'], 0)
        REPORT['gates'].append({'test': self.id(), 'report': report})

    def test_missing_source(self):
        self.blocked(ROOT / 'negative' / 'missing', 'SOURCE_UNVERIFIED')

    def test_wrong_sha(self):
        self.blocked(ROOT / 'negative' / 'wrong_sha', 'SOURCE_SHA_MISMATCH')

    def test_unverified_bytecode(self):
        self.blocked(ROOT / 'negative' / 'bytecode', 'UNVERIFIED_BYTECODE_CACHE')

    def test_other_root_cache_conflict(self):
        self.bridge.read_native(ROOT / 'inputs' / 'nested.json')
        self.blocked(ROOT / 'negative' / 'other_root', 'MODULE_CACHE_CONFLICT')

    def test_real_foreign_module_same_origin_conflict(self):
        self.bridge.read_native(ROOT / 'inputs' / 'nested.json')
        for name in ('m01_photography', 'm01_photography_R02', 'm01_data_R02'):
            original = sys.modules[name]
            spec = importlib.util.spec_from_file_location(name, ROOT / 'native' / (name + '.py'))
            foreign = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(foreign)  # Entire real V1 module, never a stub/Mock.
            sys.modules[name] = foreign
            try:
                self.blocked(ROOT / 'native', 'MODULE_CACHE_CONFLICT: ' + name)
                self.assertIs(sys.modules[name], foreign)
            finally:
                sys.modules[name] = original

    def test_import_origin_reuse_and_runtime_restoration(self):
        self.bridge.read_native(ROOT / 'inputs' / 'nested.json')
        original = {name: sys.modules[name] for name in ('m01_data_R02', 'm01_photography_R02', 'm01_photography')}
        second = NativeReadBridge(ROOT / 'native')
        second.read_native(ROOT / 'inputs' / 'nested.json')
        for name, module in original.items():
            self.assertIs(sys.modules[name], module)
            self.assertEqual(Path(module.__file__).resolve(), ROOT / 'native' / (name + '.py'))
            self.assertEqual(sha(Path(module.__file__)), SOURCE_PINS[name + '.py'])
        report = second.preflight()
        self.assertTrue(report['native_imported'])
        self.assertEqual(report['status'], 'READY_FOR_IMPORT')
        self.assertEqual(report['authority_status'], 'BLOCKED_AUTHORITY_UNVERIFIED')
        self.assertEqual(report['strict_json_equivalence'], 'NOT_TESTED')

    def test_source_pins_immutable(self):
        with self.assertRaises(TypeError):
            SOURCE_PINS['m01_data_R02.py'] = '0' * 64

    def test_invalid_root(self):
        with self.assertRaises(ValueError):
            NativeReadBridge('')
        with self.assertRaises(ValueError):
            NativeReadBridge(ROOT / 'inputs' / 'nested.json')
        with self.assertRaises(FileNotFoundError):
            NativeReadBridge(ROOT / 'absent_directory')

class RecordingResult(unittest.TextTestResult):
    def addSuccess(self, test):
        super().addSuccess(test)
        REPORT['tests'].append({'test': test.id(), 'status': 'PASS'})

    def addFailure(self, test, err):
        super().addFailure(test, err)
        REPORT['tests'].append({'test': test.id(), 'status': 'FAIL', 'traceback': self._exc_info_to_string(err, test)})
        self.stop()

    def addError(self, test, err):
        super().addError(test, err)
        REPORT['tests'].append({'test': test.id(), 'status': 'ERROR', 'traceback': self._exc_info_to_string(err, test)})
        self.stop()

def main():
    global ROOT
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    args = parser.parse_args()
    if not sys.dont_write_bytecode or sys.flags.isolated:
        parser.error('Use approved -B or -B -O without -I')
    mode = 'optimized' if sys.flags.optimize else 'normal'
    evidence = args.evidence.resolve()
    ROOT = evidence / mode
    ROOT.mkdir(parents=True, exist_ok=False)
    for part in ('native', 'inputs', 'negative', 'work'):
        (ROOT / part).mkdir()
    source = args.source.resolve(strict=True)
    source_before = {str(source / name): sha(source / name) for name in SOURCE_PINS}
    for name, pin in SOURCE_PINS.items():
        if source_before[str(source / name)] != pin:
            raise RuntimeError('Source SHA mismatch: ' + name)
        shutil.copyfile(source / name, ROOT / 'native' / name)
        if sha(ROOT / 'native' / name) != pin:
            raise RuntimeError('Copy SHA mismatch: ' + name)
    for name, raw, _ in VECTORS:
        if raw is not None:
            (ROOT / 'inputs' / (name + '.json')).write_bytes(raw)
    for negative in ('missing', 'wrong_sha', 'other_root', 'bytecode'):
        target = ROOT / 'negative' / negative
        target.mkdir()
        for name in SOURCE_PINS:
            if negative == 'missing' and name == 'm01_data_R02.py':
                continue
            shutil.copyfile(ROOT / 'native' / name, target / name)
        if negative == 'wrong_sha':
            (target / 'm01_data_R02.py').write_bytes(b'raise RuntimeError("MUST_NOT_EXECUTE")\n')
        if negative == 'bytecode':
            cache = Path(importlib.util.cache_from_source(str(target / 'm01_data_R02.py')))
            cache.parent.mkdir()
            cache.write_bytes(b'UNVERIFIED_FIXTURE_NOT_EXECUTABLE')
    REPORT.update(mode=mode, runtime={'executable': sys.executable, 'version': sys.version, 'optimize': sys.flags.optimize,
                                    'bytecode_disabled': sys.dont_write_bytecode},
                  source_before=source_before, baseline=snapshot(ROOT))
    suite = unittest.TestSuite()
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(NativeReaderSemanticTests))
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(NativeBridgeGateTests))
    result = unittest.TextTestRunner(verbosity=2, resultclass=RecordingResult, failfast=True).run(suite)
    import PIL
    from PIL import Image
    REPORT['pillow'] = {'version': PIL.__version__, 'pil_file': PIL.__file__, 'image_file': Image.__file__, 'core_file': Image.core.__file__}
    REPORT['imports'] = [{'name': name, 'file': sys.modules[name].__file__, 'sha256': sha(Path(sys.modules[name].__file__))}
                         for name in ('m01_data_R02', 'm01_photography_R02', 'm01_photography') if name in sys.modules]
    REPORT['source_after'] = {path: sha(Path(path)) for path in source_before}
    REPORT['after'] = snapshot(ROOT)
    REPORT['unchanged'] = REPORT['baseline'] == REPORT['after'] and REPORT['source_before'] == REPORT['source_after']
    REPORT['status'] = 'PASS' if result.wasSuccessful() and REPORT['unchanged'] else 'FAIL'
    with (evidence / (mode + '_tests.json')).open('x', encoding='utf-8') as stream:
        json.dump(REPORT, stream, ensure_ascii=False, indent=2, allow_nan=False)
    return 0 if REPORT['status'] == 'PASS' else 1

if __name__ == '__main__':
    raise SystemExit(main())
