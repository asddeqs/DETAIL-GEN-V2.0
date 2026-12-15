"""Lightweight eight-slot compiler: upstream data -> mappings -> one renderer.

Approval, material truth, asset permissions, compliance, lifecycle, QA and
delivery are upstream responsibilities. PASS describes compilation only.
"""
import copy,hashlib,json,re,traceback
from difflib import SequenceMatcher
from collections import deque
from contracts import BASE,InputError,canonical,digest,load_json,load_contracts,load_profile,read_slots,require,schema_errors,validate_profile,template_check
from contracts import (PROJECTION_VERSION, CANONICALIZATION_VERSION, EffectiveVisualContentV3,
                       compare_projections, verify_projection, resolve_visual_options)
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
_TRACE = frozenset({
    'task_id', 'record_id', 'image_slot_id', 'template_id', 'template_version',
    'source_refs', 'binding_metadata', 'created_at', 'timestamp', 'source_sha256',
    'serial', 'random_serial', '任务编号', '日期', '数量', 'date', 'count',
})
_NOTES = frozenset({'task_notes','task_note','management','audit','audit_note',
    'audit_notes','review','review_note','review_notes','审核说明','任务管理','追溯信息'})
_REVIEW = re.compile(r'已(?:核对|确认|登记|排期|复核|审核|检查|通过)')
_ADMIN = re.compile(r'(?:未排期|[甲乙丙丁aAbB]|one|two|checked|pass|approved|ok|reviewed|'
                    r'\d{4}-\d\d-\d\d\s*已登记\s*\d+\s*件)', re.I)
_CONTEXT = {'audience','composition','visual_focus','selling_point','scene','action',
            'lighting','color_system','model_reference','action_reference','image_ratio'}
_HEADINGS = set("""
    iso exposure shutter aperture lens distance angle camera lighting light shot
    photography contrast shadow position perspective subject person people movement
    focus zoom scene action model color colour style framing mood effect pose background
    focal_length light_direction shutter_speed camera_distance shooting_distance
    subject_position camera_angle depth_of_field task_image_ratio color_temperature
    镜头 焦段 焦距 感光度 曝光 曝光补偿 快门 快门速度 光圈 景深 拍摄角度 角度 机位
    拍摄距离 光线方向 光照 光源 光影 灯光 对比光 色温 人物 模特 受众 人群 动作 场景 构图
    主体位置 主体 光线 色彩 颜色 风格 摄影 镜头语言 背景 明暗
""".split()) | _CONTEXT
_HEADING = re.compile(r'^\s*([^\W\d][\w \t-]*?)\s*[:=：]\s*')
_BARE = re.compile(
    r'(?:主体|人物|模特|镜头|拍摄|光影|光线|构图|风格|场景|曝光|焦段|焦距|快门|光圈|'
    r'景深|距离|色彩|动作|受众|人群|角度|背景|正面|侧面|仰拍|俯拍|禁止|保持|不得|'
    r'展示用途|合成展示用途|摄影|灯光|光源|光照|阴影|画面|特写|浅景深|深景深|感光度|'
    r'(?:lens|subject|light|lighting|exposure|angle|scene|composition|person|model|'
    r'style|action|camera|shutter|aperture|focus|contrast|shadow|pose|photography|'
    r'color|colour|ratio|synthetic display use|focal length|distance|preserve|no|keep|avoid)\b|'
    r'f/\d|\d+(?:\.\d+)?\s*(?:mm|cm|m|s)\b|1/\d+\s*s\b)', re.I)
_ERR = 'CONTENT_PROJECTION_INCOMPLETE'


def _content_value(text):
    # Lexical normalization only. Quotes and structured values keep literal
    # punctuation, precision and whitespace inside the value.
    text = text.strip()
    if any(c in text for c in '"“”[]{}'):
        return text
    text = re.sub(r'[ \t\u3000]+', ' ', text)
    text = re.sub(r'(?<!\w)([+\-−±]) +(?=\d)', r'\1', text)
    return re.sub(r'(?<=\d) +(?=(?:EV|mW|MW|W|mm|cm|ms|m|s|[%°])(?:\b|$))', '', text)


def _clauses(text, where):
    """Partition a rendered segment, never a list of template tokens."""
    stack, quote, escaped, start = [], None, False, 0
    closers = {'[':']', '{':'}', '(':')', '（':'）'}
    for pos, c in enumerate(text):
        if quote:
            if escaped:
                escaped = False
            elif c == '\\':
                escaped = True
            elif c == quote:
                quote = None
        elif c in '"“':
            quote = '”' if c == '“' else c
        elif c in closers:
            stack.append(closers[c])
        elif c in ']}）)':
            require(stack and stack.pop() == c, _ERR, where+':mismatched bracket', 'BLOCKED')
        elif not stack and (c in '\r\n;；|。！？!?，,、' or
                            c == '.' and not text[pos+1:pos+2].isdigit()
                            and (pos+1 == len(text) or text[pos+1].isspace())):
            if pos > start:
                yield start, pos, False
            yield pos, pos+1, True
            start = pos+1
    require(not stack and not quote, _ERR, where+':unterminated literal', 'BLOCKED')
    if start < len(text):
        yield start, len(text), False


def _classify(raw, names, metadata, visual, trace, path):
    """No open-ended rule may discard a tail as administrative text."""
    text = raw.strip()
    if not text:
        return None, 'spacing'
    heading = _HEADING.match(text)
    if re.fullmatch(r'ratio\s+\d+:\d+', text, re.I):
        heading = None
    label = re.sub(r'[\s-]+', '_', heading[1].strip()).lower() if heading else ''
    body = text[heading.end():].strip() if heading else text
    if label in trace or label in _NOTES:
        require(not (names - metadata), _ERR, path+':data cannot declare metadata', 'BLOCKED')
        if label in _NOTES:
            # Only consume the proven management prefix. Anything remaining
            # must be independently classified, even without punctuation.
            require(_REVIEW.fullmatch(body) or _ADMIN.fullmatch(body) or
                    re.fullmatch(r'(?:日期|date)\s*[:：=]\s*\d{4}-\d{2}-\d{2}',body),
                    _ERR, path+':unclassified note', 'BLOCKED')
        elif label == 'style_source' and names:
            require(re.fullmatch(r'[\w./-]+(?: [\w./-]+)*', body)
                    and not re.search(r'(?i)\b(?:ISO|lens|angle|exposure)\b|靠左|靠右|曝光|角度',body),
                    _ERR, path+':ambiguous source id', 'BLOCKED')
        elif label in ('source_refs','binding_metadata','source_asset_ids','source_hashes',
                       'sku_ids','product_evidence_asset_ids') and body.startswith(('[','{')):
            try:
                json.loads(body)
            except ValueError:
                raise InputError(_ERR, path+':invalid trace collection', 'BLOCKED')
        else:
            require(re.fullmatch(r'[\w./:+@#\\-]+',body) and not re.search(
                r'(?:主体靠|曝光[+\-]|拍摄角度|光线方向|(?:^|-)ISO\d+)', body, re.I),
                _ERR, path+':ambiguous trace', 'BLOCKED')
        return None, 'metadata'
    if not label and _REVIEW.fullmatch(text) and not names:
        return None, 'management'
    require(not names.intersection(metadata), _ERR, path+':trace in visual expression','BLOCKED')
    if not heading:
        iso = re.fullmatch(r'ISO\s*(\d+)', text, re.I)
        if iso:
            label, body = 'iso', iso[1]
        else:
            require(_BARE.match(text), _ERR, path+':unclassified instruction', 'BLOCKED')
            label = 'instruction'
    else:
        require(label in visual, _ERR, path+':unknown target '+label, 'BLOCKED')
    require(body, _ERR, path+':empty visual value', 'BLOCKED')
    if label == 'iso':
        require(re.fullmatch(r'[0-9]+', body), _ERR, path+':ISO value', 'BLOCKED')
    return {'target':label, 'value':_content_value(body)}, 'visual'


def _effective_visual_content_projection(ctx, profile, out, slots, plan):
    # The renderer already produced every byte. Track provenance for safety and
    # coverage only. Never put offsets, placeholders or IDs in the payload.
    trace = set(_TRACE)
    visual = set(_HEADINGS)
    for spec in slots:
        for key in spec['required_fields'] + spec['optional_fields']:
            if spec['slot_category'] in ('PROCESS_INPUT','OUTPUT') or re.search(
                    r'(?:^|_)(ids?|refs?|sha256|hashes|status|source|approval|version)$', key):
                trace.add(key)
            else:
                visual.add(key)
    # The existing plan contract uses this native reference for an actual
    # selling point. Do not erase its rendered value as an administrative ID.
    trace.discard('input_snapshot_ref')
    visual.add('input_snapshot_ref')
    metadata = {n for n,b in profile['variables'].items() if b['field'] in trace | _NOTES}
    reports = {r['slot_id']: r for r in out['slot_reports']}
    ordered = out['effective_compile_slots']
    require(len(plan.expanded) == len(ordered), _ERR, 'render count', 'BLOCKED')
    coverage, rows = [], []
    full = out['compiled_prompt']
    cursor = 0

    def cover(fragment, role, sid):
        nonlocal cursor
        require(full.startswith(fragment, cursor), _ERR, sid+':render mismatch','BLOCKED')
        coverage.append((cursor,cursor+len(fragment),role,sid))
        cursor += len(fragment)

    for i, (sid, parts) in enumerate(zip(ordered, plan.expanded)):
        report = reports[sid]
        cover(('\n\n' if i else '') + report['slot_name']+'\n','structure',sid)
        text = report['compiled_text']
        require(text == ''.join(s for _,s in parts), _ERR, sid+':expansion', 'BLOCKED')
        offsets, pos = [], 0
        for name, part in parts:
            if name and part:
                binding = profile['variables'][name]
                if binding.get('source') == 'task_context':
                    require(binding['field'] in visual | trace | _NOTES, _ERR,
                            sid+':unknown context', 'BLOCKED')
                offsets.append((pos,pos+len(part),name))
            pos += len(part)
        for a,b,separator in _clauses(text,sid):
            names = {n for lo,hi,n in offsets if lo < b and hi > a}
            raw = text[a:b]
            if separator:
                cover(raw, 'separator', sid)
                continue
            # Peel only a proven status phrase. The remaining instruction
            # retains its own coordinates and must pass the ordinary grammar.
            header = _HEADING.match(raw)
            if header and header[1].strip().lower() in _NOTES:
                status = _REVIEW.match(raw, header.end())
                if status and raw[status.end():].strip():
                    require(not names, _ERR, sid+':ambiguous note binding', 'BLOCKED')
                    cover(raw[:status.end()], 'management', sid)
                    raw = raw[status.end():]
            row, role = _classify(raw,names,metadata,visual,trace,f'{sid}[{a}:{b}]')
            if row:
                rows.append(row)
            cover(raw,role,sid)
    require(cursor == len(full) and rows, _ERR, 'coverage/empty', 'BLOCKED')
    out['projection_audit'] = {'intervals': coverage, 'prompt_sha256':out['compiled_prompt_sha256']}
    payload = dict(projection_version=PROJECTION_VERSION,
                   canonicalization_version=CANONICALIZATION_VERSION,
                   effective_visual_content=rows)
    return EffectiveVisualContentV3(**payload, content_sha256=digest(payload),
                                    projection_status='COMPLETE')


def _carousel_content(ctx, profile, out, slots, plan):
    projection = _effective_visual_content_projection(ctx, profile, out, slots, plan)
    return {'projection': projection, 'content_fingerprint':projection['content_sha256'],
            'actual_compiled_prompt_sha256':out['compiled_prompt_sha256']}


def _read_content(out):
    content = out.get('carousel_content') or {}
    require(isinstance(content,dict),_ERR,'carousel_content','BLOCKED')
    p = content.get('projection')
    verify_projection(p)
    require(content.get('content_fingerprint') == p['content_sha256']
            and content.get('actual_compiled_prompt_sha256') == out['compiled_prompt_sha256']
            == hashlib.sha256(out['compiled_prompt'].encode('utf-8')).hexdigest(),
            'EVC_STALE_CONTENT', 'compiled_prompt', 'BLOCKED')
    return p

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
        if out['validation_errors'] and out.get('projection_status')!='BLOCKED':out['compiled_prompt']=''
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
        template_check(isinstance(p['slot_mapping'],dict) and set(p['slot_mapping'])==ids,'TEMPLATE_MAPPING_INVALID','slot_mapping','MAPPING_CONFLICT')
        selected_order,required_slots,order_trace=_compilation_order(ctx,p,[s['slot_id'] for s in slots]);out['order_trace']=order_trace
        require(isinstance(p['field_types'],dict),'TYPE_MISMATCH','field_types')
        require(isinstance(p.get('context_bindings',{}),dict) and isinstance(p.get('identity_bindings',[]),list),'TYPE_MISMATCH','bindings')
        for binding in list(p.get('context_bindings',{}).values())+p.get('identity_bindings',[]):
            require(isinstance(binding,dict) and isinstance(binding.get('slot_id'),str) and isinstance(binding.get('field'),str),'MAPPING_CONFLICT','binding shape');sid=binding['slot_id'];require(sid in ids and binding['field'] in byid[sid]['required_fields']+byid[sid]['optional_fields'],'MAPPING_CONFLICT','binding target')
        for binding in p.get('identity_bindings',[]):require(isinstance(binding.get('path',[]),list) and all(isinstance(x,str) for x in binding.get('path',[])) and isinstance(binding.get('context_field'),str),'MAPPING_CONFLICT','identity binding')
        for sid,rules in p['field_types'].items():require(sid in ids and isinstance(rules,dict),'TYPE_MISMATCH','field_types.'+sid)
        require(not set(inputs)-ids,'UNKNOWN_FIELD','slot_inputs')
        if ctx['production_line']=='CAROUSEL':
            product='SLOT-PRODUCT_CONSTRAINT'
            item=inputs.get(product)
            facts=item.get('exchange',item) if isinstance(item,dict) else None
            if not isinstance(facts,dict) or facts.get('status') != 'CONFIRMED' or not facts.get('slot_payload'):
                out['missing_slots'].append(product)
                raise InputError('PRODUCT_FACTS_UNAVAILABLE',product,'BLOCKED')
        for sid in ids-set(inputs):out['missing_slots'].append(sid)
        require(not ids-set(inputs),'REQUIRED_MISSING','slot identities')
        unavailable=[sid for sid in selected_order if isinstance(inputs[sid],dict) and 'exchange' in inputs[sid] and inputs[sid]['exchange'] is None and sid not in required_slots]
        active_order=[sid for sid in selected_order if sid not in unavailable];out['effective_compile_slots']=active_order;order_trace['effective_order']=list(active_order);order_trace['unprovided_optional_slots']=unavailable
        out['warnings'] += [{'code':'OPTIONAL_MISSING','path':sid,'reason':'slot not provided'} for sid in unavailable]
        out['warnings'] += [{'code':'OPTIONAL_MISSING','path':sid,'reason':'optional slot not selected'} for sid in order_trace['omitted_optional_slots']]
        if ctx['production_line']=='CAROUSEL':
            out['visual_option_trace']=resolve_visual_options(p,ctx,active_order)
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
                if field not in payload or _empty(payload[field]):
                    out['missing_slots'].append(sid)
                    if ctx['production_line']=='CAROUSEL' and sid=='SLOT-PRODUCT_CONSTRAINT':
                        raise InputError('REQUIRED_MISSING',sid+'.'+field,'BLOCKED')
                    raise InputError('REQUIRED_MISSING',sid+'.'+field)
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
        if ctx['production_line']=='CAROUSEL':
            try:
                out['carousel_content'] = _carousel_content(ctx,p,out,slots,plan)
                out['projection_status'] = 'COMPLETE'
            except InputError as exc:
                out['projection_status'] = 'BLOCKED'
                raise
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
def _batch_item(out, ctx, identities, plans, accepted):
    current = _read_content(out)
    require(ctx.get('production_line') == 'CAROUSEL', 'MAPPING_CONFLICT','line')
    ids = (ctx['task_id'],ctx['image_slot_id'])
    require(all(v not in seen for seen,v in zip(identities,ids)), 'MAPPING_CONFLICT','CAROUSEL identity')
    proposed = {}
    for key in plans:
        field = key.removesuffix('_id')
        value = ctx.get(field)
        require(type(value) is str and value.strip(), 'REQUIRED_MISSING',field)
        if key in ctx:
            pid = ctx[key]
            require(type(pid) is str and pid.strip(),'REQUIRED_MISSING',key)
            normalized = _content_value(value)
            require(plans[key].get(pid,normalized) == normalized, 'MAPPING_CONFLICT',
                    'plan reference conflict:'+key)
            proposed[key] = (pid,normalized)

    matches = []
    current_rows = current['effective_visual_content']
    focus = {'composition','input_snapshot_ref','selling_point','scene','pose','limb_action',
             'environment_mood','action','visual_focus'}
    def primary(rows):
        return [r for r in rows if r['target'] in focus]
    # This per-call comparison pool is the only cache. Entries include both
    # versions and must pass the same consumer checks on every read.
    for other in accepted:
        if compare_projections(current, other):
            raise InputError('MAPPING_CONFLICT','CAROUSEL independence:duplicate rendered content')
        previous = other['effective_visual_content']
        if primary(current_rows) == primary(previous):
            ratio = SequenceMatcher(None, [canonical(r) for r in current_rows],
                                    [canonical(r) for r in previous], autojunk=False).ratio()
            if ratio >= 0.90:
                matches.append({'reason':'near content with same focus','similarity':ratio,
                                'content_sha256':other['content_sha256']})
    for seen,v in zip(identities,ids):
        seen.add(v)
    for key,(pid,value) in proposed.items():
        plans[key][pid] = value
    accepted.append(copy.deepcopy(current))
    out['content_independence_status'] = 'NEEDS_REVISION' if matches else 'PASS'
    if matches:
        out['compile_status'] = 'WARNING'
        out['warnings'].append({'code':'CAROUSEL_INDEPENDENCE_REVIEW_REQUIRED','path':'batch','matches':matches})


def compile_carousel(tasks, slot_inputs=None, prompt_profile=None):
    if slot_inputs is not None:
        require(isinstance(tasks,list) and len(tasks)==len(slot_inputs),'MAPPING_CONFLICT','batch lengths')
        tasks = [dict(task_context=t,slot_inputs=s,prompt_profile=prompt_profile)
                 for t,s in zip(tasks,slot_inputs)]
    require(isinstance(tasks,list) and tasks,'REQUIRED_MISSING','batch')
    identities, plans, accepted = (set(),set()), {'composition_id':{},'selling_point_id':{}}, []
    results = []
    for req in tasks:
        req = req if isinstance(req,dict) else {}
        ctx = req.get('task_context')
        out = compile_prompt(ctx, req.get('slot_inputs'), req.get('prompt_profile'))
        results.append(out)
        if out['validation_errors'] or not out['compiled_prompt']:
            out['content_independence_status'] = 'BLOCKED'
            continue
        try:
            _batch_item(out,ctx,identities,plans,accepted)
        except InputError as exc:
            out['validation_errors'].append({'code':exc.code,'path':exc.path})
            out.update(compile_status=exc.status,content_independence_status=exc.status)
            if exc.status == 'BLOCKED':
                out.pop('carousel_content',None)
                out['projection_status'] = 'BLOCKED'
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
