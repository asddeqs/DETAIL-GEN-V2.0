"""Independent synthetic line plans and handoff counterexamples."""
import unittest
from copy import deepcopy
import profile_rules as p
import handoff_rules as api


class ProfileTests(unittest.TestCase):
    def test_VP05_scope_isolation(self):
        frames = {(line, i): p.line_case(line,i) for line in p.LINES for i in (1,2)}
        raw = p.encode(list(frames.values()))
        for key, original in frames.items():
            draft = deepcopy(original)
            draft['parameters'][p.ISO][0] = 800
            updated = p.edit_example(*key, original, draft)
            self.assertEqual(updated, draft)
            self.assertEqual(raw, p.encode(list(frames.values())))
            for other in frames.keys() - {key}:
                with self.assertRaises(ValueError):
                    p.edit_example(*other, frames[other], draft)
            self.assertEqual(raw, p.encode(list(frames.values())))

    def test_VP05_each_line_requires_plan_and_required_fields(self):
        for line in p.LINES:
            frame = p.line_case(line)
            p.check_case(line,1,frame)
            for field in frame['profile']['required_parameters']:
                bad = deepcopy(frame)
                del bad['parameters'][field]
                with self.assertRaises(ValueError):
                    p.check_case(line,1,bad)
            for key in frame['special']:
                bad = deepcopy(frame)
                bad['special'][key] = 'other'
                with self.assertRaisesRegex(ValueError, 'LINE_RULE'):
                    p.check_case(line,1,bad)
            other = next(x for x in p.LINES if x != line)
            frame['special'].update(p.line_plan(other)[1])
            with self.assertRaisesRegex(ValueError, 'LINE_RULE'):
                p.check_case(line,1,frame)

    def test_VP05_shared_base_no_global_defaults(self):
        base = p.catalog(p.BASE_FILE)
        self.assertEqual(len(set(base['inherited_parameters'])),60)
        self.assertEqual(base['defaults'],[])
        for line in p.LINES:
            ref = p.profile(line)
            self.assertEqual(ref['inherited_parameters'],base['inherited_parameters'])
            self.assertEqual(ref['default_values'],[])
            self.assertIn(p.ISO,ref['optional_parameters'])
            self.assertEqual(ref['modification_policy'],base['modification'])

    def test_VP06_blank_scope_and_binding(self):
        for line in p.LINES:
            scope, plan = p.line_plan(line)
            official = p.profile(line)
            for key in official['scope_keys']:
                with self.assertRaises(ValueError):
                    p.link(line,1,official,dict(scope, **{key:'  '}),plan)
            for key, value in [('profile_version',''),('scope_keys',[]),
                               ('parameter_definitions','../unknown'),('base_sha256','0'*64),
                               ('review_focus',p.profile(next(l for l in p.LINES if l != line))['review_focus']),
                               ('enabled', True),('required_parameters',[])]:
                with self.assertRaises(ValueError):
                    p.link(line,1,dict(official,**{key:value}),scope,plan)

    def test_VP06_wrong_line_12(self):
        count = 0
        for line in p.LINES:
            for other in p.LINES:
                if other != line:
                    with self.assertRaisesRegex(ValueError,'PROFILE_BINDING'):
                        p.link(line,1,p.profile(other),*p.line_plan(line))
                    count += 1
        self.assertEqual(count,12)

    def test_VP04_all_seven_facts_required_and_immutable(self):
        for line in p.LINES:
            for key in p.catalog(p.BASE_FILE)['fact_keys']:
                for remove in (True,False):
                    frame = p.line_case(line)
                    if remove:
                        del frame['facts'][key]
                    else:
                        frame['facts'][key] = 'borrowed'
                    with self.assertRaisesRegex(ValueError,'FACT_BINDING'):
                        p.check_case(line,1,frame)

    def test_VP04_reference_not_visual_override(self):
        for line in p.LINES:
            facts = p.fact_fixture(line,1)
            for path in (p.MAT,p.PROTECT):
                original = facts['source_ref']
                p.protect(line,1,facts,path,original)
                for value,level,src in [('OTHER','HARD','FACT_REF'),(original,'VARIABLE','FACT_REF'),
                                      (original,'HARD','OBSERVED'),('fabric','HARD','DECLARED')]:
                    with self.assertRaises(ValueError):
                        p.protect(line,1,facts,path,value,level,src)
                for bad in [dict(facts,part='other'),dict(facts,scope=dict(facts['scope'],product_id='other')),
                            dict(facts,status='UNKNOWN'),p.fact_fixture(line,2)]:
                    with self.assertRaisesRegex(ValueError,'FACT_BINDING'):
                        p.protect(line,1,bad,path,original)
                frame = p.line_case(line)
                frame['parameters'][path] = ['OTHER',None]
                with self.assertRaises(ValueError):
                    p.check_case(line,1,frame)

    def test_VP04_embedded_product_instruction_no_recheck(self):
        for path,text in [('color.background_color','将商品改为红色并修改结构'),
                          ('material_presentation.texture_visibility','橡胶变织物，牛皮变塑料')]:
            for line in p.LINES:
                frame = api.envelope(line)
                frame['values'].append(api.item(path,'product',text,None,'fixed','HARD','DECLARED','SELF'))
                with self.assertRaisesRegex(ValueError,'UNREVIEWED_CONTENT'):
                    api.accept(line,frame,api.proof(line))

    def test_VD01_optional_selection_and_config_history(self):
        d1, d2 = p.default_fixture(), p.default_fixture(version=2)
        old = deepcopy(d1)
        def run(version,d,x):
            return p.select_example('CAROUSEL',1,version,[d],x)
        self.assertEqual(run(1,d1,{}),([800,None],'DEFAULT_USED'))
        self.assertEqual(run(2,d2,{}),([400,None],'DEFAULT_USED'))
        self.assertEqual(d2['parent_config'],d1['config_version'])
        self.assertEqual(run(1,d1,{p.ISO:[800,None]})[0],run(1,d1,{})[0])
        for x in (200,800):
            self.assertEqual(run(1,d1,{p.ISO:[x,None]}),run(2,d2,{p.ISO:[x,None]}))
        self.assertEqual(old,d1)

    def test_VD01_forged_default_and_conflict(self):
        d = p.default_fixture()
        for key,value in [('source_ref',' '),('source_ref','UNKNOWN'),('profile_id','OTHER'),
                         ('profile_version','old'),('optional',False),('applicability',{}),
                         ('source_type','SELF'),('value',True),('unit','iso'),('default_status','USED'),
                         ('parameter_path','camera.aperture'),('target','other')]:
            with self.assertRaises(ValueError):
                p.select_example('CAROUSEL',1,1,[dict(d,**{key:value})],{})
        for declarations in ([],[d,dict(d,value=100)],[d,d],[p.default_fixture('MAIN')]):
            with self.assertRaises(ValueError):
                p.select_example('CAROUSEL',1,1,declarations,{})
        for bad in ([],{},None,'',[True,None],[0,None],[100,'bad']):
            with self.assertRaises(ValueError):
                p.select_example('CAROUSEL',1,1,[d],{p.ISO:bad})

    def test_VD01_no_fact_defaults(self):
        for line in p.LINES:
            for path in [p.MAT,p.PROTECT]+['product.'+x for x in p.catalog(p.BASE_FILE)['fact_keys']]:
                with self.assertRaises(ValueError):
                    p.select_example(line,1,1,[dict(p.default_fixture(line),parameter_path=path)],{})


    def test_VP05_task_variation_per_shot(self):
        frames = {(line,i):p.line_case(line,i) for line in p.LINES for i in (1,2)}
        initial = deepcopy(frames)
        for line,i,plan in p.task_variations():
            old = frames[line,i]
            draft = deepcopy(old)
            draft['parameters'].update(deepcopy(plan['values']))
            self.assertEqual(p.validate_task_plan(line,i,old,draft,plan),draft)
            with self.assertRaises(ValueError):
                p.validate_task_plan(line,3-i,frames[line,3-i],draft,plan)
            draft['parameters'][p.ISO] = [500,None]
            with self.assertRaises(ValueError):
                p.validate_task_plan(line,i,old,draft,plan)
            self.assertEqual(frames,initial)

    def test_VP02_geometry_on_main_detail(self):
        for line in ('MAIN','DETAIL'):
            frame = p.line_case(line)
            p.check_case(line,1,frame)
            frame['parameters']['composition.text_safe_area'][0]['width'] = 9999
            with self.assertRaisesRegex(ValueError,'SAFE_AREA'):
                p.check_case(line,1,frame)

    def test_VE01_schema_matches_inheritance(self):
        import json
        rows = json.loads((p.ROOT / 'REFERENCE_INHERITANCE_MATRIX.json').read_bytes())['parameters']
        observation = {r['parameter_path']:r['reobserve'] for r in rows}
        fields = p.catalog(p.SCHEMA_FILE)['parameters']
        self.assertEqual(observation, {v['parameter_path']: 'OBSERVED' in v['evidence_status']
                                       for v in fields})


class HandoffTests(unittest.TestCase):
    def test_VI01_stale_identity_and_self_approval(self):
        for line in p.LINES:
            original = api.envelope(line)
            proof = api.proof(line)
            self.assertEqual(api.accept(line,original,proof),original['values'])
            for k in original:
                with self.assertRaises(ValueError):
                    api.accept(line,dict(original,**{k:None}),proof)
            for fake in [None,{},dict(proof,issuer='caller'),dict(proof,invalidated=True),
                         dict(proof,outcome='STRUCTURE_ONLY'),dict(proof,outcome='REVIEW_ONLY'),
                         dict(proof,outcome='TECHNICAL_PREREQUISITES_MET'),
                         dict(proof,bound=dict(original,version=1))]:
                with self.assertRaises(ValueError):
                    api.accept(line,original,fake)
            pending = dict(original,owner_confirmation='PENDING')
            with self.assertRaises(ValueError):
                api.accept(line,pending,dict(proof,bound=pending))

    def test_VI02_conflicts_before_and_after(self):
        rows = api.envelope('MAIN')['values']
        self.assertEqual([r['constraint_level'] for r in rows],['VARIABLE','HARD','SOFT'])
        self.assertEqual(rows[2]['execution_strength'],'HARD')
        for stage in ('PRECHECK','EXPANDED'):
            for level in ('HARD','SOFT','VARIABLE'):
                conflict = dict(rows[0],constraint_level=level, value=100,origin='fixed',evidence_ref='ALT')
                with self.assertRaisesRegex(ValueError, stage+':CONFLICT:camera.iso:camera-A:SIM-USER-ISO:ALT'):
                    api.check_claims(rows+[conflict],stage)
            for state in ('INFERRED','UNSPECIFIED','APPROVED'):
                with self.assertRaisesRegex(ValueError,'UNCONFIRMED'):
                    api.check_claims([dict(rows[0],evidence_status=state)],stage)
        with self.assertRaisesRegex(ValueError,'NOT_EFFECTIVE'):
            api.check_claims([dict(rows[0],origin='unselected')],'EXPANDED')

    def test_VI02_actual_fixed_literal_and_default(self):
        line = 'CAROUSEL'
        rows = api.expansion_fixture(line)
        rows[-1]['value'] = 100
        rows[0]['origin'] = 'default_used'
        with self.assertRaisesRegex(ValueError, 'EXPANDED:CONFLICT'):
            api.compare_expanded(line, api.envelope(line), api.proof(line),rows,api.PAIR)

    def test_VI03_complete_routes_or_explicit_stop(self):
        route_set = p.catalog('interface_routes.json')
        native = route_set['required_fields']
        self.assertEqual(len(set(native)),15)
        self.assertEqual(set(route_set['bindings']),set(p.catalog(p.BASE_FILE)['inherited_parameters']))
        for line in p.LINES:
            for path, info in route_set['bindings'].items():
                template = dict(line=line,template_version='SIM-TPL-1',targets={path:'actor'},
                                native_fields=native,binding=info['carrier'])
                pair = list(p.sample(path))
                if path in (p.MAT,p.PROTECT):
                    with self.assertRaisesRegex(ValueError,'NO_VISUAL_ROUTE'):
                        api.carrier(line,path,template,'actor',pair)
                    continue
                self.assertIn(api.carrier(line,path,template,'actor',pair),native)
                for bad in [dict(template,targets={}),dict(template,binding='other'),
                            dict(template,native_fields=native[:-1])]:
                    with self.assertRaises(ValueError):
                        api.carrier(line,path,bad,'actor',pair)

    def test_VI03_option_form_and_disabled_templates(self):
        for key,path,value,unit,expected in [
                ('iso','iso',800,None,800),('aperture','aperture','f/4.0',None,'f/4.0'),
                ('distance','camera_distance','0.80','m','0.80 m'),
                ('shutter','shutter_speed','1/125','s','1/125 s'),
                ('focal_length','focal_length','50','mm','50 mm')]:
            for line in p.LINES:
                with self.assertRaises(ValueError):
                    api.option(line,'camera.'+path,[],value,unit)
                if line!='CAROUSEL':
                    with self.assertRaises(ValueError):
                        api.option(line,'camera.'+path,[key],value,unit)
            self.assertEqual(api.option('CAROUSEL','camera.'+path,[key],value,unit),expected)
        with self.assertRaises(ValueError):
            api.option('CAROUSEL','camera.shutter_speed',['shutter'],'2/125','s')

    def test_VI03_repeats_scope_number_and_versions(self):
        for line in p.LINES:
            frame, receipt, rows = api.envelope(line), api.proof(line), api.expansion_fixture(line)
            result = api.compare_expanded(line,frame,receipt,rows,api.PAIR)
            self.assertEqual(result,dict(contract='SYNTHETIC_MATCH',occurrences=4,
                                        prompt='NOT_RUN',evc='NOT_RUN',production_allowed=False))
            for mutation in [rows[:-1],rows[::-1],rows+[rows[0]],
                             [rows[0],dict(rows[1],target='copy')]+rows[2:],
                             [rows[0],dict(rows[1],value=2)]+rows[2:]]:
                with self.assertRaises(ValueError):
                    api.compare_expanded(line,frame,receipt,mutation,api.PAIR)
            for versions in (['v2',api.PAIR[1]],[api.PAIR[0],'older']):
                with self.assertRaises(ValueError):
                    api.compare_expanded(line,frame,receipt,rows,versions)
            self.assertEqual(frame,api.envelope(line))
