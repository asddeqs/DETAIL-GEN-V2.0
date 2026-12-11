"""Edge61 C02 candidate admission. No browser/engine execution on import.

Origin: R08-E owner-authorized implementation. Trust starts at a caller-pinned
manifest digest and external approval reference, never a manifest trusting itself.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import ast
import ctypes
import os
import hashlib
import json
from pathlib import Path
import stat
import subprocess

from ecommerce_visual.adapters.legacy.main.runtime_binding import RuntimeBinding, FILES
from ecommerce_visual.adapters.legacy.main.source_pins import SOURCE_PINS

ENGINE_ID = "MAIN-GEN-EDGE61-C02"
VERSION = "0.2.0-candidate"
CONTRACT_ID = "MAIN-EDGE61-CONTRACT-C02"
PROFILE_ID = "G2-06-A-EDGE61-C01"
BASE_PINS = {p.relative_path: p.expected_sha256 for p in SOURCE_PINS if p.root_kind == "source"}
CHANGES = (
    (b'profile_id="G2-06-A-R02"', b'profile_id="G2-06-A-EDGE61-C01"'),
    (b'browser_version="158.0.4370.45"', b'browser_version="158.0.4370.61"'),
    (b'browser_sha256="7b8f341751a1b3ccf73858cf5a5813616976b849748ea3ac6fc796cd93516c0f"',
     b'browser_sha256="a650903e4105d1524e5e71aa19a38879699a803e9393bb60be5a5238c5ed85bd"'),
)


C02_ENGINE_PINS = {'api.py': 'e0c630c2624b2bc682c42457af7c942b8e331a37750812a099fddaf6040684ee', 'functions.py': '76fb0209f2e7314ebd204bc199a020a3237bd759e6f90bbe05ad7ea4a2a475b6', 'modules/template_io.py': 'c0f1e4fd3b9b29df1fe417e4b27c4988c1b20d08d4341a9b3d767bf252727bba', 'modules/image_fill.py': '47d124a4726ff42c14bc3229bbeff15daf408f68f572be1947cf4bc1e673297b', 'modules/text_fill.py': 'abd732501cf1e498eff897ecfe5cd712320d2278ee82bd6037b16abfa207b309', 'modules/composition.py': 'd97b3ce0f76eeaab00ac86c2c087830e8f97d1524f3810b4917795fce52e8b57', 'modules/browser_render.py': 'bf922d4df54ea34ff86d33775dc3ec3971b38906ada6bb61e3b99fa403d5eb88', 'modules/png_output.py': 'e6398e03714190a480ecf4f0268da6f8c9c2320e5ecb0a26b63921a10fead30d'}
C01_ENGINE_PINS = {'api.py': 'e0c630c2624b2bc682c42457af7c942b8e331a37750812a099fddaf6040684ee', 'functions.py': 'bd8378b67914d35f45f6a50879d48f71436a86e4da6accba318be085defd0b30', 'modules/template_io.py': 'c0f1e4fd3b9b29df1fe417e4b27c4988c1b20d08d4341a9b3d767bf252727bba', 'modules/image_fill.py': '47d124a4726ff42c14bc3229bbeff15daf408f68f572be1947cf4bc1e673297b', 'modules/text_fill.py': 'abd732501cf1e498eff897ecfe5cd712320d2278ee82bd6037b16abfa207b309', 'modules/composition.py': 'd97b3ce0f76eeaab00ac86c2c087830e8f97d1524f3810b4917795fce52e8b57', 'modules/browser_render.py': 'a319c174bcbd72819c40d2de61c15a1ab26d762b1dc62e04294db70b1d38ca5f', 'modules/png_output.py': 'e6398e03714190a480ecf4f0268da6f8c9c2320e5ecb0a26b63921a10fead30d'}


class Edge61Error(RuntimeError):
    def __init__(self, code, reason, evidence=None):
        self.code, self.evidence = code, evidence
        super().__init__(f"{code}: {reason}")


def require(ok, code, reason):
    if not ok:
        raise Edge61Error(code, reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_file(path):
    path = Path(path)
    require(path.is_absolute(), "PATH_INVALID", "Absolute path required")
    for part in (path, *path.parents):
        try:
            info = part.lstat()
        except OSError as exc:
            raise Edge61Error('RESOURCE_UNAVAILABLE', str(part)) from exc
        require(not (stat.S_ISLNK(info.st_mode) or
                     getattr(info, "st_file_attributes", 0) & 0x400),
                "PATH_ESCAPE", "Symlink/reparse resources forbidden")
    try:
        return path.read_bytes()
    except OSError as exc:
        raise Edge61Error('RESOURCE_UNAVAILABLE', str(path)) from exc


def sha(path):
    return digest(read_file(path))


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "JSON_DUPLICATE_KEY", key)
        result[key] = value
    return result


def decode(raw):
    try:
        return json.loads(raw, object_pairs_hook=_pairs,
                          parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
    except (ValueError, TypeError) as exc:
        raise Edge61Error("JSON_INVALID", str(exc)) from exc


def pinned_json(path, expected):
    raw = read_file(path)
    require(type(expected) is str and len(expected) == 64 and digest(raw) == expected,
            "PIN_MISMATCH", str(path))
    return decode(raw)


def source_profile(raw):
    try:
        tree = ast.parse(raw)
        nodes = [n for n in tree.body if isinstance(n, ast.Assign) and
                 any(isinstance(t, ast.Name) and t.id == "_PROFILE" for t in n.targets)]
        require(len(nodes) == 1 and isinstance(nodes[0].value, ast.Call) and
                isinstance(nodes[0].value.func, ast.Name) and nodes[0].value.func.id == "dict",
                "PROFILE_INVALID", "Single literal _PROFILE required")
        keywords = nodes[0].value.keywords
        require(not nodes[0].value.args and all(k.arg is not None for k in keywords),
                "PROFILE_INVALID", "Literal keyword profile required")
        result = _pairs([(k.arg, ast.literal_eval(k.value)) for k in keywords])
        require(len(result) == 36, "PROFILE_INVALID", "36 fields required")
        return result
    except (SyntaxError, ValueError) as exc:
        raise Edge61Error("PROFILE_INVALID", str(exc)) from exc


@dataclass(frozen=True)
class Contract:
    root: Path
    manifest_sha256: str
    approval_path: Path

    def verify(self):
        return load_contract(self.root, manifest_sha256=self.manifest_sha256,
                             approval_path=self.approval_path)[1]

    def binding(self, *, python, dependency_lock_path):
        data = self.verify()
        manifest, profile = data['manifest'], data['profile']
        require(sha(dependency_lock_path) == manifest['dependency_lock']['sha256'],
                "DEPENDENCY_LOCK_MISMATCH", "Pinned R07 candidate lock required")
        require(sha(python) == manifest['environment']['interpreter_sha256'],
                "PYTHON_SHA_MISMATCH", "Interpreter differs")
        browser = browser_identity(profile)
        binding = RuntimeBinding(str(self.root), str(python), tuple(manifest['source_pins'].items()),
                                 manifest['environment']['interpreter_sha256'],
                                 profile['browser_executable'], profile['browser_sha256'],
                                 json.dumps(profile, allow_nan=False),
                                 json.dumps({'manifest_sha256': self.manifest_sha256,
                                             'approval': manifest['development_approval']}), VERSION)
        verified = binding.verify()
        return binding, verified, browser


def load_contract(root, *, manifest_sha256, approval_path):
    root = Path(root)
    require(root.is_absolute() and root.is_dir() and "portable_review" not in root.parts,
            "RUNTIME_ROOT_INVALID", str(root))
    manifest = pinned_json(root / 'compatibility_manifest.json', manifest_sha256)
    require(type(manifest) is dict, 'MANIFEST_INVALID', 'Object required')
    required_keys = {'schema','engine_id','version','contract_id','profile_id','source_origin',
                     'original_source_pins','source_pins','adapter_pins','profile_sha256',
                     'allowed_profile_changes','development_approval','dependency_lock',
                     'environment','technical_asset_approval','runtime_authorization','status',
                     'candidate_revision','repair_approval','execution_state_policy','c01_source_pins','approved_observer_delta','observation_policy'}
    require(set(manifest) == required_keys, 'MANIFEST_INVALID', 'Exact candidate manifest fields required')
    for name in ('source_origin','environment','dependency_lock','development_approval','technical_asset_approval'):
        require(type(manifest[name]) is dict, 'MANIFEST_INVALID', name)
    for name in ('dependency_lock','development_approval','technical_asset_approval'):
        require(type(manifest[name].get('ref')) is str and bool(manifest[name]['ref']) and
                type(manifest[name].get('sha256')) is str and len(manifest[name]['sha256']) == 64,
                'MANIFEST_INVALID', name + ' reference/pin required')
    require(manifest['runtime_authorization'] == 'SEPARATE_INDEPENDENT_REVIEW_AND_OWNER_GRANT_REQUIRED' and
            manifest['status'] == 'CANDIDATE_NOT_INTEGRATION_APPROVED',
            'MANIFEST_INVALID', 'No implicit runtime/release admission')
    adapter_names = {'main_edge61_contract.py','main_edge61_bridge.py','main_edge61_supervisor.py','main_edge61_state.py','main_edge61_job_observer.py'}
    require(type(manifest.get('adapter_pins')) is dict and set(manifest['adapter_pins']) == adapter_names,
            'ADAPTER_SET_INVALID', 'Five independently pinned candidate adapters/state modules required')
    for name in adapter_names:
        require(sha(Path(__file__).resolve().parent / name) == manifest['adapter_pins'][name],
                'ADAPTER_SHA_MISMATCH', name)
    require(all(manifest.get(k) == v for k, v in
                {'engine_id': ENGINE_ID, 'version': VERSION, 'contract_id': CONTRACT_ID,
                 'profile_id': PROFILE_ID, 'schema': 'main-edge61-candidate-manifest/2'}.items()),
            "CONTRACT_VERSION_MISMATCH", "Exact candidate identities required")
    require(type(manifest.get('source_pins')) is dict, 'SOURCE_SET_INVALID', 'Pin mapping required')
    require(manifest.get('original_source_pins') == BASE_PINS and
            set(manifest.get('source_pins', {})) == set(FILES),
            "SOURCE_SET_INVALID", "Original and candidate eight-file sets required")
    require(manifest.get('allowed_profile_changes') ==
            ['profile_id', 'browser_version', 'browser_sha256'],
            "DIFF_SCOPE_INVALID", "Only three profile changes authorized")
    entries = list(root.rglob('*'))
    require(not any(p.is_symlink() or getattr(p.lstat(), 'st_file_attributes', 0) & 0x400 for p in entries),
            'PATH_ESCAPE', 'Reparse resources forbidden')
    actual_files = {p.relative_to(root).as_posix() for p in entries if p.is_file()}
    require(actual_files == set(FILES) | {'profile.json', 'compatibility_manifest.json'},
            "SOURCE_SET_INVALID", "Only eight sources and two pinned contract files allowed")
    approval = pinned_json(approval_path, manifest['development_approval']['sha256'])
    require(type(approval) is dict, 'DEVELOPMENT_APPROVAL_INVALID', 'Object required')
    require(all(type(approval.get(k)) is type(v) and approval.get(k) == v for k, v in
                {'engine_id': ENGINE_ID, 'version': VERSION, 'contract_id': CONTRACT_ID,
                 'profile_id': PROFILE_ID, 'scope': 'CANDIDATE_DEVELOPMENT_ONLY',
                 'allow_browser': False, 'allow_real_engine': False, 'allow_png': False,
                 'allow_production': False}.items()),
            "DEVELOPMENT_APPROVAL_INVALID", "Development approval is not runtime approval")
    require(manifest.get('candidate_revision')=='R08-G2-OBSERVER-R01' and
            manifest.get('execution_state_policy')=='MAIN_C01_DURABLE_RUN_GATE_V1',
            'REPAIR_POLICY_MISMATCH','P1/P2 revision and persistent gate required')
    repair=manifest.get('repair_approval',{})
    require(type(repair) is dict and type(repair.get('sha256')) is str,
            'REPAIR_APPROVAL_INVALID','Pinned repair authorization required')
    repair_record=pinned_json(Path(approval_path).parent.parent/'MCS_P01_R08_E3_FIX'/'OWNER_REPAIR_AUTHORIZATION.json',repair['sha256'])
    require(repair_record.get('engine_id')=='MAIN-GEN-EDGE61-C01' and repair_record.get('contract_id')=='MAIN-EDGE61-CONTRACT-C01' and
            repair_record.get('fixes')==['E2-F01','E2-F02'] and
            repair_record.get('allow_browser') is False and repair_record.get('allow_real_engine') is False and
            repair_record.get('allow_png') is False,'REPAIR_APPROVAL_INVALID','Repair scope differs')
    require(manifest['source_pins']==C02_ENGINE_PINS and manifest['c01_source_pins']==C01_ENGINE_PINS,
            'DIFF_SCOPE_INVALID','Fixed independently reviewable C02/C01 bytes required')
    require(manifest['approved_observer_delta']==['functions.py','modules/browser_render.py'],
            'DIFF_SCOPE_INVALID','Only two observer dispatch/client source deltas')
    from .main_edge61_job_observer import policy
    require(manifest['observation_policy']==policy(),'OBSERVER_POLICY_INVALID','Pinned exact observation policy')
    for name in FILES:
        raw=read_file(root/name)
        require(digest(raw)==C02_ENGINE_PINS[name],'SOURCE_SHA_MISMATCH',name)
        if name not in manifest['approved_observer_delta']:
            require(digest(raw)==BASE_PINS[name],'DIFF_SCOPE_INVALID','Six original source files remain byte-identical')
    profile = pinned_json(root / 'profile.json', manifest['profile_sha256'])
    expected = source_profile(read_file(root / 'modules/browser_render.py'))
    require(profile == expected and set(profile) == set(expected) and
            all(type(profile[k]) is type(expected[k]) for k in expected),
            "PROFILE_MISMATCH", "All 36 values and types must match candidate source")
    require(manifest['profile_sha256']=='9b9a336874237fbdb9b87196d6bc7615c32ca1cba7ca7c85eb712564003335e2',
            'PROFILE_MISMATCH','C01 profile bytes must remain frozen')
    contract = Contract(root, manifest_sha256, Path(approval_path))
    return contract, {'manifest': manifest, 'profile': profile}


def browser_identity(profile):
    require(sha(profile['browser_executable']) == profile['browser_sha256'],
            "BROWSER_SHA_MISMATCH", "Browser changed")
    # Read-only signature and file metadata; not an actual running-version claim.
    path = profile['browser_executable'].replace("'", "''")
    script = ("$ErrorActionPreference='Stop';$p='" + path + "';"
              "$s=Get-AuthenticodeSignature -LiteralPath $p;"
              "@{signature=$s.Status.ToString();subject=$s.SignerCertificate.Subject;"
              "file_version=(Get-Item -LiteralPath $p).VersionInfo.FileVersion}|ConvertTo-Json -Compress")
    require(os.name == 'nt', 'BROWSER_SIGNATURE_UNAVAILABLE', 'Windows Authenticode required')
    # A PowerShell 7 parent can export its own module path into Windows PowerShell
    # 5.1. Constrain only THIS child's lookup to the native OS module directory.
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    system_directory = kernel.GetSystemDirectoryW
    system_directory.argtypes = [ctypes.c_wchar_p, ctypes.c_uint]
    system_directory.restype = ctypes.c_uint
    directory = ctypes.create_unicode_buffer(32768)
    length = system_directory(directory, len(directory))
    require(0 < length < len(directory), 'BROWSER_SIGNATURE_UNAVAILABLE', 'Cannot locate native OS PowerShell')
    home = Path(directory.value) / 'WindowsPowerShell' / 'v1.0'
    executable = home / 'powershell.exe'
    child_env = os.environ.copy()
    child_env['PSModulePath'] = str(home / 'Modules')
    module = str(home / 'Modules/Microsoft.PowerShell.Security/Microsoft.PowerShell.Security.psd1').replace("'", "''")
    script = ("[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false);"
              "Import-Module '" + module + "' -ErrorAction Stop;" + script)
    try:
        r = subprocess.run([str(executable), '-NoProfile', '-NonInteractive', '-Command', script],
                           capture_output=True, encoding='utf-8', timeout=30, check=True, env=child_env)
        info = decode(r.stdout.lstrip('\ufeff').encode('utf-8'))
    except (OSError, subprocess.SubprocessError) as exc:
        raise Edge61Error("BROWSER_SIGNATURE_UNAVAILABLE", str(exc),
                          {'stdout': getattr(exc, 'stdout', None), 'stderr': getattr(exc, 'stderr', None)}) from exc
    require(info.get('signature') == 'Valid' and
            info.get('subject', '').startswith('CN=Microsoft Corporation,') and
            info.get('file_version') == profile['browser_version'],
            "BROWSER_IDENTITY_MISMATCH", "Microsoft signature/file-version mismatch")
    return info


def runtime_authorization(contract, path, expected_sha256, identity):
    require(type(contract) is Contract, 'CONTRACT_INVALID', 'Verified candidate Contract required')
    require(path is not None and expected_sha256 is not None,
            "INTEGRATION_NOT_AUTHORIZED", "Separate runtime grant required; current grant forbids execution")
    data = contract.verify()
    grant = pinned_json(path, expected_sha256)
    require(type(grant) is dict, 'INTEGRATION_NOT_AUTHORIZED', 'Object required')
    require(all(type(grant.get(k)) is type(v) and grant.get(k) == v for k, v in
                {'stage': 'REAL_TECHNICAL_INTEGRATION', 'engine_id': ENGINE_ID,
                 'contract_id': CONTRACT_ID, 'manifest_sha256': contract.manifest_sha256,
                 'allow_browser': True, 'allow_real_engine': True, 'allow_png': True,
                 'allow_production': False, 'identity': identity.to_dict()}.items()),
            "INTEGRATION_NOT_AUTHORIZED", "Exact manifest, task and scope required")
    try:
        expiry = datetime.fromisoformat(grant['expires_at'])
        require(expiry.tzinfo is not None and datetime.now(timezone.utc) < expiry,
                "INTEGRATION_NOT_AUTHORIZED", "Expired grant")
    except (ValueError, KeyError, TypeError) as exc:
        raise Edge61Error("INTEGRATION_NOT_AUTHORIZED", "Valid expiry required") from exc
    review = grant.get('independent_review', {})
    require(type(review) is dict and type(review.get('path')) is str and bool(review['path']) and
            type(review.get('sha256')) is str, 'INDEPENDENT_REVIEW_REQUIRED', 'Pinned review reference required')
    approved = pinned_json(review.get('path', ''), review.get('sha256'))
    require(approved.get('decision') == 'APPROVED_FOR_TECHNICAL_INTEGRATION' and
            approved.get('manifest_sha256') == contract.manifest_sha256,
            "INDEPENDENT_REVIEW_REQUIRED", "Review must bind this exact manifest")
    return data
