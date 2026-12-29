"""Lightweight eight-slot compiler: upstream data -> mappings -> one renderer.

Approval, material truth, asset permissions, compliance, lifecycle, QA and
delivery are upstream responsibilities. PASS describes compilation only.
"""
import copy,hashlib,json,re,traceback,unicodedata
from difflib import SequenceMatcher
from collections import deque
from contracts import BASE,InputError,canonical,digest,load_json,load_contracts,load_profile,read_slots,require,schema_errors,validate_profile,template_check
from core import _plan,_render_verified

def template_digest(profile):return digest({k:v for k,v in profile.items() if k!='template_sha256'})
def _empty(value):return value is None or value=='' or value==[] or value=={}
def _compilation_order(ctx,profile,schema_order):
    default=profile.get('compile_slots',schema_order);order=ctx['compile_slots'] if 'compile_slots' in ctx else default
    source='task_context' if 'compile_slots' in ctx else 'profile' if 'compile_slots' in profile else 'schema_registry'
    require(isinstance(order,list) and bool(order) and all(isinstance(s,str) for s in order),'MAPPING_CONFLICT','compile_slots:type/empty')
    require(len(order)==len(set(order)),'MAPPING_CONFLICT','compile_slots:duplicate');require(set(order)<=set(schema_order),'MAPPING_CONFLICT','compile_slots:unknown')
    required=profile.get('required_slots',default);require(set(required)<=set(schema_order),'TEMPLATE_MAPPING_INVALID','required_slots')
    missing=set(required)-set(order);require(not missing,'REQUIRED_MISSING','compile_slots:'+','.join(sorted(missing)))
    require(set(order)<=set(profile['slot_mapping']),'MAPPING_CONFLICT','compile_slots:outside Profile mapping')
    return list(order),list(required),{'source':source,'profile_validated_independently':True,'task_compile_slots':copy.deepcopy(ctx.get('compile_slots')),'profile_compile_slots':copy.deepcopy(profile.get('compile_slots')),'profile_mapping_order':list(profile['slot_mapping']),'schema_registry_order':list(schema_order),'selected_order':list(order),'omitted_optional_slots':[s for s in default if s not in order]}
def _content_value(value):
    """Normalize field-bound visual values without erasing signed quantities.

    Projection already retains each field's key and filters trace metadata.
    Numeric text stays in that field: keep sign, magnitude, decimal/exponent
    and symbolic units; normalize only surrounding formatting. No unit
    conversion, absolute-value conversion or numeric-value bag is introduced.
    """
    if isinstance(value,str):
        text=unicodedata.normalize('NFKC',value)
        text=re.sub(r'\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b',' opaque ',text,flags=re.I)
        text=re.sub(r'\b[0-9a-f]{24,}\b',' opaque ',text,flags=re.I)
        text=re.sub(r'\b(?:nonce|random|record_id|task_id|created_at|timestamp)\s*[:=\-_ ]\s*[a-z0-9_\-:.]+',' opaque ',text,flags=re.I)
        text=text.replace('\u2212','-')
        text=_RELATION.sub(lambda m: ' '+_RELATIONS.get(m[0],m[0])+' ',text)
        parts=re.split(r'([+\-±]?\s*(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+\-]?\d+)?(?:\s*(?:°(?:\s*[CcFf](?!\w))?|[%‰‱′″]))?)',text)
        for i,part in enumerate(parts):
            if i%2:
                parts[i]=re.sub(r'\s+','',part).replace('E','e')
                continue
            # Keep a numeric suffix verbatim before folding prose. Treat a
            # standalone quantity as opaque; in prose protect compact symbols.
            symbol=''
            if i and parts[i-1][-1].isdigit():
                suffix=re.match(r'\s*([A-Za-zμΩ]+)',part)
                standalone=len(parts)==3 and not parts[0].strip()
                if suffix and (len(suffix[1])<=3 or (standalone and not part[suffix.end():].strip())):
                    symbol=suffix[1]+' '
                    part=part[suffix.end():]
            parts[i]=symbol+''.join(c if c.isalnum() or c in '<>=!←→↑↓' else ' ' for c in part.casefold())
        return ' '.join(' '.join(parts).split())
    if isinstance(value,list):return [_content_value(x) for x in value]
    if isinstance(value,dict):return {k:_content_value(v) for k,v in sorted(value.items())}
    return value
_PROJECTION_VERSION = 'EffectiveVisualContentProjection/v2-R04.2.1'
_CONTEXT_VISUAL = frozenset({
    'composition', 'selling_point', 'visual_focus', 'action', 'scene', 'audience',
    'lighting', 'color_system', 'model_reference', 'action_reference',
})
_PRIMARY = frozenset({'composition', 'selling_point', 'visual_focus', 'action', 'scene'})
# Only explicit management keys may suppress a template clause. Recognize
# field labels, never remove matching words from the rendered visual data.
_TRACE_FIELDS = frozenset({
    'task_id', 'record_id', 'image_slot_id', 'created_at', 'timestamp', 'template_id',
    'template_version', 'source_refs', 'source_sha256', 'binding_metadata', 'random_serial',
    'serial', 'task_notes', 'task_note', 'management', 'audit', 'audit_note', 'audit_notes',
    'review', 'review_note', 'review_notes', '审核说明', '任务管理', '追溯信息',
})
_TRACE_SUFFIX = re.compile(r'(?:^|_)(?:id|ids|ref|refs|sha256|hashes|version|status|source|approval)$')
# Free-standing instructions lack a binding. Accept known visual directions
# and field vocabulary, not arbitrary notes or unknown extension namespaces.
_VISUAL_TERMS = re.compile(
    r'\b(?:light(?:ing)?|shadow|exposure|angle|camera|photograph(?:y|ic)?|shoot|shot|view|'
    r'lens|focus|frame|framing|composition|background|decoration|effect|contrast|colour|'
    r'color|ev|aperture|depth of field|focal length|white balance|shutter|perspective|reflection|texture|pose|scene|render(?:ing)?|'
    r'zoom|keylight|backlight|softbox|highlight|portrait|bokeh|silhouette|visual)\b|'
    r'色温|白平衡|对比度|色彩调整|饱和度|亮度|主体靠[左右]|光|影|曝光|角度|摄影|拍摄|镜头|构图|焦距|背景|效果|画面|色调|色彩|动作|姿态|场景|景深|光圈|快门|特写|俯拍|仰拍',
    re.I)


# Scan a length-preserving view. The indices always refer to the raw rendered
# slot, not to the input template or a normalized copy of the request.
_SCAN = {n: chr(n-0xFEE0) for n in range(0xFF01, 0xFF5F)}
_SCAN.update({ord('−'): '-', ord('　'): ' ', ord('\u00a0'): ' '})
_RELATIONS = {'大于等于': '>=', '小于等于': '<=', '不等于': '!=', '不小于': '>=',
              '不大于': '<=', '大于': '>', '小于': '<', '等于': '=',
              '≥': '>=', '≤': '<=', '≠': '!=', '==': '=', '←': '←', '→': '→',
              '↑': '↑', '↓': '↓', '->': '→', '<-': '←'}
_RELATION = re.compile(r'大于等于|小于等于|不等于|不小于|不大于|大于|小于|等于|'
                       r'<=|>=|!=|==|≤|≥|≠|[←→↑↓]|->|<-(?!\s*(?:\d|\.\d))|[<>=]')
_BAD_RELATION = re.compile(r'[≈≃≅≲≳≪≫≡∼~≦≧≮≯]|[<>=!]{3,}|<>|><|=>|=<|<<|>>|'
                           r'[<>!=≤≥≠]\s+[=<>!≤≥≠]|[=<>!≤≥≠]\s*$')
_NUMBER = r'[+\-±]?\s*(?:\d|\.\d|[fF]/\d)'
_PARAMETER = (
    r'exposure(?: compensation)?|ev|iso|aperture|depth of field|colou?r temperature|'
    r'white balance|lighting|light (?:direction|intensity)|fill light|key light|'
    r'camera(?: angle)?|angle|lens(?: language)?|focal length|composition|'
    r'framing|focus|perspective|shutter(?: speed)?|contrast|background|scene|'
    r'曝光(?:补偿)?|对比度|色彩调整|饱和度|亮度|光圈|景深|色温|白平衡|光源方向|光线方向|光影|光强|打光|'
    r'光源|构图(?:参数)?|拍摄角度|相机角度|角度|镜头(?:参数)?|焦距|快门|背景|场景')
_PREFIX = re.compile(r'^\s*([^:=\n\r;|,。！？?!<>≤≥≠]{1,96}?)\s*(?:(?<!\d):|:(?!\d)|=(?!=))\s*')
# A leading operator on a numeric field is significant even if unsupported.
# Detect it before prose punctuation can be folded away. No operator inference.
_UNKNOWN_OPERATOR = re.compile(r'[^\w\s.,:+\-±<>=≤≥≠]\s*(?=[+\-]?\s*(?:\d|\.\d))')
_COMPACT = re.compile(r'^\s*(' + _PARAMETER + r')\s*(?:设为|设置为|调整为|为)?\s*(?='
                      + _NUMBER + r'|[<>=!≤≥≠]|[不大小等]于|不[等大小]于|' + _UNKNOWN_OPERATOR.pattern + r')', re.I)
_BOUNDARY = re.compile(r'\s+|[;|。,?、]|!(?!=)|\.(?!\d)')
_EV_VALUE = re.compile('^' + _NUMBER + r'(?:\d*(?:\.\d+)?)\s*EV(?![A-Za-z])',re.I)
_JSON = json.JSONDecoder()
_QUOTED = re.compile(r'"(?:\\.|[^"\\\r\n])*"|「[^」\r\n]*」|“[^”\r\n]*”|‘[^’\r\n]*’|'
                     r"(?<!\w)'[^'\r\n]+'(?!\w)")
_STATUS = re.compile(r'(?:已|待)?(?:核对|审核|确认|复核|审|通过|完成|合格|签字|签收|归档|登记)|'
                     r'checked|approved|reviewed|verified|pending', re.I)
_DIRECTION = re.compile(
    r'(?:please\s+)?(?:use|set|place|shoot|render|keep|apply|add|adjust)\b|'
    r'(?:请)?(?:使用|采用|设置|保持|安排|调整)|光(?:源|线)(?:方向)?从|镜头朝|从[左右前后上下]|'
    r'[左右前后上下]{1,2}方?打光|主体靠[左右]', re.I)
_VISUAL_NAME = re.compile(r'(?:' + _PARAMETER + r')$',re.I)


# Comparisons use the existing operator spellings. Check the entire operand
# before normalization can erase punctuation or turn a word into a lone sign.
_SCALAR = r'[+-]?\s*(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?'
_COMPARISON_OPERANDS = {
    name: re.compile(pattern)
    for names, pattern in (
        (('色温', 'color_temperature', 'colour_temperature', '白平衡', 'white_balance'),
         _SCALAR + r'\s*K'),
        (('曝光', '曝光补偿', 'exposure', 'exposure_compensation', 'ev'), _SCALAR + r'\s*EV'),
        (('光圈', 'aperture'), r'[fF]/\s*' + _SCALAR),
        (('焦距', '镜头', 'focal_length', 'lens'), _SCALAR + r'\s*mm'),
        (('角度', '拍摄角度', '相机角度', 'angle', 'camera_angle'), _SCALAR + r'\s*(?:°|radians)'),
        (('对比度', '亮度', '饱和度', '色彩调整', 'contrast'), _SCALAR + r'\s*%'),
        (('光强', 'light_intensity'), _SCALAR + r'\s*(?:[mkM]?W|%)'),
        (('iso',), _SCALAR),
    )
    for name in names
}


def _complete_comparison(label, body):
    op = _RELATION.match(body)
    if not op or op[0] in ('←', '→', '↑', '↓', '->', '<-'):
        return True
    operand = _COMPARISON_OPERANDS.get(label)
    return operand is not None and operand.fullmatch(body[op.end():].strip()) is not None


def _label(name):
    return re.sub(r'[\s-]+', '_', unicodedata.normalize('NFKC', name).strip().casefold())


def _heading(text):
    return _PREFIX.match(text) or _COMPACT.match(text)


def _boundaries(text, known, trace):
    """Only the displayed text and fixed field vocabulary determine boundaries."""
    scan = text.translate(_SCAN)
    quoted = bytearray(len(scan))
    for match in _QUOTED.finditer(scan):
        quoted[match.start():match.end()] = b'\1' * len(match[0])
    start = 0
    for boundary in _BOUNDARY.finditer(scan):
        a, end = boundary.span()
        if a <= start or quoted[a]:
            continue
        sep = boundary[0]
        tail = scan[end:end+160].lstrip()
        if not tail:
            continue
        lead = _heading(scan[start:min(a, start+160)])
        current = _label(lead[1]) if lead else ''
        audit = current in trace
        new_line = any(ch in sep for ch in '\r\n\u2028\u2029')
        prefix = _PREFIX.match(tail)
        label = _label(prefix[1]) if prefix else ''
        explicit = label in known or label in trace or _VISUAL_NAME.fullmatch(label.replace('_', ' '))
        named = _COMPACT.match(tail)
        compact = named or _EV_VALUE.match(tail)
        guided = _DIRECTION.match(tail) and _VISUAL_TERMS.search(tail)
        if sep.isspace() and not new_line:
            # A space inside a visual value is not by itself another field.
            # Recognize declared names and audit labels in either order.
            # An explicit note closes even an unlabelled EV or prose span.
            # Quoted text has already been excluded above.
            if label not in _TRACE_FIELDS and (not lead or (lead.end() == a-start and not audit)):
                continue
            if not explicit and not named and not (audit and (compact or guided)):
                continue
        elif new_line:
            # A quantity may have been wrapped between its sign, number and unit.
            prior = scan[start:a].rstrip()
            # After a note, a named parameter starts a new visual clause.
            # In particular "EV -1" is not a wrapped unit of the note.
            if not prefix and not (audit and named) and (
                    prior.endswith((':', '=', '+', '-')) or
                    re.match(r'^(?:°|%|EV\b|[mkM]?W\b)', tail)):
                continue
        elif not (prefix or compact or guided):
            # Semicolons and pipes before free visual phrases work identically
            # in a literal and in a replacement. Keep native prose intact.
            if sep not in ';|' or not _VISUAL_TERMS.search(tail.split('\n',1)[0]):
                continue
        yield start, a
        start = end
    if start < len(scan):
        yield start, len(scan)


def _clauses(text, known, trace):
    """Map each rendered interval back to the unchanged raw string."""
    for begin, end in _boundaries(text, known, trace):
        raw = text[begin:end]
        if raw.strip():
            yield begin, end, raw


def _expression(body):
    """Preserve collection boundaries from the rendered bytes, regardless of origin."""
    value = _content_value(body)
    structures = []
    pos = 0
    while pos < len(body):
        if body[pos] not in '[{':
            pos += 1
            continue
        try:
            item, end = _JSON.raw_decode(body, pos)
        except ValueError:
            pos += 1
        else:
            structures.append(_content_value(item))
            pos = end
    return dict(expression=value, typed=structures) if structures else value


def _index_expressions(sid, expressions, vector):
    """Independent named parameters commute. Keep repeats and free prose ordered."""
    lines = []
    counts = {}
    pending = []

    def emit():
        for label, value, record in sorted(pending, key=lambda item: item[0]):
            target = sid + '.' + label
            number = counts.get(target, 0)
            counts[target] = number + 1
            storage = target if not number else f'{target}@{number}'
            vector[storage] = value
            lines.append(dict(label=label, fields=[target], value_key=storage))
            record['value_key'] = storage
        pending.clear()

    for entry in expressions:
        label, value, record = entry
        if label:
            pending.append(entry)
        else:
            emit()
            lines.append(dict(label='', literal=value))
    emit()
    return lines


def _effective_visual_content_projection(ctx, profile, out, slots, plan):
    """Use the single renderer's actual substitutions and literal spans."""
    expanded = plan.expanded
    reference = load_profile('CAROUSEL', ctx['language'])
    visual = _CONTEXT_VISUAL | {v['field'] for v in reference['variables'].values()
                                 if v.get('source') == 'task_context'}
    roles = {(v['slot_id'], v['field']): k for k, v in reference.get('context_bindings', {}).items()
             if k in visual}
    categories = {s['slot_id']: s['slot_category'] for s in slots}
    native = {f for s in slots for f in s['required_fields'] + s['optional_fields']}
    trace = set(_TRACE_FIELDS) | {f for f in native if _TRACE_SUFFIX.search(f)}
    trace.update(f for s in slots if s['slot_category'] in ('PROCESS_INPUT', 'OUTPUT')
                 for f in s['required_fields'] + s['optional_fields'])
    labels = (native - trace) | visual | {'task_image_ratio'}
    compiled = {r['slot_id']: r.get('compiled_text') for r in out['slot_reports']}
    order = out['effective_compile_slots']
    code = 'CONTENT_PROJECTION_INCOMPLETE'
    require(len(expanded) == len(order), code, 'render count', 'BLOCKED')
    vector, layout, core, values = {}, {}, {}, {}

    def endpoint(name):
        binding = profile['variables'][name]
        sid, field = binding['slot_id'], binding['field']
        if binding.get('source') == 'task_context':
            require(field in visual or field in _TRACE_FIELDS, code, 'context.' + field, 'BLOCKED')
            return ('context.' + field, field) if field in visual else (None, None)
        role = roles.get((sid, field))
        if role and field in trace:
            return 'mapped.' + role, role
        if field in trace or categories[sid] in ('PROCESS_INPUT', 'OUTPUT'):
            return None, None
        return sid + '.' + field, role

    # Only the final text is parsed. Bindings are recorded separately and
    # remain available to the legacy near-match and plan diagnostics.
    audit = out['order_trace']
    audit['FinalContentFingerprint'] = dict(version='FinalContentFingerprint/1',
                                             sha256=out['compiled_prompt_sha256'],
                                             bytes=len(out['compiled_prompt'].encode('utf-8')))
    audit['VisualSemanticFingerprint'] = dict(version=_PROJECTION_VERSION, status='UNPARSED')
    diagnostics = audit['effective_visual_trace'] = {}
    provenance = audit['ProvenanceRecord'] = dict(version='ProvenanceRecord/1',
                                                   path='order_trace.effective_visual_trace')
    for sid, parts in zip(order, expanded):
        require(''.join(v for _, v in parts) == compiled[sid], code, sid + ':render', 'BLOCKED')
        spans = []
        cursor = 0
        for name, value in parts:
            end = cursor + len(value)
            binding = copy.deepcopy(profile['variables'][name]) if name else None
            spans.append(dict(variable=name, text=value, binding=binding, start=cursor, end=end))
            cursor = end
            if name:
                key, role = endpoint(name)
                if key is not None:
                    values[key] = _content_value(plan.variables[name])
                    if role in _PRIMARY:
                        core[('context.' if key.startswith('context.') else 'mapped.') + role] = values[key]
        diagnostics[sid] = dict(template=profile['slot_mapping'][sid], spans=spans, clauses=[])

    def unparsed(record, reason):
        record.update(classification='UNPARSED', reason=reason)
        audit['VisualSemanticFingerprint']['reason'] = reason
        provenance['sha256'] = digest(diagnostics)
        raise InputError(code, location + ':UNPARSED:' + reason, 'BLOCKED')

    for sid in order:
        slot = diagnostics[sid]
        expressions = []
        reviewing = False
        for index, (begin, end, raw) in enumerate(_clauses(compiled[sid], labels, trace), 1):
            location = f'{sid}:clause[{index}]'
            names = [s['variable'] for s in slot['spans']
                     if s['variable'] and s['start'] < end and s['end'] > begin]
            record = dict(raw=raw, start=begin, end=end, variables=names,
                          sources=[v for v, _ in map(endpoint, names) if v], classification='TRACE')
            slot['clauses'].append(record)
            rendered = raw.translate(_SCAN).strip()
            prefix = _heading(rendered)
            label = _label(prefix[1]) if prefix else ''
            if prefix and label not in trace and label not in labels and re.search(r'\d', prefix[1]):
                label = _content_value(prefix[1])
            body = rendered[prefix.end():].strip() if prefix else rendered
            record['label'] = label
            if label in trace and (sid, label) not in roles:
                reviewing = label in _TRACE_FIELDS
                # An explicit signed exposure remains a value even directly
                # after a note header. Quoted examples are not directives.
                if reviewing and _EV_VALUE.match(body):
                    record['trace_prefix'] = label
                    label = 'ev'
                else:
                    continue
            if reviewing and _STATUS.fullmatch(body.strip(' .。')):
                continue
            reviewing = False
            known = (label in labels or (sid, label) in roles or _VISUAL_NAME.fullmatch(label)
                     or _VISUAL_TERMS.search(label.replace('_',' ') if label else body))
            quantity = not label and categories[sid] == 'VISUAL' and re.match(_NUMBER, body)
            if not known and not quantity:
                unparsed(record, 'unknown role')
            if (not body or _BAD_RELATION.search(body) or not _complete_comparison(label, body) or
                    (_VISUAL_NAME.fullmatch(label.replace('_', ' ')) and _UNKNOWN_OPERATOR.match(body))):
                unparsed(record, 'unresolved condition')
            normalized = _expression(body)
            if not normalized:
                unparsed(record, 'unclassified text')
            record.update(classification='VISUAL', label=label, normalized=normalized)
            expressions.append((label, normalized, record))
        lines = _index_expressions(sid, expressions, vector)
        if lines:
            layout[sid] = lines
    provenance['sha256'] = digest(diagnostics)
    projection = dict(projection_type='CarouselContentProjection', projection_version=_PROJECTION_VERSION,
                      visual_values=vector, effective_template_content=layout,
                      visual_slot_order=[sid for sid in order if sid in layout])
    return projection, core, values, reference['template_sha256']


def _carousel_content(ctx,profile,out,slots,plan):
    projection,core,values,interpretation_sha = _effective_visual_content_projection(
        ctx,profile,out,slots,plan)
    vector=projection['visual_values']
    statics=projection['effective_template_content']
    fingerprint=digest(projection)
    out['order_trace']['VisualSemanticFingerprint'].update(status='PARSED', sha256=fingerprint)
    references={}
    for name,alias in (('composition_id','composition'),('selling_point_id','selling_point')):
        explicit=ctx.get(name);legacy=ctx.get(alias)
        require(explicit is None or isinstance(explicit,str) and bool(explicit.strip()),'REQUIRED_MISSING','task_context.'+name)
        chosen=explicit if explicit is not None else legacy;require(isinstance(chosen,str) and bool(chosen.strip()),'REQUIRED_MISSING','task_context.'+name+' or '+alias)
        references[name]={'value':chosen,'source':name if explicit is not None else 'legacy:'+alias}
    return {'normalization_version':_PROJECTION_VERSION,'projection':projection,'interpretation_profile_sha256':interpretation_sha,'content_fingerprint':fingerprint,'rendered_values_sha256':digest(values),'core_content_fingerprint':digest(core),'effective_prompt_content_sha256':fingerprint,'template_static_sha256':digest(statics),'normalized_content':vector,'normalized_core_content':core,'plan_references':references,'actual_compiled_prompt_sha256':out['compiled_prompt_sha256'],'comparison_scope':'SINGLE_IMAGE_ONLY_BATCH_NOT_CHECKED','scope':'Structural rendered-content comparison only; no semantic service or approval'}
def _trace(inputs):
    refs=[];hashes={}
    if not isinstance(inputs,dict):return refs,hashes
    for sid,item in inputs.items():
        if not isinstance(item,dict):continue
        exchange=item.get('exchange',item)
        supplied=item.get('source_refs',exchange.get('source_refs',[]) if isinstance(exchange,dict) else [])
        refs.append({'slot_id':sid,'source_refs':copy.deepcopy(supplied),'input_version':item.get('input_version',item.get('slot_version')),'input_sha256':item.get('input_sha256')})
        if isinstance(item.get('source_sha256'),dict):hashes[sid]=copy.deepcopy(item['source_sha256'])
    return refs,hashes
class Compiler:
    def __init__(self,input_port=None):self.input_port=input_port;self._errors=deque(maxlen=64)
    def get_internal_errors(self):return copy.deepcopy(list(self._errors))
    def compile_prompt(self,task_context,slot_inputs,prompt_profile):
        ctx=task_context if isinstance(task_context,dict) else {};profile=prompt_profile if isinstance(prompt_profile,dict) else {};refs,hashes=_trace(slot_inputs)
        out={k:ctx.get(k) for k in ('task_id','product_id','sku_id','production_line','image_slot_id','module_id','screen_id')}
        out.update(prompt_id=None,prompt_version=profile.get('template_version'),template_id=profile.get('template_id'),template_version=profile.get('template_version'),template_sha256=profile.get('template_sha256'),slot_inputs=copy.deepcopy(slot_inputs),compiled_prompt='',missing_slots=[],warnings=[],validation_errors=[],source_refs=refs,source_sha256=hashes,compiled_prompt_sha256=hashlib.sha256(b'').hexdigest(),compile_status='BLOCKED',input_sha256=None,slot_reports=[],variable_bindings=[],registry_status='SPECIFIED_NOT_ACTIVE',checks={'upstream_approval':'DELEGATED_NOT_RUN','semantic_compliance':'DELEGATED_NOT_RUN','generation_QA_delivery':'NOT_RUN'})
        try:
            try:out['input_sha256']=digest({'task_context':task_context,'slot_inputs':slot_inputs,'prompt_profile':prompt_profile})
            except (TypeError,ValueError):raise InputError('TYPE_MISMATCH','request must contain finite JSON data')
            require(all(isinstance(x,dict) for x in (task_context,slot_inputs)),'TYPE_MISMATCH','request')
            self._compile(copy.deepcopy(task_context),copy.deepcopy(slot_inputs),copy.deepcopy(prompt_profile),out)
        except InputError as exc:
            out['compile_status']=exc.status;out['validation_errors'].append({'code':exc.code,'path':exc.path})
            out['validation_errors'] += [{'code':alias,'path':exc.path,'compatibility_alias':True} for alias in exc.aliases]
        except OSError as exc:
            out['compile_status']='BLOCKED';out['validation_errors'] += [{'code':'TEMPLATE_DEPENDENCY_UNAVAILABLE','path':str(exc)},{'code':'DEPENDENCY_UNAVAILABLE','path':str(exc),'compatibility_alias':True}];out['error_class']='DEPENDENCY';out['retry_class']='TRANSIENT' if isinstance(exc,TimeoutError) else 'PERMANENT'
        except Exception as exc:
            text=traceback.format_exc();ref='ERROR-'+hashlib.sha256(text.encode()).hexdigest();self._errors.append({'error_ref':ref,'traceback':text,'exception_type':type(exc).__name__})
            out['compile_status']='BLOCKED';out['error_class']='SYSTEM_ERROR';out['retry_class']='MANUAL_REVIEW';out['error_ref']=ref;out['validation_errors'] += [{'code':'INTERNAL_SYSTEM_ERROR','path':type(exc).__name__},{'code':'INTERNAL_ERROR','path':type(exc).__name__,'compatibility_alias':True}]
        if out['validation_errors']:out['compiled_prompt']=''
        out['compiled_prompt_sha256']=hashlib.sha256(out['compiled_prompt'].encode('utf-8')).hexdigest()
        if out['input_sha256']:out['prompt_id']='PROMPT-'+out['input_sha256'][:24]
        return out
    def _compile(self,ctx,inputs,p,out):
        schema,registry,refs=load_contracts();slots=sorted(registry['slots'],key=lambda s:s['slot_order']);byid={s['slot_id']:s for s in slots};ids=set(byid)
        validate_profile(p,slots)
        out['native_sha256']={k:v['sha256'] for k,v in refs.items()}
        for field in ('task_id','product_id','production_line','image_slot_id','task_type','language','image_ratio'):require(isinstance(ctx.get(field),str) and bool(ctx[field]),'REQUIRED_MISSING','task_context.'+field)
        require(ctx['production_line'] in ('MAIN','CAROUSEL','SKU','DETAIL'),'MAPPING_CONFLICT','production_line')
        for field in ('audience','scene','style_id','style_version'):
            if field in ctx:require(isinstance(ctx[field],str),'TYPE_MISMATCH','task_context.'+field)
        require(isinstance(p.get('identity_fields',[]),list) and all(isinstance(x,str) for x in p.get('identity_fields',[])),'TYPE_MISMATCH','identity_fields')
        for field in p.get('identity_fields',[]):require(isinstance(ctx.get(field),str) and bool(ctx[field]),'REQUIRED_MISSING','task_context.'+field)
        template_check(p.get('production_line')==ctx['production_line'],'TEMPLATE_PROFILE_MISMATCH','production_line','IDENTITY_CONFLICT')
        template_check(p.get('language')==ctx['language'],'TEMPLATE_PROFILE_MISMATCH','language','MAPPING_CONFLICT')
        if 'expected_template_version' in ctx:template_check(ctx['expected_template_version']==p.get('template_version'),'TEMPLATE_PROFILE_MISMATCH','task_context.expected_template_version','TEMPLATE_VERSION_MISMATCH')
        for field in ('template_id','template_version','slot_mapping','variables','required_variables','optional_variables','default_values','source_refs','template_sha256','field_types'):require(field in p,'REQUIRED_MISSING','prompt_profile.'+field)
        require(isinstance(p['template_id'],str) and bool(p['template_id']) and isinstance(p['template_version'],str) and bool(p['template_version']),'TYPE_MISMATCH','template_identity')
        require(p['template_sha256']==template_digest(p),'TEMPLATE_SHA_MISMATCH','prompt_profile','BLOCKED');require(isinstance(p['source_refs'],list) and bool(p['source_refs']),'REQUIRED_MISSING','template.source_refs')
        out['template_source_refs']=copy.deepcopy(p['source_refs'])
        require(p['default_values']=={},'UNAUTHORIZED_DEFAULT','default_values')
        template_check(isinstance(p['slot_mapping'],dict) and set(p['slot_mapping'])==ids,'TEMPLATE_MAPPING_INVALID','slot_mapping','MAPPING_CONFLICT')
        selected_order,required_slots,order_trace=_compilation_order(ctx,p,[s['slot_id'] for s in slots]);out['order_trace']=order_trace
        require(isinstance(p['field_types'],dict),'TYPE_MISMATCH','field_types')
        require(isinstance(p.get('context_bindings',{}),dict) and isinstance(p.get('identity_bindings',[]),list),'TYPE_MISMATCH','bindings')
        for binding in list(p.get('context_bindings',{}).values())+p.get('identity_bindings',[]):
            require(isinstance(binding,dict) and isinstance(binding.get('slot_id'),str) and isinstance(binding.get('field'),str),'MAPPING_CONFLICT','binding shape');sid=binding['slot_id'];require(sid in ids and binding['field'] in byid[sid]['required_fields']+byid[sid]['optional_fields'],'MAPPING_CONFLICT','binding target')
        for binding in p.get('identity_bindings',[]):require(isinstance(binding.get('path',[]),list) and all(isinstance(x,str) for x in binding.get('path',[])) and isinstance(binding.get('context_field'),str),'MAPPING_CONFLICT','identity binding')
        for sid,rules in p['field_types'].items():require(sid in ids and isinstance(rules,dict),'TYPE_MISMATCH','field_types.'+sid)
        require(not set(inputs)-ids,'UNKNOWN_FIELD','slot_inputs')
        for sid in ids-set(inputs):out['missing_slots'].append(sid)
        require(not ids-set(inputs),'REQUIRED_MISSING','slot identities')
        unavailable=[sid for sid in selected_order if isinstance(inputs[sid],dict) and 'exchange' in inputs[sid] and inputs[sid]['exchange'] is None and sid not in required_slots]
        active_order=[sid for sid in selected_order if sid not in unavailable];out['effective_compile_slots']=active_order;order_trace['effective_order']=list(active_order);order_trace['unprovided_optional_slots']=unavailable
        out['warnings'] += [{'code':'OPTIONAL_MISSING','path':sid,'reason':'slot not provided'} for sid in unavailable]
        out['warnings'] += [{'code':'OPTIONAL_MISSING','path':sid,'reason':'optional slot not selected'} for sid in order_trace['omitted_optional_slots']]
        for field in ('required_variables','optional_variables'):
            require(isinstance(p[field],list) and all(isinstance(v,str) for v in p[field]) and len(p[field])==len(set(p[field])),'MAPPING_CONFLICT',field)
        required=set(p['required_variables']);optional=set(p['optional_variables']);declared=required|optional
        require(not required&optional and isinstance(p['variables'],dict) and set(p['variables'])==declared,'MAPPING_CONFLICT','variable declarations')
        endpoints=[];rendered_tokens=set();token_slots={}
        for sid,text in p['slot_mapping'].items():
            require(isinstance(text,str),'TYPE_MISMATCH','slot_mapping.'+sid);tokens=re.findall(r'\{\{([^{}]+)\}\}',text)
            for v in tokens:require(v in declared,'UNKNOWN_VARIABLE',v)
            if sid in active_order:
                rendered_tokens.update(tokens)
                for v in tokens:token_slots.setdefault(v,set()).add(sid)
        for v in required:template_check(v in rendered_tokens,'TEMPLATE_VARIABLE_INVALID','unconsumed required variable:'+v,'MAPPING_CONFLICT')
        normalized={};upstream_values={}
        for spec in slots:
            sid=spec['slot_id'];item=inputs[sid];require(isinstance(item,dict),'TYPE_MISMATCH',sid)
            wrapped='exchange' in item
            if wrapped:
                require(not set(item)-{'exchange','input_version','input_sha256','source_refs','source_sha256','variables'},'UNKNOWN_FIELD',sid)
                for field in ('exchange','input_version','input_sha256','source_refs','variables'):require(field in item,'REQUIRED_MISSING',sid+'.'+field)
                require(isinstance(item['input_version'],str) and bool(item['input_version']),'TYPE_MISMATCH',sid+'.input_version')
                exchange=item['exchange']
            else:exchange=item
            report={'slot_id':sid,'slot_name':spec['slot_name'],'slot_version':spec['version'],'input_version':item.get('input_version',spec['version']),'availability':'NOT_PROVIDED','compiled_text':'','input_sha256':None,'source_refs':copy.deepcopy(item.get('source_refs',[])),'unrendered_fields':[]};out['slot_reports'].append(report)
            if exchange is None:
                require(wrapped and item['input_sha256'] is None and item['source_refs']==[] and item['variables']=={},'MAPPING_CONFLICT',sid+':absent data')
                if sid in required_slots:out['missing_slots'].append(sid);raise InputError('REQUIRED_MISSING',sid)
                normalized[sid]=None;continue
            errors=schema_errors(exchange,schema['$defs']['exchange'],schema['$defs'],sid)
            if errors:out['validation_errors'].extend(errors);raise InputError('INPUT_STRUCTURE',sid)
            for field,value in (('slot_id',sid),('slot_version',spec['version']),('contract_version',registry['slot_interface_version']),('prompt_profile_ref',p['template_id'])):require(exchange.get(field)==value,'MAPPING_CONFLICT',sid+'.'+field)
            for field in ('task_id','product_id','image_slot_id'):require(exchange.get(field)==ctx[field],'IDENTITY_CONFLICT',sid+'.'+field,'BLOCKED')
            require(exchange.get('sku_ids')==([ctx['sku_id']] if ctx.get('sku_id') else []),'IDENTITY_CONFLICT',sid+'.sku_ids','BLOCKED')
            payload=exchange['slot_payload'];require(isinstance(payload,dict),'TYPE_MISMATCH',sid+'.slot_payload');allowed=set(spec['required_fields']+spec['optional_fields']);require(not set(payload)-allowed,'UNKNOWN_FIELD',sid+'.slot_payload')
            for field in spec['required_fields']:
                if field not in payload or _empty(payload[field]):out['missing_slots'].append(sid);raise InputError('REQUIRED_MISSING',sid+'.'+field)
            for field,value in payload.items():
                rule=p['field_types'].get(sid,{}).get(field);require(isinstance(rule,dict),'TYPE_MISMATCH',sid+'.'+field+':untyped field');errors=schema_errors(value,rule,{},sid+'.'+field)
                if errors:out['validation_errors'].extend(errors);raise InputError('TYPE_MISMATCH',sid+'.'+field)
                if field in ('task_id','product_id','image_slot_id'):require(value==ctx[field],'IDENTITY_CONFLICT',sid+'.'+field,'BLOCKED')
                if field=='prompt_profile_id':require(value==p['template_id'],'MAPPING_CONFLICT',sid+'.'+field)
                if field=='prompt_version':require(value==p['template_version'],'TEMPLATE_VERSION_MISMATCH',sid+'.'+field)
                if field=='sku_ids':require(value==([ctx['sku_id']] if ctx.get('sku_id') else []),'IDENTITY_CONFLICT',sid+'.'+field,'BLOCKED')
            # The original finalOutput shape is found from the Registry output ref,
            # rather than a Python slot-name table.
            if set(schema['$defs']['finalOutput']['required'])<=set(spec['required_fields']):
                errors=schema_errors(payload,schema['$defs']['finalOutput'],schema['$defs'],sid)
                if errors:out['validation_errors'].extend(errors);raise InputError('INPUT_STRUCTURE',sid)
            actual=digest(exchange);report.update(input_sha256=actual,availability='PROVIDED');normalized[sid]=exchange
            if wrapped:
                require(item['input_sha256']==actual,'INPUT_SHA_MISMATCH',sid,'BLOCKED');require(item['source_refs']==exchange['source_refs'],'MAPPING_CONFLICT',sid+'.source_refs');require(isinstance(item['variables'],dict),'TYPE_MISMATCH',sid+'.variables')
                if 'source_sha256' in item:require(isinstance(item['source_sha256'],dict) and all(isinstance(x,str) and re.fullmatch('[0-9a-f]{64}',x) for x in item['source_sha256'].values()),'TYPE_MISMATCH',sid+'.source_sha256')
                for name,value in item['variables'].items():
                    require(name in declared,'UNKNOWN_VARIABLE',name);require(name not in upstream_values,'MAPPING_CONFLICT','duplicate upstream variable:'+name);upstream_values[name]=(sid,value)
        values={};missing_optional=set();used_fields={sid:set() for sid in ids}
        for name,binding in p['variables'].items():
            if isinstance(binding,dict) and binding.get('source')=='task_context':
                require(set(binding)=={'source','slot_id','field'} and all(isinstance(v,str) for v in binding.values()) and binding['slot_id'] in ids,'MAPPING_CONFLICT',name);field=binding['field'];sid=binding['slot_id'];endpoint=('@context',field);require(endpoint not in endpoints,'MAPPING_CONFLICT',name);endpoints.append(endpoint)
                require(all(target==sid for target in token_slots.get(name,set())),'MAPPING_CONFLICT','context variable target:'+name);require(name not in upstream_values,'MAPPING_CONFLICT','context variable overwritten:'+name)
                if field not in ctx:
                    if name in required:raise InputError('REQUIRED_MISSING','task_context.'+field)
                    if name in rendered_tokens:missing_optional.add(name)
                    continue
                rule=p.get('context_types',{}).get(field);require(isinstance(rule,dict),'TYPE_MISMATCH','task_context.'+field+':untyped');errors=schema_errors(ctx[field],rule,{},'task_context.'+field)
                if errors:out['validation_errors'].extend(errors);raise InputError('TYPE_MISMATCH',field)
                values[name]=ctx[field];out['variable_bindings'].append({'variable':name,'source':'task_context','slot_id':sid,'field':field,'value_sha256':digest(ctx[field]),'input_sha256':digest(ctx),'used_in_prompt':name in rendered_tokens});continue
            require(isinstance(binding,dict) and set(binding)=={'slot_id','field'} and all(isinstance(x,str) for x in binding.values()),'MAPPING_CONFLICT',name);sid=binding['slot_id'];field=binding['field'];require(sid in ids and field in byid[sid]['required_fields']+byid[sid]['optional_fields'],'MAPPING_CONFLICT',name)
            endpoint=(sid,field);require(endpoint not in endpoints,'MAPPING_CONFLICT','duplicate variable endpoint:'+name);endpoints.append(endpoint)
            for target in token_slots.get(name,set()):
                if target!=sid:require({'variable':name,'from_slot':sid,'to_slot':target} in p.get('slot_transfers',[]),'MAPPING_CONFLICT','undeclared slot transfer:'+name)
            exchange=normalized[sid];payload=exchange['slot_payload'] if exchange is not None else {}
            if field not in payload:
                if name in required:raise InputError('REQUIRED_MISSING',name)
                if name in rendered_tokens:missing_optional.add(name)
                continue
            values[name]=payload[field]
            if name in upstream_values:require(upstream_values[name][0]==sid and digest(upstream_values[name][1])==digest(payload[field]),'MAPPING_CONFLICT','upstream variable:'+name)
            if name in rendered_tokens:used_fields[sid].add(field)
            out['variable_bindings'].append({'variable':name,'slot_id':sid,'field':field,'value_sha256':digest(payload[field]),'input_sha256':digest(exchange),'used_in_prompt':name in rendered_tokens})
        require(not set(upstream_values)-set(values),'MAPPING_CONFLICT','unbound upstream variables')
        for param,binding in p.get('context_bindings',{}).items():
            if param in ctx:
                sid=binding['slot_id'];ex=normalized.get(sid);require(ex is not None and ex['slot_payload'].get(binding['field'])==ctx[param],'MAPPING_CONFLICT','context.'+param)
        for binding in p.get('identity_bindings',[]):
            ex=normalized.get(binding['slot_id']);require(ex is not None,'REQUIRED_MISSING','identity binding');value=ex['slot_payload'].get(binding['field'])
            for key in binding.get('path',[]):value=value.get(key) if isinstance(value,dict) else None
            require(value==ctx.get(binding['context_field']),'IDENTITY_CONFLICT',binding['context_field'],'BLOCKED')
        segments=[];selected=[]
        for report in out['slot_reports']:
            sid=report['slot_id'];exchange=normalized[sid]
            if exchange is not None:
                report['unrendered_fields']=sorted(set(exchange['slot_payload'])-used_fields[sid])
                if sid in active_order:require(not set(byid[sid]['required_fields'])-used_fields[sid],'MAPPING_CONFLICT',sid+':required fields not rendered')
        by_report={r['slot_id']:r for r in out['slot_reports']};occurrences=[]
        for sid in active_order:
            report=by_report[sid];report['compile_position']=len(selected);selected.append(report);segments.append(p['slot_mapping'][sid]);occurrences.extend(re.findall(r'\{\{([^{}]+)\}\}',p['slot_mapping'][sid]))
        rank={name:occurrences.index(name) for name in set(occurrences)}
        out['variable_bindings'].sort(key=lambda b:rank.get(b['variable'],len(occurrences)))
        order_trace.update(slot_mapping_order=list(active_order),variable_occurrence_order=occurrences,variable_binding_order=[b['variable'] for b in out['variable_bindings'] if b['used_in_prompt']],template_compile_order=list(active_order),final_prompt_slot_order=list(active_order))
        for name in missing_optional:values[name]=''
        plan=_plan(segments,values,declared)
        texts=_render_verified(plan)
        for report,text in zip(selected,texts):report['compiled_text']=text
        result='\n\n'.join(r['slot_name']+'\n'+r['compiled_text'] for r in selected)
        require(bool(result.strip()),'REQUIRED_MISSING','compiled_prompt');require(len(result.encode('utf-16-le'))//2<=32000,'PROMPT_HARD_LIMIT')
        out['warnings'] += [{'code':'OPTIONAL_MISSING','path':name} for name in sorted(missing_optional)]
        out['checks']['input_structure']='PASS';out['checks']['mapping_and_substitution']='PASS';out['compile_status']='WARNING' if out['warnings'] else 'PASS';out['compiled_prompt']=result
        out['compiled_prompt_sha256']=hashlib.sha256(result.encode('utf-8')).hexdigest()
        if ctx['production_line']=='CAROUSEL':out['carousel_content']=_carousel_content(ctx,p,out,slots,plan)
    def compile_from_upstream(self,task_id,prompt_profile):
        request=None
        try:
            require(self.input_port is not None,'UPSTREAM_UNAVAILABLE',task_id,'BLOCKED');request=self.input_port.get_task_inputs(task_id)
            require(isinstance(request,dict) and set(request)=={'task_context','slot_inputs'},'TYPE_MISMATCH','upstream response')
            require(isinstance(request['task_context'],dict) and request['task_context'].get('task_id')==task_id,'IDENTITY_CONFLICT','upstream task_id','BLOCKED');return self.compile_prompt(prompt_profile=prompt_profile,**request)
        except Exception as exc:
            result=self.compile_prompt({}, {}, prompt_profile);result['compile_status']='BLOCKED';result['validation_errors']=[{'code':exc.code if isinstance(exc,InputError) else 'UPSTREAM_UNAVAILABLE','path':str(exc)}]
            result.update(task_id=task_id,dependency_name='PreconstraintInputPort.get_task_inputs',failure_stage='UPSTREAM_READ')
            result['input_sha256']=digest({'requested_task_id':task_id,'prompt_profile':prompt_profile})
            if isinstance(request,dict):
                ctx=request.get('task_context',{});inputs=request.get('slot_inputs',{});result['slot_inputs']=copy.deepcopy(inputs);result['source_refs'],result['source_sha256']=_trace(inputs)
                if isinstance(ctx,dict):result.update({k:ctx.get(k) for k in ('task_id','product_id','sku_id','production_line','image_slot_id','module_id','screen_id')})
                try:result['input_sha256']=digest({'upstream_task_id':task_id,'request':request,'prompt_profile':prompt_profile})
                except (TypeError,ValueError):result['input_sha256']=None
            if not isinstance(exc,(InputError,OSError)):
                text=traceback.format_exc();ref='ERROR-'+hashlib.sha256(text.encode()).hexdigest();self._errors.append({'error_ref':ref,'traceback':text,'exception_type':type(exc).__name__});result.update(error_class='SYSTEM_ERROR',retry_class='MANUAL_REVIEW',error_ref=ref)
                result['validation_errors']=[{'code':'UPSTREAM_INTERNAL_ERROR','path':type(exc).__name__}]
            elif isinstance(exc,OSError):result.update(error_class='DEPENDENCY',retry_class='TRANSIENT' if isinstance(exc,TimeoutError) else 'PERMANENT')
            return result
_DEFAULT=Compiler()
def compile_prompt(task_context,slot_inputs,prompt_profile):return _DEFAULT.compile_prompt(task_context,slot_inputs,prompt_profile)
def compile_carousel(tasks,slot_inputs=None,prompt_profile=None):
    if slot_inputs is not None:
        require(isinstance(tasks,list) and len(tasks)==len(slot_inputs),'MAPPING_CONFLICT','batch lengths');requests=[{'task_context':t,'slot_inputs':s,'prompt_profile':prompt_profile} for t,s in zip(tasks,slot_inputs)]
    else:requests=tasks
    require(isinstance(requests,list) and bool(requests),'REQUIRED_MISSING','batch');results=[];seen_tasks=set();seen_slots=set();accepted=[];plan_values={'composition_id':{},'selling_point_id':{}}
    for req in requests:
        if not isinstance(req,dict):results.append(compile_prompt(None,None,None));continue
        raw_ctx=req.get('task_context',{});out=compile_prompt(raw_ctx,req.get('slot_inputs'),req.get('prompt_profile'));ctx=raw_ctx if isinstance(raw_ctx,dict) else {};tid=ctx.get('task_id');iid=ctx.get('image_slot_id')
        if out['validation_errors'] or not out['compiled_prompt']:results.append(out);continue
        valid_ids=isinstance(tid,str) and isinstance(iid,str);failure=None;review=False;matches=[];content=out.get('carousel_content')
        if not valid_ids or ctx.get('production_line')!='CAROUSEL' or tid in seen_tasks or iid in seen_slots:failure='identity'
        if content is None:failure='missing content fingerprint'
        if content is not None:
            for key,alias in (('composition_id','composition'),('selling_point_id','selling_point')):
                ref=content['plan_references'][key];normalized=content['normalized_core_content'].get('mapped.'+alias,content['normalized_core_content'].get('context.'+alias))
                if ref['source']==key and ref['value'] in plan_values[key] and plan_values[key][ref['value']]!=normalized:failure='plan reference conflict:'+key
            for prior in accepted:
                if (content['actual_compiled_prompt_sha256']==prior['actual_compiled_prompt_sha256']
                        or content['content_fingerprint']==prior['content_fingerprint']):
                    failure='duplicate rendered content'
                elif content['rendered_values_sha256']==prior['rendered_values_sha256']:
                    review=True;matches.append({'reason':'template-only difference','content_fingerprint':prior['content_fingerprint']})
                elif content['core_content_fingerprint']==prior['core_content_fingerprint']:
                    ratio=SequenceMatcher(None,canonical(content['normalized_content']).decode('utf-8'),canonical(prior['normalized_content']).decode('utf-8'),autojunk=False).ratio()
                    if ratio>=0.90:review=True;matches.append({'reason':'near content with same core focus','similarity':ratio,'content_fingerprint':prior['content_fingerprint']})
        if failure:
            out['validation_errors'].append({'code':'MAPPING_CONFLICT','path':'CAROUSEL independence:'+failure});out.update(compile_status='FAIL',compiled_prompt='',compiled_prompt_sha256=hashlib.sha256(b'').hexdigest(),content_independence_status='FAIL')
        else:
            seen_tasks.add(tid);seen_slots.add(iid);accepted.append(content)
            for key,alias in (('composition_id','composition'),('selling_point_id','selling_point')):
                ref=content['plan_references'][key]
                if ref['source']==key:plan_values[key][ref['value']]=content['normalized_core_content'].get('mapped.'+alias,content['normalized_core_content'].get('context.'+alias))
            out['content_independence_status']='NEEDS_REVISION' if review else 'PASS'
            if review:out['warnings'].append({'code':'CAROUSEL_INDEPENDENCE_REVIEW_REQUIRED','path':'batch','matches':matches});out['compile_status']='WARNING'
        results.append(out)
    return results
def compile_detail(task_context,slot_inputs,prompt_profile):
    result=compile_prompt(task_context,slot_inputs,prompt_profile)
    ctx=task_context if isinstance(task_context,dict) else {}
    if ctx.get('production_line')!='DETAIL' or not ctx.get('module_id') or not ctx.get('screen_id'):
        result['validation_errors'].append({'code':'REQUIRED_MISSING','path':'DETAIL module_id/screen_id'});result.update(compile_status='FAIL',compiled_prompt='',compiled_prompt_sha256=hashlib.sha256(b'').hexdigest())
    return result
def adapt_r01_request(task_context,slot_inputs,prompt_profile,language='zh',screen_id=None):
    """Shape-only adapter; legacy approvals/compliance deliberately stay upstream."""
    ctx=copy.deepcopy(task_context);profile=copy.deepcopy(prompt_profile)
    require(profile.get('template_sha256')==template_digest(profile),'TEMPLATE_SHA_MISMATCH','R01 profile','BLOCKED')
    origin=profile['template_sha256'];ctx.update(task_type='FULL_SLOT_RECORD',language=language,image_ratio=ctx.get('aspect_ratio'),sku_id=next(iter(ctx.get('sku_ids',[])),None))
    if ctx.get('production_line')=='DETAIL':
        if screen_id is not None:ctx['screen_id']=screen_id
        require(bool(ctx.get('screen_id')),'REQUIRED_MISSING','DETAIL screen_id')
    _,registry,_=load_contracts();all_ids=[s['slot_id'] for s in sorted(registry['slots'],key=lambda s:s['slot_order'])]
    profile.update(language=language,output_format='structured_prompt',compile_slots=all_ids,required_slots=all_ids,origin_template_sha256=origin)
    profile['identity_fields']=load_profile(ctx['production_line'],language).get('identity_fields',[]);profile['identity_bindings']=load_profile(ctx['production_line'],language).get('identity_bindings',[])
    profile['template_sha256']=template_digest(profile)
    wrapped={sid:{'exchange':copy.deepcopy(ex),'input_version':ex.get('slot_version'),'input_sha256':digest(ex),'source_refs':copy.deepcopy(ex.get('source_refs',[])),'source_sha256':{r['source_object_id']:ctx.get('sources',{}).get(r['source_object_id'],{}).get('sha256') for r in ex.get('source_refs',[])},'variables':{}} for sid,ex in slot_inputs.items()}
    return {'task_context':ctx,'slot_inputs':wrapped,'prompt_profile':profile}
