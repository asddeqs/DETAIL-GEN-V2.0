"""Versioned, synthetic-only task fact decisions. No generation or authority grant.

The application ships without a review trust anchor. Isolated fixtures can pin
independent review files, never a caller-supplied status or a list of required fields.
"""
from dataclasses import asdict, dataclass
import json
from types import MappingProxyType
from unicodedata import category, normalize

from ecommerce_visual.repositories.product.reader import SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, text
from . import core_r09_5 as core
from .sales_unit import COUNTS as _UNITS, declared_sales_unit_count, sales_unit_kind

VERSION = 'task-facts/1.3.0-candidate'
REVIEW = 'synthetic-attribute-review/1'
PARTIAL = 'synthetic-partial-sku/1'
_FIELDS = ('product_id', 'sku_id', 'structure', 'color', 'material',
           'pieces_per_sales_unit', 'sales_spec', 'size_or_spec')
_SKU_ONLY = frozenset(('sku_id', 'pieces_per_sales_unit', 'sales_spec', 'size_or_spec'))
_REQUIREMENTS = MappingProxyType({
    'MAIN': ('product_id',),
    'MAIN_STRUCTURE': ('product_id', 'structure'),
    'MAIN_COLOR': ('product_id', 'color'),
    'MAIN_STRUCTURE_COLOR': ('product_id', 'structure', 'color'),
    'SIZE_COMPARISON': ('product_id', 'sku_id', 'size_or_spec'),
    'SKU_SINGLE': ('product_id', 'sku_id', 'pieces_per_sales_unit'),
    'SKU_PAIR': ('product_id', 'sku_id', 'pieces_per_sales_unit', 'sales_spec'),
    'MATERIAL_FEATURE': ('product_id', 'material'),
})


def _read(reader, ref, version):
    core._require(type(ref) is SourceRef and ref.version == version,
                  'TASK_SOURCE_INVALID', 'source', 'Exact source version required')
    raw = reader.read_verified(ref, expected_version=version).raw
    value = strict_json(raw)
    core._require(value.get('version') == version and value.get('mode') == 'SYNTHETIC_TEST_ONLY',
                  'TASK_SOURCE_INVALID', 'source', 'Synthetic profile required')
    return value


def _inputs(source, packet, task, sku_id, review_ref, pins):
    ctx = packet['context']
    reader = core._source_state(source).binding.context.reader
    sku = packet['sku']
    if ctx['sku_id'] is not None:
        core._require(sku_id == ctx['sku_id'], 'SKU_PRODUCT_CONFLICT', 'sku_id',
                      'Cannot change selected SKU')
    if review_ref is None:
        return {}, sku
    core._require(type(review_ref) is SourceRef and review_ref in pins,
                  'TASK_REVIEW_UNTRUSTED', 'review', 'Independent synthetic pin required')
    review = _read(reader, review_ref, REVIEW)
    core._require(review.get('source_digest') == source.digest and review.get('task') == task
                  and review.get('sku_id') == sku_id and review.get('product_id') == ctx['product_id']
                  and review.get('task_scope') == ctx['task_scope']
                  and type(review.get('attributes')) is dict,
                  'TASK_REVIEW_MISMATCH', 'review', 'Wrong source, task or product')
    partial = review.get('partial_sku_ref')
    if partial is not None:
        core._require(sku is None and sku_id is not None and type(partial) is dict,
                      'SKU_PRODUCT_CONFLICT', 'sku_id', 'Cannot substitute the P2 record')
        ref = SourceRef(**partial)
        record = _read(reader, ref, PARTIAL)
        core._require(record.get('master_ref') == ctx['master_ref']
                      and record.get('task_scope') == ctx['task_scope']
                      and record.get('product_id') == ctx['product_id'] and record.get('sku_id') == sku_id,
                      'SKU_PRODUCT_CONFLICT', 'sku_id', 'Exact scoped owner and selected master required')
        sku = dict(record, source=asdict(ref))
    return review['attributes'], sku


def _raw(packet, sku, name, sku_id):
    master = packet['product']['source_payload']
    from_sku = name in _SKU_ONLY or (name == 'color' and sku_id is not None)
    if from_sku and sku is None:
        return None, None, 'NO_SOURCE'
    obj = sku if from_sku else master
    ref = sku['source'] if from_sku else packet['context']['master_ref']
    if name == 'product_id':
        return packet['context']['product_id'], ref, 'VALUE'
    if name in ('pieces_per_sales_unit', 'sales_spec'):
        obj = obj.get('packaging')
        if obj is None:
            return None, ref, 'ABSENT'
        if type(obj) is not dict:
            return obj, ref, 'MALFORMED'
        if name == 'sales_spec':
            name = 'sales_unit_label'
    if name not in obj:
        return None, ref, 'ABSENT'
    return obj[name], ref, 'NULL' if obj[name] is None else 'VALUE'


# Normalize only to recognize state markers. Never rewrite source facts.
_RESERVED = frozenset(('unknown', '未知', 'notprovided', 'missing', 'notapplicable',
                       'unverified', 'conflict'))
_COUNT = 'pieces_per_sales_unit'
_SPEC = 'sales_spec'
_LABEL = 'sales_unit_label'
_PACKAGING_KEYS = frozenset((_COUNT, 'unit', _LABEL))
_INVALID = 'INVALID_REVIEW_EVIDENCE'


def _invisible(value):
    return type(value) is str and any(category(ch) == 'Cf' for ch in value)


def _review_json(value):
    # Lossless comparison and export, including JSON-escaped lone surrogates.
    # This representation never replaces a source digest or a business value.
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _format_error(value):
    """Check raw and reviewed JSON without sanitizing either input."""
    try:
        encoded = canonical(value)
    except UnicodeEncodeError:
        return 'INVALID_UNICODE'
    return 'INVISIBLE_FORMAT' if _invisible(encoded.decode('utf8')) else None


def _suspect_field(key, nested):
    """Classify rejected declarations only. No token here can supply a value."""
    folded = ''.join(c for c in normalize('NFKC', key).casefold()
                     if category(c) not in ('Cf', 'Cs')).strip()
    token = ''.join(c for c in folded if c.isalnum())
    dotted = folded.startswith(('packaging.', 'packaging[', 'packaging/'))
    token = token.removeprefix('packaging')
    if token in ('piecespersalesunit', 'unit'):
        return _COUNT
    if nested or dotted or token in ('salesunitlabel', 'salesspec') or (
            not token and 'packaging' in folded):
        return _SPEC
    return None


def _packaging_issues(sku, *, sales_review_present=False):
    """Preserve the exact declarations by affected fact, independent of task."""
    if sku is None:
        return {}
    package = sku.get('packaging')
    fields = package if type(package) is dict else {}
    groups = {}

    def record(name, container, key, value, *reasons):
        entries = groups.setdefault(name, {})
        item = entries.setdefault((container, key), dict(
            code=_INVALID, reasons=[], source_ref=sku['source'], container=container,
            entry_json=_review_json([key, value])))
        for reason in (*reasons, _format_error([key, value])):
            if reason and reason not in item['reasons']:
                item['reasons'].append(reason)

    def peer(name, key):
        if key in fields:
            record(name, 'packaging', key, fields[key])

    for container, obj in (('', sku), ('packaging', fields)):
        for key, value in obj.items():
            if not container and key == 'packaging':
                if type(value) is not dict and _format_error(value):
                    record(_SPEC, '', key, value)
                continue
            name = _suspect_field(key, bool(container))
            if name is None:
                continue
            if container and key in _PACKAGING_KEYS:
                if _format_error(value):
                    record(name, container, key, value)
                elif key == _LABEL and not sales_review_present and not _known(value):
                    # Without a review, only a missing label can use the absence rule.
                    # Leave explicit review and conflict diagnostics to the existing checks.
                    record(_SPEC, container, key, value, 'INVALID_SALES_UNIT_LABEL')
                continue

            record(name, container, key, value, 'INVALID_FIELD_NAME')
            if name == _COUNT:
                peer(_COUNT, _COUNT)
                peer(_COUNT, 'unit')
                continue
            peer(_SPEC, _LABEL)
            # An invalid declaration can contradict an exact quantity, never
            # establish it. Preserve a displaced container intact as one entry.
            count = fields.get(_COUNT)
            labels = [value]
            if type(value) is dict:
                labels = [v for k, v in value.items() if _suspect_field(k, True) == _SPEC]
            opposite = any(declared_sales_unit_count(v, sku.get('size_or_spec')) not in (None, count)
                           for v in labels)
            if _specified(_COUNT, count) and opposite:
                record(_COUNT, container, key, value, 'INVALID_FIELD_NAME')
                peer(_COUNT, _COUNT)
                peer(_SPEC, _COUNT)
            if type(value) is dict and any(_suspect_field(k, True) == _COUNT for k in value):
                record(_COUNT, container, key, value, 'INVALID_FIELD_NAME')
                peer(_COUNT, _COUNT)

    issues = {name:list(group.values()) for name, group in groups.items()}
    for entries in issues.values():
        if len(entries) > 1:
            for entry in entries:
                entry['reasons'].append('CONFLICTING_DECLARATIONS')
    # Retain the R08 diagnostic for an absent label on a malformed package.
    # A separately verified label is independent of a quantity-only error.
    if _COUNT in issues and _SPEC not in issues and _LABEL not in fields:
        issues[_SPEC] = issues[_COUNT]
    return issues


def _review_fields(proofs, ref):
    """Check the key and the inner declaration before any optional-field lookup."""
    usable = {}
    issues = {}
    sales = []
    for name, item in proofs.items():
        declared = item.get('attribute') if type(item) is dict else None
        known = type(name) is str and name in _FIELDS
        exact = known and type(declared) is str and declared == name
        reasons = []
        if not known:
            reasons.append('INVALID_FIELD_NAME')
        if not exact:
            reasons.append('INVALID_DECLARATION')
        error = _format_error([name, item])
        if error == 'INVALID_UNICODE':
            # Never pass an unencodable entry to _assess or a UTF-8 exporter.
            reasons.append('INVALID_UNICODE')
        else:
            if known:
                # Preserve malformed but encodable candidates for the existing
                # evidence contract. _assess still requires an exact match.
                usable[name] = item
            if name == _SPEC and error:
                reasons.append(error)

        if not reasons and name != _SPEC:
            continue
        entry = dict(code=_INVALID, reasons=reasons, source_ref=asdict(ref),
                     entry_json=_review_json([name, item]))
        if known and name != _SPEC and reasons:
            issues.setdefault(name, []).append(entry)
        # An out-of-contract key or inconsistent declaration cannot prove
        # absence of a sales review. Never repair it into an approved field.
        if name == _SPEC or not known or not exact:
            sales.append(entry)
    if len(sales) > 1:
        for entry in sales:
            entry['reasons'].append('CONFLICTING_DECLARATIONS')
    if sales and sales[0]['reasons']:
        issues[_SPEC] = sales
    return usable, issues


def _record_issues(facts, issues, ref, *, raw=False):
    for name, entries in issues.items():
        fact = facts[name]
        conflict = len(entries) > 1 or fact['fact_status'] == 'CONFLICT'
        status = 'CONFLICT' if conflict else 'UNVERIFIED'
        if raw:
            fact['packaging_issues'] = entries
        else:
            fact.update(review_issues=entries, evidence_ref=asdict(ref))
        fact.update(normalized_value=None, fact_status=status,
                    applicability_status=status, verification_result=status)
        if conflict:
            fact['conflicting_sources'].extend(entries)


def _known(value):
    if not text(value) or _invisible(value):
        return False
    token = ''.join(value.split()).casefold().replace('_','').replace('-','')
    return bool(token) and token not in _RESERVED


def _master_values(master, sku_id, name):
    """Only an explicit exact SKU selector may narrow a sales attribute."""
    if sku_id is None or name not in (_COUNT, _SPEC, 'size_or_spec'):
        return
    rows = master.get('sku_constraints', {})
    if type(rows) is not dict or type(rows.get(sku_id, {})) is not dict:
        raise core.ProductFactError('SKU_CONSTRAINT_INVALID','sku_constraints','Expected keyed SKU constraints')
    records = [('sku_constraints',rows.get(sku_id, {}))]
    if master.get('sku_id') == sku_id:
        records.append(('master',master))
    for selector,row in records:
        if name in row:
            yield selector,name,row[name],False
        if name not in (_COUNT,_SPEC) or 'packaging' not in row:
            continue
        package = row['packaging']
        if type(package) is not dict:
            yield selector,'packaging',package,True
            continue
        field = 'sales_unit_label' if name == _SPEC else name
        if name == _COUNT and 'status' in package:
            # A declaration on the entire container cannot hide a quantity.
            yield selector,'packaging',package,False
        if field in package:
            yield selector,'packaging.'+field,package[field],(
                name == _COUNT and package.get('unit','piece') != 'piece')


def _master_count_status(value):
    """Classify declarations separately from the SKU's evidence status."""
    if type(value) is int:
        return 'VALUE' if value > 0 else 'INVALID'
    if _not_applicable(value):
        return 'NOT_APPLICABLE'
    marker = value
    if type(value) is dict and 'status' in value and set(value) <= {'status','reason'}:
        marker = value['status']
        if 'reason' in value and not _known(value['reason']):
            return 'INVALID'
    if type(marker) is str and not _invisible(marker):
        token = marker.strip().upper()
        if token in ('NOT_PROVIDED','UNVERIFIED','CONFLICT'):
            return token
        if token in ('UNKNOWN','未知','MISSING',''):
            return 'UNVERIFIED'
    return 'INVALID'


def _not_applicable(value):
    return (type(value) is dict and set(value)=={'status','reason'}
            and value['status']=='NOT_APPLICABLE' and _known(value['reason']))


def _specified(name, value):
    return type(value) is int and value > 0 if name == _COUNT else _known(value)


def _packaging_conflicts(facts, size_or_spec):
    # Test explicit signals even when a reviewer omitted a contradictory field.
    # Missing labels remain missing. A master constraint cannot supply a SKU fact.
    signals = {}
    for name in (_COUNT, _SPEC):
        fact = facts[name]
        pairs = [(fact['raw_value'],fact['source_ref'])] if fact['presence']=='VALUE' else []
        pairs.extend((item['raw_value'],item['source_ref']) for item in fact['master_constraints']
                     if item['constraint_status'] == 'VALUE')
        signals[name] = [dict(attribute=name,source_ref=ref,raw_value=v)
                         for v,ref in pairs if _specified(name,v)]
    for count in signals[_COUNT]:
        for spec in signals[_SPEC]:
            expected = declared_sales_unit_count(spec['raw_value'], size_or_spec)
            if expected is not None and expected != count['raw_value']:
                for name in (_COUNT,_SPEC):
                    fact = facts[name]
                    fact.update(fact_status='CONFLICT',applicability_status='CONFLICT',
                                verification_result='CONFLICT',normalized_value=None)
                    for signal in (count,spec):
                        if signal not in fact['conflicting_sources']:
                            fact['conflicting_sources'].append(signal)


def _assess(packet, sku, sku_id, name, proofs, evidence_ref):
    value, ref, presence = _raw(packet, sku, name, sku_id)
    if name in (_COUNT, _SPEC) and _format_error(value) == 'INVALID_UNICODE':
        # Keep the unencodable source value reversible in the UTF-8 audit.
        # This tagged diagnostic is never a comparable or normalized fact.
        value = {'encoding':'JSON_ASCII', 'value_json':_review_json(value)}
        presence = 'INVALID'
    proof = proofs.get(name)
    # A present null/malformed sales review is evidence of a bad input.
    # Only an absent key may take the optional-label path for SKU_SINGLE.
    reviewed_label = name == _SPEC and name in proofs
    candidates = [proof] if reviewed_label or proof is not None else []
    conflicts = []
    applicable = 'UNVERIFIED'
    status = 'UNVERIFIED'
    na = presence == 'VALUE' and _not_applicable(value)
    valid = presence == 'VALUE' and _specified(name, value)
    if name == 'pieces_per_sales_unit' and valid:
        valid = sku['packaging'].get('unit') == 'piece'
    scoped = (type(proof) is dict and ref is not None and proof.get('source_ref') == ref
              and 'value' in proof and proof.get('attribute') == name
              and proof.get('method') == 'DOCUMENT_REVIEW' and proof.get('applicable') is True)
    if presence == 'NO_SOURCE':
        status = 'MISSING'
    elif presence in ('ABSENT','NULL'):
        status = 'NOT_PROVIDED'
    if scoped and presence != 'INVALID':
        claim = proof['value']
        # A review cannot supply an absent sales label or replace a placeholder.
        if canonical(claim) != canonical(value):
            if valid or na or (name == _SPEC and (_known(claim) or _not_applicable(claim))):
                conflicts.append({'source_ref':asdict(evidence_ref),'raw_value':claim})
        elif valid or na:
            applicable = 'CONFIRMED'
            status = 'NOT_APPLICABLE' if na else 'VERIFIED'
    if reviewed_label:
        claim = proof['value'] if scoped else None
        if not (_known(claim) or _not_applicable(claim)):
            status, applicable = 'UNVERIFIED', 'UNVERIFIED'
    # A partial SKU profile cannot override an explicit master color.
    if name == 'color' and sku_id is not None and presence == 'VALUE' and valid:
        color = packet['product']['source_payload'].get('color')
        if _known(color) and color != value:
            conflicts.append({'source_ref':packet['context']['master_ref'],'raw_value':color})
        elif not _known(color):
            status, applicable = 'UNVERIFIED', 'UNVERIFIED'
    constraints = []
    master = packet['product']['source_payload']
    for selector,field,limit,malformed in _master_values(master,sku_id,name):
        if malformed:
            kind = 'INVALID'
        elif name == _COUNT:
            kind = _master_count_status(limit)
        elif _not_applicable(limit):
            kind = 'NOT_APPLICABLE'
        else:
            kind = 'VALUE' if _specified(name,limit) else 'UNVERIFIED'
        item = {'source_ref':packet['context']['master_ref'],'raw_value':limit,
                'selector':selector,'field':field,'constraint_status':kind}
        constraints.append(item)
        if kind == 'CONFLICT':
            conflicts.append(item)
        elif kind in ('INVALID','UNVERIFIED'):
            status, applicable = 'UNVERIFIED', 'UNVERIFIED'
        elif kind == 'NOT_PROVIDED' or not (valid or na):
            # Absence cannot supply a fact. An independent SKU proof is required.
            continue
        elif kind == 'NOT_APPLICABLE':
            # Reasons are preserved separately. Two inapplicable declarations
            # agree about applicability even when their wording differs.
            if not na:
                conflicts.append(item)
        elif na or limit != value:
            conflicts.append(item)
    if conflicts:
        status, applicable = 'CONFLICT', 'CONFLICT'
        conflicts.insert(0, {'source_ref':ref,'raw_value':value})
    return {
        'product_id':packet['context']['product_id'], 'sku_id':sku_id, 'attribute':name,
        'raw_value':value, 'presence':presence, 'normalized_value':value if status=='VERIFIED' else None,
        'source_ref':ref, 'source_sha256':ref['sha256'] if ref else None,
        'candidate_evidence':candidates, 'conflicting_sources':conflicts,
        'master_constraints':constraints,
        'evidence_ref':asdict(evidence_ref) if candidates else None,
        'fact_status':status, 'applicability_status':applicable,
        'verification_method':proof.get('method') if type(proof) is dict else None,
        'verification_result':status,
    }


@dataclass(frozen=True)
class TaskFactRequirements:
    """A fresh review-only decision per call. Never accept an exported view."""
    synthetic_review_pins: frozenset[SourceRef] = frozenset()

    def __post_init__(self):
        core._require(type(self.synthetic_review_pins) is frozenset and all(
            type(ref) is SourceRef and ref.version == REVIEW for ref in self.synthetic_review_pins),
            'TASK_REVIEW_UNTRUSTED', 'pins', 'Fixed synthetic review references required')

    @staticmethod
    def required(task):
        core._require(type(task) is str and task in _REQUIREMENTS,
                      'TASK_UNSUPPORTED','task','A fixed task profile is required')
        return _REQUIREMENTS[task]

    def evaluate(self, view, task, *, sku_id=None, review_ref=None):
        required = TaskFactRequirements.required(task)
        core._require(type(view) is core.ProductFactView, 'FACT_OBJECT_UNTRUSTED',
                      'view', 'Live PC01 view required')
        source = view.source
        packet = strict_json(core._verify_source(source))
        if sku_id is None:
            sku_id = packet['context']['sku_id']
        core._require(sku_id is None or _known(sku_id),
                      'SKU_ID_INVALID', 'sku_id', 'Exact sales SKU required')
        if sku_id is not None and 'color' in required:
            required = (*required, 'sku_id')
        proofs, sku = _inputs(source, packet, task, sku_id, review_ref, self.synthetic_review_pins)
        usable, issues = _review_fields(proofs, review_ref)
        raw_issues = _packaging_issues(sku, sales_review_present=_SPEC in proofs)
        facts = {name:_assess(packet,sku,sku_id,name,usable,review_ref) for name in _FIELDS}
        size_or_spec = sku.get('size_or_spec') if sku else None
        _packaging_conflicts(facts, size_or_spec)
        _record_issues(facts, issues, review_ref)
        _record_issues(facts, raw_issues, None, raw=True)
        blocked = {name:facts[name]['fact_status'] for name in required
                   if facts[name]['fact_status'] != 'VERIFIED'}
        count = facts['pieces_per_sales_unit']['normalized_value']
        spec = facts[_SPEC]
        spec['sales_unit_kind'] = (sales_unit_kind(spec['raw_value'], size_or_spec)
                                   if spec['fact_status'] == 'VERIFIED' else None)
        expected = {'SKU_SINGLE':1, 'SKU_PAIR':2}.get(task)
        if expected and count is not None and count != expected:
            blocked['pieces_per_sales_unit'] = 'TASK_QUANTITY_MISMATCH'
        if expected:
            spec = facts[_SPEC]
            if spec['fact_status'] == 'CONFLICT':
                blocked[_SPEC] = 'CONFLICT'
            elif spec['candidate_evidence'] and spec['fact_status'] == 'UNVERIFIED':
                blocked[_SPEC] = 'UNVERIFIED'
            elif _invisible(spec['raw_value']) or any(
                    _invisible(item['raw_value']) for item in spec['master_constraints']):
                blocked[_SPEC] = 'UNVERIFIED'
            elif spec['fact_status'] == 'VERIFIED' and _UNITS.get(spec['sales_unit_kind']) != expected:
                blocked[_SPEC] = 'PAIR_SPEC_MISMATCH' if task=='SKU_PAIR' else 'SINGLE_SPEC_MISMATCH'
        for name in issues:
            if name in required or (expected and name == _SPEC):
                blocked[name] = _INVALID
        if expected:
            for name in raw_issues:
                blocked[name] = _INVALID
        checked = _inputs(source, packet, task, sku_id, review_ref, self.synthetic_review_pins)
        if _review_json(checked) != _review_json((proofs,sku)):
            raise core.ProductFactError('TASK_SOURCE_CHANGED','review','Task evidence changed')
        core._verify_source(source)
        return {'version':VERSION, 'mode':'SYNTHETIC_TEST_ONLY', 'source_digest':source.digest,
                'repository_snapshot_id':packet['context']['repository_snapshot_id'],
                'review_ref':asdict(review_ref) if review_ref else None,
                'task':task, 'required':list(required), 'facts':facts, 'blockers':blocked,
                'decision':'BLOCKED' if blocked else 'FACT_REQUIREMENTS_MET',
                'generation_authorized':False, 'production_ready':False}
