"""Synthetic two-stage handoff checks. Does not create prompts or EVC records."""
import re
from copy import deepcopy
from profile_rules import (LINES, ISO, MAT, PROFILE_VERSION, catalog, fact_fixture,
                           line_plan, require, same, validate)

PAIR = ['EVC-V3', 'EVC-CANON-R01']


def item(path, target, value, unit, origin, level, evidence, ref):
    return dict(path=path, target=target, value=value, unit=unit, origin=origin,
                constraint_level=level, execution_strength='HARD', evidence_status=evidence,
                evidence_ref=ref)


def envelope(line):
    scope, plan = line_plan(line)
    return dict(specification_id='SIM-' + line, version=2, parent_version=1,
                profile_id=line + '_VISUAL_PROFILE', profile_version=PROFILE_VERSION,
                input_version='SIM-INPUT-1', template_version='SIM-TPL-1',
                rule_pack='SIM-POLICY-1', scope=scope, line_plan=plan,
                source_refs=['SIM-USER-ISO', 'SIM-USER-PEOPLE', 'SIM-OBS-LIGHT'],
                history_ref='SIM-HISTORY-2', authorization_ref='SIM-PLAN-2',
                reference_versions=['SIM-LIGHT@1'], facts=fact_fixture(line, 1),
                mode='SYNTHETIC_ONLY', owner_confirmation='SIM-CONFIRMED-2',
                values=[
                    item(ISO, 'camera-A', 800, None, 'variable', 'VARIABLE',
                         'DECLARED', 'SIM-USER-ISO'),
                    item('composition.subject_count', 'people', 1, None, 'variable',
                         'HARD', 'DECLARED', 'SIM-USER-PEOPLE'),
                    item('lighting.light_quality', 'key', 'SOFT', None, 'variable',
                         'SOFT', 'OBSERVED', 'SIM-OBS-LIGHT')])


def proof(line):
    # Test oracle independent of all submitted fields, including approval IDs.
    return dict(issuer='SIM-PRECHECK', receipt='SIM-CHECK-' + line,
                outcome='SYNTHETIC_RECHECK_ONLY', invalidated=False, bound=envelope(line))


def accept(line, frame, supplied):
    require(same(supplied, proof(line)), 'MISSING_STALE_OR_INVALIDATED_PROOF')
    require(same(frame, supplied['bound']), 'UNREVIEWED_CONTENT')
    check_claims(frame['values'], 'PRECHECK')
    return deepcopy(frame['values'])


def check_claims(rows, stage):
    require(stage in ('PRECHECK', 'EXPANDED') and type(rows) is list and rows, 'STAGE')
    from binding_rules import check_effective_claims
    check_effective_claims(rows, stage)


def carrier(line, path, route_set, target, pair):
    """Only compare explicit template declarations. No best-effort fallback."""
    require(line in LINES and type(target) is str and target.strip(), 'TARGET')
    route = catalog('interface_routes.json')['bindings'].get(path)
    require(route and line in route['lines'] and route['carrier'], 'NO_VISUAL_ROUTE')
    require(type(pair) is list and len(pair) == 2, 'VALUE_UNIT')
    validate(path, *pair)
    require(type(route_set) is dict and route_set.get('line') == line
            and route_set.get('template_version') == 'SIM-TPL-1'
            and route_set.get('targets', {}).get(path) == target, 'MISSING_TEMPLATE_TARGET')
    require(route_set.get('native_fields') == catalog('interface_routes.json')['required_fields'],
            'NATIVE_15')
    require(route_set.get('binding') == route['carrier'], 'NO_DECLARED_BINDING')
    return route['carrier']


def option(line, path, declared, value, unit):
    opt = catalog('interface_routes.json')['bindings'].get(path, {}).get('carousel_option_if_declared')
    require(line == 'CAROUSEL' and opt and opt in declared, 'OPTION_UNAVAILABLE')
    validate(path, value, unit)
    if opt == 'iso':
        return value
    text = str(value) + (' ' + unit if unit else '')
    patterns = {'focal_length': r'\d+(?:\.\d+)? mm', 'shutter': r'(?:1/[1-9]\d*|\d+(?:\.\d+)?) s',
                'aperture': r'[fF]/\d+(?:\.\d+)?', 'distance': r'\d+(?:\.\d+)? (?:m|cm|mm)'}
    require(re.fullmatch(patterns[opt], text) and re.search('[1-9]', text), 'UNSUPPORTED_LITERAL')
    return text


def expansion_fixture(line):
    """Pre-recorded expected ordered occurrences, including a fixed repeat."""
    expected = envelope(line)['values']
    expected.append(dict(expected[0], origin='fixed', evidence_ref='SIM-TEMPLATE-BODY'))
    return expected


def compare_expanded(line, frame, receipt, rows, pair):
    accepted = accept(line, frame, receipt)
    require(pair == PAIR, 'ALGORITHM_VERSION')
    try:
        check_claims(rows, 'EXPANDED')
    except ValueError as exc:
        raise ValueError(f'RENDER_TRACE: {exc}') from exc
    expected = expansion_fixture(line)
    require(same(rows, expected) and same(accepted, rows[:-1]), 'RENDER_TRACE')
    # Compare occurrences against the independently declared synthetic template.
    fields = catalog('interface_routes.json')['required_fields']
    template = {'line':line, 'template_version':'SIM-TPL-1', 'native_fields':fields,
                'targets':{ISO:'camera-A', 'composition.subject_count':'people',
                           'lighting.light_quality':'key'}}
    for row, field in zip(rows, ('exposure','composition','lighting_system','exposure'), strict=True):
        carrier(line, row['path'], dict(template, binding=field),
                row['target'], [row['value'],row['unit']])
    return dict(contract='SYNTHETIC_MATCH', occurrences=len(rows),
                prompt='NOT_RUN', evc='NOT_RUN', production_allowed=False)
