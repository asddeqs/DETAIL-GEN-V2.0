"""Synthetic PC02 decision composition. This module cannot authorize generation."""
from dataclasses import asdict, dataclass
from types import MappingProxyType

from ecommerce_visual.product_facts import core_r09_5 as core
from ecommerce_visual.product_facts.task_facts_r03 import REVIEW
from ecommerce_visual.repositories.product.reader import SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical
from . import color, material, specification_r03 as specification, structure_r02 as structure
from .evidence import STATES, decision, finish, get

VERSION = 'pc02-evaluator/1.2-candidate'
PROFILE = 'synthetic-constraint-review/1'
MODE = structure.MODE
# Projection order is fixed. MAIN may leave one unclaimed; identity is universal.
TASKS = MappingProxyType({
    'MAIN': ('structure', 'materials', 'colors'),
    'MATERIAL_FEATURE': ('structure', 'materials'),
    'COLOR_DISPLAY': ('colors',),
    'SIZE_COMPARISON': ('specification',),
    'SKU_SINGLE': ('specification',),
    'SKU_PAIR': ('specification',),
    'STRUCTURE_MATERIAL': ('structure', 'materials'),
    'MATERIAL_COLOR': ('structure', 'materials', 'colors'),
    'STRUCTURE_MATERIAL_COLOR': ('structure', 'materials', 'colors'),
})
_LOCKS = dict(structure='LOCK-02', materials='LOCK-03', colors='LOCK-04')


def requested_projections(task, proposal):
    """Resolve the submitted claims without treating an omitted fact as verified."""
    supported = TASKS.get(task)
    if supported is None or type(proposal) is not dict:
        return None
    if task == 'MAIN':
        if len(proposal) < 2 or not proposal.keys() <= set(supported):
            return None
        return tuple(field for field in supported if field in proposal)
    return supported if set(proposal) == set(supported) else None


def _nested(plan, name, profile):
    obj = plan.get(name)
    if type(obj) is not dict or obj.get('version') != profile:
        raise ValueError('Invalid nested review: ' + name)
    return SourceRef(**obj)


def _block(report, reason):
    report['block_reasons'].append(reason)
    return report


def _structure(view, context, task, args, ref, proposal, variations):
    lock = structure.StructureLock(frozenset([ref]))
    result = lock.evaluate(view, **args, review_ref=ref, proposal=proposal, variations=variations)
    row = decision(context, task, 'LOCK-02', asdict(ref))
    row['structure'] = result
    row['block_reasons'] = [i['reason'] for i in result['issues'] if i['blocking']]
    states = {r['verification_status'] for r in result['components']}
    if 'product_type' in result:
        states.add(result['product_type']['status'])
    status = next((s for s in STATES if s in states), result.get('verification_status', 'UNVERIFIED'))
    if result['decision'] != 'STRUCTURE_REQUIREMENTS_MET' and not row['block_reasons']:
        row['block_reasons'].append('STRUCTURE_REJECTED')
    return finish(row, status)


@dataclass(frozen=True)
class ProductConstraintEvaluator:
    """Fixture owners pin a task review, including its exact subordinate references."""
    synthetic_review_pins: frozenset[SourceRef] = frozenset()

    def __post_init__(self):
        if type(self.synthetic_review_pins) is not frozenset or not all(
                type(ref) is SourceRef and ref.version == PROFILE for ref in self.synthetic_review_pins):
            raise ValueError('Expected fixed synthetic review references')

    def evaluate(self, view, *, product_id, sku_id, master_ref, task_scope, task_type,
                 review_ref, proposal, variations=None):
        task = task_type
        reference = asdict(review_ref) if type(review_ref) is SourceRef else None
        request = dict(product_id=product_id, sku_id=sku_id, master_ref=master_ref,
                       task_scope=task_scope)
        report = decision(request, task, 'PC02', reference)
        report.update(mode=MODE, version=VERSION, locks=[])
        if type(view) is not core.ProductFactView:
            return _block(report, 'LIVE_VIEW_REQUIRED')
        if type(task) is not str or task not in TASKS:
            return _block(report, 'UNSUPPORTED_TASK')
        try:
            view.identity_lock.verify(**request)
            source = view.source
            packet = source.to_dict()
            context = packet['context']
            report.update(context, source_digest=source.digest, required=list(TASKS[task]))
            identity = decision(context, task, 'LOCK-01', context['master_ref'])
            report['locks'].append(finish(identity, 'VERIFIED'))
            if reference is None or review_ref not in self.synthetic_review_pins:
                return _block(report, 'REVIEW_NOT_PINNED')
            reader = core._source_state(source).binding.context.reader
            raw = reader.read_verified(review_ref, expected_version=PROFILE).raw
            plan = strict_json(raw)
            if (type(plan) is not dict or plan.get('version') != PROFILE or plan.get('mode') != MODE
                    or plan.get('source_digest') != source.digest or plan.get('context') != context
                    or plan.get('task_type') != task):
                return _block(report, 'REVIEW_BINDING_MISMATCH')
            required = requested_projections(task, proposal)
            if required is None or variations is not None and 'structure' not in required:
                return _block(report, 'TASK_PROJECTION_MISMATCH')
            if 'specification' in required and (sku_id is None or packet['sku'] is None):
                report['fact_status'] = 'MISSING'
                return _block(report, 'BOUND_SKU_REQUIRED')
            claim = strict_json(canonical(proposal))
            report['proposal'] = claim
            master = strict_json(source.original_bytes())
            nested = []
            for projection in TASKS[task]:
                if projection not in required:
                    row = decision(context, task, _LOCKS[projection], None)
                    row.update(fact_status='NOT_APPLICABLE', decision='LOCK_REQUIREMENTS_MET',
                               check_status='NOT_REQUESTED')
                    report['locks'].append(row)
                    continue
                if projection == 'structure':
                    ref = _nested(plan, 'structure_ref', structure.PROFILE)
                    nested.append(ref)
                    row = _structure(view, context, task, request, ref, claim[projection], variations)
                elif projection == 'materials':
                    row = material._evaluate(context, task, reference, master,
                                             get(plan, projection), claim[projection],
                                             (source.original_bytes(), raw, canonical(claim)))
                elif projection == 'colors':
                    row = color.evaluate(context, task, reference, master, packet['sku'],
                                         get(plan, projection), claim[projection])
                else:
                    ref = _nested(plan, 'sku_review_ref', REVIEW)
                    nested.append(ref)
                    row = specification.evaluate(view, context, task, reference, ref, master,
                                                 get(plan, 'measurement'), claim[projection])
                report['locks'].append(row)
                report['block_reasons'].extend(row['lock_id'] + ':' + reason
                                               for reason in row['block_reasons'])
            for ref in nested:
                reader.read_verified(ref, expected_version=ref.version)
            if reader.read_verified(review_ref, expected_version=PROFILE).raw != raw:
                return _block(report, 'REVIEW_CHANGED')
            view.verify_current()
        except (ValueError, TypeError, OSError, RecursionError) as exc:
            report['error'] = dict(type=type(exc).__name__, message=str(exc))
            return _block(report, getattr(exc, 'code', 'INVALID_INPUT_OR_SOURCE'))
        statuses = {row['fact_status'] for row in report['locks'] if row.get('check_status') != 'NOT_REQUESTED'}
        report['fact_status'] = next(s for s in STATES if s in statuses)
        if not report['block_reasons'] and all(row['decision'] == 'LOCK_REQUIREMENTS_MET'
                                               for row in report['locks']):
            report['decision'] = 'CONSTRAINT_REQUIREMENTS_MET'
        return report
