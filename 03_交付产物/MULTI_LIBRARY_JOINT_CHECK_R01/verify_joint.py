"""Read-only joint verification of the registered catalogs; no production entrypoint calls."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
SRC=PROJECT/'02_代码骨架/src';sys.path.insert(0,str(SRC))
from ecommerce_visual.entrypoints.product_query import query_product
from ecommerce_visual.entrypoints.product_asset_query import query_product_assets
from ecommerce_visual.entrypoints.template_query import query_template
from ecommerce_visual.entrypoints.style_query import query_style
from ecommerce_visual.entrypoints.scene_reference_query import query_scene_reference

SKELETON=PROJECT/'01_项目骨架'
CONFIGS={
    'product':('13_跨设备与运行环境/公司电脑/device.company.product.local-r02.json','234c1b86cec388ca5dc8977c3114134e7feac74f3ea24be6988c5dc4f646473a'),
    'photo':('02_产品素材库/catalog.product-assets.r02.json','e44ac13de6a732533b273b9ef836ce495fbe59c9bf5d7e710b4bce3434b26542'),
    'template':('05_模板资源库/catalog.templates.r01.json','f4a774dd19dc566b04207b398f52242f48522644c5fa8b6395d5a6a5fb31a1f2'),
    'style':('04_风格与视觉知识库/catalog.style.r01.json','4e3ffdbd60f6bf365a0cee80d90d2d15b42c4cd08f0dbb96f6f54ca88905c703'),
    'scene':('03_人物与场景素材库/catalog.scene-reference.r01.json','3ec6f932a82e63e2c36330b52b4a7968058309d2296fc04e0f4f4270406e32e5'),
}
SLOTS={'MAIN':['MAIN-01'],'CAROUSEL':[f'CAR-{i:02}' for i in range(1,5)],'SKU':['SKU-01','SKU-02'],'DETAIL':['M04']}
SQUARE='HX57-PHOTO-019-MAIN01-SQUARE'
HX57_STYLE='AST-84f10925-a307-4476-8a4d-e9fb7e33efc7'
HX28_STYLE='AST-a8b07ce7-2bc9-4665-baa6-2c5668d8357d'
TAGS={'CHARACTER':['人物身份参考','三视图'],'ACTION':['坐姿','双腿前伸'],'SCENE':['居家','坐姿'],'ENVIRONMENT':['米白沙发']}


def check(ok,detail):
    if not ok:raise RuntimeError(detail)


def digest(path):return sha256(path.read_bytes()).hexdigest()


def options(key):
    relative,pin=CONFIGS[key];path=SKELETON/relative
    return dict(config_path=path,config_sha256=pin) if key=='product' else dict(catalog_path=path,catalog_sha256=pin)


def context(product,line,slot):
    pieces=2 if slot=='SKU-02' else 1
    sku=None
    if line=='SKU' or (line=='MAIN' and product=='HX57'):
        sku=f'{product}-M-{pieces}PC' if product=='HX57' else f'{product}-BLUE-M-{pieces}PC'
    return dict(product_id=product,sku_id=sku,production_line=line,image_slot_id=slot,
                task_id=f'JOINT-R01-{product}-{slot}',run_id=f'JOINT-R01-{product}-{slot}-RUN-01')


def product_context(ctx):
    return {key:ctx[key] for key in ('product_id','sku_id','production_line','task_id','run_id')}


def scene_context(ctx,kind):
    return dict(ctx,image_set_id=f'JOINT-R01-{ctx["product_id"]}-IMAGESET') if kind=='CHARACTER' else ctx


def tags(product,kind):
    if kind=='COMPOSITION':return ['正斜侧视角','左侧留白'] if product=='HX57' else ['暖米色配色','构图']
    if kind=='LIGHTING':return ['中性','光影'] if product=='HX57' else ['窗光','光影']
    return TAGS[kind]


def style_tags(product):return ['中性','浅灰'] if product=='HX57' else ['暖色','窗光']


def read_or_block(operation,expected=()):
    try:
        value=operation()
    except Exception as error:
        code=getattr(error,'code',None)
        check(code in expected,f'Unexpected error {code}: {error}')
        return dict(status='BLOCKED',code=code)
    check(not expected,f'Expected {expected}, got a successful query')
    return value


def check_result(value,expected_context):
    check(value['status']=='OK' and value['task_context']==expected_context and value['production_authorized'] is False,value)


def canvas(width,height):return dict(width=width,height=height,view_box=[0,0,width,height])


def joint_order(product,line,slot):
    ctx=context(product,line,slot);sku=ctx['sku_id'];pieces=2 if slot=='SKU-02' else 1
    outcomes={};pending=[]
    value=read_or_block(lambda:query_product(**options('product'),product_id=product,sku_id=sku,task_context=product_context(ctx)),
                        ('SKU_UNKNOWN',) if product=='HX28' and line=='SKU' else ())
    if value['status']=='OK':
        check_result(value,product_context(ctx));check(value['product']['product_id']==product,value)
        if sku is not None:check(value['sku']['sku_id']==sku and value['sku']['packaging']['pieces_per_sales_unit']==pieces,value)
        outcomes['product']=dict(status='OK',product_id=product,sku_id=sku,sku_status=value['sku_status'],source_scope=value['evidence']['source_scope'])
        if value['sku_status']=='SOURCE_SKU_IDS_MISSING':pending.append('HX28_SELLER_SKU_ID_MISSING')
    else:
        outcomes['product']=value;pending.append(value['code'])

    value=read_or_block(lambda:query_product_assets(**options('photo'),product_id=product,sku_id=sku,task_context=ctx),
                        ('PRODUCT_ASSET_NO_MATCH',) if slot=='SKU-02' else ())
    if value['status']=='OK':
        check_result(value,ctx)
        for candidate in value['candidates']:
            check(candidate['product_id']==product and (sku is None or candidate['sku_id']==sku)
                  and digest(Path(candidate['file_path']))==candidate['sha256'],candidate)
        outcomes['photo']=dict(status='OK',assets=[dict(asset_id=row['asset_id'],version=row['version'],sha256=row['sha256'],
            use_status=row['use_status'],material_authorized=row['material_authorized']) for row in value['candidates']])
        if not any(row['material_authorized'] for row in value['candidates']):pending.append('PHOTO_USE_SCOPE_NOT_MATCHED')
    else:
        outcomes['photo']=value;pending.append(value['code'])

    value=query_template(**options('template'),task_context=ctx,canvas_ratio=canvas(1124,1960) if line=='DETAIL' else canvas(800,800),
                         pieces_per_sales_unit=pieces if line=='SKU' else None)
    check_result(value,ctx);chosen=value['selected']
    check(chosen['production_line']==line and chosen['module_scope']==slot,chosen)
    if line=='SKU':check(chosen['product_slot_count']==pieces,chosen)
    outcomes['template']=dict(status='OK',template_id=chosen['template_id'],version=chosen['version'],sha256=chosen['source_ref']['sha256'],
                              inspection_status=chosen['inspection_status'],use_status=chosen['use_status'])
    if chosen['inspection_status']!='DESCRIPTOR_INSPECTED':pending.append('TEMPLATE_DESCRIPTOR_REQUIRED')
    if chosen['use_status']!='MATERIAL_SCOPE_MATCH':pending.append('TEMPLATE_USE_SCOPE_NOT_MATCHED')

    style=query_style(**options('style'),task_context=ctx,required_tags=style_tags(product),required_uses=['lighting','tone'])
    check_result(style,ctx);ref=style['selected']['reference']
    check(style['selected']['asset_product_id']==product and ref['asset_id']==(HX57_STYLE if product=='HX57' else HX28_STYLE)
          and digest(Path(style['selected']['file_path']))==ref['sha256'],style)
    outcomes['style']=dict(status='OK',reference=ref,use_status=style['selected']['use_status'])
    pending.append('STYLE_CURRENT_TASK_SCOPE_PENDING')

    for kind in ('CHARACTER','ACTION','SCENE','ENVIRONMENT','COMPOSITION','LIGHTING'):
        current=scene_context(ctx,kind)
        value=read_or_block(lambda:query_scene_reference(**options('scene'),task_context=current,kind=kind,required_tags=tags(product,kind)),
                            ('CHARACTER_NO_MATCH',) if product=='HX57' and kind=='CHARACTER' else ())
        if value['status']=='OK':
            check_result(value,current);selected=value['selected']
            check(selected['asset_product_id']==product and digest(Path(selected['file_path']))==selected['reference']['sha256'],selected)
            if kind=='LIGHTING':check(selected['reference']==ref,'Lighting differs from selected style')
            outcomes[kind.lower()]=dict(status='OK',reference=selected['reference'],use_status=selected['use_status'])
            if selected['use_status']=='HISTORICAL_PLAN_ONLY':pending.append(kind+'_HISTORICAL_PLAN_ONLY')
            elif selected['use_status']=='REVIEW_REQUIRED' and kind!='LIGHTING':pending.append(kind+'_USE_SCOPE_PENDING')
        else:
            outcomes[kind.lower()]=value;pending.append(value['code'])
    return dict(task_context=ctx,outcomes=outcomes,all_references_read=all(row['status']=='OK' for row in outcomes.values()),
                pending=sorted(set(pending)),imagegen_calls=0,preconstraint_calls=0)


def worker(product,line):return [joint_order(product,line,slot) for slot in SLOTS[line]]


def reject(operation,code):
    result=read_or_block(operation,(code,));return result['code']


def blockers():
    hx57=context('HX57','MAIN','MAIN-01');hx28=context('HX28','MAIN','MAIN-01')
    style28=query_style(**options('style'),task_context=hx28,required_tags=style_tags('HX28'),required_uses=['lighting','tone'])['selected']['reference']
    action28=query_scene_reference(**options('scene'),task_context=hx28,kind='ACTION',required_tags=TAGS['ACTION'])['selected']['reference']
    return dict(
        cross_product_sku=reject(lambda:query_product(**options('product'),product_id='HX28',sku_id='HX57-M-1PC'),'SKU_PRODUCT_MISMATCH'),
        cross_product_photo=reject(lambda:query_product_assets(**options('photo'),product_id='HX28',task_context=hx28,asset_id=SQUARE),'PRODUCT_ASSET_NO_MATCH'),
        wrong_template_line=reject(lambda:query_template(**options('template'),task_context=dict(hx57,production_line='CAROUSEL'),canvas_ratio=canvas(800,800)),'TEMPLATE_QUERY_NO_MATCH'),
        wrong_template_quantity=reject(lambda:query_template(**options('template'),task_context=context('HX57','SKU','SKU-01'),canvas_ratio=canvas(800,800),pieces_per_sales_unit=2),'TEMPLATE_QUERY_NO_MATCH'),
        cross_product_style=reject(lambda:query_style(**options('style'),task_context=hx57,required_tags=style_tags('HX28'),required_uses=['lighting','tone'],expected_style=style28),'STYLE_NO_MATCH'),
        cross_product_action=reject(lambda:query_scene_reference(**options('scene'),task_context=hx57,kind='ACTION',required_tags=TAGS['ACTION'],expected_reference=action28),'SCENE_REFERENCE_NO_MATCH'),
        action_as_character=reject(lambda:query_scene_reference(**options('scene'),task_context=scene_context(hx28,'CHARACTER'),kind='CHARACTER',required_tags=TAGS['CHARACTER'],expected_reference=action28),'CHARACTER_NO_MATCH'),
        hx28_photo_material=reject(lambda:query_product_assets(**options('photo'),product_id='HX28',task_context=hx28,require_material=True),'PRODUCT_ASSET_USE_DENIED'),
        hx57_style_new_run_scope=reject(lambda:query_style(**options('style'),task_context=hx57,required_tags=style_tags('HX57'),required_uses=['lighting','tone'],require_offline_scope=True),'STYLE_SCOPE_REQUIRED'),
        historical_scene_use=reject(lambda:query_scene_reference(**options('scene'),task_context=hx28,kind='SCENE',required_tags=TAGS['SCENE'],require_current_scope=True),'SCENE_REFERENCE_SCOPE_REQUIRED'),
    )


def snapshot():
    folders=('01_商品与品牌资料库','02_产品素材库','03_人物与场景素材库','04_风格与视觉知识库','05_模板资源库')
    return {str(path.relative_to(SKELETON)):digest(path) for folder in folders for path in (SKELETON/folder).rglob('*') if path.is_file()}


def run():
    for relative,pin in CONFIGS.values():check(digest(SKELETON/relative)==pin,relative)
    before=snapshot()
    combinations=[(product,line) for product in ('HX57','HX28') for line in SLOTS]
    sequential=[item for product,line in combinations for item in worker(product,line)]
    flags=['-O'] if sys.flags.optimize else [];python=[sys.executable,'-B','-s',*flags,'-X','utf8']
    processes=[subprocess.Popen([*python,str(Path(__file__).resolve()),'worker',product,line],stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE,text=True,encoding='utf-8') for product,line in combinations]
    concurrent=[]
    for process in processes:
        out,err=process.communicate(timeout=180);check(process.returncode==0,err);concurrent.extend(json.loads(out))
    check(concurrent==sequential,'Parallel calls changed the selected references or blockers')
    result=dict(status='PASS_WITH_IDENTIFIED_GAPS',mode=sys.flags.optimize,orders=sequential,
        sequential_orders=len(sequential),concurrent_orders=len(concurrent),process_count=len(processes),
        concurrent_library_calls=sum(len(order['outcomes']) for order in concurrent),blocked=blockers(),
        library_unchanged=before==snapshot(),preconstraint_calls=0,imagegen_calls=0)
    check(result['library_unchanged'],'Actual library files changed')
    return result


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='worker':print(json.dumps(worker(sys.argv[2],sys.argv[3]),ensure_ascii=True))
    else:print(json.dumps(run(),ensure_ascii=True,indent=2))
