"""PC02 synthetic, read-only composition. No production or generation capability."""
from dataclasses import asdict, dataclass, field, replace
from types import MappingProxyType
from uuid import uuid4

from .evaluator_r03 import MODE, TASKS, ProductConstraintEvaluator, SourceRef


VERSION = 'pc02-engine/1.2-candidate'
LINES = ('MAIN', 'CAROUSEL', 'SKU', 'DETAIL')
_LOCKS = MappingProxyType({'structure': 'LOCK-02', 'materials': 'LOCK-03',
                           'colors': 'LOCK-04', 'specification': 'LOCK-05'})


def _states(row):
    """Index source facts separately from the outcome of comparing a claim."""
    items = [dict(attribute=f['attribute'], fact_status=f['fact_status'],
                  required=f['required']) for f in row['facts']]
    structure = row.get('structure', {})
    product = structure.get('product_type')
    if product:
        items.append(dict(attribute=product['source_field'], fact_status=product['status']))
    for part in structure.get('components', ()):
        for key, value in part['fields'].items():
            items.append(dict(component=part['entry_id'], field=key,
                              attribute=value.get('source_field'), fact_status=value['status']))
    return dict(fact_status=row['fact_status'], items=items)


def _references(report, master_ref):
    """Keep submitted references distinct from returned evidence, even on rejection."""
    refs = []

    def add(lock, role, ref, path=None):
        if ref is not None:
            refs.append(dict(lock_id=lock, role=role, attribute=path, reference=dict(ref),
                             version=ref['version'], sha256=ref['sha256']))

    if type(master_ref) is SourceRef:
        add('LOCK-01', 'requested_master', asdict(master_ref))
    add('PC02', 'requested_review', report['evidence_reference'])
    for row in report['locks']:
        lock = row['lock_id']
        add(lock, 'lock_evidence', row['evidence_reference'])
        for fact in row['facts']:
            add(lock, 'source', fact.get('source_reference', fact.get('source_ref')),
                fact['attribute'])
            add(lock, 'review', fact.get('evidence_reference'), fact['attribute'])
        for part in row.get('structure', {}).get('components', ()):
            add(lock, 'source', part.get('source_reference'), part['entry_id'])
            add(lock, 'review', part.get('review_reference'), part['entry_id'])
    return refs


@dataclass(frozen=True)
class ProductConstraintEngine:
    """Reuse the accepted evaluator for all routing, source checks and comparisons."""
    synthetic_review_pins: frozenset[SourceRef] = frozenset()
    line: str | None = None
    _evaluator: ProductConstraintEvaluator = field(init=False, repr=False)

    def __post_init__(self):
        if self.line is not None and (type(self.line) is not str or self.line not in LINES):
            raise ValueError('Unknown production line')
        object.__setattr__(self, '_evaluator', ProductConstraintEvaluator(self.synthetic_review_pins))

    def for_line(self, line: str):
        """Bind only the calling line. Never infer a business task from its name."""
        if type(line) is not str or line not in LINES:
            raise ValueError('Expected MAIN, CAROUSEL, SKU or DETAIL')
        return replace(self, line=line)

    def evaluate(self, view, *, product_id, sku_id, master_ref, task_scope, task_type,
                 review_ref, proposal, variations=None):
        report = self._evaluator.evaluate(
            view, product_id=product_id, sku_id=sku_id, master_ref=master_ref,
            task_scope=task_scope, task_type=task_type, review_ref=review_ref,
            proposal=proposal, variations=variations)
        projections = TASKS.get(task_type) if type(task_type) is str else None
        required = ['LOCK-01', *(_LOCKS[k] for k in projections)] if projections else []
        rows = report['locks']
        returned = [row['lock_id'] for row in rows]
        reasons = list(report['block_reasons'])
        for row in rows:
            for reason in row['block_reasons']:
                tagged = row['lock_id'] + ':' + reason
                if tagged not in reasons:
                    reasons.append(tagged)
        # A stopped or incomplete evaluation cannot be promoted by a successful subset.
        complete = bool(required) and returned == required
        met = (complete and not reasons and report['decision'] == 'CONSTRAINT_REQUIREMENTS_MET'
               and all(row['decision'] == 'LOCK_REQUIREMENTS_MET' for row in rows))
        if not met and not reasons:
            reasons.append('INCOMPLETE_EVALUATION' if not complete else 'EVALUATION_REJECTED')
        return dict(
            version=VERSION, evaluator_version=report['version'], mode=MODE, line=self.line,
            evaluation_id=str(uuid4()), product_id=report['product_id'], sku_id=report['sku_id'],
            task_type=task_type, task_scope=report.get('task_scope', task_scope),
            repository_snapshot_id=report.get('repository_snapshot_id'),
            source_digest=report.get('source_digest'), required_lock_ids=required,
            locks_without_result=[k for k in required if k not in returned],
            lock_results=rows, fact_states={row['lock_id']: _states(row) for row in rows},
            evidence_references=_references(report, master_ref), block_reasons=reasons,
            evaluator_fact_status=report['fact_status'], error=report.get('error'),
            overall_decision='CONSTRAINT_REQUIREMENTS_MET' if met else 'BLOCKED',
            generation_authorized=False, production_ready=False, numeric_thresholds='DISABLED')
