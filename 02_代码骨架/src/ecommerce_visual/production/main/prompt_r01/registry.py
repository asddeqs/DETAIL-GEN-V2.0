"""Typed, closed module contracts. Requests cannot provide implementations or priorities."""
from dataclasses import dataclass, asdict
from importlib import import_module
from types import MappingProxyType
import hashlib
import json

from .mapping import OWNERS


class Blocked(ValueError):
    pass


def check(condition, code):
    if not condition:
        raise Blocked(code)


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def display(value):
    """Native text fields must not create adjacent template delimiters."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=1)


def unique(values):
    return list(dict.fromkeys(values))


def validate(record, schema, optional=()):
    check(type(record) is dict and not record.keys()-schema.keys(), 'UNKNOWN_FIELD')
    for k, kind in schema.items():
        if k in optional and k not in record:
            continue
        v = record.get(k)
        check(type(v) is {'str':str,'int':int,'list':list,'dict':dict}[kind], 'REQUIRED_OR_TYPE '+k)
        if kind == 'str':
            check(v.strip() and not any(x in v for x in ('{{','}}','\n','\r','\0')), 'TEXT '+k)
    return record


@dataclass(frozen=True)
class Contract:
    module_id: str
    module_version: str
    input_schema: tuple
    output_schema: tuple
    required_fields: tuple
    optional_fields: tuple
    dependencies: tuple
    priority: int
    conflict_policy: str
    evidence_reference: str
    enabled_status: str
    implementation: str

    def export(self):
        return dict(asdict(self), input_schema=dict(self.input_schema), output_schema=dict(self.output_schema),
                    slots=[s for s, ids in OWNERS.items() if self.module_id in ids])


def contract(mid, file, inputs, outputs, depends, priority, policy, evidence, optional='', status='REQUIRED'):
    def parse(fields):
        return tuple(tuple(item.split(':')) for item in fields.split())
    extra = tuple(optional.split())
    return Contract(mid, '1.0.0', parse(inputs), parse(outputs),
                    tuple(k for k,_ in parse(inputs) if k not in extra), extra,
                    tuple(depends.split()), priority, policy, evidence, status, file)


REGISTRY = MappingProxyType({c.module_id:c for c in (
    contract('M01','task','task_id:str product_id:str sku_id:str image_slot_id:str scenario:str purpose:str width:int height:int ratio:str edit_scope:str',
             'task:dict','',100,'LOCK_IDENTITY','task_id','sku_id edit_scope'),
    contract('M02','facts','product:dict','facts:dict evidence:dict','M01',100,'HARD_FACT_LOCK','snapshot_sha256'),
    contract('M03','references','references:list','references:list','M02',90,'ROLE_ONLY','asset_id'),
    contract('M04','presentation','angle:str position:str emphasis:list relation:str','display:dict',
             'M01 M02 M03',80,'REQUIRE_MATCH','product','relation'),
    contract('M05','person','person:dict','person:dict','M04',90,'LOCK_PERSON','person_lock',status='CONDITIONAL'),
    contract('M06','scene','scene:str elements:list exclude:list','environment:dict',
             'M01',60,'SCENE_ONLY','brief','elements exclude','CONDITIONAL'),
    contract('M07','visual','visual:dict','style:dict parameters:dict','M01 M02 M03 M04',70,'NO_FACT_OVERRIDE','visual_snapshot'),
    contract('M08','marketing','points:list layout:dict','copy:dict claims:list','M01 M02',50,'EVIDENCE_ONLY','fact_ref',status='CONDITIONAL'),
    contract('M09','negative','rules:list','negative:list','M01 M02',95,'SCOPE_ONLY','rule_id',status='CONDITIONAL'),
    contract('M10','output','format:str','request:dict positive:dict exclusions:list',
             'M01 M02 M03 M04 M07',10,'NO_OVERWRITE','module_trace'),
)})

SCENES = MappingProxyType({
    'ordinary':(), 'wear':('M05',), 'structure':(), 'material':('M08',),
    'color':(), 'function':('M08',), 'multi':('M08',), 'still':(), 'marketing':('M08',)
})


def load(scenario, enabled=(), disabled=()):
    check(scenario in SCENES, 'SCENARIO')
    on, off = set(enabled), set(disabled)
    check((on|off) <= REGISTRY.keys() and not on & off, 'MODULE_SWITCH')
    mandatory = {i for i,c in REGISTRY.items() if c.enabled_status == 'REQUIRED'} | set(SCENES[scenario])
    check(not mandatory & off, 'REQUIRED_MODULE')
    ids = (mandatory | on) - off
    check(scenario != 'still' or not ids & {'M05','M08'}, 'STILL_CONFLICT')
    order = [i for i in REGISTRY if i in ids]
    for j, mid in enumerate(order):
        check(set(REGISTRY[mid].dependencies) <= set(order[:j]), 'MODULE_DEPENDENCY')
    return tuple(order)


def agree(field, assignments):
    """Choose the highest priority owner only on agreement. Divergence is a hard stop."""
    ranked = sorted(assignments, key=lambda k: -REGISTRY[k].priority)
    owner = ranked[0]
    for other in ranked[1:]:
        check(assignments[owner]==assignments[other],
              'CONFLICT '+field+' '+owner+' > '+other+' '+REGISTRY[owner].conflict_policy)
    return assignments[owner]


def invoke(mid, inputs, dependencies):
    check(mid in REGISTRY, 'UNKNOWN_MODULE')
    spec = REGISTRY[mid]
    check(set(spec.dependencies) <= dependencies.keys(), 'MISSING_DEPENDENCY')
    allowed = set(spec.dependencies) if mid != 'M10' else set(REGISTRY)-{'M10'}
    check(dependencies.keys() <= allowed, 'UNDECLARED_DEPENDENCY')
    # A JSON boundary also removes aliases between the same value in two module inputs.
    payload, prior = json.loads(encode([inputs,dependencies]))
    validate(payload, dict(spec.input_schema), spec.optional_fields)
    run = import_module('.modules.'+spec.implementation, __package__).run
    value = run(payload, prior)
    validate(value, dict(spec.output_schema))
    return json.loads(encode(value))
