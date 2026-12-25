"""Disposable offline data. No image, grant, task store or renderer."""
from pathlib import Path
import hashlib
import sys

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT/'02_代码骨架/src'
OUT = ROOT/'03_交付产物'
PORTS = OUT/'CORE_INTEGRATION_R01_MAIN_FIRST/source'
VISUAL = OUT/'VISUAL_SPECIFICATION_SYSTEM_R01_1_FINAL_CONVERGENCE_R03_1/source'
sys.path[:0] = list(map(str, (SRC, SRC.parent/'tests/unit', VISUAL, PORTS)))
import profile_rules
from test_sku_authority_source import SKUAuthorityTests
from ecommerce_visual.production.main.prompt_r01 import upstream
from ecommerce_visual.production.main.prompt_r01.registry import digest, encode
from ecommerce_visual.production.main.prompt_r01.assembly import assemble
from ecommerce_visual.product_facts.task_facts_r03 import TaskFactRequirements

SHA = lambda b: hashlib.sha256(b).hexdigest()
MASTER = dict(id='P',version='R1',structure='双格袋身',materials='棉布',color='黑色',
              component_colors={'body':'黑色'},function='分区收纳',appearance='黑色双格收纳袋',
              proportion='以产品参考为准',logo_position='无标识',key_structures=['袋身','隔层'])
LIGHT = b'P3\n1 1\n255\n50 60 70\n'
ASSETS = {'SIM-PHOTO':SHA(b'synthetic product reference')}
STYLE = dict(style_name='静物摄影',style_keywords=['简洁','自然'],style_source='SIM-STYLE',
             style_version='1.0',confirmation_status='CONFIRMED')
PARAM = dict(lighting_system='自然光',light_direction='左侧',light_intensity='柔和',
             shadow_character='浅阴影',color_system='中性',primary_colors=['浅灰'],secondary_colors=['白色'],
             exposure='均衡',contrast='适中',camera_angle='平视',lens_language='标准视角',depth_of_field='主体清晰',
             composition='主体居中',material_rendering=encode('棉布'),environment_mood='浅灰背景')
PERSON = dict(audience='成人',pose='直立',limb_action='手扶袋口',hand_structure='手指自然弯曲',
              wearing_method='腰间佩戴',person_product_relation='腰间佩戴',anatomy_limits='不增手指')
LAYOUT = dict(font='演示字库',font_size='32px',color='墨黑',position='上方',alignment='居中',
              line_spacing='1.3',layer_requirements='独立文字层')


def prepare(case, scenario='ordinary', *, rehearsal=True, task_id='SIM-T1'):
    task = dict(task_id=task_id,product_id='P',sku_id='S1',image_slot_id='MAIN-01',scenario=scenario,
                purpose='合成样本审阅',width=800,height=1000,ratio='4:5')
    scope = dict(product_id='P',production_line='MAIN',image_slot_id='MAIN-01',task_id=task_id,run_id='SIM-R1')
    t = dict(**scope, mode='SYNTHETIC_ONLY',product_version='R1',sku='S1',
             visual_snapshot_ref='SIM-V1',scenario=scenario)
    fixture = SKUAuthorityTests()
    fixture.setUp()
    case.addCleanup(fixture.doCleanups)
    fixture.build([dict(id='P',payload=MASTER)])
    sku_scope = dict(task_id=task_id, run_id=t['run_id'])
    sku = fixture.sku_source(records=[dict(product_id='P',sku_id='S1',color='黑色',task_scope=sku_scope)])
    repo = fixture.repo(sku_source=sku)
    package = dict(pieces_per_sales_unit=1,unit='piece',sales_unit_label='单只装')
    evidence = dict(mode=t['mode'],snapshot_id=repo.snapshot_id,source_sha256=fixture.master_refs['master_0.json'].sha256,
                    sku_sha256=fixture.sku_ref.sha256,
                    facts={k:digest(v) for k,v in dict(MASTER,size='M',sku_spec='S1',package_quantity=package).items()})
    request = dict(requested_task_id=task_id,product_id='P',product_version='R1',
                   requested_scope='PRODUCT_FACTS',production_line='MAIN')
    product = upstream.verified_master(t, repo, request, evidence)
    ref = dict(id='SYNTH-LIGHT',role='STYLE_LIGHT',sha256=SHA(LIGHT),status='SYNTHETIC_ACTIVE',
               task_id=task_id,start=1,end=9)
    initial = profile_rules.line_case('MAIN')['parameters']
    initial['lighting.key_light_direction']=['左侧',None]
    visual_request = dict(**scope, selected_profile=profile_rules.profile('MAIN')['profile_id'],
        profile_sha256=digest(profile_rules.profile('MAIN')),initial=initial,decision='SIM_CONFIRMED',
        policy={'lighting.key_light_direction':dict(level='SOFT',reference=ref['id'],reference_sha256=ref['sha256'])},
        reference_refs=[ref],requested_visual_changes={})
    brief = dict(M03=dict(references=[dict(asset_id='SIM-PHOTO',role='product',
                inherit=['structure','color','appearance'],sha256=ASSETS['SIM-PHOTO']),
                dict(asset_id=ref['id'],role='light',inherit=['lighting'],sha256=ref['sha256'])]),
        M04=dict(angle='平视',position='居中',emphasis=['隔层'] if scenario=='structure' else ['袋身']),
        M07=dict(visual=dict(style=STYLE,parameters=PARAM)),
        M09=dict(rules=[dict(rule_id='P1',target='product',scope='MAIN-01',text='禁止增减隔层')]))
    if scenario=='wear':
        brief['M04']['relation']=PERSON['person_product_relation']
        brief['M05']=dict(person=PERSON)
        brief['M06']=dict(scene='浅灰背景',elements=['桌面'],exclude=['杂物'])
    points = dict(material=['materials'],function=['function'],multi=['function','materials','color'],
                  marketing=['function','structure'])
    if scenario in points:
        brief['M08']=dict(points=points[scenario],layout=LAYOUT)
    native = None if rehearsal else dict(repository=repo,binding=fixture.binding,gate=TaskFactRequirements(),
                                         review=None,proposal={},pins=frozenset())
    source = upstream.bind_preview(dict(task,production_line='MAIN'),t,product,ASSETS,
                                   visual_request,LIGHT,2,brief,rehearsal=rehearsal,native=native)
    return task,source


if __name__=='__main__':
    import unittest
    host = unittest.TestCase()
    try:
        result = assemble(*prepare(host,sys.argv[1] if len(sys.argv)>1 else 'ordinary'))
        print(result['final_prompt'])
    finally:
        host.doCleanups()
