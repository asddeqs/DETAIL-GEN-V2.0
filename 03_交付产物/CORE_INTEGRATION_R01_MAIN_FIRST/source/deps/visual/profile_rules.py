"""R01.1 offline contract fixtures. No live precheck, rendering, or fingerprint."""
import json
from pathlib import Path
from copy import deepcopy
from hashlib import sha256

from param_rules import validate, sample, validate_scope

ROOT = Path(__file__).resolve().parent
LINES = ('MAIN', 'CAROUSEL', 'SKU', 'DETAIL')
ISO = 'camera.iso'
MAT = 'material_presentation.material_type'
PROTECT = 'color.color_protection'
BASE_FILE = 'BASE_VISUAL_SPECIFICATION.json'
SCHEMA_FILE = 'VISUAL_PARAMETER_SCHEMA_R01_1.json'
PROFILE_VERSION = 'R01.1-design'


def encode(data):
    return json.dumps(data, sort_keys=True, allow_nan=False, ensure_ascii=False,
                      separators=(',', ':')).encode('utf8')


def require(ok, code):
    if not ok:
        raise ValueError(code)


def same(left, right):
    return encode(left) == encode(right)


def catalog(name):
    # Only the packaged synthetic reference set is a trust input in these tests.
    pins = json.loads((ROOT / 'fixture_pins.json').read_bytes())
    require(name in pins, 'UNKNOWN_DEFINITION')
    raw = (ROOT / name).read_bytes()
    require(sha256(raw).hexdigest() == pins[name], 'DEFINITION_DRIFT')
    return json.loads(raw)


def profile(line):
    require(line in LINES, 'LINE')
    return catalog('profiles/' + line + '_VISUAL_PROFILE.json')


def line_plan(line, index=1):
    """Independent task-side plan. No submitted fields are used to construct it."""
    require(line in LINES and index in (1, 2), 'SYNTHETIC_TASK')
    i = str(index)
    scope = dict(production_line=line, task_id='SIM-' + line, product_id='SIM-P',
                 image_slot_id='SIM-I' + i)
    if line == 'SKU':
        scope['sku_id'] = 'SIM-S' + i
    if line == 'DETAIL':
        scope.update(module_id='SIM-M' + i, screen_id='SIM-D' + i)
    special = {
        'MAIN': dict(hero_product='SIM-P', person_relation='person beside product',
                     first_center='SIM-P', text_frame='SIM-FRAME-' + i),
        'CAROUSEL': dict(series_style='SIM-STYLE@1', selling_point='SIM-POINT-' + i,
                         composition_plan='SIM-POS-' + i),
        'SKU': dict(display='SIM-DISPLAY-' + i, package_ref='SIM-PACK-' + i,
                    sku_binding='SIM-S' + i),
        'DETAIL': dict(story='SIM-STORY', detail_target='SIM-P/part-' + i,
                       continuity='SIM-PAGE@1', page_layout='SIM-SCREEN-' + i)
    }
    return scope, special[line]


def link(line, index, proposed, scope, special):
    official = profile(line)
    require(same(proposed, official), 'PROFILE_BINDING')
    base = catalog(BASE_FILE)
    fields = [x['parameter_path'] for x in catalog(SCHEMA_FILE)['parameters']]
    require(official['base_sha256'] == sha256((ROOT / BASE_FILE).read_bytes()).hexdigest()
            and official['parameter_definitions'] == '../' + SCHEMA_FILE
            and official['profile_version'] == base['version'] == PROFILE_VERSION
            and official['profile_id'] == line + '_VISUAL_PROFILE'
            and official['production_line'] == line, 'CATALOG')
    items = set(fields)
    must, may = set(official['required_parameters']), set(official['optional_parameters'])
    require(len(fields) == len(items) == 60 and items == set(base['inherited_parameters'])
            == set(official['inherited_parameters']) == must | may
            and not must & may and set(official['overridden_parameters']) == must, 'INHERITANCE')
    expected, plan = line_plan(line, index)
    require(same(scope, expected) and set(official['scope_keys']) == set(expected)-{'production_line'},
            'SCOPE')
    require(same(special, plan) and set(special) == set(official['line_requirements']),
            'LINE_RULE')
    return official


def fact_fixture(line, index):
    scope, _ = line_plan(line, index)
    return dict(scope=scope, part='SIM-P/shell', source_ref='SIM-FACT-' + line + str(index),
                version='1', status='SYNTHETIC_VERIFIED', material='rubber',
                color='black', structure='one piece', size='120 mm', function='display sample',
                sku_spec=scope.get('sku_id', 'SIM-product'), package_quantity=index,
                package_unit='piece')


def protect(line, index, facts, path, value, level='HARD', source='FACT_REF'):
    expected = fact_fixture(line, index)
    require(same(facts, expected), 'FACT_BINDING')
    require(path in (MAT, PROTECT) and level == 'HARD' and source == 'FACT_REF'
            and value == expected['source_ref'], 'READ_ONLY')


def line_case(line, index=1):
    p = profile(line)
    scope, special = line_plan(line, index)
    # Template-selected examples, not global defaults.
    values = {path: list(sample(path)) for path in p['required_parameters']}
    values[ISO] = [100, None]
    return dict(scope=scope, special=special, profile=p, parameters=values,
                facts=fact_fixture(line, index))


def check_case(line, index, frame, *, routes=None):
    require(type(frame) is dict and set(frame) ==
            {'scope', 'special', 'profile', 'parameters', 'facts'}, 'FRAME')
    p = link(line, index, frame['profile'], frame['scope'], frame['special'])
    require(same(frame['facts'], fact_fixture(line, index)), 'FACT_BINDING')
    vals = frame['parameters']
    require(type(vals) is dict and set(p['required_parameters']) <= set(vals)
            <= set(p['inherited_parameters']) - set(p['readonly']), 'REQUIRED_OR_FORBIDDEN')
    for path, pair in vals.items():
        require(type(pair) is list and len(pair) == 2, 'VALUE_UNIT')
        validate(path, *pair)
    check_targets(frame, routes=routes)




def check_targets(frame, *, routes=None):
    """Resolve subjects, lights and bases from the independent synthetic plan."""
    from binding_rules import Layout
    line = frame['scope']['production_line']
    Layout(line, routes).check(frame['parameters'])


def validate_task_plan(line, index, original, draft, plan, *, routes=None):
    """Legacy bridge. Only the fixture host supplies the independent plan."""
    from binding_rules import Ledger
    check_case(line, index, original)
    check_case(line, index, draft, routes=routes)
    require(same(original, line_case(line, index)), 'BASELINE')
    require(type(plan) is dict and set(plan) == {'scope','issuer','profile_version','values'}
            and same(original['scope'], plan['scope']) and plan['issuer'] == 'SIM-REVIEW'
            and plan['profile_version'] == PROFILE_VERSION, 'TASK_PLAN')
    scope = dict(original['scope'])
    if line == 'CAROUSEL':
        scope.update(carousel_task_id=scope['task_id'], composition_id=original['special']['composition_plan'])
    ledger = Ledger(scope, original['parameters'], routes=routes, facts=dict(original['facts'],scope=scope))
    request = ledger.review(plan['values'], reason='legacy independent plan')
    expected = deepcopy(original)
    expected['parameters'].update(plan['values'])
    require(same(draft, expected), 'UNREVIEWED_DIFF')
    ledger.commit(request)
    return expected


def task_variations():
    """Separate demonstrations, with different settings for each line and shot."""
    choices = {
        'MAIN': ('camera.focal_length', [['35','mm'],['85','mm']]),
        'CAROUSEL': ('lighting.key_light_direction', [['left',None],['right',None]]),
        'SKU': ('color.background_color', [['浅灰',None],['米白',None]]),
        'DETAIL': ('camera.exposure_compensation', [['-1','EV'],['+1','EV']])
    }
    for line, (path, values) in choices.items():
        for index, pair in enumerate(values,1):
            yield line, index, dict(scope=line_plan(line,index)[0], issuer='SIM-REVIEW',
                                    profile_version=PROFILE_VERSION, values={path:pair})


def edit_example(line, index, original, draft):
    """Fixed independent ISO-only plan for four-line isolation tests."""
    check_case(line, index, original)
    check_case(line, index, draft)
    expected = line_case(line, index)
    require(same(original, expected), 'BASELINE')
    expected['parameters'][ISO] = [800, None]
    require(same(draft, expected), 'UNREVIEWED_DIFF')
    return deepcopy(expected)


def default_fixture(line='CAROUSEL', index=1, version=1):
    # Two synthetic, versioned profile supplements. Real candidates declare no defaults.
    require(version in (1, 2), 'CONFIG_VERSION')
    scope, _ = line_plan(line, index)
    return dict(profile_id=line + '_VISUAL_PROFILE', profile_version=PROFILE_VERSION,
                config_version=version, parent_config=version-1 or None,
                applicability=scope, target='camera-A', source_ref='SIM-CONFIG-' + str(version),
                source_type='SYNTHETIC_PROFILE', parameter_path=ISO,
                value=800 if version == 1 else 400, unit=None,
                optional=True, default_status='UNUSED')


def select_example(line, index, version, declarations, explicit):
    """Synthetic expansion decision for a single optional camera target."""
    p = profile(line)
    source = default_fixture(line, index, version)
    require(same(declarations, [source]), 'DEFAULT_SOURCE_OR_CONFLICT')
    require(source['parameter_path'] in p['optional_parameters']
            and source['parameter_path'] not in p['readonly'], 'DEFAULT_TARGET')
    require(type(explicit) is dict and set(explicit) <= {ISO}, 'UNKNOWN_EXPLICIT')
    value, unit = source['value'], source['unit']
    validate(ISO, value, unit)
    if ISO in explicit:
        pair = explicit[ISO]
        require(type(pair) is list and len(pair) == 2, 'EXPLICIT')
        validate(ISO, *pair)
        return deepcopy(pair), 'EXPLICIT'
    return [value, unit], 'DEFAULT_USED'
