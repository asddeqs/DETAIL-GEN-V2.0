"""Explicit standalone real-V1 Reader experiment; no automatic test discovery execution."""
import argparse
import ast
import hashlib
import importlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import platform
import site
import sys
import traceback
from datetime import datetime, timezone

PINS = {
    'm01_data_R02.py': '9a8b111ff7f2d45f975e7d376cc15f6e35020849628e927218b2ca49da222296',
    'm01_photography_R02.py': 'f1ca218beaa7598133c7d0977a24d1491c1a92065ec4cf843d83d3b36a760d6e',
    'm01_photography.py': '95212a12b1d1c063c1a622b4d237b34b6abed66907d3d5f22828383aac5b5a03',
}
# Literal independent fixtures and expected values; no replacement JSON parser.
CASES = [
    ('nested', '{"中文":{"items":[1,true,false,null,"文本"]}}'.encode(), 'value', {'中文': {'items': [1, True, False, None, '文本']}}),
    ('duplicate', b'{"x":1,"x":2}', 'duplicate', None),
    ('nested_duplicate', b'{"outer":{"x":1,"x":2}}', 'duplicate', None),
    ('nan', b'NaN', 'constant', None),
    ('infinity', b'Infinity', 'constant', None),
    ('negative_infinity', b'-Infinity', 'constant', None),
    ('exponent', b'1e999', 'inf', None),
    ('bom', b'\xef\xbb\xbf{"bom":true}', 'value', {'bom': True}),
    ('invalid_utf8', b'{"x":"\xff"}', 'UnicodeDecodeError', None),
    ('syntax', b'{"x":}', 'JSONDecodeError', None),
    ('root_list', b'[1,"x",true,null]', 'value', [1, 'x', True, None]),
    ('root_string', b'"text"', 'value', 'text'),
    ('root_integer', b'42', 'value', 42),
    ('root_float', b'1.25', 'value', 1.25),
    ('root_bool', b'true', 'value', True),
    ('root_null', b'null', 'value', None),
    ('missing', None, 'FileNotFoundError', None),
]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    # Reports only; refuse to overwrite evidence from a previous invocation.
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)


def snapshot(source, artifact, project):
    files = {str(source / name): sha(source / name) for name in PINS}
    for relative in ('src/ecommerce_visual/adapters/legacy/detail/native_read_bridge.py',
                     'tests/adapter/test_detail_native_read_bridge.py'):
        path = project / '02_代码骨架' / relative
        files[str(path)] = sha(path)
    files[str(Path(__file__).resolve())] = sha(Path(__file__).resolve())
    directories = []
    for path in sorted(artifact.rglob('*')):
        relative = path.relative_to(artifact)
        if relative.parts[0] == 'reports':
            continue
        if path.is_symlink():
            raise RuntimeError('Unexpected symlink: ' + str(path))
        if path.is_file():
            files[str(path)] = sha(path)
        elif path.is_dir():
            directories.append(relative.as_posix())
    return {'files': files, 'directories': directories}


def prepare(source, artifact, project):
    for part in ('native', 'inputs', 'work'):
        (artifact / part).mkdir(exist_ok=False)
    (artifact / 'reports').mkdir(exist_ok=True)
    records = []
    for name, expected in PINS.items():
        path = source / name
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise RuntimeError('SOURCE_SHA_MISMATCH: ' + name)
        tree = ast.parse(raw.decode('utf-8-sig'), filename=name)
        record = {'name': name, 'source': str(path), 'bytes': len(raw), 'sha256': expected,
                  'top_level': [], 'defaults_decorators': []}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                record['defaults_decorators'].append({
                    'function': node.name, 'line': node.lineno,
                    'defaults': [ast.unparse(x) for x in node.args.defaults + [x for x in node.args.kw_defaults if x is not None]],
                    'decorators': [ast.unparse(x) for x in node.decorator_list]})
            else:
                record['top_level'].append({'line': node.lineno, 'code': ast.unparse(node)})
        target = artifact / 'native' / name
        with target.open('xb') as stream:
            stream.write(raw)
        record['copy'] = str(target)
        record['copy_sha256'] = sha(target)
        if record['copy_sha256'] != expected or sha(path) != expected:
            raise RuntimeError('COPY_OR_SOURCE_CHANGED: ' + name)
        records.append(record)
    for name, raw, _, _ in CASES:
        if raw is not None:
            with (artifact / 'inputs' / (name + '.json')).open('xb') as stream:
                stream.write(raw)
    save(artifact / 'reports' / '02D1B_prepare.json', {'sources': records, 'baseline': snapshot(source, artifact, project)})
    print('PREPARED: 3 exact copies, 16 fixtures; review top-level statements before --run')


def describe_error(error):
    return {'type': type(error).__module__ + '.' + type(error).__qualname__,
            'message': str(error), 'cause': None if error.__cause__ is None else {
                'type': type(error.__cause__).__module__ + '.' + type(error.__cause__).__qualname__,
                'message': str(error.__cause__)}}


def observe(value):
    if type(value) is float and not math.isfinite(value):
        return {'type': 'float', 'repr': repr(value), 'isinf': math.isinf(value)}
    return {'type': type(value).__name__, 'value': value}


def run(source, artifact, project):
    mode = 'optimized' if sys.flags.optimize else 'normal'
    output = artifact / 'reports' / ('02D1B_' + mode + '.json')
    if output.exists():
        raise RuntimeError('Report already exists; do not overwrite')
    baseline = json.loads((artifact / 'reports' / '02D1B_prepare.json').read_text(encoding='utf-8'))['baseline']
    result = {'mode': mode, 'status': 'FAIL', 'started_utc': datetime.now(timezone.utc).isoformat(),
              'environment': {'executable': sys.executable, 'version': sys.version, 'architecture': platform.machine(),
                              'python_sha256': sha(Path(sys.executable)), 'optimize': sys.flags.optimize,
                              'isolated': sys.flags.isolated, 'bytecode_disabled': sys.dont_write_bytecode,
                              'user_site': site.getusersitepackages()},
              'imports': [], 'cases': [], 'checkpoints': [], 'native_read_calls': 0}

    def check(label):
        current = snapshot(source, artifact, project)
        delta = [p for p in sorted(set(current['files']) | set(baseline['files']))
                 if current['files'].get(p) != baseline['files'].get(p)]
        ok = current == baseline
        result['checkpoints'].append({'label': label, 'unchanged': ok, 'changed_paths': delta, 'snapshot': current})
        if not ok:
            raise RuntimeError('UNEXPECTED_FILES_OR_SHA_CHANGE: ' + label)

    try:
        if not sys.dont_write_bytecode or sys.flags.isolated:
            raise RuntimeError('Use approved -B without -I')
        if Path.cwd().resolve() != artifact / 'work':
            raise RuntimeError('Independent work directory required')
        check('before_import')
        result['environment']['pillow_distribution'] = importlib.metadata.version('Pillow')
        import PIL
        from PIL import Image
        user_site = Path(site.getusersitepackages()).resolve()
        for file in (PIL.__file__, Image.__file__, Image.core.__file__):
            if not Path(file).resolve().is_relative_to(user_site):
                raise RuntimeError('Pillow not from existing user installation')
        result['environment']['pillow'] = {'version': PIL.__version__, 'pil_file': PIL.__file__,
            'image_file': Image.__file__, 'core_file': Image.core.__file__,
            'files_sha256': {str(p): sha(Path(p)) for p in (PIL.__file__, Image.__file__, Image.core.__file__)}}
        check('after_pillow_import')
        native = artifact / 'native'
        # Explicitly select only the approved V1 test copies; Pillow retains normal user-site discovery.
        sys.path.insert(0, str(native))
        for name, expected in PINS.items():
            if sha(native / name) != expected:
                raise RuntimeError('COPY_PIN_MISMATCH: ' + name)
        for name in ('m01_photography', 'm01_photography_R02', 'm01_data_R02'):
            if name in sys.modules:
                raise RuntimeError('Native module unexpectedly preloaded')
            module = importlib.import_module(name)
            actual = Path(module.__file__).resolve()
            if actual != native / (name + '.py') or sha(actual) != PINS[name + '.py']:
                raise RuntimeError('IMPORT_ORIGIN_MISMATCH: ' + name)
            result['imports'].append({'module': name, 'file': str(actual), 'sha256': sha(actual)})
            check('after_import_' + name)
        reader = sys.modules['m01_data_R02']
        for name, _, kind, expected in CASES:
            path = artifact / 'inputs' / (name + '.json')
            row = {'case': name, 'input': str(path), 'expectation': kind, 'status': 'FAIL'}
            try:
                result['native_read_calls'] += 1
                value = reader.read(path)
            except Exception as error:
                row['exception'] = describe_error(error)
                cause = error.__cause__
                if kind == 'duplicate':
                    ok = type(error) is reader.DataError and str(error) == 'Duplicate JSON key: x' and cause is None
                elif kind == 'constant':
                    ok = type(error) is reader.DataError and str(error) == 'Non-finite JSON' and cause is None
                else:
                    cause_type = {'UnicodeDecodeError': UnicodeDecodeError, 'JSONDecodeError': json.JSONDecodeError,
                                  'FileNotFoundError': FileNotFoundError}.get(kind)
                    ok = cause_type is not None and type(error) is reader.DataError and type(cause) is cause_type and str(error) == 'JSON_READ: ' + str(path)
            else:
                row['return'] = observe(value)
                row['exception'] = None
                ok = (type(value) is float and math.isinf(value) and value > 0) if kind == 'inf' else (
                    kind == 'value' and type(value) is type(expected) and value == expected)
                if name == 'nested' and ok:
                    items = value['中文']['items']
                    ok = [type(x) for x in items] == [int, bool, bool, type(None), str]
            row['status'] = 'PASS' if ok else 'FAIL'
            result['cases'].append(row)
            check('after_read_' + name)
            if not ok:
                raise RuntimeError('SEMANTIC_MISMATCH: ' + name)
        result['status'] = 'PASS'
    except Exception as error:
        result['failure'] = describe_error(error)
        result['traceback'] = traceback.format_exc()
    finally:
        try:
            check('finally')
        except Exception as error:
            result['status'] = 'FAIL'
            result['final_check_error'] = describe_error(error)
        save(output, result)
    print(json.dumps({'mode': mode, 'status': result['status'], 'read_calls': result['native_read_calls'],
                      'passed': sum(r['status'] == 'PASS' for r in result['cases']), 'report': str(output)}, ensure_ascii=True))
    return 0 if result['status'] == 'PASS' else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--artifact', type=Path, required=True)
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--prepare', action='store_true')
    args = parser.parse_args()
    source, artifact, project = (p.resolve() for p in (args.source, args.artifact, args.project))
    if args.prepare:
        prepare(source, artifact, project)
        return 0
    return run(source, artifact, project)


if __name__ == '__main__':
    raise SystemExit(main())
