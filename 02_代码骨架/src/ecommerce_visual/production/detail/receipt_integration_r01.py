"""Opt-in M02 TEST_ONLY receipt consumption. Candidate R01, no production API.

Persisted JSON is audit data, never a trusted receipt import. Live receipts are
registered only after a fixed verifier executes. This is an application trust
boundary, not isolation against malicious code modifying process memory.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import subprocess
import sys
import time
import uuid

from .runtime_profile import _freeze, _plain, RuntimeProfile, TaskPlan
from ecommerce_visual.adapters.legacy.detail.native_read_bridge import NativeReadBridge

VERSION = 'M02_RECEIPT_R01_CANDIDATE'
KINDS = {
    'prdprefill': 'PRDPREFILL_UNVERIFIED',
    'scene': 'SCENE_GATE_UNVERIFIED',
    'registry': 'V1_REGISTRY_CONTRACT_UNVERIFIED',
    'output': 'OUTPUT_WRITABILITY_UNVERIFIED',
    'task_contract': 'TASKPLAN_NATIVE_CONTRACT_UNVERIFIED',
}
PINS = {
    'scene': 'd32361051731e052dd29afdd173dfb644c8a655abb3abe726e879415b04842e4',
    'registry': '9394bd9b0c67259e782ea8ff71fa4f831517fd63dc81d181ef79e7ef4026cc61',
    'schema': '07c9bbe55f97f9a47e3ba518c49025736f3c452609af8c554be019bca3fe9d25',
    'audit': '327626982ad61d6a290677ef5181bdf562873da9c289a2a5942ff4d6d48246e1',
    'guard': 'b7c3d3aed62c088c393b985679df6f6027a4c70b8fe69d0e538d4f87d9a24cc0',
    'common': 'e2d9c30c6538bb4f09a58347a9242537d5a90ab5b2029fefbc7b69b613d2ef06',
}


class ReceiptRejected(ValueError): pass


def require(ok, message):
    if not ok: raise ReceiptRejected(message)


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def digest(value):
    return hashlib.sha256(json.dumps(_plain(value), ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


ADAPTER_SOURCE_SHA256 = sha(__file__)


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec); spec.loader.exec_module(result)
    return result


def context(profile, plan):
    require(isinstance(profile, RuntimeProfile) and isinstance(plan, TaskPlan), 'BASE_TYPES_REQUIRED')
    profile.verify_integrity()
    require(profile.test_only and not profile.production_authorized and not plan.production_authorized,
            'TEST_ONLY_REQUIRED')
    require(plan.profile_sha256 == profile.profile_sha256 and len(plan.steps) == 3, 'PROFILE_PLAN_MISMATCH')
    tasks = []
    for step in plan.steps:
        require(step.task['module_id'] == 'M02_T01' and step.task.get('is_mock') is True,
                'M02_TEST_TASK_REQUIRED')
        tasks.append(dict(identity={k: step.task.get(k) for k in
            ('product_id','sku_id','group_id','task_id','run_id','module_id','photo_object_id')},
            input=dict(path=step.input_ref.relative_path, sha256=step.input_ref.sha256),
            task_ref=_plain(step.binding['task_refs']['M02_T01'][step.task['photo_object_id']]),
            binding_ref=_plain(step.manifest['binding_ref']),
            manifest_path=step.input_data['manifest_path'],
            manifest_sha256=sha(step.input_data['manifest_path']),
            template_sha256=step.template.sha256, template_version=step.template_version))
    require([t['identity']['photo_object_id'] for t in tasks] ==
            ['scene-photo-1','scene-photo-2','scene-photo-3'], 'THREE_SLOT_ORDER_REQUIRED')
    return dict(profile_sha256=profile.profile_sha256, plan_sha256=plan.plan_sha256,
        profile_config_sha256=profile.config.sha256, profile_identity=str(profile.config.path),
        runtime_root=str(profile.runtime_root), tasks=tasks,
        inputs_dependencies={k: v.sha256 for k,v in profile.files.items()},
        routing_sha256=profile.routing.sha256, fixture_evidence_sha256=profile.fixture_evidence.sha256,
        base_blockers=[dict(code=i.code, location=i.location, message=i.message) for i in plan.blockers])


@dataclass(frozen=True)
class LiveReceipt:
    receipt_id: str
    document: object
    document_sha256: str

    def export(self): return _plain(self.document)


class ReceiptSession:
    def __init__(self, profile, plan, *, powershell, b02_auditor, ttl_seconds=300):
        require(0 < ttl_seconds <= 300, 'TTL_POLICY_INVALID')
        self.profile, self.plan = profile, plan
        self.powershell, self.auditor = Path(powershell), Path(b02_auditor)
        require(sha(self.auditor) == PINS['audit'], 'AUDITOR_SOURCE_SHA_MISMATCH')
        self.binding = context(profile, plan)
        self.ttl = ttl_seconds
        self._issued = {}

    def _source(self, relative, expected):
        path = (self.profile.runtime_root / relative).resolve()
        require(path.is_relative_to(self.profile.runtime_root) and sha(path) == expected,
                'VERIFIER_SOURCE_SHA_MISMATCH')
        return path

    def _execute(self, kind):
        p = self.profile; root = p.runtime_root
        if kind == 'registry':
            validator = self._source('engine/registry_schema_check.ps1', PINS['registry'])
            schema = self._source('schema/asset_registry_schema.v1.json', PINS['schema'])
            target = Path(self.plan.steps[0].binding['registry']['path'])
            result = subprocess.run([str(self.powershell), '-NoProfile', '-NonInteractive', '-File', str(validator),
                '-RegistryPath', str(target), '-SchemaPath', str(schema)], capture_output=True,
                text=True, encoding='utf8', errors='replace', timeout=60)
            body = json.loads(result.stdout.lstrip('\ufeff')) if result.returncode == 0 else {}
            passed = (result.returncode == 0 and body.get('valid') is True
                and body.get('require_format_validation') is True and body.get('require_real_calendar_validation') is True)
            return validator, 'V1 Registry native strict validator', 'PASS' if passed else 'BLOCKED', dict(
                exit_code=result.returncode, native_result=body, stderr=result.stderr,
                registry_sha256=sha(target), schema_sha256=sha(schema))
        if kind == 'scene':
            validator = self._source('engine/scene_gate.py', PINS['scene'])
            bridge = NativeReadBridge(p.engine_root)
            bridge.read_native(self.plan.steps[0].input_ref.path)
            native = load_module('receipt_native_guard', self._source('engine/m02_m04_prepare.py', PINS['guard']))
            gate = load_module('receipt_scene_gate', validator)
            auditor = load_module('receipt_b02_auditor', self.auditor)
            observations = []
            for step in self.plan.steps:
                refs = step.request_bundle
                source, snapshot = (bridge.read_native(refs[k]['path']) for k in ('scene_input', 'scene_snapshot'))
                gate.verify(root, source, snapshot)
                review = bridge.read_native(refs['semantic_review']['path'])
                require(review['projection_ref'] == _plain(refs['projection']), 'REVIEW_PROJECTION_MISMATCH')
                records = {e['check']: bridge.read_native(e['path']) for e in review['evidence']}
                auditor.revalidate(root, records, native)
                require(review['checks'] == {k: records[k]['result'] for k in auditor.CHECKS}, 'REVIEW_RESULT_MISMATCH')
                observations.append(dict(task_id=step.task['task_id'], scene_verified=True, reviews=4,
                                         generation_authorized=snapshot['generation_authorized']))
            return validator, 'Native scene verify + pinned B02 evidence revalidation', 'PASS', dict(tasks=observations,
                b02_auditor_sha256=sha(self.auditor),guard_sha256=PINS['guard'])
        if kind == 'output':
            target = p.output_root / ('receipt_probe_' + uuid.uuid4().hex + '.txt')
            require(target.parent.resolve() == p.output_root.resolve() and target.parent.is_dir(), 'OUTPUT_BOUNDARY')
            content = b'GENERATED_TEST_ONLY_RECEIPT_WRITE_READ'
            with target.open('xb') as stream: stream.write(content)
            require(target.read_bytes() == content, 'WRITE_READ_FAILED')
            return Path(__file__), 'Isolated TEST_ONLY output write/read R01', 'PASS', dict(
                probe_path=str(target), probe_sha256=sha(target), production_directory_tested=False)
        if kind == 'prdprefill':
            validator = self._source('engine/PrdPrefill.Common.ps1', PINS['common'])
            return validator, 'PrdPrefill applicability evidence only; no PRD approval', 'BLOCKED', dict(
                source_identity_verified=True, failure_reason='Full M02 applicability contract not established; source SHA is not scope approval')
        return Path(__file__), 'Full native Task/Binding/Manifest contract availability R01', 'BLOCKED', dict(
            failure_reason='No authoritative full three-slot native contract/validator available; candidate structure is insufficient')

    def issue(self, kind):
        require(kind in KINDS, 'UNKNOWN_VERIFIER')
        require(sha(__file__) == ADAPTER_SOURCE_SHA256 and sha(self.auditor) == PINS['audit'],
                'ISSUER_SOURCE_CHANGED')
        require(context(self.profile, self.plan) == self.binding, 'ISSUER_CONTEXT_CHANGED')
        started = datetime.now(timezone.utc).isoformat()
        try:
            validator, identity, result, details = self._execute(kind)
        except Exception as exc:
            validator, identity, result = Path(__file__), 'R01 verifier execution failure', 'BLOCKED'
            details = dict(failure_reason=str(exc), exception_type=type(exc).__name__)
        require(context(self.profile, self.plan) == self.binding, 'INPUT_CHANGED_DURING_VALIDATION')
        require(sha(__file__) == ADAPTER_SOURCE_SHA256 and sha(self.auditor) == PINS['audit'],
                'ISSUER_SOURCE_CHANGED_DURING_VALIDATION')
        doc = dict(receipt_version=VERSION, module='M02_T01', scope='GENERATED_TEST_ONLY_B02_THREE_SLOT',
            kind=kind, issue_code=KINDS[kind], verifier=dict(identity=identity, version='SOURCE_SHA256:' + sha(validator),
                path=str(validator), sha256=sha(validator), adapter_sha256=ADAPTER_SOURCE_SHA256),
            context=self.binding, native_result=result, details=details,
            started_utc=started, finished_utc=datetime.now(timezone.utc).isoformat(), ttl_seconds=self.ttl,
            environment=dict(python=sys.version, executable_sha256=sha(sys.executable), platform=platform.platform(),
                powershell=str(self.powershell), powershell_sha256=sha(self.powershell),
                pillow=self.profile.dependencies['pillow_version']), test_only=True, production_authorized=False)
        rid = uuid.uuid4().hex; receipt = LiveReceipt(rid, _freeze(doc), digest(doc))
        self._issued[rid] = (receipt, time.monotonic() + self.ttl)
        return receipt

    def accept(self, receipt, profile, plan):
        require(isinstance(receipt, LiveReceipt), 'AUDIT_JSON_NOT_TRUSTED_REEXECUTE_REQUIRED')
        registered = self._issued.get(receipt.receipt_id)
        require(registered is not None and registered[0] is receipt, 'UNREGISTERED_OR_MODIFIED_RECEIPT')
        require(time.monotonic() <= registered[1], 'RECEIPT_EXPIRED')
        require(digest(receipt.document) == receipt.document_sha256, 'RECEIPT_DIGEST_MISMATCH')
        require(context(profile, plan) == self.binding == _plain(receipt.document['context']), 'CONTEXT_MISMATCH')
        verifier = receipt.document['verifier']
        require(sha(verifier['path']) == verifier['sha256'] and sha(__file__) == verifier['adapter_sha256'],
                'VERIFIER_SOURCE_CHANGED')
        require(sha(self.auditor) == PINS['audit'], 'AUDITOR_SOURCE_CHANGED')
        if receipt.document['kind'] == 'output' and receipt.document['native_result'] == 'PASS':
            details = receipt.document['details']
            require(sha(details['probe_path']) == details['probe_sha256'], 'OUTPUT_PROBE_CHANGED')
        return dict(receipt_valid=True, profile_accepted=True, kind=receipt.document['kind'],
                    native_result=receipt.document['native_result'], production_authorized=False)


@dataclass(frozen=True)
class ReceiptProfileR01:
    base: RuntimeProfile
    observations: object
    original_issues: tuple
    unresolved: tuple
    production_authorized: bool = field(default=False, init=False)


@dataclass(frozen=True)
class ReceiptTaskPlanR01:
    base: TaskPlan
    profile: ReceiptProfileR01
    execution_ready: bool
    status: str
    approval_status: str = field(default='NOT_AUTHORIZED', init=False)
    production_authorized: bool = field(default=False, init=False)


def integrate_m02_receipts(session, profile, plan, receipts):
    """Consume live receipts independently; leave original Profile/Plan intact."""
    require(context(profile, plan) == session.binding, 'CONTEXT_MISMATCH')
    observations = {}
    for receipt in receipts:
        observation = session.accept(receipt, profile, plan)
        require(observation['kind'] not in observations, 'DUPLICATE_RECEIPT_KIND')
        observations[observation['kind']] = observation
    satisfied = {KINDS[k] for k,v in observations.items() if v['native_result'] == 'PASS'}
    original = tuple(plan.blockers)
    unresolved = tuple(i for i in original if i.code not in satisfied)
    # Missing required receipts must block even if a caller supplied an unusual base.
    missing = set(KINDS) - observations.keys()
    ready = not unresolved and not missing and all(v['native_result'] == 'PASS' for v in observations.values())
    view = ReceiptProfileR01(profile, _freeze(observations), original, unresolved)
    return ReceiptTaskPlanR01(plan, view, ready, 'TEST_ONLY_CONDITIONS_MET' if ready else 'BLOCKED')


def require_m02_test_execution(session, profile, plan, receipts):
    """Revalidate at use time; a prior immutable observation is not a permit."""
    current = integrate_m02_receipts(session, profile, plan, receipts)
    require(current.execution_ready, 'TEST_ONLY_EXECUTION_BLOCKED')
    return current
