"""Only versioned input structure, native definition loading and trace hashes.

The recursive structure check is reused from R01.schema_errors, with const,
array bounds and uniqueItems support for the recovered native subschemas.
This is not the project's Validator, an approval service or semantic review.
"""
import copy,hashlib,json,re
from pathlib import Path
BASE=Path(__file__).resolve().parent
def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')
def digest(value):return hashlib.sha256(canonical(value)).hexdigest()
class InputError(Exception):
    def __init__(self,code,path='',status='FAIL',aliases=()):self.code=code;self.path=path;self.status=status;self.aliases=tuple(aliases);self.input_sha256=None;self.input_sha_scope=None;super().__init__(code+':'+str(path))
def require(test,code,path='',status='FAIL'):
    if not test:raise InputError(code,path,status)
def load_json(path):return json.loads(Path(path).read_bytes().decode('utf-8-sig'))
def schema_errors(value,rule,definitions,path='$'):
    if '$ref' in rule:rule=definitions[rule['$ref'].split('/')[-1]]
    errors=[];types={'object':dict,'array':list,'string':str,'null':type(None),'integer':int,'boolean':bool,'number':(int,float)}
    kinds=rule.get('type',[]);kinds=[kinds] if isinstance(kinds,str) else kinds
    if kinds and not any(isinstance(value,types[k]) and not (k in ('integer','number') and isinstance(value,bool)) for k in kinds):return [{'code':'TYPE_MISMATCH','path':path}]
    if 'enum' in rule and value not in rule['enum']:errors.append({'code':'TYPE_MISMATCH','path':path+':enum'})
    if 'const' in rule and value!=rule['const']:errors.append({'code':'TYPE_MISMATCH','path':path+':const'})
    if isinstance(value,str):
        if 'pattern' in rule and re.search(rule['pattern'],value) is None:errors.append({'code':'TYPE_MISMATCH','path':path+':pattern'})
        if len(value)<rule.get('minLength',0):errors.append({'code':'REQUIRED_MISSING','path':path})
    if isinstance(value,dict):
        errors += [{'code':'REQUIRED_MISSING','path':path+'.'+k} for k in rule.get('required',[]) if k not in value]
        if rule.get('additionalProperties') is False:errors += [{'code':'UNKNOWN_FIELD','path':path+'.'+k} for k in value if k not in rule.get('properties',{})]
        for k,v in value.items():
            if k in rule.get('properties',{}):errors+=schema_errors(v,rule['properties'][k],definitions,path+'.'+k)
    if isinstance(value,list):
        if not rule.get('minItems',0)<=len(value)<=rule.get('maxItems',10**9):errors.append({'code':'TYPE_MISMATCH','path':path+':length'})
        if rule.get('uniqueItems') and len({digest(x) for x in value})!=len(value):errors.append({'code':'MAPPING_CONFLICT','path':path+':duplicates'})
        if 'items' in rule:
            for i,v in enumerate(value):errors+=schema_errors(v,rule['items'],definitions,path+f'[{i}]')
    return errors
def load_contracts():
    refs=load_json(BASE/'source_bindings.json');native={}
    for name,ref in refs.items():
        p=(BASE/ref['path']).resolve();require(p.is_relative_to(BASE),'DEPENDENCY_PATH_INVALID',name,'BLOCKED');raw=p.read_bytes()
        require(hashlib.sha256(raw).hexdigest()==ref['sha256'],'DEPENDENCY_SHA_MISMATCH',name,'BLOCKED');native[name]=json.loads(raw.decode('utf-8-sig'))
    require(len(native['registry']['slots'])==8,'NATIVE_CONTRACT_INVALID',status='BLOCKED')
    require(all(s['status']=='SPECIFIED_NOT_ACTIVE' for s in native['registry']['slots']),'REGISTRY_STATE_CONFLICT',status='BLOCKED')
    return native['schema'],native['registry'],refs
def read_slots(slot_inputs,slot_ids=None):
    _,reg,_=load_contracts();known={s['slot_id'] for s in reg['slots']};require(isinstance(slot_inputs,dict),'TYPE_MISMATCH','slot_inputs')
    require(not set(slot_inputs)-known,'UNKNOWN_FIELD','slot_inputs');selected=list(slot_inputs) if slot_ids is None else slot_ids
    require(isinstance(selected,list) and all(isinstance(x,str) for x in selected) and len(selected)==len(set(selected)),'MAPPING_CONFLICT','slot_ids');require(set(selected)<=known,'UNKNOWN_FIELD','slot_ids');require(set(selected)<=set(slot_inputs),'REQUIRED_MISSING','selected slots')
    return {sid:copy.deepcopy(slot_inputs[sid]) for sid in selected}
def load_profile(production_line,language='zh'):
    try:return _load_profile(production_line,language)
    except InputError as exc:
        if exc.input_sha256 is None:
            exc.input_sha256=digest({'production_line':production_line,'language':language});exc.input_sha_scope='profile_reference'
        raise
def _load_profile(production_line,language):
    def read(path):
        try:return path.read_bytes()
        except OSError as exc:raise InputError('TEMPLATE_DEPENDENCY_UNAVAILABLE',str(path)+':'+str(exc),'BLOCKED',('DEPENDENCY_UNAVAILABLE',)) from exc
    def decode(raw,path):
        def unique_object(pairs):
            value={}
            for key,item in pairs:
                if key in value:raise InputError('TEMPLATE_CONFIG_MALFORMED',str(path)+':duplicate JSON key:'+key,aliases=('MAPPING_CONFLICT',))
                value[key]=item
            return value
        try:return json.loads(raw.decode('utf-8-sig'),object_pairs_hook=unique_object)
        except InputError as exc:
            exc.input_sha256=hashlib.sha256(raw).hexdigest();exc.input_sha_scope='template_config_bytes';raise
        except (json.JSONDecodeError,UnicodeDecodeError) as exc:
            error=InputError('TEMPLATE_CONFIG_MALFORMED',str(path)+':'+str(exc),aliases=('TYPE_MISMATCH',));error.input_sha256=hashlib.sha256(raw).hexdigest();error.input_sha_scope='template_config_bytes';raise error from exc
    require(isinstance(production_line,str) and isinstance(language,str),'TEMPLATE_PROFILE_MISMATCH','profile reference')
    index_path=BASE/'profiles/index.json';index=decode(read(index_path),index_path);template_check(isinstance(index,dict),'TEMPLATE_CONFIG_MALFORMED','profiles/index.json','TYPE_MISMATCH');key=production_line+':'+language
    if key not in index:raise InputError('TEMPLATE_DEPENDENCY_UNAVAILABLE',key,'BLOCKED',('TEMPLATE_MISSING',))
    ref=index[key];template_check(isinstance(ref,dict) and isinstance(ref.get('path'),str) and isinstance(ref.get('sha256'),str),'TEMPLATE_CONFIG_MALFORMED','profiles.index.'+key,'TYPE_MISMATCH');path=(BASE/ref['path']).resolve()
    require(path.is_relative_to(BASE/'profiles'),'TEMPLATE_MAPPING_INVALID','profile path','BLOCKED');raw=read(path)
    try:
        require(hashlib.sha256(raw).hexdigest()==ref['sha256'],'TEMPLATE_SHA_MISMATCH',key,'BLOCKED');profile=decode(raw,path);validate_profile(profile);return profile
    except InputError as exc:
        exc.input_sha256=hashlib.sha256(raw).hexdigest();exc.input_sha_scope='template_config_bytes';raise

def template_check(ok,code,path,alias='TYPE_MISMATCH'):
    if not ok:raise InputError(code,path,aliases=(alias,) if alias and alias!=code else ())

def validate_profile(profile,slots=None):
    """Validate the complete Profile independently of any task override.

    This remains template structure/mapping validation, not fact approval.
    """
    check=template_check;check(isinstance(profile,dict),'TEMPLATE_CONFIG_MALFORMED','prompt_profile');check(all(isinstance(k,str) for k in profile),'TEMPLATE_CONFIG_MALFORMED','prompt_profile.keys')
    mandatory={'template_id','template_version','production_line','language','slot_mapping','variables','required_variables','optional_variables','default_values','source_refs','template_sha256','field_types'}
    optional={'compile_slots','required_slots','output_format','context_bindings','context_types','identity_fields','identity_bindings','slot_transfers','validation_rules','field_sources','origin_template_sha256','evc_options'}
    unknown=set(profile)-mandatory-optional;check(not unknown,'TEMPLATE_CONFIG_MALFORMED','prompt_profile.unknown:'+','.join(sorted(unknown)),'UNKNOWN_FIELD')
    for key in sorted(mandatory):check(key in profile,'TEMPLATE_CONFIG_MISSING','prompt_profile.'+key,'REQUIRED_MISSING')
    check(isinstance(profile['template_id'],str) and bool(profile['template_id'].strip()),'TEMPLATE_CONFIG_MALFORMED','prompt_profile.template_id')
    check(isinstance(profile['template_version'],str) and len(profile['template_version'])<=128 and re.fullmatch(r'[A-Za-z0-9]+(?:[._+\-][A-Za-z0-9]+)*',profile['template_version']) is not None,'TEMPLATE_VERSION_INVALID','prompt_profile.template_version')
    check(profile['production_line'] in ('MAIN','CAROUSEL','SKU','DETAIL'),'TEMPLATE_PROFILE_MISMATCH','prompt_profile.production_line','MAPPING_CONFLICT')
    check(profile['language'] in ('zh','en'),'TEMPLATE_PROFILE_MISMATCH','prompt_profile.language','MAPPING_CONFLICT')
    for key in ('slot_mapping','variables','default_values','field_types','context_bindings','context_types','field_sources','validation_rules'):
        if key in profile:check(isinstance(profile[key],dict),'TEMPLATE_CONFIG_MALFORMED','prompt_profile.'+key)
    for key in ('required_variables','optional_variables','identity_fields','compile_slots','required_slots'):
        if key in profile:
            value=profile[key];check(isinstance(value,list) and all(isinstance(x,str) and bool(x) for x in value),'TEMPLATE_VARIABLE_INVALID' if 'variables' in key else 'TEMPLATE_MAPPING_INVALID','prompt_profile.'+key,'MAPPING_CONFLICT')
            check(len(value)==len(set(value)),'TEMPLATE_VARIABLE_INVALID' if 'variables' in key else 'TEMPLATE_MAPPING_INVALID','prompt_profile.'+key+':duplicate','MAPPING_CONFLICT')
    for key in ('compile_slots','required_slots'):
        if key in profile:check(bool(profile[key]),'TEMPLATE_MAPPING_INVALID','prompt_profile.'+key+':empty','MAPPING_CONFLICT')
    declared=profile['required_variables']+profile['optional_variables'];check(len(declared)==len(set(declared)) and set(profile['variables'])==set(declared),'TEMPLATE_VARIABLE_INVALID','prompt_profile.variables:declarations','MAPPING_CONFLICT')
    check(isinstance(profile['source_refs'],list) and bool(profile['source_refs']) and all(isinstance(x,dict) for x in profile['source_refs']),'TEMPLATE_CONFIG_MALFORMED','prompt_profile.source_refs','REQUIRED_MISSING')
    check(isinstance(profile['template_sha256'],str) and re.fullmatch('[0-9a-f]{64}',profile['template_sha256']) is not None,'TEMPLATE_CONFIG_MALFORMED','prompt_profile.template_sha256')
    for sid,text in profile['slot_mapping'].items():
        check(isinstance(sid,str) and isinstance(text,str),'TEMPLATE_MAPPING_INVALID','slot_mapping.'+str(sid),'MAPPING_CONFLICT')
        tokens=re.findall(r'\{\{([^{}]+)\}\}',text)
        check(set(tokens)<=set(declared),'TEMPLATE_VARIABLE_INVALID','slot_mapping.'+sid+':unknown variable','UNKNOWN_VARIABLE')
        residual=re.sub(r'\{\{([^{}]+)\}\}','',text)
        check(re.search(r'\{\{|\}\}|\[\[|\]\]',residual) is None,'TEMPLATE_VARIABLE_INVALID','slot_mapping.'+sid+':malformed placeholder','UNRESOLVED_VARIABLE')
    for name,binding in profile['variables'].items():
        allowed={'slot_id','field','source'} if isinstance(binding,dict) and binding.get('source')=='task_context' else {'slot_id','field'}
        check(isinstance(binding,dict) and set(binding)==allowed and all(isinstance(x,str) and bool(x) for x in binding.values()),'TEMPLATE_MAPPING_INVALID','variables.'+name,'MAPPING_CONFLICT')
    for key in ('identity_bindings','slot_transfers'):
        if key in profile:check(isinstance(profile[key],list),'TEMPLATE_MAPPING_INVALID',key,'MAPPING_CONFLICT')
    for key,binding in profile.get('context_bindings',{}).items():check(isinstance(binding,dict) and set(binding)=={'slot_id','field'} and all(isinstance(x,str) for x in binding.values()),'TEMPLATE_MAPPING_INVALID','context_bindings.'+key,'MAPPING_CONFLICT')
    for binding in profile.get('identity_bindings',[]):check(isinstance(binding,dict) and set(binding)<= {'slot_id','field','path','context_field'} and all(isinstance(binding.get(x),str) for x in ('slot_id','field','context_field')) and isinstance(binding.get('path',[]),list) and all(isinstance(x,str) for x in binding.get('path',[])),'TEMPLATE_MAPPING_INVALID','identity_bindings','MAPPING_CONFLICT')
    for binding in profile.get('slot_transfers',[]):check(isinstance(binding,dict) and set(binding)=={'variable','from_slot','to_slot'} and all(isinstance(x,str) for x in binding.values()),'TEMPLATE_MAPPING_INVALID','slot_transfers','MAPPING_CONFLICT')
    types={'object','array','string','integer','number','null','boolean'}
    def rule_shape(rule,path):
        check(isinstance(rule,dict),'TEMPLATE_CONFIG_MALFORMED',path)
        supported={'type','enum','const','pattern','minLength','minItems','maxItems','uniqueItems','properties','required','additionalProperties','items'}
        check(not set(rule)-supported,'TEMPLATE_CONFIG_MALFORMED',path+':unsupported rule')
        if 'type' in rule:
            kind=rule['type'];check(isinstance(kind,str) and kind in types or isinstance(kind,list) and bool(kind) and all(isinstance(x,str) and x in types for x in kind),'TEMPLATE_CONFIG_MALFORMED',path+'.type')
        if 'pattern' in rule:
            check(isinstance(rule['pattern'],str),'TEMPLATE_CONFIG_MALFORMED',path+'.pattern')
            try:re.compile(rule['pattern'])
            except re.error as exc:raise InputError('TEMPLATE_CONFIG_MALFORMED',path+'.pattern',aliases=('TYPE_MISMATCH',)) from exc
        for key in ('minLength','minItems','maxItems'):
            if key in rule:check(type(rule[key]) is int and rule[key]>=0,'TEMPLATE_CONFIG_MALFORMED',path+'.'+key)
        if 'minItems' in rule and 'maxItems' in rule:check(rule['minItems']<=rule['maxItems'],'TEMPLATE_CONFIG_MALFORMED',path+':array bounds')
        for key in ('uniqueItems','additionalProperties'):
            if key in rule:check(type(rule[key]) is bool,'TEMPLATE_CONFIG_MALFORMED',path+'.'+key)
        if 'enum' in rule:check(isinstance(rule['enum'],list),'TEMPLATE_CONFIG_MALFORMED',path+'.enum')
        if 'required' in rule:check(isinstance(rule['required'],list) and all(isinstance(x,str) for x in rule['required']),'TEMPLATE_CONFIG_MALFORMED',path+'.required')
        if 'items' in rule:rule_shape(rule['items'],path+'.items')
        if 'properties' in rule:
            check(isinstance(rule['properties'],dict),'TEMPLATE_CONFIG_MALFORMED',path+'.properties')
            for key,value in rule['properties'].items():rule_shape(value,path+'.properties.'+key)
    for sid,rules in profile['field_types'].items():
        check(isinstance(sid,str) and isinstance(rules,dict),'TEMPLATE_CONFIG_MALFORMED','field_types')
        for field,rule in rules.items():check(isinstance(field,str),'TEMPLATE_CONFIG_MALFORMED','field_types.fields');rule_shape(rule,'field_types.'+sid+'.'+field)
    for field,rule in profile.get('context_types',{}).items():check(isinstance(field,str),'TEMPLATE_CONFIG_MALFORMED','context_types.fields');rule_shape(rule,'context_types.'+field)
    if 'output_format' in profile:check(profile['output_format']=='structured_prompt','TEMPLATE_CONFIG_MALFORMED','output_format')
    if slots is None:slots=load_contracts()[1]['slots']
    ordered=sorted(slots,key=lambda s:s['slot_order']);byid={s['slot_id']:s for s in ordered};ids=set(byid)
    check(set(profile['slot_mapping'])==ids,'TEMPLATE_MAPPING_INVALID','slot_mapping:original eight identities','MAPPING_CONFLICT')
    default=profile.get('compile_slots',[s['slot_id'] for s in ordered]);required=profile.get('required_slots',default)
    check(set(default)<=ids,'TEMPLATE_MAPPING_INVALID','prompt_profile.compile_slots:unknown','MAPPING_CONFLICT')
    check(set(required)<=ids,'TEMPLATE_MAPPING_INVALID','prompt_profile.required_slots:unknown','MAPPING_CONFLICT')
    check(set(required)<=set(default),'TEMPLATE_MAPPING_INVALID','prompt_profile.compile_slots:missing required','REQUIRED_MISSING')
    require(profile['template_sha256']==digest({k:v for k,v in profile.items() if k!='template_sha256'}),'TEMPLATE_SHA_MISMATCH','prompt_profile','BLOCKED')
    validate_visual_options(profile, ordered)
    def target(binding,path):
        sid=binding['slot_id'];field=binding['field'];check(sid in ids and field in byid[sid]['required_fields']+byid[sid]['optional_fields'],'TEMPLATE_MAPPING_INVALID',path,'MAPPING_CONFLICT')
    for key,binding in profile.get('context_bindings',{}).items():target(binding,'context_bindings.'+key)
    for binding in profile.get('identity_bindings',[]):target(binding,'identity_bindings')
    for sid,rules in profile['field_types'].items():
        check(sid in ids,'TEMPLATE_MAPPING_INVALID','field_types.'+sid,'TYPE_MISMATCH')
        check(set(rules)<=set(byid[sid]['required_fields']+byid[sid]['optional_fields']),'TEMPLATE_MAPPING_INVALID','field_types.'+sid+':unknown field','MAPPING_CONFLICT')
    endpoints=set();tokens_by_slot={sid:re.findall(r'\{\{([^{}]+)\}\}',text) for sid,text in profile['slot_mapping'].items()}
    available={name for sid in default for name in tokens_by_slot[sid]}
    check(set(profile['required_variables'])<=available,'TEMPLATE_VARIABLE_INVALID','prompt_profile:unconsumed required variable','MAPPING_CONFLICT')
    for name,binding in profile['variables'].items():
        sid=binding['slot_id'];check(sid in ids,'TEMPLATE_MAPPING_INVALID','variables.'+name+':unknown slot','MAPPING_CONFLICT')
        context=binding.get('source')=='task_context'
        if not context:target(binding,'variables.'+name)
        endpoint=('@context' if context else sid,binding['field']);check(endpoint not in endpoints,'TEMPLATE_MAPPING_INVALID','variables.'+name+':duplicate endpoint','MAPPING_CONFLICT');endpoints.add(endpoint)
        for dest,tokens in tokens_by_slot.items():
            if name not in tokens or dest==sid:continue
            transfer={'variable':name,'from_slot':sid,'to_slot':dest}
            check(not context and transfer in profile.get('slot_transfers',[]),'TEMPLATE_MAPPING_INVALID','variables.'+name+':undeclared slot transfer','MAPPING_CONFLICT')
    for transfer in profile.get('slot_transfers',[]):
        check(transfer['variable'] in profile['variables'] and transfer['from_slot'] in ids and transfer['to_slot'] in ids,'TEMPLATE_MAPPING_INVALID','slot_transfers:unknown identity','MAPPING_CONFLICT')
    # Required native fields must be mapped by the Profile itself, before a
    # task can select a different order. Optional/unprovided data stay optional.
    for sid in required:
        fields={profile['variables'][name]['field'] for name in tokens_by_slot[sid] if profile['variables'][name]['slot_id']==sid and profile['variables'][name].get('source')!='task_context'}
        check(set(byid[sid]['required_fields'])<=fields,'TEMPLATE_MAPPING_INVALID',sid+':required fields not mapped','MAPPING_CONFLICT')
    return profile


from typing import TypedDict, Literal

PROJECTION_VERSION = 'EVC-V3'
CANONICALIZATION_VERSION = 'EVC-CANON-R01'


class VisualInstruction(TypedDict):
    target: str
    value: str


class EffectiveVisualContentV3(TypedDict):
    projection_version: str
    canonicalization_version: str
    effective_visual_content: list[VisualInstruction]
    content_sha256: str
    projection_status: Literal['COMPLETE']


def _compatible(record):
    require(isinstance(record, dict) and
            record.get('projection_version') == PROJECTION_VERSION and
            record.get('canonicalization_version') == CANONICALIZATION_VERSION,
            'EVC_VERSION_INCOMPATIBLE', 'projection/canonicalization', 'BLOCKED')


def verify_projection(record: EffectiveVisualContentV3) -> bytes:
    """Consume only a complete, supported record. Never infer a missing version."""
    _compatible(record)
    rows = record.get('effective_visual_content')
    require(set(record) == set(EffectiveVisualContentV3.__annotations__)
            and record.get('projection_status') == 'COMPLETE'
            and isinstance(rows, list) and rows and all(
                isinstance(row, dict) and set(row) == {'target', 'value'}
                and all(type(x) is str and x.strip() for x in row.values()) for row in rows),
            'CONTENT_PROJECTION_INCOMPLETE', 'content', 'BLOCKED')
    raw = canonical({key: record[key] for key in (
        'projection_version', 'canonicalization_version', 'effective_visual_content')})
    require(record['content_sha256'] == hashlib.sha256(raw).hexdigest(),
            'EVC_DIGEST_MISMATCH', 'content_sha256', 'BLOCKED')
    return raw


def compare_projections(left: EffectiveVisualContentV3, right: EffectiveVisualContentV3) -> bool:
    _compatible(left)
    _compatible(right)
    a, b = verify_projection(left), verify_projection(right)
    equal = left['content_sha256'] == right['content_sha256']
    require(equal == (a == b), 'EVC_DIGEST_MISMATCH', 'comparison', 'BLOCKED')
    return equal


# Profile-only optional photographic controls. No product fields, free-form
# defaults, native-slot substitutions or globally chosen values are allowed.
_OPTION_TYPES = {
    'iso': ('ISO', 'integer', None),
    'focal_length': ('Focal length', 'string', r'\d+(?:\.\d+)?\s*mm'),
    'shutter': ('Shutter', 'string', r'(?:1/[1-9]\d*|\d+(?:\.\d+)?)\s*s'),
    'aperture': ('Aperture', 'string', r'[fF]/\d+(?:\.\d+)?'),
    'distance': ('Distance', 'string', r'\d+(?:\.\d+)?\s*(?:m|cm|mm)'),
}


def _option_value(key, value):
    pattern = _OPTION_TYPES[key][2]
    valid = (type(value) is int and value > 0 if pattern is None else
             type(value) is str and re.fullmatch(pattern, value) is not None
             and re.search(r'[1-9]', value) is not None)
    require(valid, 'TYPE_MISMATCH', 'visual option.' + key, 'BLOCKED')


def _profile_stamp(source, fields, path):
    keys = {'profile_id', 'profile_version', 'source_ref'}
    require(isinstance(source, dict) and set(source) == keys | {'source_sha256'} | set(fields)
            and all(type(source[x]) is str and source[x].strip() for x in keys),
            'EVC_PROFILE_SOURCE_INVALID', path, 'BLOCKED')
    require(digest({k: v for k, v in source.items() if k != 'source_sha256'}) ==
            source['source_sha256'], 'EVC_PROFILE_SHA_MISMATCH', path, 'BLOCKED')


def validate_visual_options(profile, slots):
    # Original mandatory visual declarations cannot be demoted to optional,
    # even on an otherwise well-formed caller-supplied template.
    if profile['production_line'] == 'CAROUSEL':
        for spec in slots:
            if spec['slot_category'] != 'VISUAL':
                continue
            sid = spec['slot_id']
            fields = {profile['variables'][n]['field'] for n in profile['required_variables']
                      if profile['variables'][n].get('source') != 'task_context'
                      and profile['variables'][n]['slot_id'] == sid
                      and '{{'+n+'}}' in profile['slot_mapping'][sid]}
            require(sid in profile.get('required_slots', profile.get('compile_slots', profile['slot_mapping']))
                    and set(spec['required_fields']) <= fields, 'TEMPLATE_MAPPING_INVALID', sid)
    values = profile['default_values']
    if 'evc_options' not in profile:
        require(not values, 'UNAUTHORIZED_DEFAULT', 'default_values')
        return
    require(profile['production_line'] == 'CAROUSEL', 'UNAUTHORIZED_DEFAULT', 'evc_options')
    cfg = profile['evc_options']
    require(isinstance(cfg, dict) and set(cfg) == {'profile_id', 'profile_version', 'source_ref',
            'source_sha256', 'parameters'}, 'EVC_PROFILE_SOURCE_INVALID', 'evc_options', 'BLOCKED')
    _profile_stamp({**cfg, 'default_values': values}, ('parameters','default_values'), 'evc_options')
    keys = cfg['parameters']
    require(isinstance(keys, list) and keys and all(type(k) is str for k in keys)
            and len(keys) == len(set(keys)) and set(values) <= set(keys) <= set(_OPTION_TYPES),
            'UNAUTHORIZED_DEFAULT', 'evc_options.parameters', 'BLOCKED')
    for key in keys:
        label, kind, _ = _OPTION_TYPES[key]
        binding = profile['variables'].get(key, {})
        sid = binding.get('slot_id')
        require(key in profile['optional_variables'] and binding.get('source') == 'task_context'
                and binding.get('field') == key and profile.get('context_types', {}).get(key) == {'type': kind}
                and any(s['slot_id'] == sid and s['slot_category'] == 'VISUAL' for s in slots),
                'UNAUTHORIZED_DEFAULT', 'evc_options.' + key, 'BLOCKED')
        token = '{{' + key + '}}'
        for dest, segment in profile['slot_mapping'].items():
            for line in segment.splitlines():
                if token in line:
                    require(dest == sid and line.strip() in (label+' '+token, label+': '+token),
                            'UNAUTHORIZED_DEFAULT', 'option target.'+key, 'BLOCKED')
        if key in values:
            _option_value(key, values[key])


def resolve_visual_options(profile, ctx, active):
    """Select typed values before expansion. The caller owns these local copies."""
    if profile['production_line'] != 'CAROUSEL':
        return {}
    cfg = profile.get('evc_options', {})
    names = set(cfg.get('parameters', []))
    supplied = set(ctx) & _OPTION_TYPES.keys()
    require(supplied <= names, 'UNKNOWN_VARIABLE', 'undeclared visual option', 'BLOCKED')
    sources = []
    for source in ('camera_profile', 'visual_profile'):
        if source not in ctx:
            continue
        item = ctx[source]
        _profile_stamp(item, ('values',), source)
        require(isinstance(item['values'], dict) and item['values']
                and set(item['values']) <= names, 'UNKNOWN_VARIABLE', source, 'BLOCKED')
        for key, value in item['values'].items():
            _option_value(key, value)
        sources.append((source, item))
    selected = {}
    for name in sorted(names):
        choices = [(src, x, x['values'][name]) for src,x in sources if name in x['values']]
        if name in ctx:
            origin, ref, value = 'task_override', {}, ctx[name]
        elif choices:
            require(all(it[2] == choices[0][2] for it in choices),
                    'EVC_OPTION_CONFLICT', name, 'BLOCKED')
            origin, ref, value = choices[0]
        elif name in profile['default_values']:
            origin, ref, value = 'profile_default', cfg, profile['default_values'][name]
        else:
            # Only a whole declared option line may be absent.
            for sid in active:
                lines = profile['slot_mapping'][sid].splitlines(keepends=True)
                profile['slot_mapping'][sid] = ''.join(line for line in lines if '{{'+name+'}}' not in line)
            selected[name] = {'origin': 'omitted', 'rendered': False}
            continue
        _option_value(name, value)
        used = any('{{'+name+'}}' in profile['slot_mapping'][s] for s in active)
        if used:
            ctx[name] = value
        selected[name] = dict(origin=origin, rendered=used, value_sha256=digest(value),
                              reference={k:ref[k] for k in ('profile_id','profile_version',
                                         'source_ref','source_sha256') if k in ref})
    return selected
