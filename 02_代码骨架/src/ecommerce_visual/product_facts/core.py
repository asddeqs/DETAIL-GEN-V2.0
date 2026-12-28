"""PC01: P1/P2 source integrity, immutable fact evidence and identity conflicts.

No fact-authority provider is selected. Reading a pinned value never makes its
evidence_status VERIFIED. Exported dictionaries are historical evidence only.
"""
from dataclasses import asdict, dataclass, field as _dc_field
from datetime import datetime, timezone
from copy import deepcopy
from tempfile import NamedTemporaryFile
import os
import hashlib
import math
from pathlib import Path
import re
from threading import RLock
from weakref import WeakKeyDictionary

from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceReadError, SourceRef, strict_json
from ecommerce_visual.repositories.product import repository as p2
from ecommerce_visual.repositories.product.repository import ProductRepository
from ecommerce_visual.repositories.product.sku_source import canonical, digest, owned_reader, scope
from ecommerce_visual.infrastructure.paths.path_resolver import resolve_path

CONTRACT_VERSION = 'product-constraint-visual-tolerance/0.2.0-draft'
EXTRACTION_VERSION = 'pc01-exact-json-pointer/1.0.0'
MODE = 'READ_ONLY_CANDIDATE'
PINS = {
    'repositories/product/reader.py': '9c081a79408bc0e8dfe25db89299592fcd3bd0522d42eaec2a54c6e72d511002',
    'repositories/product/repository.py': 'f7498af826f91fcc6ba5d342d3d5482c47b2324b54f39c6e5f447f7e22e069b3',
    'repositories/product/sku_source.py': '7e8dcac7213595e29d1215a3ab69a63eeae7768893ad3f30a1901db743117a81',
    'infrastructure/paths/path_resolver.py': '3cdb742de4971a8aca617f4fa2db17f411c2e85454d9c32e0ea8162a9263ca35',
}
_TOKEN = object()
_ABSENT = object()


class ProductFactError(ValueError):
    def __init__(self, code, location, message, *, evidence=None, cause=None):
        self.code, self.location = code, str(location)
        self.evidence = {} if evidence is None else strict_json(canonical(evidence))
        self.upstream = None if cause is None else {
            'type': type(cause).__name__, 'code': getattr(cause, 'code', None),
            'location': str(getattr(cause, 'location', location)), 'message': str(cause)}
        super().__init__(f'{code}: {location}: {message}')


def _require(ok, code, location, message, **kw):
    if not ok:
        raise ProductFactError(code, location, message, **kw)


def _text(value):
    return type(value) is str and bool(value.strip())


def _pins():
    root = Path(__file__).resolve().parents[1]
    for name, expected in PINS.items():
        _require(hashlib.sha256((root/name).read_bytes()).hexdigest() == expected,
                 'DEPENDENCY_PIN_MISMATCH', name, 'Reviewed dependency changed; do not refresh automatically')


def _pointer_parts(pointer):
    _require(_text(pointer) and pointer.startswith('/') and not re.search(r'~(?![01])', pointer),
             'FIELD_PROFILE_INVALID', 'pointer', 'Exact non-root JSON Pointer required')
    return tuple(part.replace('~1', '/').replace('~0', '~') for part in pointer[1:].split('/'))


def _at(value, pointer):
    for part in _pointer_parts(pointer):
        if type(value) is dict:
            value = value.get(part, _ABSENT)
        elif type(value) is list and re.fullmatch(r'0|[1-9][0-9]*', part):
            value = value[int(part)] if int(part) < len(value) else _ABSENT
        else:
            return _ABSENT
        if value is _ABSENT:
            return _ABSENT
    return value


@dataclass(frozen=True)
class FactField:
    """Explicit extraction request, not an authority/semantic approval profile.

    Only exact primitive fields are supported. No coercion, unit conversion,
    inferred packaging or arbitrary RECORD facts are admitted.
    """
    attribute: str
    pointer: str
    value_type: str = 'TEXT'
    origin: str = 'MASTER'

    def __post_init__(self):
        _require(_text(self.attribute) and self.attribute == self.attribute.strip(),
                 'FIELD_PROFILE_INVALID', 'attribute', 'Exact nonempty attribute required')
        _pointer_parts(self.pointer)
        _require(self.value_type in ('TEXT', 'INTEGER', 'NUMBER', 'BOOLEAN')
                 and self.origin in ('MASTER', 'SKU'),
                 'FIELD_PROFILE_UNSUPPORTED', self.attribute, 'Only declared primitive extraction is supported')


class _Record:
    __slots__ = ('__raw', '__seal')

    def __init__(self, token=None, body=None):
        _require(token is _TOKEN, 'FACT_OBJECT_UNTRUSTED', type(self).__name__, 'Use the source reader factory')
        object.__setattr__(self, '_Record__raw', canonical(body))
        object.__setattr__(self, '_Record__seal', hashlib.sha256(self.__raw).hexdigest())

    def __setattr__(self, name, value):
        raise AttributeError('Read-only source-bound object')

    def to_dict(self):
        _require(hashlib.sha256(self.__raw).hexdigest() == self.__seal,
                 'FACT_OBJECT_INVALID', type(self).__name__, 'Stored evidence changed')
        return strict_json(self.__raw)

    @property
    def digest(self):
        self.to_dict()
        return self.__seal


@dataclass(frozen=True)
class _ExportRoot:
    directory: Path
    identity: tuple
    protected: tuple


def _plain_absolute(path):
    if (not path.is_absolute() or '..' in path.parts or path.anchor.startswith('\\\\')
            or any(':' in part or part.endswith((' ', '.')) for part in path.parts[1:])
            or path.is_reserved()):
        raise ValueError('Absolute local evidence path without aliases required')


def _plain_directory(path):
    _plain_absolute(path)
    for component in (*reversed(path.parents), path):
        info = component.lstat()
        if component.is_symlink() or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Evidence path crosses a link or reparse point')
    if not path.is_dir() or path.resolve(strict=True) != path:
        raise ValueError('Expected a canonical evidence directory')
    return info.st_dev, info.st_ino


def _disjoint(directory, roots):
    for source in roots:
        if directory.is_relative_to(source) or source.is_relative_to(directory):
            raise ValueError('Source and evidence directories must be disjoint')


def _bind_export(roots):
    # An absent/invalid output configuration disables export, never a source read.
    configured = os.environ.get('PC01_EVIDENCE_ROOT')
    if not configured:
        return None
    try:
        directory = Path(configured)
        identity = _plain_directory(directory)
        protected = tuple(Path(root).resolve(strict=True) for root in roots.values())
        _disjoint(directory, protected)
        return _ExportRoot(directory, identity, protected)
    except (ValueError, OSError, RuntimeError):
        return None


# Repository objects need not be weak-referenceable. Retain the roots
# encountered at PC01 assembly for this process, even if a Reader expires.
_REPOSITORY_ROOTS = set()


# P2's public dependency packet omits device ownership. Keep the read-only
# layout adapter for the pinned P2 revision here. Never rebind its readers.
def _repository_readers(repository):
    primary = repository._ProductRepository__reader
    sku = repository._ProductRepository__sku
    return (primary,) if sku is None else (primary,sku._JsonSKUAuthoritySource__reader)


def _check_ownership(repository, reader, binding_digest, roots_raw, dependencies_raw):
    roots = strict_json(roots_raw)
    sku = repository._ProductRepository__sku
    sku_binding = sku.binding() if sku is not None else None
    for candidate in (*_repository_readers(repository),reader):
        _require(type(candidate) is ProductSourceReader and candidate._roots == roots,
                 'SOURCE_BINDING_MISMATCH', 'roots', 'Actual P1/P2 source roots disagree')
    # Verify the existing P2 device commitment, including same-root device changes.
    deps = strict_json(dependencies_raw)['dependencies']
    selection = repository._ProductRepository__selection_ref
    manifest = repository._ProductRepository__selection
    _require((selection is None and manifest is None) or
             (type(selection) is SourceRef and type(manifest) is dict),
             'SOURCE_BINDING_MISMATCH','selection','Selection dependency layout unavailable',
             evidence={'source_status':'UNVERIFIED'})
    applicability = repository._ProductRepository__sku_master_ref
    expected = digest({
        'contract':p2.RESULT_VERSION, 'reader_sha256':p2.P1_READER_SHA256,
        'reader_test_sha256':p2.P1_TEST_SHA256,
        'descriptor_ref':deps['DESCRIPTOR']['source_ref'],
        'descriptor_sha256':deps['DESCRIPTOR']['expected_sha256'],
        'index_sha256':deps['INDEX']['expected_sha256'],
        'device_binding_sha256':binding_digest,
        'selection_ref':asdict(selection) if selection else None,
        'sku_binding':sku_binding,
        'sku_master_binding_ref':asdict(applicability) if applicability else None})
    _require(repository.snapshot_id == expected and
             (sku_binding is None or sku_binding['device_binding_sha256'] == binding_digest),
             'SOURCE_BINDING_MISMATCH', 'repository', 'Device is not bound to this P2 snapshot')
    return tuple(sorted((name, Path(path).resolve(strict=True)) for name,path in roots.items()))


def _protected_directories():
    # Called under the same lock as registration. Sources can outlive Readers.
    yield from _REPOSITORY_ROOTS
    contexts = list(_READERS.values()) + [s.binding.context for s in list(_SOURCES.values())]
    for ctx in contexts:
        for owner in (*_repository_readers(ctx.repository),ctx.reader):
            for path in owner._roots.values():
                yield Path(path).resolve(strict=False)
        for _,root in ctx.source_roots:
            yield root
        for path in strict_json(ctx.roots_raw).values():
            yield Path(path).resolve(strict=False)


def _export_target(context, destination):
    bound = context.export
    if bound is None:
        raise ValueError('Independent PC01_EVIDENCE_ROOT was not bound at open')
    target = Path(destination)
    _plain_absolute(target)
    if not target.parent.is_relative_to(bound.directory):
        raise ValueError('Outside the bound evidence directory')
    if _plain_directory(bound.directory) != bound.identity:
        raise ValueError('Evidence directory replaced')
    _plain_directory(target.parent)
    current = strict_json(context.roots_raw)
    _disjoint(bound.directory, bound.protected)
    _disjoint(bound.directory, _protected_directories())
    _disjoint(bound.directory, (Path(p).resolve(strict=True) for p in current.values()))
    try:
        target.lstat()
    except FileNotFoundError:
        return target
    raise FileExistsError('Existing files and dangling links are not export targets')


@dataclass(frozen=True)
class _ReaderContext:
    repository: ProductRepository
    reader: ProductSourceReader
    snapshot_id: str
    binding_digest: str
    roots_raw: bytes
    dependencies_raw: bytes
    export: _ExportRoot | None
    source_roots: tuple


@dataclass(frozen=True)
class _SourceBinding:
    context: _ReaderContext
    product_id: str
    sku_id: str | None
    master_ref: SourceRef | None
    scope_raw: bytes


# Serialize issuance and rechecks with process-local group revocation.
_COHORT_LOCK = RLock()


@dataclass
class _SourceState:
    binding: _SourceBinding
    keys: frozenset
    targets: tuple
    invalidated: bool = False
    first: dict | None = None
    persistence: str = 'EVIDENCE_NOT_REQUESTED'
    save_error: dict | None = None
    first_failure_raw: bytes | None = None
    lock: object = _dc_field(default_factory=lambda: _COHORT_LOCK)


# Identity-based issuance records: an exported packet or copied/manual object is
# never a live source capability. No caller-provided verifier is stored here.
_READERS = WeakKeyDictionary()
_SOURCES = WeakKeyDictionary()
# Accessed only under _COHORT_LOCK. Keep observed physical identities, including
# failed initial reads, even after the last issued source object is released.
# No reader, source bytes, or live capability is retained here.
_ENTRY_HISTORY = {}


class ProductFactSource(_Record):
    """Pinned raw bytes, P2 selection and sticky source-drift observation."""
    __slots__ = ('__weakref__',)

    @classmethod
    def _create(cls, token, binding, _legacy_guard=None):
        _require(token is _TOKEN and cls is ProductFactSource
                 and type(binding) is _SourceBinding and _legacy_guard is None,
                 'FACT_OBJECT_UNTRUSTED', 'source', 'Issued binding required; packets/callbacks are not sources')
        with _COHORT_LOCK:
            try:
                seen = set()
                packet = _read_source_packet(binding, seen)
                targets = tuple(_freeze_target(binding.context, SourceRef(**ref))
                                for _,ref in _failure_refs(packet))
                _require(len(seen) == 1 and seen.issubset(targets), 'SOURCE_CHANGED_DURING_READ', 'master',
                         'Frozen master differs from acquisition observations',
                         evidence={'source_status':'UNVERIFIED'})
            except Exception as exc:
                _failed_read(binding, exc, seen)
                raise
            obj = ProductFactSource(_TOKEN, packet)
            _remember_entries(binding.context, targets)
            _SOURCES[obj] = _SourceState(binding, frozenset(t.key for t in targets), targets)
            return obj

    def original_bytes(self, origin='MASTER'):
        _require(origin in ('MASTER','SKU'), 'REQUEST_INVALID', 'origin', 'MASTER or SKU required')
        record = self.to_dict()['originals'].get(origin)
        _require(record is not None, 'SKU_SOURCE_UNCONFIGURED', origin, 'No SKU source was read')
        return bytes.fromhex(record['raw_hex'])

    @property
    def invalidated(self):
        return _source_state(self).invalidated

    @property
    def first_failure(self):
        state = _source_state(self)
        with state.lock:
            return deepcopy(state.first)

    def verify_current(self):
        return _current_source_status(self)


class ProductFactSnapshot(_Record):
    """One R02 FactSnapshot. Audit/raw-presence information is stored separately."""
    __slots__ = ('__source', '__audit', '__field')

    @classmethod
    def _create(cls, token, body, source, audit, field):
        _require(token is _TOKEN, 'FACT_OBJECT_UNTRUSTED', 'snapshot', 'Internal factory only')
        _verify_source(source)
        obj = cls(_TOKEN, body)
        object.__setattr__(obj, '_ProductFactSnapshot__source', source)
        object.__setattr__(obj, '_ProductFactSnapshot__audit', canonical(audit))
        object.__setattr__(obj, '_ProductFactSnapshot__field', field)
        return obj

    def audit(self):
        return strict_json(self.__audit)

    def verify_current(self):
        body, audit = _extract(self.__source, self.__field)
        _require(body == self.to_dict() and audit == self.audit(),
                 'FACT_OBJECT_INVALID', 'fact', 'Snapshot must replay from original field')
        return {'status':'CURRENT_SOURCE_BOUND_CANDIDATE', 'fact_id':body['fact_id'],
                'evidence_status':body['evidence_status'], 'fact_authority':'NOT_EVALUATED', 'production_ready':False}


class ProductIdentityLock(_Record):
    __slots__ = ('__source',)

    @classmethod
    def _create(cls, token, source):
        _require(token is _TOKEN, 'FACT_OBJECT_UNTRUSTED', 'identity', 'Internal factory only')
        packet = strict_json(_verify_source(source))
        obj = cls(_TOKEN, packet['context'])
        object.__setattr__(obj, '_ProductIdentityLock__source', source)
        return obj

    def verify(self, *, product_id, sku_id, master_ref, task_scope):
        packet = strict_json(_verify_source(self.__source))
        supplied = {'product_id':product_id,'sku_id':sku_id,
                    'master_ref':asdict(master_ref) if type(master_ref) is SourceRef else None,
                    'task_scope':scope(task_scope)}
        context = self.to_dict()
        _require(context == packet['context'] and type(master_ref) is SourceRef
                 and all(supplied[k] == context[k] for k in supplied),
                 'PRODUCT_IDENTITY_CONFLICT', 'identity_lock', 'Exact product/SKU/master/task binding required',
                 evidence={'expected':context,'supplied':supplied})
        return {'status':'IDENTITY_SOURCE_BINDING_MATCH','production_ready':False}


class ProductFactConflict(_Record):
    __slots__ = ()

    @classmethod
    def inspect(cls, facts):
        _require(type(facts) is tuple and all(type(f) is ProductFactSnapshot for f in facts),
                 'FACT_OBJECT_UNTRUSTED', 'facts', 'Factory snapshot tuple required')
        groups = {}
        for fact in facts:
            fact.verify_current()
            body = fact.to_dict()
            key = (body['product_id'], body['sku_id'], body['attribute'])
            groups.setdefault(key, []).append(fact)
        issues = []
        for (pid, sku, attr), group in groups.items():
            if len(group) < 2:
                continue
            # Preserve types, presence and every source. Never first/latest-wins.
            values = {canonical({'value':f.to_dict()['authoritative_value'],
                                 'presence':f.audit()['presence']}) for f in group}
            issues.append({'code':'FACT_VALUE_CONFLICT' if len(values)>1 else 'DUPLICATE_FACT',
                           'product_id':pid,'sku_id':sku,'attribute':attr,
                           'records':[{'fact':f.to_dict(),'audit':f.audit()} for f in group]})
        return cls(_TOKEN, {'status':'CONFLICTS_FOUND' if issues else 'NO_DUPLICATES_OR_VALUE_CONFLICTS',
                            'issues':issues,'production_ready':False})


def _extract(source, field):
    packet = strict_json(_verify_source(source))
    record = packet['originals'].get(field.origin)
    _require(record is not None, 'SKU_SOURCE_REQUIRED', field.attribute, 'Explicit validated SKU source required')
    pointer = field.pointer
    if field.origin == 'SKU':
        parts = _pointer_parts(pointer)
        bindings = packet['sku']['field_sources']
        _require(parts[0] in bindings, 'FIELD_PROFILE_UNSUPPORTED', pointer, 'Must address an original P2 SKU fact')
        base = bindings[parts[0]]
        _require(base['source'] == record['source_ref'], 'SKU_SOURCE_SUBSTITUTION', pointer, 'Field reference differs')
        pointer = base['pointer'] + pointer[len('/'+pointer[1:].split('/')[0]):]
    obj = strict_json(bytes.fromhex(record['raw_hex']))
    value = _at(obj, pointer)
    presence = 'MISSING' if value is _ABSENT else 'NULL' if value is None else 'VALUE'
    raw = None if value is _ABSENT else value
    if field.attribute in ('product_id', 'sku_id'):
        expected = packet['context'][field.attribute]
        allowed = ((field.attribute == 'product_id' and field.origin == 'MASTER'
                    and pointer in ['/'+key for key in packet['product']['source_fields']])
                   or (field.attribute == 'sku_id' and field.origin == 'SKU'
                       and field.pointer == '/sku_id'))
        _require(allowed and value is not _ABSENT and type(value) is str and value == expected,
                 'PRODUCT_IDENTITY_CONFLICT', pointer, 'Identity facts must use their exact original identity field',
                 evidence={'attribute':field.attribute,'raw_value':raw,'expected':expected,
                           'source_ref':record['source_ref'],'source_field':pointer})
    unknown = value is not _ABSENT and (value is None or (type(value) is str and
              (not value.strip() or value.strip().casefold() == 'unknown')))
    if value is not _ABSENT and not unknown:
        valid = ((field.value_type == 'TEXT' and type(value) is str)
                 or (field.value_type == 'INTEGER' and type(value) is int)
                 or (field.value_type == 'NUMBER' and (type(value) is int or
                     (type(value) is float and math.isfinite(value))))
                 or (field.value_type == 'BOOLEAN' and type(value) is bool))
        _require(valid, 'FACT_TYPE_INVALID', pointer, 'Exact declared primitive type required; no coercion',
                 evidence={'raw_value':raw,'source_ref':record['source_ref'],'source_field':pointer})
    status = 'MISSING' if value is _ABSENT else 'UNVERIFIED'
    reason = 'FIELD_MISSING' if value is _ABSENT else 'FIELD_UNKNOWN' if unknown else 'AUTHORITY_UNAVAILABLE'
    body = dict(kind='FACT_SNAPSHOT',contract_version=CONTRACT_VERSION,mode=MODE,
        fact_id=digest({'domain':EXTRACTION_VERSION,'source':source.digest,'field':asdict(field)}),
        product_id=packet['context']['product_id'],sku_id=packet['context']['sku_id'],attribute=field.attribute,
        authoritative_value=raw,source_ref=record['source_ref'],source_sha256=record['source_ref']['sha256'],
        source_version=record['source_ref']['version'],evidence_status=status,source_field=pointer,scope_ref=None)
    audit = {'presence':presence, 'raw_value':raw, 'reason_codes':[reason],
             'source_digest':source.digest,'extraction_version':EXTRACTION_VERSION,
             'extraction_field':asdict(field), 'fact_authority':'NOT_EVALUATED',
             'validation_status':'NOT_RUN','production_ready':False}
    return body, audit


class ProductFactView(_Record):
    """PC01 fact-only view; does not synthesize PC02/PC04 rule/detector refs."""
    __slots__ = ('__source','__facts','__identity')

    @classmethod
    def _create(cls, token, source, facts):
        _require(token is _TOKEN, 'FACT_OBJECT_UNTRUSTED', 'view', 'Internal factory only')
        _verify_source(source)
        obj = cls(_TOKEN, {'kind':'PC01_FACT_VIEW','source_digest':source.digest,
            'facts':[f.to_dict() for f in facts], 'audits':[f.audit() for f in facts],
            'extraction_version':EXTRACTION_VERSION,'numeric_profiles_active':False,
            'fact_authority':'NOT_EVALUATED','production_ready':False,'generation_authorized':False})
        object.__setattr__(obj, '_ProductFactView__source', source)
        object.__setattr__(obj, '_ProductFactView__facts', facts)
        object.__setattr__(obj, '_ProductFactView__identity', ProductIdentityLock._create(_TOKEN, source))
        return obj

    @property
    def facts(self): return self.__facts

    @property
    def source(self): return self.__source

    @property
    def identity_lock(self): return self.__identity

    def verify_current(self):
        return _current_source_status(self.__source)

    def export_evidence(self):
        state = _source_state(self.__source)
        with state.lock:
            return {'view':self.to_dict(),'view_digest':self.digest,'source':self.__source.to_dict(),
                    **_failure_status(state),'audience':'FROZEN_REVIEW_ONLY',
                    'production_ready':False,'generation_authorized':False}

    def persist_failure(self, destination):
        return _save_failure(self.__source, destination)

    def to_constraint_view(self):
        raise ProductFactError('PC02_PC04_NOT_IMPLEMENTED','constraint_view',
                               '14-field rule/detection join requires later approved components; no placeholder references')


class ProductFactValidator:
    @staticmethod
    def validate(view):
        _require(type(view) is ProductFactView, 'FACT_OBJECT_UNTRUSTED', 'view', 'Factory view required; exports are not trusted inputs')
        view.verify_current()
        for fact in view.facts:
            fact.verify_current()
            _require(fact.audit()['source_digest'] == view.source.digest,
                     'SOURCE_SUBSTITUTION', 'facts', 'All facts must share the view source binding')
        report = ProductFactConflict.inspect(view.facts).to_dict()
        _require(not report['issues'], 'FACT_CONFLICT', 'facts', 'Duplicate/conflicting facts cannot form a usable view', evidence=report)
        return {'status':'SOURCE_BOUND_CANDIDATES_ONLY','facts':[
            {'fact_id':f.to_dict()['fact_id'],'evidence_status':f.to_dict()['evidence_status'],
             'reason_codes':f.audit()['reason_codes']} for f in view.facts],
            'all_facts_verified':False,'fact_authority':'NOT_EVALUATED','production_ready':False}


class ProductFactReader:
    __slots__ = ('__snapshot','__weakref__')

    def __init__(self):
        raise TypeError('Use ProductFactReader.open')

    def __setattr__(self, name, value):
        raise AttributeError('Read-only issued Reader')

    @classmethod
    def open(cls, *, repository, device_binding):
        _require(cls is ProductFactReader, 'READER_UNSUPPORTED', 'reader', 'Only the fixed PC01 Reader is admitted')
        _pins()
        _require(type(repository) is ProductRepository, 'REPOSITORY_UNSUPPORTED', 'repository', 'Existing P2 instance required')
        obj = object.__new__(ProductFactReader)
        try:
            reader = owned_reader(ProductSourceReader, device_binding)
            dependencies_raw = _repository_dependencies(repository, repository.snapshot_id)
        except Exception as exc:
            raise ProductFactError(getattr(exc,'code','SOURCE_READ_FAILED'),'device_binding',
                                   'Existing P1/P2 binding rejected',cause=exc,
                                   evidence={'source_status':'UNVERIFIED'}) from exc
        object.__setattr__(obj, '_ProductFactReader__snapshot', repository.snapshot_id)
        with _COHORT_LOCK:
            binding_digest, roots_raw = digest(device_binding), canonical(device_binding['roots'])
            try:
                for owner in _repository_readers(repository):
                    _REPOSITORY_ROOTS.update(Path(r).resolve(strict=False) for r in owner._roots.values())
                roots = _check_ownership(repository,reader,binding_digest,roots_raw,dependencies_raw)
            except (AttributeError, KeyError, OSError, RuntimeError, TypeError) as exc:
                raise ProductFactError('SOURCE_BINDING_MISMATCH','repository',
                                       'Cannot verify pinned source roots',cause=exc,
                                       evidence={'source_status':'UNVERIFIED'}) from exc
            _READERS[obj] = _ReaderContext(repository,reader,repository.snapshot_id,
                                           binding_digest,roots_raw,dependencies_raw,
                                           _bind_export(strict_json(roots_raw)),roots)
        return obj

    def _once(self, product_id, sku_id, master_ref, task_scope):
        return _read_source_once(_binding_for(self,product_id,sku_id,master_ref,task_scope))

    def _load(self, product_id, sku_id, master_ref, task_scope):
        return _read_source_packet(_binding_for(self,product_id,sku_id,master_ref,task_scope))

    def read(self, product_id, *, fields, expected_snapshot_id, sku_id=None, master_ref=None, task_scope=None):
        _require(type(self) is ProductFactReader and self in _READERS,
                 'READER_UNSUPPORTED','reader','An issued fixed Reader is required')
        _require(expected_snapshot_id==self.__snapshot and type(expected_snapshot_id) is str,
                 'SNAPSHOT_MISMATCH','snapshot_id','Exact P2 snapshot required')
        _require(_text(product_id) and (sku_id is None or _text(sku_id))
                 and (master_ref is None or type(master_ref) is SourceRef),
                 'REQUEST_INVALID','identity','Exact product and optional SKU/master required')
        _require(type(fields) is tuple and bool(fields) and len(fields)<=256 and all(type(f) is FactField for f in fields),
                 'FIELD_PROFILE_INVALID','fields','1..256 explicit immutable field specs required')
        binding = _binding_for(self,product_id,sku_id,master_ref,task_scope)
        source = ProductFactSource._create(_TOKEN,binding)
        facts = tuple(ProductFactSnapshot._create(_TOKEN,*_snapshot_args(source, field)) for field in fields)
        conflicts = ProductFactConflict.inspect(facts).to_dict()
        _require(not conflicts['issues'],'FACT_CONFLICT','facts','All duplicate/conflicting records retained in error evidence',evidence=conflicts)
        _verify_source(source)
        return ProductFactView._create(_TOKEN,source,facts)


def _binding_for(reader, product_id, sku_id, master_ref, task_scope):
    _require(type(reader) is ProductFactReader and reader in _READERS,
             'READER_UNSUPPORTED','reader','An issued fixed Reader is required')
    return _SourceBinding(_READERS[reader],product_id,sku_id,master_ref,
                          canonical({'task_scope':scope(task_scope)}))


def _read_source_once(binding, seen=None):
    """Fixed P1/P2 calls. This path never dispatches to Reader overrides."""
    ctx = binding.context
    _require(_repository_dependencies(ctx.repository,ctx.snapshot_id)==ctx.dependencies_raw,
             'DEPENDENCY_EVIDENCE_CHANGED','source_dependencies','Original dependency bindings changed')
    _require(_check_ownership(ctx.repository,ctx.reader,ctx.binding_digest,ctx.roots_raw,
                              ctx.dependencies_raw)==ctx.source_roots,
             'SOURCE_BINDING_MISMATCH','roots','Original root target changed')
    task = strict_json(binding.scope_raw)['task_scope']
    pending = _master_candidates(binding) if seen is not None else {}
    try:
        p = ProductRepository.get(ctx.repository,binding.product_id,expected_snapshot_id=ctx.snapshot_id,
                                  master_ref=binding.master_ref,task_scope=task)
    except Exception as exc:
        if pending:
            _remember_interruption(pending, seen, exc)
        raise
    _require(p['status']=='OK','PRODUCT_NOT_FOUND',binding.product_id,'No uniquely selected indexed product')
    product = p['product']
    # In this pinned P2, __select re-reads every configured manifest on get.
    # Only a matching rule also consumes its authority. Keep the two distinct.
    manifest = ctx.repository._ProductRepository__selection_ref
    rule = product['selection_evidence']
    _require(rule is None or (manifest is not None and type(rule) is dict and
             rule.get('selection_ref') == asdict(manifest)),
             'SOURCE_BINDING_MISMATCH','selection','Inconsistent selection evidence',
             evidence={'source_status':'UNVERIFIED'})
    ref = SourceRef(**product['master_ref'])
    if seen is not None:
        initial = pending.get(ref)
        if isinstance(initial, ProductFactError):
            raise initial
        _record_boundary(initial, 'BEFORE_GET', seen)
        _check_boundary(ctx, ref, seen, 'AFTER_GET')
    try:
        ev = ProductSourceReader.read_verified(ctx.reader,ref,expected_version=ref.version)
    except Exception as exc:
        if seen:
            _remember_interruption({}, seen, exc)
        raise
    if seen is not None:
        _check_boundary(ctx, ref, seen, 'AFTER_VERIFIED')
    value = strict_json(ev.raw)
    _require(product['product_id']==binding.product_id
             and ev.raw==product['source_raw'] and value==product['source_payload']
             and hashlib.sha256(ev.raw).hexdigest()==ref.sha256
             and value.get('version')==ref.version,
             'SOURCE_SUBSTITUTION','master','Exact request, original bytes, SHA and version must agree')
    originals = {'MASTER':{'source_ref':asdict(ref),'raw_hex':ev.raw.hex()}}
    sku = None
    if binding.sku_id is not None:
        sku = ProductRepository.resolve_sku(ctx.repository,binding.product_id,binding.sku_id,
                                            expected_snapshot_id=ctx.snapshot_id,task_scope=task)
        _require(sku['product_id']==binding.product_id and sku['sku_id']==binding.sku_id
                 and sku['product_master_ref']==asdict(ref),
                 'SKU_PRODUCT_CONFLICT','sku','SKU must bind the exact selected master/product')
        sku_ref = SourceRef(**sku['source'])
        sev = ProductSourceReader.read_verified(ctx.reader,sku_ref,expected_version=sku_ref.version)
        _require(strict_json(sev.raw).get('version')==sku_ref.version,
                 'SOURCE_VERSION_MISMATCH','sku','Original SKU version must agree')
        originals['SKU'] = {'source_ref':asdict(sku_ref),'raw_hex':sev.raw.hex()}
    return {'mode':'SYNTHETIC_TEST_ONLY','device_binding_sha256':ctx.binding_digest,
            'context':{'product_id':binding.product_id,'sku_id':binding.sku_id,
                       'master_ref':asdict(ref),'task_scope':task,'repository_snapshot_id':ctx.snapshot_id},
            'originals':originals,'product':{k:v for k,v in product.items() if k!='source_raw'},'sku':sku,
            'selection_manifest_loaded':manifest is not None,
            'selection_manifest_ref':asdict(manifest) if manifest is not None else None,
            'selection_rule_matched':rule is not None,
            'repository_dependencies':strict_json(ctx.dependencies_raw)}


def _repository_dependencies(repository, snapshot_id):
    """Only the pinned public P2 interface may supply these frozen references."""
    packet = ProductRepository.source_dependencies(repository,expected_snapshot_id=snapshot_id)
    _require(type(packet) is dict and set(packet)=={'version','repository_snapshot_id','dependencies'}
             and packet['version']=='product-repository-dependencies/0.1.0'
             and packet['repository_snapshot_id']==snapshot_id,
             'DEPENDENCY_EVIDENCE_INVALID','source_dependencies','Exact snapshot-bound evidence required')
    rows = packet['dependencies']
    _require(type(rows) is dict and set(rows)=={'DESCRIPTOR','INDEX'},
             'DEPENDENCY_EVIDENCE_INVALID','dependencies','Both original dependencies required')
    for role,row in rows.items():
        _require(type(row) is dict and set(row)=={'source_ref','expected_sha256'}
                 and type(row['source_ref']) is dict
                 and set(row['source_ref'])=={'root','relative_path','sha256','version'},
                 'DEPENDENCY_EVIDENCE_INVALID',role,'Original reference and expected SHA required')
        ref = SourceRef(**row['source_ref'])
        _require(row['expected_sha256']==ref.sha256,
                 'DEPENDENCY_EVIDENCE_INVALID',role,'Expected SHA must equal the original trusted pin')
    return canonical(packet)


def _read_source_packet(binding, seen=None):
    _require(type(binding) is _SourceBinding and type(binding.context) is _ReaderContext
             and type(binding.context.repository) is ProductRepository
             and type(binding.context.reader) is ProductSourceReader,
             'FACT_OBJECT_UNTRUSTED','binding','Owned source binding required')
    try:
        _pins()
        first = _read_source_once(binding, seen)
        second = _read_source_once(binding, seen)
        _require(canonical(first)==canonical(second),'SOURCE_CHANGED_DURING_READ','aggregate',
                 'Two complete P1/P2 observations must agree')
        return first
    except ProductFactError:
        raise
    except Exception as exc:
        raise ProductFactError(getattr(exc,'code','SOURCE_READ_FAILED'),'product_facts',
                               'Upstream source rejected',cause=exc,
                               evidence={'source_status':'UNVERIFIED'}) from exc


def _source_state(source):
    _require(type(source) is ProductFactSource and source in _SOURCES,
             'FACT_OBJECT_UNTRUSTED','source','Only a live issued source is admitted; exports cannot be replayed')
    return _SOURCES[source]


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00','Z')


def _safe_text(value):
    try:
        return str(value).encode('utf-8', 'backslashreplace').decode('utf-8')
    except Exception:
        return '<unprintable ' + type(value).__name__ + '>'


def _describe_error(exc):
    code = getattr(exc, 'code', None)
    return {'type':type(exc).__name__, 'code':None if code is None else _safe_text(code),
            'location':_safe_text(getattr(exc, 'location', 'source')), 'message':_safe_text(exc)}


def _exception_graph(exc, stage):
    """Flat IDs retain shared/cyclic cause and context without a depth cap."""
    queue = [exc]
    ids = {id(exc): 0}
    nodes = []
    for index, item in enumerate(queue):
        node = dict(_describe_error(item), id=index, stage=stage,
                    suppress_context=item.__suppress_context__)
        for edge, other in (('cause', item.__cause__), ('context', item.__context__)):
            if other is not None and id(other) not in ids:
                ids[id(other)] = len(queue)
                queue.append(other)
            node[edge] = None if other is None else ids[id(other)]
        nodes.append(node)
    return nodes


def _diagnostic(exc, stage):
    return dict(_describe_error(exc), failure_stage=stage, chain_status='AVAILABLE',
                cause_chain=_exception_graph(exc, stage))


def _failure_refs(packet):
    """Only already-verified snapshot references; never discover refs in facts."""
    refs = {}
    def collect(value, label):
        if type(value) is dict:
            if set(value)=={'root','relative_path','sha256','version'}:
                refs.setdefault(tuple(sorted(value.items())),(label,value))
            else:
                for key,item in value.items():collect(item,label+'/'+key)
        elif type(value) is list:
            for i,item in enumerate(value):collect(item,label+'/'+str(i))
    # Prioritize the original fact source labels over repeated metadata refs.
    collect(packet['originals'],'/originals')
    collect(packet['product'].get('selection_evidence'),'/product/selection_evidence')
    if packet['selection_manifest_loaded']:
        collect(packet['selection_manifest_ref'],'/selection_manifest_ref')
    if packet['sku'] is not None:
        for key in ('source','authority_ref','ownership_review_ref','field_sources',
                    'product_master_ref','master_applicability'):
            collect(packet['sku'].get(key),'/sku/'+key)
    for role,row in packet['repository_dependencies']['dependencies'].items():
        collect(row['source_ref'],'/repository_dependencies/'+role)
    # Never discover more sources from unverified source_payload/fact values.
    return tuple(refs.values())


def _observation(label, ref):
    role = label.rsplit('/',1)[-1] if label.startswith('/repository_dependencies/') else label
    return {'source_ref':ref,'expected_sha256':ref['sha256'],'source_role':label,
            'dependency_role':role,'dependency_identity':digest({'role':role,'source_ref':ref}),
            'actual_sha256':None,'state':'UNAVAILABLE','dependency_status':'UNAVAILABLE',
            'observed_at_utc':_utc_now(),'phase':'POST_FAILURE_DIAGNOSTIC_ONLY'}


def _failure_observations(binding, packet):
    """Post-failure diagnostics only. Never repin a SourceRef or authorize data."""
    roots = strict_json(binding.context.roots_raw)
    observations = []
    for label,ref in _failure_refs(packet):
        obs = _observation(label,ref)
        reading = False
        try:
            resolved = resolve_path(ref['root'],ref['relative_path'],roots)
            obs['state'] = resolved['target_status']
            if obs['state']=='MISSING':
                obs.update(dependency_status='MISSING',failure_reason='Dependency file is absent')
            elif resolved.get('target_error'):
                summary = dict(resolved['target_error'], chain_status='UNAVAILABLE', failure_stage='STAT')
                obs.update(dependency_status='READ_ERROR',diagnostic_error=summary,
                           failure_reason='Dependency stat failed')
            elif obs['state']!='FILE':
                obs['failure_reason'] = 'Dependency is not a readable regular file'
            if obs['state']=='FILE':
                reading = True
                raw,_ = ProductSourceReader._read_once(binding.context.reader,Path(resolved['resolved_path']))
                obs['actual_sha256'] = hashlib.sha256(raw).hexdigest()
                obs['dependency_status'] = 'PRESENT_MATCH' if obs['actual_sha256']==ref['sha256'] else 'PRESENT_MISMATCH'
                if obs['dependency_status']=='PRESENT_MISMATCH':
                    obs['failure_reason'] = 'Actual dependency bytes differ from the original pin'
                try:
                    version = strict_json(raw).get('version')
                    if type(version) is str:
                        obs['embedded_version'] = _safe_text(version)
                    elif version is not None:
                        obs['invalid_version_type'] = type(version).__name__
                except Exception as exc:obs['parse_error'] = _diagnostic(exc, 'PARSE')
        except FileNotFoundError as exc:
            obs['state'] = 'MISSING'
            obs.update(dependency_status='MISSING',diagnostic_error=_diagnostic(exc, 'READ'),failure_reason=_safe_text(exc))
        except Exception as exc:
            obs['state'] = 'UNAVAILABLE'
            obs['diagnostic_error'] = _diagnostic(exc, 'READ' if reading else 'LOCATE')
            obs['dependency_status'] = 'READ_ERROR' if reading or isinstance(exc,OSError) else 'UNAVAILABLE'
            obs['failure_reason'] = _safe_text(exc)
        observations.append(obs)
    return observations


def _encode_failure(first):
    return canonical(first)


@dataclass(frozen=True)
class _FrozenTarget:
    ref: SourceRef
    original: Path
    resolved: Path
    file_id: tuple
    parent_id: tuple
    entry_names: frozenset

    @property
    def key(self):
        # Same identity predicate as samefile, qualified by the logical root
        # and pinned revision. Hash equality alone never links two sources.
        return self.ref.root, self.file_id, self.ref.version, self.ref.sha256

    def evidence(self):
        return dict(source_ref=asdict(self.ref), resolved_path=str(self.resolved),
                    device=str(self.file_id[0]), file_id=str(self.file_id[1]))


def _physical_id(path):
    stat = path.stat()
    if not stat.st_ino:
        raise OSError('Physical identity unavailable')
    return stat.st_dev, stat.st_ino


def _entry_names(resolved):
    # Freeze only proven names within the physical parent. Never enumerate
    # combinations of long and short spellings of every ancestor.
    yield os.path.normcase(resolved.name)
    if os.name == 'nt':
        import ctypes
        get_short = ctypes.windll.kernel32.GetShortPathNameW
        size = get_short(str(resolved), None, 0)
        if size:
            buf = ctypes.create_unicode_buffer(size)
            if 0 < get_short(str(resolved), buf, size) < size:
                short = Path(buf.value)
                if resolved.samefile(short):
                    yield os.path.normcase(short.name)


def _freeze_target(context, ref):
    original = dict(context.source_roots)[ref.root] / ref.relative_path
    try:
        path = original.resolve(strict=True)
        file_id = _physical_id(path)
        parent_id = _physical_id(path.parent)
        names = frozenset(_entry_names(path))
        if _physical_id(original) != file_id:
            raise OSError('Stable physical file identity unavailable')
        return _FrozenTarget(ref, original, path, file_id, parent_id, names)
    except (OSError, RuntimeError) as exc:
        raise _target_failure(ref,exc,'IDENTITY') from exc


def _target_failure(ref, exc, stage):
    error = ProductFactError('SOURCE_UNAVAILABLE',ref.relative_path,'Original target check failed',
                             cause=exc,evidence={'source_status':'UNVERIFIED'})
    error.stat_failure = dict(_diagnostic(exc,stage),source_ref=asdict(ref),raw_summary=None)
    return error


def _check_known_targets(targets):
    # A successful stat never replaces either complete P1/P2 read.
    for target in targets:
        try:
            if _physical_id(target.original) != target.file_id:
                raise OSError('Original physical source identity changed')
        except OSError as exc:
            raise _target_failure(target.ref,exc,'STAT') from exc


_P1_READ = getattr(getattr(ProductSourceReader,'read_verified',None),'__code__',None)
_P1_LOCATE = getattr(getattr(ProductSourceReader,'_locate',None),'__code__',None)
_P1_ONCE = ProductSourceReader._read_once.__code__


def _handle_observations(error, ref):
    """Copy only P1's actual fstat identities, including an interrupted read."""
    observations = []
    for failure in (error, error.__cause__):
        tb = getattr(failure, '__traceback__', None)
        bound = False
        while tb is not None:
            frame = tb.tb_frame
            tb = tb.tb_next
            if frame.f_code is _P1_READ:
                local = frame.f_locals
                bound = local.get('ref') is ref
                fields = (('path', 'stamp'), ('again', 'final'))
            elif bound and frame.f_code is _P1_ONCE:
                local = frame.f_locals
                fields = (('path', 'before'), ('path', 'after'))
            else:
                continue
            if not bound:
                continue
            for name, stage in fields:
                path, stamp = local.get(name), local.get(stage)
                if (isinstance(path, Path) and path.is_absolute() and type(stamp) is tuple
                        and len(stamp) == 5 and all(type(n) is int for n in stamp)
                        and stamp[1] > 0):
                    item = dict(stage=stage, resolved_path=str(path),
                                device=str(stamp[0]), file_id=str(stamp[1]))
                    if item not in observations:
                        observations.append(item)
    return observations


def _first_error(exc):
    """Capture the pinned P1 fault before diagnostic I/O.

    P1 exposes only relative_path on SourceReadError. Its existing traceback
    still contains the exact SourceRef and, for stat failures, the original
    resolver summary and any handle stamps. Never retain a frame, inspect
    unrelated code, infer a missing OS exception or guess a root by filename.
    """
    if isinstance(exc, ProductFactError) and hasattr(exc, 'stat_failure'):
        return exc.stat_failure
    current, seen = exc, set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, SourceReadError):
            ref = summary = read_ref = None
            tb = current.__traceback__
            while tb is not None:
                frame = tb.tb_frame
                if frame.f_code is _P1_READ or frame.f_code is _P1_LOCATE:
                    local_ref = frame.f_locals.get('ref')
                    if type(local_ref) is SourceRef:
                        ref = asdict(local_ref)
                        if frame.f_code is _P1_READ:
                            read_ref = local_ref
                    if frame.f_code is _P1_LOCATE:
                        result = frame.f_locals.get('result')
                        if type(result) is dict and type(result.get('target_error')) is dict:
                            summary = deepcopy(result['target_error'])
                tb = tb.tb_next
            lost = ref is None or summary is not None or (current.code=='SOURCE_UNAVAILABLE'
                                           and current.__cause__ is None)
            return dict(_describe_error(current),source_ref=ref,raw_summary=summary,
                        p1_observations=_handle_observations(current, read_ref) if read_ref else [],
                        source_ref_status='AVAILABLE' if ref is not None else 'UNAVAILABLE',
                        failure_stage='STAT' if summary is not None else 'READ',
                        chain_status='UNAVAILABLE' if lost else 'AVAILABLE',
                        upstream_type=('UNAVAILABLE' if lost else
                                       type(current.__cause__).__name__ if current.__cause__ else None))
        current = current.__cause__
    return dict(_describe_error(exc),source_ref=None,raw_summary=None,
                chain_status='UNAVAILABLE',failure_stage='SOURCE_RECHECK')


def _revoke(entries, exc, fault):
    # Stop every affected live capability before any fallible evidence work.
    for _, state in entries:
        state.invalidated = True
    when = _utc_now()
    captured = {}
    for obj, state in entries:
        try:
            # The same logical snapshot can refer to different physical files.
            # Only identical ordered bindings may share a captured record.
            record_key = (obj.digest, state.targets)
            previous = captured.get(record_key)
            if previous is None:
                _capture_failure(state, obj, _Record.to_dict(obj), exc, when, fault)
                captured[record_key] = state
            else:
                state.first = deepcopy(previous.first)
                state.first_failure_raw = previous.first_failure_raw
                state.persistence = previous.persistence
                state.save_error = deepcopy(previous.save_error)
        except Exception as err:
            state.persistence = 'EVIDENCE_PERSIST_FAILED'
            state.save_error = _diagnostic(err, 'CAPTURE')


def _master_boundary(ctx, ref):
    """Independent PC01 observation. Neither a P1 handle nor proof of authority."""
    root = dict(ctx.source_roots)[ref.root]
    original = root / ref.relative_path
    if '..' in original.parts or not original.is_relative_to(root):
        return None
    try:
        path = original.resolve(strict=True)
        if not path.is_relative_to(root):
            return None
        parent = _physical_id(path.parent)
    except FileNotFoundError:
        return None  # Keep the normal P1 missing-source diagnostics.
    except (OSError, RuntimeError) as exc:
        raise _target_failure(ref, exc, 'IDENTITY') from exc
    target = _freeze_target(ctx, ref)
    try:
        if (target.resolved != path or target.parent_id != parent
                or _physical_id(path.parent) != parent):
            raise OSError('Unstable directory entry')
    except OSError as exc:
        raise _target_failure(ref, exc, 'IDENTITY') from exc
    return target


@dataclass(frozen=True)
class _AbsentLeaf:
    """A directory observed without this leaf. Never evidence of file ownership."""
    parent_id: tuple
    path: Path


def _absent_leaf(ctx, ref):
    root = dict(ctx.source_roots)[ref.root]
    original = root / ref.relative_path
    if '..' in original.parts or not original.is_relative_to(root):
        return None
    try:
        parent = original.parent.resolve(strict=True)
        if not parent.is_relative_to(root) or not parent.is_dir():
            return None
        anchor = _physical_id(parent)
        try:
            original.lstat()
        except FileNotFoundError:
            if (original.parent.resolve(strict=True) == parent
                    and _physical_id(parent) == anchor):
                return _AbsentLeaf(anchor, parent / original.name)
    except (OSError, RuntimeError):
        # Let P1 report its own failure. No guessed directory association.
        return None
    return None


def _remember_absent_interruption(source, absent, fault):
    # Keep the handle at its actual path via _remember_handles. A prior empty
    # entry is only a reason to veto fallback, not the handle's proven parent.
    for item in fault.get('p1_observations', ()):
        actual = Path(item['resolved_path'])
        if actual != absent.path:
            continue
        entry = _entry_key(source, absent.parent_id, os.path.normcase(absent.path.name))
        key = (source.root, (int(item['device']), int(item['file_id'])),
               source.version, source.sha256)
        _ENTRY_HISTORY.setdefault(('PC01_WITNESS',) + entry, set()).add(
            (source, actual, 'P1_AFTER_ABSENT_' + item['stage'], key))


def _master_candidates(binding):
    # Same pinned layout as _check_ownership. Never choose between masters:
    # only get() or the bound failure identifies which observation to retain.
    ctx = binding.context
    repo = ctx.repository
    rows = repo._ProductRepository__groups.get(binding.product_id, ())
    masters = dict(repo._ProductRepository__descriptor.masters)
    refs = {masters[row[0]] for _, row in rows if row[0] in masters}
    pending = {}
    for ref in refs:
        try:
            pending[ref] = _master_boundary(ctx, ref) or _absent_leaf(ctx, ref)
        except ProductFactError as exc:
            # A different candidate's missing access is not a selection rule.
            pending[ref] = exc
    return pending


def _record_boundary(target, stage, seen):
    if not isinstance(target, _FrozenTarget):
        return
    seen.add(target)
    # Only negative evidence. Never add an owner, spelling or trusted parent.
    # A different name of the same directory cannot hide this observation.
    for leaf in target.entry_names:
        entry = _entry_key(target.ref, target.parent_id, leaf)
        _ENTRY_HISTORY.setdefault(('PC01_WITNESS',) + entry, set()).add(
            (target.ref, target.resolved, stage, target.key))


def _mark_uncertain(prior):
    # A veto on this previously observed entry only. Never infer the parent
    # of a later P1 handle from an earlier or a restored path.
    for leaf in prior.entry_names:
        entry = _entry_key(prior.ref, prior.parent_id, leaf)
        _ENTRY_HISTORY.setdefault(('PC01_WITNESS',) + entry, set()).add(
            (prior.ref, prior.resolved, 'UNVERIFIED_GAP', None))


def _remember_interruption(pending, seen, exc):
    # P1's interrupted fstat can disagree with the PC01 boundary. Keep its
    # exact path/stamps in P1_HANDLE; a disagreement disqualifies fallback
    # even if the original directory comes back under a different name.
    fault = _first_error(exc)
    ref = fault.get('source_ref')
    for source, target in pending.items():
        if asdict(source) == ref:
            if isinstance(target, _AbsentLeaf):
                _remember_absent_interruption(source, target, fault)
            else:
                _record_boundary(target, 'BEFORE_GET', seen)
    stamps = {(int(i['device']), int(i['file_id']))
              for i in fault.get('p1_observations', ())}
    for prior in seen:
        if asdict(prior.ref) == ref and stamps and stamps != {prior.file_id}:
            _mark_uncertain(prior)


def _check_boundary(ctx, ref, seen, stage):
    current = _master_boundary(ctx, ref)
    _record_boundary(current, stage, seen)
    if current is None:
        # A successful call ended without a visible target. Do not assume
        # that the earlier file was necessarily the one read inside P2.
        for prior in seen:
            _mark_uncertain(prior)
    if current is None or seen != {current}:
        raise ProductFactError('SOURCE_CHANGED_DURING_READ', ref.relative_path,
                               'Master entry changed during acquisition',
                               evidence={'source_status': 'UNVERIFIED',
                                         'source_identity_status': 'UNVERIFIED',
                                         'matched_instances': 0})


def _entry_key(ref, parent_id, leaf):
    return ref.root, parent_id, leaf, ref.version, ref.sha256


def _path_key(kind, root, source, path):
    # Different tuple shape from physical entries. These records can veto a
    # fallback, but are never themselves candidates for revocation.
    return kind, source.root, root, path, source.version, source.sha256


def _parent_key(root, source, parent):
    return 'PARENT', source.root, root, parent


def _remember_entries(context, targets):
    roots = dict(context.source_roots)
    for target in targets:
        ref = target.ref
        root = roots[ref.root]
        parent = target.resolved.parent
        _ENTRY_HISTORY.setdefault(_parent_key(root, ref, parent), set()).add(target.parent_id)
        spellings = {target.original, target.resolved}
        for leaf in target.entry_names:
            entry = _entry_key(ref, target.parent_id, leaf)
            _ENTRY_HISTORY.setdefault(entry, set()).add(target.key)
            spellings.add(parent / leaf)
        # Only spellings of this directory entry, never its other hard links.
        for path in spellings:
            names = _path_key('SPELLINGS', root, ref, path)
            _ENTRY_HISTORY.setdefault(names, set()).update(spellings)


def _remember_handles(root, source, fault):
    """Record P1's observations before any further filesystem access."""
    observed = set()
    original = root / source.relative_path
    for item in fault.get('p1_observations', ()):
        path = Path(item['resolved_path'])
        if any('..' in p.parts or not p.is_relative_to(root) for p in (original, path)):
            raise ValueError('Unbound P1 handle path')
        key = (source.root, (int(item['device']), int(item['file_id'])),
               source.version, source.sha256)
        observation = (source, path, item['stage'], key)
        for location in {original, path}:
            slot = _path_key('P1_HANDLE', root, source, location)
            _ENTRY_HISTORY.setdefault(slot, set()).add(observation)
        observed.add((path, key))
    return observed


def _confirm_handles(root, source, path, parent_id, observed):
    # The post-failure directory alone cannot establish where the handle was
    # opened. A previously frozen anchor must agree before writing any owner.
    parent = path.parent
    anchors = _ENTRY_HISTORY.get(_parent_key(root, source, parent), set())
    original = root / source.relative_path
    if (anchors != {parent_id} or original.parent.resolve(strict=True) != parent
            or any(actual.parent != parent for actual, _ in observed)):
        return False
    for actual, key in observed:
        for name in {actual.name, original.name}:
            entry = _entry_key(source, parent_id, os.path.normcase(name))
            _ENTRY_HISTORY.setdefault(entry, set()).add(key)
    return True


def _conflicting_handle(root, source, path, owner):
    locations = {root / source.relative_path, path}
    for spelling in tuple(locations):
        names = _path_key('SPELLINGS', root, source, spelling)
        locations.update(_ENTRY_HISTORY.get(names, ()))
    for location in locations:
        slot = _path_key('P1_HANDLE', root, source, location)
        if any(key != owner for _, _, _, key in _ENTRY_HISTORY.get(slot, ())):
            return True
    return False


def _failure_identity(context, fault, frozen, acquired=()):
    """Find one previously bound identity. No diagnostic read can authorize use."""
    ref = fault['source_ref']
    unknown = (None, 'UNAVAILABLE')
    if not ref:
        return unknown
    if frozen is not None:
        # An existing snapshot owns the pre-failure identity even when its
        # location has since been reused by an unrelated file.
        keys = {t.key for t in frozen.targets if asdict(t.ref) == ref}
        return (keys.pop(), 'SNAPSHOT') if len(keys) == 1 else unknown

    try:
        source = SourceRef(**ref)
        roots = strict_json(context.roots_raw)
        root = dict(context.source_roots)[source.root]
        # Only this acquisition and this exact reference qualify. Earlier
        # snapshots must not veto precise attribution to a still-live B.
        prior = tuple(t for t in acquired if t.ref == source)
        observed = _remember_handles(root, source, fault)
        handles = {key for _, key in observed}
        if Path(roots[source.root]).resolve(strict=True) != root:
            return unknown
        resolved = resolve_path(source.root,source.relative_path,roots)
        path = Path(resolved['resolved_path'])
        if not path.is_relative_to(root):
            return unknown
        if resolved['target_status'] == 'FILE':
            # A live target is identified exactly as it was at issuance.
            # This includes a previously unseen hard link and mixed 8.3 names.
            current = _freeze_target(context,source)
            if current.resolved != path:
                return unknown
            # The file can have returned between a failed P1 lookup and this
            # stat. The present entry cannot erase a different observed owner.
            if any(t.key != current.key or t.parent_id != current.parent_id for t in prior):
                fault['observed_identity'] = current.evidence()
                return unknown
            # Record the observed owner before filtering live peers. This is
            # historical evidence only, never a source or an issuance.
            if observed and not _confirm_handles(root, source, path, current.parent_id, observed):
                return unknown
            _remember_entries(context, (current,))
            fault['observed_identity'] = current.evidence()
            if handles and handles != {current.key}:
                return unknown
            return current.key, 'PHYSICAL_FILE'
        if resolved['target_status'] != 'MISSING':
            return unknown
        # Only an absent leaf is recoverable from the frozen directory entry.
        # A missing/replaced parent, ambiguous prior IDs or a stat denial
        # cannot be resolved by a path string or a content hash.
        directory = path.parent.resolve(strict=True)
        if directory != path.parent:
            return unknown
        parent = _physical_id(directory)
        anchors = _ENTRY_HISTORY.get(_parent_key(root, source, directory), set())
        if anchors and anchors != {parent}:
            return unknown
        if observed and not _confirm_handles(root, source, path, parent, observed):
            return unknown
        leaf = os.path.normcase(path.name)
        entry = _entry_key(source, parent, leaf)
        owners = _ENTRY_HISTORY.get(entry, ())
        if len(owners) != 1 or (handles and handles != owners):
            return unknown
        owner = next(iter(owners))
        if any(t.key != owner or t.parent_id != parent for t in prior):
            return unknown
        witnesses = _ENTRY_HISTORY.get(('PC01_WITNESS',) + entry, ())
        if any(key != owner for _, _, _, key in witnesses):
            return unknown
        if _conflicting_handle(root, source, path, owner):
            return unknown
        return owner, 'FROZEN_DIRECTORY_ENTRY'
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError):
        return unknown


def _revoke_related(binding, exc, trigger=None, *, acquired=()):
    # Called under _COHORT_LOCK for both first issuance and revalidation.
    # The initiating snapshot always fails closed, even with no reliable ref.
    if trigger is not None:
        trigger[1].invalidated = True
    fault = _first_error(exc)
    # Resolve against all confirmed observations before testing eligibility.
    key,basis = _failure_identity(binding.context,fault,
                                  trigger[1] if trigger is not None else None, acquired)
    entries = [trigger] if trigger is not None else []
    if key is not None:
        entries.extend((obj,s) for obj,s in list(_SOURCES.items())
                       if not s.invalidated and key in s.keys)
    identity = dict(identity_basis=basis, matched_instances=len(entries) if key is not None else 0,
                    source_identity_status='BOUND' if key is not None else 'UNVERIFIED')
    fault.update(identity)
    if isinstance(exc,ProductFactError):
        exc.evidence.update(identity,source_status='UNVERIFIED')
        if fault.get('p1_observations'):
            exc.evidence['p1_observations'] = deepcopy(fault['p1_observations'])
        if 'observed_identity' in fault:
            exc.evidence['observed_identity'] = deepcopy(fault['observed_identity'])
    _revoke(entries,exc,fault)


def _revoke_peers(source, state, exc):
    _revoke_related(state.binding,exc,(source,state))


def _failed_read(binding, exc, seen=()):
    acquired = tuple(seen)
    if acquired and isinstance(exc, ProductFactError):
        exc.evidence['acquisition_identities'] = sorted(
            (t.evidence() for t in acquired), key=canonical)
    _revoke_related(binding, exc, acquired=acquired)


def _capture_failure(state, source, frozen, exc, when, fault):
    # Revocation is independent of diagnostics, encoding and any later I/O.
    state.invalidated = True
    graph = _exception_graph(exc, 'SOURCE_RECHECK')
    chain, seen, index = [], set(), 0
    while index is not None and index not in seen:
        seen.add(index)
        node = graph[index]
        chain.append({k:node[k] for k in ('type', 'code', 'location', 'message')})
        index = node['cause']
    sid = source.digest
    deps = frozen['repository_dependencies']['dependencies']
    identities = [t.evidence() for t in state.targets]
    first = {
        'kind':'PC01_SOURCE_FIRST_FAILURE', 'version':'pc01-first-failure/1.3.0',
        'first_source_error':deepcopy(fault),
        'source_identities':identities,
        'failure_id':digest({'source_snapshot_id':sid,'detected_at':when,
                             'source_identities':identities}),
        'snapshot_id':sid, 'source_snapshot_id':sid,
        'repository_snapshot_id':frozen['context']['repository_snapshot_id'],
        'product_id':frozen['context']['product_id'], 'sku_id':frozen['context']['sku_id'],
        'first_failure_time':when, 'first_detected_at_utc':when,
        'reason_code':graph[0]['code'] or 'SOURCE_READ_FAILED',
        'failure_reason':graph[0]['message'], 'exception_type':graph[0]['type'],
        'exception_message':graph[0]['message'], 'failure_stage':'SOURCE_RECHECK',
        'upstream':chain[0], 'error_chain':chain, 'cause_chain':graph,
        'descriptor_identity':deps['DESCRIPTOR'], 'index_identity':deps['INDEX'],
        'source_observations':[]}
    state.first = first
    try:
        first['source_observations'] = _failure_observations(state.binding, frozen)
    except Exception as err:
        detail = _diagnostic(err, 'DIAGNOSTICS')
        first['diagnostic_error'] = detail
        first['source_observations'] = [
            {**_observation(label,ref), 'diagnostic_error':detail,
             'failure_reason':detail['message']} for label,ref in _failure_refs(frozen)]
    try:
        raw = _encode_failure(first)
        if strict_json(raw) != first:
            raise ValueError('First failure encoding did not round-trip')
        state.first_failure_raw = raw
    except Exception as err:
        state.persistence = 'EVIDENCE_PERSIST_FAILED'
        state.save_error = _diagnostic(err, 'SERIALIZE')


def _failure_status(state):
    return {'observed_invalidated':state.invalidated,
            'source_identities':[t.evidence() for t in state.targets],
            'snapshot_status':'SNAPSHOT_INVALIDATED' if state.invalidated else 'NOT_OBSERVED_INVALID',
            'persistence_status':state.persistence, 'persistence_error':deepcopy(state.save_error),
            'first_failure':deepcopy(state.first)}


def _write_evidence(stream, raw):
    return stream.write(raw)


def _save_failure(source, destination):
    """Explicit create-only export. No load/resume path and no source writes."""
    state = _source_state(source)
    with state.lock:
        _require(state.invalidated, 'NO_FIRST_FAILURE', 'source', 'No observed failure')
        raw = state.first_failure_raw
        if raw is None:
            return _failure_status(state)
        temp = None
        stage = 'PATH_ISOLATION'
        try:
            target = _export_target(state.binding.context, destination)
            stage = 'OPEN'
            with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
                temp = Path(stream.name)
                stage = 'WRITE'
                if _write_evidence(stream, raw) != len(raw):
                    raise OSError('Short evidence write')
                stream.flush()
                os.fsync(stream.fileno())
            stage = 'READBACK'
            if temp.read_bytes() != raw:
                raise OSError('Partial or altered evidence')
            stage = 'PATH_ISOLATION'
            _export_target(state.binding.context, target)
            stage = 'PUBLISH'
            # Neither operation may replace an existing file.
            if os.name == 'nt':
                os.rename(temp, target)
                temp = None
            else:
                os.link(temp, target)
            stage = 'VERIFY_PUBLISHED'
            if target.read_bytes() != raw:
                raise OSError('Published evidence differs')
            state.persistence = 'EVIDENCE_PERSISTED'
            state.save_error = None
        except Exception as err:
            state.persistence = 'EVIDENCE_PERSIST_FAILED'
            state.save_error = _diagnostic(err, stage)
        finally:
            if temp is not None:
                try:
                    temp.unlink(missing_ok=True)
                except OSError as err:
                    state.persistence = 'EVIDENCE_PERSIST_FAILED'
                    state.save_error = {'original':state.save_error, 'cleanup':_diagnostic(err,'CLEANUP')}
        return _failure_status(state)


def _verify_source(source):
    state = _source_state(source)
    with state.lock:
        cause = None
        if not state.invalidated:
            frozen = _Record.to_dict(source)
            try:
                _check_known_targets(state.targets)
                current = _read_source_packet(state.binding)
                raw = canonical(current)
                _require(raw==canonical(frozen),'SOURCE_SNAPSHOT_DRIFT','source',
                         'Verified source differs from the fixed source snapshot')
                return raw
            except Exception as exc:
                cause = exc
                _revoke_peers(source, state, exc)
        error = ProductFactError('FACT_SNAPSHOT_INVALIDATED','source',
                                 'Rebuild explicitly; restoration does not revive old evidence')
        # Error reporting must not depend on serializing the failed evidence.
        error.evidence = dict(_failure_status(state), source_digest=source.digest,
                              source_status='UNVERIFIED')
        if state.first is not None:
            error.upstream = deepcopy(state.first['upstream'])
        raise error from cause


def _current_source_status(source):
    _verify_source(source)
    return {'status':'CURRENT_SOURCE_EVIDENCE_ONLY','source_digest':source.digest,
            'fact_authority':'NOT_EVALUATED','production_ready':False}


def _snapshot_args(source, field):
    body, audit = _extract(source, field)
    return body, source, audit, field
