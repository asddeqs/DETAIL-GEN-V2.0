"""Selected-source identity evidence only; never a DETAIL/native input adapter."""
from copy import deepcopy
from dataclasses import asdict
import hashlib
import os
from pathlib import Path
import stat

from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest, scope
from ecommerce_visual.infrastructure.paths.path_resolver import resolve_path

VIEW_VERSION = 'detail-identity-view/0.1.0'
MODE = 'DETAIL_IDENTITY_SIDECAR_READ_ONLY'
UNADAPTED = 'DETAIL_NATIVE_IDENTITY_VIEW_UNADAPTED'
PINS = {
    'src/ecommerce_visual/repositories/product/reader.py': '9c081a79408bc0e8dfe25db89299592fcd3bd0522d42eaec2a54c6e72d511002',
    'src/ecommerce_visual/repositories/product/repository.py': 'f7498af826f91fcc6ba5d342d3d5482c47b2324b54f39c6e5f447f7e22e069b3',
    'src/ecommerce_visual/repositories/product/sku_source.py': '7e8dcac7213595e29d1215a3ab69a63eeae7768893ad3f30a1901db743117a81',
    'src/ecommerce_visual/infrastructure/paths/path_resolver.py': '3cdb742de4971a8aca617f4fa2db17f411c2e85454d9c32e0ea8162a9263ca35',
}


class IdentityViewError(ValueError):
    def __init__(self, code, location, message, *, evidence=None, cause=None):
        self.code, self.location = code, str(location)
        self.evidence = deepcopy(evidence or {})
        self.upstream = None if cause is None else {
            'type': type(cause).__name__, 'code': getattr(cause, 'code', None),
            'location': str(getattr(cause, 'location', location)), 'message': str(cause)}
        super().__init__(f'{code}: {location}: {message}')


def require(ok, code, location, message):
    if not ok:
        raise IdentityViewError(code, location, message)


def check_pins():
    root = Path(__file__).resolve().parents[3]
    for name, pin in PINS.items():
        require(hashlib.sha256((root/name).read_bytes()).hexdigest() == pin,
                'DEPENDENCY_PIN_MISMATCH', name, 'Approved bytes changed; no automatic refresh')


def observations(value):
    return [dict(source_field='$.'+key, presence='MISSING' if key not in value else 'NULL' if value[key] is None else 'VALUE',
                 **({'raw_value': deepcopy(value[key])} if key in value else {})) for key in ('id', 'product_id')]


def native_status(value):
    return UNADAPTED if 'product_id' not in value else 'DETAIL_NATIVE_IDENTITY_NOT_VALIDATED'


class IdentityView:
    """Owned immutable snapshot. Frozen export never attests current usability."""
    __slots__ = ('__body', '__guard', '__invalidated', '__file_verifier')

    def __init__(self):
        raise TypeError('Use DetailIdentityReader.inspect with pinned original sources')

    @classmethod
    def _create(cls, body, guard, verifier):
        obj = object.__new__(cls)
        obj.__body, obj.__guard, obj.__file_verifier = deepcopy(body), guard, verifier
        obj.__body['view_digest'] = digest(body)
        obj.__invalidated = False
        return obj

    @property
    def view_digest(self):
        return self.__body['view_digest']

    def to_dict(self):
        """Previously verified frozen payload, not a fresh file/permission check."""
        return deepcopy(self.__body)

    def export_evidence(self):
        return dict(identity_view=self.to_dict(), observed_invalidated=self.__invalidated,
                    audience='FROZEN_REVIEW_ONLY', current_use_authorized=False, production_ready=False)

    def verify_current(self):
        cause = None
        if not self.__invalidated:
            try:
                self.__invalidated = digest(self.__guard()) != self.view_digest
            except Exception as exc:
                self.__invalidated, cause = True, exc
        if self.__invalidated:
            raise IdentityViewError('IDENTITY_VIEW_INVALIDATED', 'view', 'Rebuild explicitly; restore does not revive the snapshot',
                                    evidence=self.export_evidence(), cause=cause) from cause
        return dict(status='CURRENT_SIDECAR_EVIDENCE_ONLY', view_digest=self.view_digest,
                    native_status=self.__body['native_status'], production_ready=False, authorization='NOT_EVALUATED')

    def verify_view_file(self, view_ref):
        self.verify_current()
        result = self.__file_verifier(view_ref, self.to_dict())
        self.verify_current()
        return result


class DetailIdentityReader:
    """Audit an explicitly selected row/master. No product get/list or selection policy."""
    __slots__ = ('__reader', '__roots', '__descriptor_ref', '__source_kind')

    def __init__(self):
        raise TypeError('Use DetailIdentityReader.open')

    @classmethod
    def open(cls, *, roots, descriptor_ref, source_kind):
        check_pins()
        require(type(descriptor_ref) is SourceRef and type(roots) is dict and bool(roots)
                and all(type(k) is str and type(v) is str for k, v in roots.items()),
                'SOURCE_BINDING_INVALID', 'assembly', 'Explicit SourceRef and owned roots required')
        require(source_kind in ('SYNTHETIC_TEST_ONLY', 'ORIGINAL_READ_ONLY'),
                'SOURCE_KIND_INVALID', 'source_kind', 'Explicit audit data classification required')
        obj = object.__new__(cls)
        obj.__roots, obj.__descriptor_ref, obj.__source_kind = deepcopy(roots), descriptor_ref, source_kind
        obj.__reader = ProductSourceReader(roots=deepcopy(roots))
        obj.__path(descriptor_ref)
        obj.__reader.load_descriptor(descriptor_ref)
        return obj

    def __path(self, ref):
        require(type(ref) is SourceRef, 'SOURCE_REF_INVALID', 'source_ref', 'Pinned P1 SourceRef required')
        located = resolve_path(ref.root, ref.relative_path, self.__roots)
        # Restrict this new consumer's support surface; do not replace Resolver.
        # Inspect lexical ancestors too, before resolution could hide a link.
        lexical = Path(self.__roots[ref.root])/ref.relative_path
        for part in reversed((lexical, *lexical.parents)):
            try:
                info = part.lstat()
            except FileNotFoundError:
                break
            require(not stat.S_ISLNK(info.st_mode) and not getattr(info, 'st_reparse_tag', 0),
                    'LINK_SOURCE_UNSUPPORTED', part, 'No symlink/junction/reparse source support in this batch')
        return Path(located['resolved_path'])

    def __separate(self, left, right):
        lpath, rpath = self.__path(left), self.__path(right)
        require(lpath != rpath and not (lpath.exists() and rpath.exists() and os.path.samefile(lpath, rpath)),
                'REFERENCE_ROLE_COLLISION', right.relative_path, 'Original, derived and view must be separate files')

    def __payload(self, index_row, master_ref, task_scope, derived_ref):
        diagnostic = dict(master_ref=asdict(master_ref), canonical_product_id=None,
                          native_status='DETAIL_NATIVE_IDENTITY_NOT_VERIFIED')
        try:
            check_pins()
            require(master_ref.version != VIEW_VERSION, 'ORIGINAL_REFERENCE_REQUIRED', 'master_ref', 'View is not an original master')
            self.__path(self.__descriptor_ref)
            descriptor = self.__reader.load_descriptor(self.__descriptor_ref)
            self.__path(descriptor.index); self.__path(master_ref)
            index = self.__reader.inspect_index(descriptor)
            require(dict(descriptor.masters).get(index_row[0]) == master_ref,
                    'MASTER_REF_MISMATCH', 'master_ref', 'Explicit original source differs from descriptor mapping')
            raw = self.__reader.read_verified(master_ref, expected_version=master_ref.version)
            value = strict_json(raw.raw, master_ref.relative_path)
            diagnostic.update(actual_original_sha256=raw.actual_sha256, identity_observations=observations(value),
                              native_status=native_status(value), observation_status='RAW_SOURCE_NOT_YET_IDENTITY_VALIDATED')
            identity = self.__reader.read_master(descriptor, index_row)
            require(identity.evidence == raw, 'SOURCE_CHAIN_MISMATCH', 'master', 'Identity and raw evidence differ')
            primary = 'id' if identity.profile == 'product-master-id/1.0.0' else 'product_id'
            derived = None; differences = []
            if derived_ref is not None:
                require(derived_ref.version != VIEW_VERSION, 'DERIVED_REFERENCE_REQUIRED', 'derived_ref', 'View is not a derived master')
                self.__separate(master_ref, derived_ref)
                ev = self.__reader.read_verified(derived_ref, expected_version=derived_ref.version)
                data = strict_json(ev.raw, derived_ref.relative_path)
                require(data.get('version') == derived_ref.version, 'SOURCE_VERSION_MISMATCH', 'derived.version', 'No version inference')
                present = [k for k in ('id', 'product_id') if k in data]
                for key in present:
                    if type(data[key]) is not str or data[key] != identity.product_id:
                        differences.append(dict(code='DERIVED_IDENTITY_DIFFERENCE', source_field='$.'+key, raw_value=deepcopy(data[key]),
                                                original_value=identity.product_id, source_ref=asdict(derived_ref)))
                if not present:
                    differences.append(dict(code='DERIVED_IDENTITY_MISSING', source_ref=asdict(derived_ref)))
                derived = dict(role='DERIVED_MASTER', source_ref=asdict(derived_ref), actual_sha256=ev.actual_sha256,
                               identity_observations=observations(data), lineage_status='NOT_VERIFIED_NO_AUTHORITY_INFERRED')
            # A row/ref names the selected source, not authority to merge other masters.
            alternatives = [dict(data_row=n, index_values=list(row)) for n, row in enumerate(index.rows, 1)
                            if row[1] == identity.product_id and row != index_row]
            body = dict(version=VIEW_VERSION, mode=MODE, source_kind=self.__source_kind, production_ready=False,
                        canonical_product_id=identity.product_id, source_field='$.'+primary, raw_value=deepcopy(value[primary]),
                        identity_observations=observations(value), identity_profile=identity.profile,
                        view_profile_version=VIEW_VERSION, source_ref=asdict(master_ref), master_ref=asdict(master_ref),
                        actual_original_sha256=identity.evidence.actual_sha256,
                        descriptor_ref=asdict(self.__descriptor_ref), index_ref=asdict(descriptor.index), index_values=list(index_row),
                        task_scope=deepcopy(task_scope), task_scope_status='CALLER_DECLARED_NOT_TASKPLAN_VERIFIED',
                        source_kind_status='CALLER_DECLARED_AUDIT_CLASSIFICATION', identity_status='SELECTED_SOURCE_IDENTITY_VERIFIED',
                        master_selection_status='EXPLICIT_SOURCE_ONLY_NOT_GLOBAL_MASTER_SELECTION',
                        other_index_candidates=alternatives, native_status=native_status(value),
                        comparison_status='NO_DERIVED_REFERENCE' if derived is None else 'DERIVED_IDENTITY_DIFFERENCE' if differences else 'IDENTITY_VALUES_MATCH_ONLY_LINEAGE_UNVERIFIED',
                        mismatches=differences, references=dict(
                            original=dict(role='ORIGINAL_MASTER', source_ref=asdict(master_ref), actual_sha256=raw.actual_sha256),
                            derived=derived, identity_view=dict(role='IDENTITY_VIEW', format_version=VIEW_VERSION,
                                digest_kind='CANONICAL_PAYLOAD_SHA256_NOT_ORIGINAL_FILE_SHA')),
                        roots_digest=digest(self.__roots), approved_dependency_pins=deepcopy(PINS),
                        sidecar_code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                        fact_authority='NOT_EVALUATED', authorization='NOT_EVALUATED',
                        sku_status='NOT_QUERIED', unverified_facts=['color','packaging','size_or_spec'],
                        taskplan_adaptation='NOT_INSTALLED', native_execution=False)
            self.__reader.read_verified(self.__descriptor_ref, expected_version=self.__descriptor_ref.version)
            self.__reader.read_verified(descriptor.index, expected_version=descriptor.index.version)
            self.__reader.read_verified(master_ref, expected_version=master_ref.version)
            if derived_ref is not None:self.__reader.read_verified(derived_ref, expected_version=derived_ref.version)
            return body
        except Exception as exc:
            if isinstance(exc, IdentityViewError):
                exc.evidence = {**diagnostic, **exc.evidence}
                raise
            raise IdentityViewError(getattr(exc, 'code', 'SOURCE_READ_FAILED'), getattr(exc, 'location', 'source'),
                                    str(exc), evidence=diagnostic, cause=exc) from exc

    def inspect(self, *, index_row, master_ref, task_scope, derived_ref=None):
        require(type(index_row) is tuple and len(index_row) == 7 and all(type(x) is str for x in index_row)
                and type(master_ref) is SourceRef and (derived_ref is None or type(derived_ref) is SourceRef),
                'REQUEST_INVALID', 'request', 'Original P1 row and explicit original/derived refs required')
        require(type(task_scope) is dict, 'TASK_SCOPE_REQUIRED', 'task_scope', 'Explicit task/run scope required')
        selected_scope = scope(task_scope)
        guard = lambda:self.__payload(index_row, master_ref, selected_scope, derived_ref)
        body = guard()
        require(guard() == body, 'SOURCE_CHANGED_DURING_VIEW', 'sources', 'Source observations changed during assembly')
        def verify_file(view_ref, expected):
            require(type(view_ref) is SourceRef and view_ref.version == VIEW_VERSION,
                    'VIEW_REFERENCE_INVALID', 'view_ref', 'Separate pinned view format reference required')
            self.__separate(master_ref, view_ref)
            if derived_ref is not None:self.__separate(derived_ref, view_ref)
            ev = self.__reader.read_verified(view_ref, expected_version=VIEW_VERSION)
            data = strict_json(ev.raw, view_ref.relative_path)
            require('view_digest' in data and digest({k:v for k,v in data.items() if k!='view_digest'}) == data['view_digest'],
                    'VIEW_DIGEST_MISMATCH', 'view_digest', 'View digest covers only its canonical payload')
            require(data == expected, 'VIEW_CONTENT_MISMATCH', 'view', 'Pinned view differs from selected source/task/profile')
            return dict(role='IDENTITY_VIEW', view_ref=asdict(view_ref), actual_view_file_sha256=ev.actual_sha256,
                        view_digest=data['view_digest'], original_ref=asdict(master_ref),
                        actual_original_sha256=expected['actual_original_sha256'], authorization='NOT_EVALUATED', production_ready=False)
        return IdentityView._create(body, guard, verify_file)

    def diagnose(self, **request):
        try:
            return dict(status='SIDECAR_VIEW_CREATED_NOT_NATIVE_ADAPTED', **self.inspect(**request).export_evidence())
        except Exception as exc:
            evidence = deepcopy(getattr(exc, 'evidence', {}))
            return dict(status='IDENTITY_READ_REJECTED', mode=MODE, production_ready=False, canonical_product_id=None,
                        native_status=evidence.get('native_status', 'DETAIL_NATIVE_IDENTITY_NOT_VERIFIED'),
                        error=dict(code=getattr(exc, 'code', 'REQUEST_OR_SOURCE_ERROR'), type=type(exc).__name__, message=str(exc),
                                   upstream=deepcopy(getattr(exc, 'upstream', None))), source_evidence=evidence,
                        authorization='NOT_EVALUATED', native_execution=False)


def compare_identity_views(left, right):
    require(type(left) is IdentityView and type(right) is IdentityView,
            'IDENTITY_VIEW_REQUIRED', 'comparison', 'Owned views required, not exported dictionaries')
    left.verify_current(); right.verify_current()
    a, b = left.to_dict(), right.to_dict()
    differences = [dict(field=key, left=deepcopy(a[key]), right=deepcopy(b[key]),
                        left_master_ref=a['master_ref'], right_master_ref=b['master_ref'])
                   for key in ('canonical_product_id','master_ref','task_scope','source_field','raw_value') if a[key]!=b[key]]
    left.verify_current(); right.verify_current()
    return dict(mode=MODE, production_ready=False, authorization='NOT_EVALUATED',
                status='CANONICAL_IDENTITY_CONFLICT' if a['canonical_product_id']!=b['canonical_product_id'] else
                       'CONTEXT_OR_SOURCE_DIFFERENCE' if differences else 'SOURCE_IDENTITY_MATCH_NOT_FACT_OR_PERMISSION_APPROVAL',
                left_view_digest=a['view_digest'], right_view_digest=b['view_digest'], differences=differences,
                left_native_status=a['native_status'], right_native_status=b['native_status'],
                shared_product_id_is_not_shared_facts=True)
