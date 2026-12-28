"""Restricted M02 TEST_ONLY contract draft and real, still-blocked TaskPlan.

No PRE/POST, approval registration, model service or production authorization.
P02 keeps the native exact geometry check; S02 never receives generated PASS.
All originals are read by SHA and copied into NEW ignored run directories only.
"""
import argparse
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

MODULE = 'M02_T01'
OBJECT = 'scene-photo-1'
ORIGIN = 'GENERATED_TEST_ONLY'
PRODUCT = ORIGIN + '_B015_M02_R02'
CHECKS = ('facts', 'reference_roles', 'copy_separation', 'image_geometry')
SLOTS = ('STYLE', 'VISUAL', 'PRODUCT', 'CHARACTER', 'COPY', 'IMAGE', 'TEXT', 'FINAL')
PINS = {
    'compile_task.py': '34da061b281e874e0007818ee108d9fcad880777e7a4f6e0055465ab19ad6897',
    'm02_m04_prepare.py': 'b7c3d3aed62c088c393b985679df6f6027a4c70b8fe69d0e538d4f87d9a24cc0',
    'm01_data_R02.py': '9a8b111ff7f2d45f975e7d376cc15f6e35020849628e927218b2ca49da222296',
    'scene_gate.py': 'd32361051731e052dd29afdd173dfb644c8a655abb3abe726e879415b04842e4',
    'PrdPrefill.Common.ps1': 'e2d9c30c6538bb4f09a58347a9242537d5a90ab5b2029fefbc7b69b613d2ef06',
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf8')


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as stream:
        stream.write(encode(value))


def read(path):
    return json.loads(Path(path).read_text('utf-8-sig'))


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def obj(properties):
    # R02 subset: every declared field required; only explicit nulls accepted.
    return dict(type='object', properties=properties, required=list(properties), additionalProperties=False)


def schema():
    """New TEST_ONLY subset draft, not a claimed historical/full native Schema."""
    string = dict(type='string', minLength=1)
    relative = dict(type='string', pattern=r'^(?![A-Za-z]:|/|\\)(?!.*(?:^|/)\.\.(?:/|$))[^\\:]+$')
    ref = obj(dict(path=relative, sha256=dict(type='string', pattern='^[0-9a-f]{64}$')))
    empty_array = dict(type='array', maxItems=0)
    empty_object = obj({})
    task = obj(dict(group_id=string, task_id=string, run_id=string, product_id=string,
                    sku_id=dict(type='null'), module_id=dict(const=MODULE),
                    photo_object_id=dict(const=OBJECT), is_mock=dict(const=True),
                    depends_on_photo_index=dict(type='null'), actual_references=empty_array,
                    product_visible=dict(const=False)))
    template = obj(dict(path=relative, sha256=ref['properties']['sha256'], version=dict(const='R04')))
    slot = obj({k: string for k in SLOTS})
    request = obj(dict(prompt=string, referenced_image_paths=empty_array))
    bundle = obj({k: ref for k in ('slots', 'projection', 'scene_input', 'scene_snapshot', 'request', 'semantic_review')})
    metadata = obj({k: string for k in ('schema_version', 'registry_id', 'created_at', 'root_relative_path', 'hash_manifest_path')})
    binding = obj(dict(mode=dict(const='MOCK_TEST'), product_id=string, sku_id=dict(type='null'),
        project_root=dict(const='.'), scene_root=dict(const='.'), test_only=dict(const=True),
        product_master=ref, selector=ref, source_refs=dict(type='array', items=ref, minItems=1),
        registry=ref, registry_metadata=metadata, asset_records=empty_array, asset_uses=empty_array,
        photo_uses=obj({MODULE: empty_object}), task_refs=obj({MODULE: obj({OBJECT: ref})}),
        request_refs=obj({MODULE: obj({OBJECT: bundle})}), scene_gate=ref))
    photo_binding = obj(dict(template_id=dict(const=MODULE), template_version=dict(const='R04'),
        template_sha256=ref['properties']['sha256'], template_ref=ref, photo_object_id=dict(const=OBJECT)))
    photo = obj(dict(product_id=string, sku_id=dict(type='null'), product_visible=dict(const=False),
                     depends_on_photo_index=dict(type='null'), binding=photo_binding))
    source = obj(dict(path=relative, sha256=ref['properties']['sha256'], json_pointer=dict(const='/test_copy')))
    mapping = obj(dict(template_ref=obj(dict(template_id=dict(const=MODULE), version=dict(const='R04'), file=ref)),
                       source=source, target_node_id=string, value=string, content_required=dict(const=True)))
    evidence = obj(dict(check=dict(enum=list(CHECKS)), path=relative, sha256=ref['properties']['sha256']))
    evidence_list = dict(type='array', items=evidence, minItems=4, maxItems=4,
        allOf=[dict(contains=dict(type='object', properties=dict(check=dict(const=k)), required=['check']),
                    minContains=1, maxContains=1) for k in CHECKS])
    machine_evidence = obj({k: obj(dict(check=dict(const=k), machine_test=dict(const=True),
        decision=dict(const='BLOCKED_PENDING_S02'), structural_observation=dict(type='boolean'),
        observations=dict(type='array', items=string, minItems=1))) for k in CHECKS})
    definitions = dict(
        task=task, slots=slot, request=request, binding=binding, machine_evidence=machine_evidence,
        source_note=obj(dict(data_origin=dict(const=ORIGIN), version=dict(const='B01.5_R02'), production_authorized=dict(const=False))),
        asset_hash_index=obj(dict(data_origin=dict(const=ORIGIN), scope=dict(const='EMPTY_TEST_ONLY_ASSET_SET'), files=empty_array)),
        input=obj(dict(task=task, manifest_path=relative, request=request, photos=empty_object, approval_instructions=empty_array)),
        manifest=obj(dict(binding_ref=ref, templates=obj({MODULE: template}), task_data=ref, text_mapping=ref)),
        projection=obj(dict(photography_slots=slot, full_slots_ref=ref, task_data_ref=ref, text_mapping_ref=ref,
            product_id=string, photo_object_id=dict(const=OBJECT),
            image_box=dict(type='array', items=dict(type='number'), minItems=4, maxItems=4), reference_roles=empty_array)),
        semantic_review=obj(dict(product_source=ref, selector_source=ref,
            reviewer=dict(const='DETERMINISTIC_MACHINE_TEST_B015'),
            evidence=evidence_list, projection_ref=ref,
            checks=obj({k: dict(const='BLOCKED_PENDING_S02') for k in CHECKS}))),
        task_data=obj(dict(photo_tasks=dict(type='array', items=photo, minItems=1, maxItems=1), test_copy=string)),
        text_mapping=obj(dict(business_objects=dict(type='array', items=mapping, minItems=1, maxItems=1))),
        product=obj(dict(product_id=string, sku_id=dict(type='null'), product_name=string, is_mock=dict(const=True))),
        selector=obj(dict(product_id=string, sku_id=dict(type='null'))))
    return {'$schema': 'https://json-schema.org/draft/2020-12/schema',
            'title': 'B01.5 M02 single-slot TEST_ONLY subset DRAFT R01; P02/S02 blocked',
            '$defs': definitions, **obj({k: {'$ref': '#/$defs/' + k} for k in definitions})}


def import_file(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_graph(runtime, files):
    edges = []
    def walk(value, owner):
        if isinstance(value, dict):
            if 'path' in value:
                p = Path(value['path'])
                need(not p.is_absolute() and '..' not in p.parts, 'NON_PORTABLE_REFERENCE')
                target = (runtime / p).resolve()
                need(target.is_relative_to(runtime) and target.is_file(), 'REFERENCE_OUTSIDE_OR_MISSING')
                need(sha(target) == value['sha256'], 'REFERENCE_SHA_MISMATCH')
                edges.append(dict(owner=owner, target=p.as_posix(), sha256=value['sha256']))
            for child in value.values(): walk(child, owner)
        elif isinstance(value, list):
            for child in value: walk(child, owner)
    for n in files:
        if n.endswith('.json'): walk(read(runtime / n), n)
    return edges


def run(project, output, powershell):
    project, output = Path(project).resolve(), Path(output).resolve()
    need(output.is_relative_to(project), 'OUTPUT_MUST_STAY_IN_PROJECT')
    need(not output.exists(), 'NEW_BATCH_DIRECTORY_REQUIRED')
    output.mkdir(parents=True)
    local = output / 'local'; local.mkdir()
    old = project / '03_交付产物/B01_1_M02/local/runtime_R01'
    scene_sources = project / '03_交付产物/B01_3_M02/local/sources_R01'
    common = project / '03_交付产物/B01_4_M02/local/sources_R01/3/PrdPrefill.Common.ps1'
    cfg0 = read(old / 'device.company.json')
    ledger = read(project / '03_交付产物/B01_1_M02/runtime_file_sha256.json')
    known = {r['file'].removeprefix('runtime_R01/runtime_v1/'): r['sha256'] for r in ledger['files']}
    sources = {n: (old / 'runtime_v1' / n, pin) for n, pin in cfg0['core_files'].items()}
    for key in ('approval_policy', 'approval_state'):
        ref = cfg0[key]; sources[ref['path']] = (old / 'runtime_v1' / ref['path'], ref['sha256'])
    sources.update({
        'engine/scene_gate.py': (scene_sources / 'scene_gate.py', PINS['scene_gate.py']),
        'engine/PrdPrefill.Common.ps1': (common, PINS['PrdPrefill.Common.ps1']),
        'schema/asset_registry_schema.v1.json': (project / '03_交付产物/B01_1_M02/local/authority_V1/asset_registry_schema.json', '07c9bbe55f97f9a47e3ba518c49025736f3c452609af8c554be019bca3fe9d25'),
        'schema/scene_binding.schema.json': (scene_sources / 'scene_binding.schema.json', 'f1b161ae4dc3d0f0c66d4aac44a6e2261c0fef8035c7236eded0ccc025810f6b'),
        '11-全局前置约束/11_全局场景约束.json': (scene_sources / 'scene_root/11-全局前置约束/11_全局场景约束.json', '41785ce5e021bbcdff3ae9be18984c22a8bf250ccd95963b3038d0e33161683a'),
        '11-全局前置约束/模块索引.json': (scene_sources / 'scene_root/11-全局前置约束/模块索引.json', '402b2342f5633274d890001623fe399dd5ea86004d52f97ec3c051fbaf707f6f'),
    })
    for n, (p, pin) in sources.items():
        need(sha(p) == pin, 'ORIGINAL_SOURCE_SHA_MISMATCH:' + n)
        if n.startswith('engine/') and Path(n).name in PINS:
            need(pin == PINS[Path(n).name], 'HISTORICAL_PIN_CONFLICT')
        if n in cfg0['core_files']: need(known[n] == pin, 'ORIGINAL_LEDGER_CONFLICT')
    sys.path.insert(0, str(project / '02_代码骨架/src'))
    sys.path.insert(0, str(old / 'runtime_v1/engine'))
    from ecommerce_visual.production.detail.runtime_profile import load_runtime_profile, build_task_plan, RuntimeProfileError
    native = import_file('b015_original_guard', old / 'runtime_v1/engine/m02_m04_prepare.py')
    scene = import_file('b015_original_scene', scene_sources / 'scene_gate.py')
    save(output / 'contract/M02_TEST_ONLY_SUBSET_DRAFT_R01.schema.json', schema())

    def environment(name):
        base = local / name; runtime = base / 'runtime_v1'
        for n, (source, _) in sources.items():
            target = runtime / n; target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as f: f.write(source.read_bytes())
        for d in ('fixtures', 'work'): (runtime / d).mkdir(exist_ok=True)
        return base, runtime

    def dataset(runtime, variant=None, *, native_paths=False):
        blobs = {}; objects = {}
        def add(n, v): objects[n] = v; blobs[n] = encode(v); return ref(n)
        def ref(n):
            return dict(path=str(runtime / n) if native_paths else n,
                        sha256=hashlib.sha256(blobs[n]).hexdigest() if n in blobs else sha(runtime / n))
        product = dict(product_id=PRODUCT, sku_id=None, product_name=ORIGIN + ' synthetic identity only', is_mock=True)
        selector = dict(product_id=PRODUCT, sku_id=None)
        add('fixtures/product_master.json', product); add('fixtures/selector.json', selector)
        task = dict(group_id='B015_R02', task_id='GENERATED_TEST_ONLY_M02_SLOT1', run_id='B015_R02_RUN',
            product_id=PRODUCT, sku_id=None, module_id=MODULE, photo_object_id=OBJECT, is_mock=True,
            depends_on_photo_index=None, actual_references=[], product_visible=False)
        if variant == 'missing_task_id': del task['task_id']
        if variant == 'unauthorized_real_task': task['is_mock'] = False
        if variant == 'forbidden_M09': task['module_id'] = 'M09'
        add('fixtures/task.json', task)
        template = ref('templates/M02_T01_TEST_TEMPLATE.svg')
        nodes = {n.get('id'): n for n in ET.fromstring((runtime / template['path']).read_bytes()).iter() if n.get('id')}
        need(all(x in nodes for x in ('scene-photo-1', 'scene-photo-2', 'scene-photo-3')), 'THREE_NATIVE_OBJECTS_REQUIRED')
        text_id = next(k for k, n in nodes.items() if n.tag.endswith(('text', 'tspan')) and not list(n))
        photo = dict(product_id=PRODUCT, sku_id=None, product_visible=False, depends_on_photo_index=None,
            binding=dict(template_id=MODULE, template_version='R04', template_sha256=template['sha256'],
                         template_ref=template, photo_object_id=OBJECT))
        data = dict(photo_tasks=[photo], test_copy=ORIGIN + ' - UNSENT STRUCTURAL TEST')
        add('fixtures/task_data.json', data)
        mapping = dict(business_objects=[dict(template_ref=dict(template_id=MODULE, version='R04', file=template),
            source=dict(**ref('fixtures/task_data.json'), json_pointer='/test_copy'), target_node_id=text_id,
            value=data['test_copy'], content_required=True)])
        add('fixtures/text_mapping.json', mapping)
        slots = {k: ORIGIN + ': ' + k + ' machine-test-only; no production instructions' for k in SLOTS}
        slots['PRODUCT'] = PRODUCT
        slots['COPY'] = 'TEST_ONLY layout metadata; no photographed commercial copy'
        slots['TEXT'] = 'TEST_ONLY text layer; no rendering requested'
        slots['FINAL'] = 'TEST_ONLY output condition metadata; do not generate or release'
        add('fixtures/requests/slots.json', slots)
        payload = read(project / '03_交付产物/B01_3_M02/generated_test_only/R01/scene_probes/scene_input.json')
        payload.update(task_id=task.get('task_id', 'INVALID_TEST_ONLY'), product_id=PRODUCT,
                       base_prompt='\n\n'.join(k + '\n' + slots[k] for k in SLOTS))
        snapshot = scene.expand(runtime, payload); scene.verify(runtime, payload, snapshot)
        request = dict(prompt=snapshot['prompt'], referenced_image_paths=[])
        add('fixtures/request.json', request)
        add('fixtures/requests/scene_input.json', payload); add('fixtures/requests/scene_snapshot.json', snapshot)
        projection = dict(photography_slots=native.prompt_slots(payload['base_prompt']), full_slots_ref=ref('fixtures/requests/slots.json'),
            task_data_ref=ref('fixtures/task_data.json'), text_mapping_ref=ref('fixtures/text_mapping.json'),
            product_id=PRODUCT, photo_object_id=OBJECT, image_box=[float(nodes[OBJECT].get(k)) for k in ('x','y','width','height')], reference_roles=[])
        if variant == 'wrong_geometry': projection['image_box'][0] += 1
        add('fixtures/requests/projection.json', projection)
        observations = dict(facts=['Synthetic identity only; no product fact authority or PRD fields'],
            reference_roles=['Zero asset/reference uses; no production permissions inherited'],
            copy_separation=['COPY/TEXT/FINAL marked unsent test metadata'],
            image_geometry=['Exact native SVG coordinates captured; no tolerance decision'])
        evidence = []
        structural = dict(facts=product['product_id'] == selector['product_id'] == task['product_id'] and task['is_mock'] is True,
            reference_roles=task['actual_references'] == [] and projection['reference_roles'] == [],
            copy_separation=all('TEST_ONLY' in slots[k] for k in ('COPY','TEXT','FINAL')),
            image_geometry=projection['image_box'] == [float(nodes[OBJECT].get(k)) for k in ('x','y','width','height')])
        machine = {}
        for check in CHECKS:
            n = f'fixtures/reviews/evidence/{check}.json'
            record = dict(check=check, machine_test=True, decision='BLOCKED_PENDING_S02',
                          structural_observation=structural[check], observations=observations[check])
            machine[check] = record
            add(n, record)
            evidence.append(dict(check=check, **ref(n)))
        review = dict(product_source=ref('fixtures/product_master.json'), selector_source=ref('fixtures/selector.json'),
            reviewer='DETERMINISTIC_MACHINE_TEST_B015', evidence=evidence, projection_ref=ref('fixtures/requests/projection.json'),
            checks={k: 'BLOCKED_PENDING_S02' for k in CHECKS})
        add('fixtures/reviews/semantic_review.json', review)
        registry = read(project / '03_交付产物/B01_3_M02/generated_test_only/R01/registry_probes/valid_denied_registry.json')
        hash_index = dict(data_origin=ORIGIN, scope='EMPTY_TEST_ONLY_ASSET_SET', files=[])
        add('registry/asset_hash_index.B015.json', hash_index)
        registry['registry_id'] = 'GENERATED_TEST_ONLY_B015_R02'; registry['assets'] = []
        registry['hash_manifest_path'] = 'registry/asset_hash_index.B015.json'
        add('registry/test_registry.v1.json', registry)
        registry_v2 = read(old / 'runtime_v1/registry/test_asset_registry.json')
        registry_v2['registry_id'] = 'GENERATED_TEST_ONLY_B015_R02_V2'; registry_v2['assets'] = []
        add('registry/test_registry.v2.json', registry_v2)
        source_note = dict(data_origin=ORIGIN, version='B01.5_R02', production_authorized=False)
        add('sources/test_source_refs.B015.json', source_note)
        bundle = {key: ref(n) for key, n in dict(slots='fixtures/requests/slots.json', projection='fixtures/requests/projection.json',
            scene_input='fixtures/requests/scene_input.json', scene_snapshot='fixtures/requests/scene_snapshot.json',
            request='fixtures/request.json', semantic_review='fixtures/reviews/semantic_review.json').items()}
        root_path = str(runtime) if native_paths else '.'
        binding = dict(mode='MOCK_TEST', product_id=PRODUCT, sku_id=None, project_root=root_path, scene_root=root_path, test_only=True,
            product_master=ref('fixtures/product_master.json'), selector=ref('fixtures/selector.json'),
            source_refs=[ref('sources/test_source_refs.B015.json')], registry=ref('registry/test_registry.v1.json'),
            registry_metadata=native.registry_metadata(registry), asset_records=[], asset_uses=[], photo_uses={MODULE: {}},
            task_refs={MODULE: {OBJECT: ref('fixtures/task.json')}}, request_refs={MODULE: {OBJECT: bundle}}, scene_gate=ref('engine/scene_gate.py'))
        if variant == 'wrong_binding': binding['product_id'] = 'OTHER_GENERATED_TEST_ONLY'
        add('fixtures/binding.json', binding)
        manifest = dict(binding_ref=ref('fixtures/binding.json'), templates={MODULE: dict(**template, version='R04')},
            task_data=ref('fixtures/task_data.json'), text_mapping=ref('fixtures/text_mapping.json'))
        if variant == 'wrong_template': manifest['templates'][MODULE]['version'] = 'WRONG_TEST_ONLY'
        add('fixtures/manifest.json', manifest)
        job = dict(task=task, manifest_path=str(runtime / 'fixtures/manifest.json') if native_paths else 'fixtures/manifest.json',
                   request=request, photos={}, approval_instructions=[])
        add('fixtures/input.json', job)
        envelope = dict(task=task, slots=slots, request=request, binding=binding, input=job, manifest=manifest,
            projection=projection, semantic_review=review, task_data=data, text_mapping=mapping,
            product=product, selector=selector, machine_evidence=machine, source_note=source_note, asset_hash_index=hash_index)
        return blobs, objects, envelope, nodes

    base, runtime = environment('run_R02')
    blobs, objects, envelope, nodes = dataset(runtime)
    cases = [dict(name='positive_single_slot_draft', expected=True, data=envelope)]
    def invalid(name, mutate):
        changed = copy.deepcopy(envelope); mutate(changed)
        cases.append(dict(name=name, expected=False, data=changed))
    invalid('missing_required', lambda x: x['task'].pop('group_id'))
    invalid('null_is_not_missing_or_string', lambda x: x['task'].update(task_id=None))
    invalid('root_unknown', lambda x: x.update(extra=True))
    invalid('nested_unknown', lambda x: x['binding']['request_refs'][MODULE][OBJECT]['projection'].update(extra=True))
    invalid('task_wrong_type', lambda x: x['task'].update(is_mock='true'))
    invalid('slot_missing', lambda x: x['slots'].pop('TEXT'))
    invalid('slot_wrong_type', lambda x: x['projection']['photography_slots'].update(COPY=[]))
    invalid('manifest_extension', lambda x: x['manifest'].update(calls=[]))
    invalid('absolute_reference', lambda x: x['manifest']['binding_ref'].update(path='C:/outside/binding.json'))
    invalid('parent_reference', lambda x: x['manifest']['binding_ref'].update(path='../binding.json'))
    invalid('unauthorized_request', lambda x: x['input'].update(approval_instructions=[{}]))
    invalid('synthetic_review_cannot_pass', lambda x: x['semantic_review']['checks'].update(facts='PASS'))
    invalid('machine_evidence_unknown', lambda x: x['machine_evidence']['facts'].update(production_approved=True))
    invalid('machine_evidence_cannot_approve', lambda x: x['machine_evidence']['image_geometry'].update(decision='PASS'))
    invalid('machine_evidence_missing', lambda x: x['machine_evidence'].pop('facts'))
    invalid('duplicate_review_evidence_category', lambda x: x['semantic_review']['evidence'][1].update(check='facts'))
    save(local / 'contract_cases.json', cases)
    proc = subprocess.run([str(powershell), '-NoProfile', '-NonInteractive', '-File', str(Path(__file__).with_name('b015_schema_cases.ps1')),
        '-SchemaPath', str(output / 'contract/M02_TEST_ONLY_SUBSET_DRAFT_R01.schema.json'), '-CasesPath', str(local / 'contract_cases.json')],
        capture_output=True, text=True, encoding='utf8', errors='replace', timeout=60)
    result = json.loads(proc.stdout.lstrip('\ufeff'))
    save(output / 'contract_validation.json', result)
    need(proc.returncode == 0 and result['passed'] == len(cases), 'CONTRACT_CASES_FAILED_NO_R02_CREATED')

    def install(base, runtime, blobs):
        # Called only after contract cases above passed; no old SHA is edited.
        for n, raw in blobs.items():
            target = runtime / n; target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as f: f.write(raw)
        core = {n: sha(runtime / n) for n in sources}
        fixtures = {n: hashlib.sha256(raw).hexdigest() for n, raw in blobs.items()}
        save(base / 'fixture_evidence.json', dict(status='TEST_ONLY', fixture_model=dict(mode='MOCK_TEST'),
            data_origin=ORIGIN, version='B01.5_R02', files=[dict(path=n, sha256=s) for n, s in fixtures.items()]))
        ref = lambda n: dict(path=n, sha256=sha(runtime / n))
        route = dict(TEST_ONLY=True, generation_enabled=False, production_authorized=False, status='BLOCKED',
            asset_source=dict(registry_ref=ref('registry/test_registry.v2.json'), schema_ref=ref('schema/registry.v2.schema.json'),
                              registry_path='registry/test_registry.v2.json'),
            production_routing=dict(output_root='work', modules={MODULE: dict(entry=ref('engine/compile_task.py'),
                template=ref('templates/M02_T01_TEST_TEMPLATE.svg'), template_version='R04', photo_objects=[OBJECT])}),
            approval_management=dict(environment='ISOLATED_TECHNICAL', policy_file='审批权限策略.json', state_file='审批当前状态.json'))
        save(base / 'routing.json', route)
        cfg = dict(test_only=True, runtime_root='runtime_v1', engine_root='engine', fixture_root='fixtures',
            template_root='templates', output_root='work', routing=dict(path='routing.json', sha256=sha(base / 'routing.json')),
            registry=ref('registry/test_registry.v2.json'), schema=ref('schema/registry.v2.schema.json'),
            fixture_evidence=dict(path='fixture_evidence.json', sha256=sha(base / 'fixture_evidence.json')),
            core_files=core, fixture_files=fixtures, approval_policy=ref('engine/审批权限策略.json'),
            approval_state=ref('engine/审批当前状态.json'), python_executable=sys.executable,
            prdprefill=ref('engine/PrdPrefill.Common.ps1'), scene_gate=ref('engine/scene_gate.py'))
        save(base / 'device.company.B015.json', cfg)
        profile = load_runtime_profile((base / 'device.company.B015.json').resolve(), sha256=sha(base / 'device.company.B015.json'),
            preparation_root=base.resolve(), routing_root=base.resolve())
        return profile

    profile = install(base, runtime, blobs)
    need(profile.dependencies['v2_registry_schema']['valid'], 'V2_REGISTRY_INVALID')
    need(profile.dependencies['python_version'] == '3.14.7' and profile.dependencies['pillow_version'] == '12.3.0', 'RUNTIME_VERSION_MISMATCH')
    edges = check_graph(runtime, blobs)
    # Native checked_ref(...,{}) requires absolute legacy paths. Materialize a
    # separate, bounded device-local overlay; never alter portable input bytes.
    nb, nr = environment('native_overlay_R02')
    nblobs, no, ne, nn = dataset(nr, native_paths=True)
    np = install(nb, nr, nblobs)
    save(nb / 'device.local.overlay.json', dict(alias='B015_RUNTIME', mapped_root=str(nr),
        mode='ISOLATED_TEST_ONLY', original_fixtures_modified=False,
        files=[dict(path=n, portable_sha256=hashlib.sha256(blobs[n]).hexdigest(),
                    native_overlay_sha256=hashlib.sha256(raw).hexdigest()) for n, raw in nblobs.items()]))
    executed = set()
    def trace(frame, event, arg):
        if event == 'call':
            name = Path(frame.f_code.co_filename).name
            if name in set(PINS) | {'runtime_profile.py', 'prd_field_reader.ps1', 'product_field_approval.py'}:
                executed.add(name + ':' + frame.f_code.co_name)
    sys.setprofile(trace)
    cwd = Path.cwd()
    try:
        plan = build_task_plan(profile, ['fixtures/input.json'])
        native_plan = build_task_plan(np, ['fixtures/input.json'])
        ctx = native.task_context(no['fixtures/manifest.json'], True)
        row = ne['text_mapping']['business_objects'][0]
        need(native.pointer(ne['task_data'], row['source']['json_pointer']) == row['value']
             and row['target_node_id'] in nn and not list(nn[row['target_node_id']]), 'TEXT_MAPPING_MISMATCH')
        native.check_task_prerequisites(MODULE, ne['request'], ne['task'], ctx, nn,
            ne['manifest'], ne['task_data']['photo_tasks'], True)
        scene.verify(nr, no['fixtures/requests/scene_input.json'], no['fixtures/requests/scene_snapshot.json'])
        try:
            native.check_request(MODULE, ne['request'], ne['task'], ctx, nn, ne['manifest'])
        except ValueError as exc:
            need(str(exc) == 'Business/source review incomplete', 'UNEXPECTED_NATIVE_REJECTION:' + str(exc))
            native_review_block = str(exc)
        else:
            raise ValueError('S02_WAS_NOT_BLOCKED')
    finally:
        os.chdir(cwd); sys.setprofile(None)
    need(plan.status == 'BLOCKED' and plan.approval_status == 'NOT_AUTHORIZED' and not plan.production_authorized, 'AUTHORIZATION_CHANGED')
    need(native_plan.status == 'BLOCKED' and native_plan.approval_status == 'NOT_AUTHORIZED'
         and not native_plan.production_authorized, 'NATIVE_OVERLAY_AUTHORIZATION_CHANGED')
    save(output / 'taskplan_result.json', dict(entry='existing build_task_plan', structure_valid=plan.structure_valid,
        steps=len(plan.steps), plan_sha256=plan.plan_sha256, profile_sha256=plan.profile_sha256,
        status=plan.status, native_contract_status=plan.native_contract_status, approval_status=plan.approval_status,
        production_authorized=plan.production_authorized, blockers=[vars(x) for x in plan.blockers],
        native_overlay=dict(plan_sha256=native_plan.plan_sha256, status=native_plan.status,
                            approval_status=native_plan.approval_status, steps=len(native_plan.steps))))
    save(output / 'overlay_mapping.json', dict(boundary='Independent device-local configuration only; no absolute paths in portable dataset',
        files=[dict(path=n, portable_sha256=hashlib.sha256(blobs[n]).hexdigest(),
                    native_overlay_sha256=hashlib.sha256(raw).hexdigest()) for n, raw in nblobs.items()]))
    save(output / 'reference_graph.json', dict(edges=edges, verified=len(edges), scope='all generated JSON path/SHA references'))
    negatives = []
    for variant, expected in [('wrong_binding', 'PRODUCT_ID_MISMATCH'), ('missing_task_id', 'IDENTITY_INVALID'),
        ('wrong_template', 'TEMPLATE_REFERENCE_MISMATCH'), ('unauthorized_real_task', 'TASK_NOT_TEST_ONLY'), ('forbidden_M09', 'MODULE_NOT_DETAIL')]:
        vb, vr = environment('negative_' + variant)
        vblobs, _, _, _ = dataset(vr, variant)
        vp = install(vb, vr, vblobs)
        try: build_task_plan(vp, ['fixtures/input.json'])
        except RuntimeProfileError as exc:
            negatives.append(dict(case=variant, expected=expected, actual=exc.code, passed=exc.code == expected))
        else: negatives.append(dict(case=variant, passed=False))
    # Check current strict native geometry without changing the original template.
    vb, vr = environment('negative_wrong_geometry')
    vblobs, vo, ve, vn = dataset(vr, 'wrong_geometry', native_paths=True); install(vb, vr, vblobs)
    try:
        os.chdir(vr)
        vc = native.task_context(vo['fixtures/manifest.json'], True)
        try: native.check_request(MODULE, ve['request'], ve['task'], vc, vn, ve['manifest'])
        except ValueError as exc:
            negatives.append(dict(case='strict_geometry', actual=str(exc), passed=str(exc) == 'IMAGE geometry/object mismatch'))
        else: negatives.append(dict(case='strict_geometry', passed=False))
    finally: os.chdir(cwd)
    save(output / 'negative_results.json', dict(cases=negatives, passed=sum(x['passed'] for x in negatives), total=len(negatives)))
    need(all(x['passed'] for x in negatives), 'NEGATIVE_TEST_FAILED')
    proc = subprocess.run([str(powershell), '-NoProfile', '-NonInteractive', '-File', str(runtime / 'engine/registry_schema_check.ps1'),
        '-RegistryPath', str(runtime / 'registry/test_registry.v1.json'), '-SchemaPath', str(runtime / 'schema/asset_registry_schema.v1.json')],
        capture_output=True, text=True, encoding='utf8', errors='replace', timeout=60)
    registry_result = json.loads(proc.stdout.lstrip('\ufeff'))
    save(output / 'v1_registry_validation.json', dict(returncode=proc.returncode, native_result=registry_result))
    need(proc.returncode == 0 and registry_result['valid'], 'V1_REGISTRY_CONTRACT_REJECTED')
    proc = subprocess.run([str(powershell), '-NoProfile', '-NonInteractive', '-File', str(Path(__file__).with_name('b013_scene_schema_probe.ps1')),
        '-SchemaPath', str(runtime / 'schema/scene_binding.schema.json'), '-InputPath', str(runtime / 'fixtures/requests/scene_input.json')],
        capture_output=True, text=True, encoding='utf8', errors='replace', timeout=60)
    scene_schema = json.loads(proc.stdout.lstrip('\ufeff'))
    save(output / 'scene_schema_validation.json', dict(returncode=proc.returncode, native_result=scene_schema))
    need(proc.returncode == 0 and scene_schema['valid'], 'SCENE_SCHEMA_REJECTED')
    need(all(sha(p) == pin for p, pin in sources.values()), 'ORIGINAL_SOURCE_CHANGED')
    # Export only generated data, never native sources/authority originals.
    portable = output / 'generated_test_only/R02'
    for n, raw in blobs.items():
        p = portable / n; p.parent.mkdir(parents=True, exist_ok=True)
        with p.open('xb') as f: f.write(raw)
    save(portable / 'dataset_manifest.json', dict(data_origin=ORIGIN, version='B01.5_R02', scope='SINGLE_SLOT_STRUCTURAL_PREPARATION_ONLY',
        production_authorized=False, approval_inherited=False, original_fixtures_recovered=0,
        full_three_slot_acceptance=False, pending=['P02','S02'], PRE='NOT_EXECUTED', POST='NOT_EXECUTED',
        model_calls=0, files=[dict(path=n, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw)) for n, raw in blobs.items()],
        external_dependencies=[dict(path=n, sha256=pin, source=str(p.relative_to(project)).replace('\\','/')) for n, (p, pin) in sources.items()]))
    save(output / 'native_checks.json', dict(task_context='RETURNED', task_prerequisites='RETURNED', scene_gate='RETURNED', text_mapping='RETURNED',
        check_request='BLOCKED_PENDING_S02', native_reason=native_review_block, geometry='EXISTING_STRICT_EQUALITY_ONLY',
        executed_functions=sorted(executed), PrdPrefill='NOT_CONSUMED_IN_OBSERVED_STRUCTURAL_PATH_ONLY',
        broader_M02_PRD_applicability='NOT_ESTABLISHED_FOR_UNEXECUTED_PRE_POST',
        RuntimeProfile_prdprefill_check='PRESERVED_BLOCKED_UNVERIFIED', native_PRE='NOT_EXECUTED', native_POST='NOT_EXECUTED', model_calls=0))
    save(output / 'environment.json', dict(python=sys.version, python_exe_sha256=sha(sys.executable), pillow=profile.dependencies['pillow_version'],
        powershell=result['powershell'], runtime_versions_lowered=False, sources_unchanged=True))
    return dict(schema_cases=len(cases), negative_cases=len(negatives), reference_edges=len(edges), TaskPlan=plan.status, PRE='NOT_EXECUTED', POST='NOT_EXECUTED')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--powershell', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.project, args.output, args.powershell), ensure_ascii=False))
