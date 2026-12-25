from ..registry import check, unique


FOCUS = {
    'ordinary':'展示完整商品和识别特征', 'wear':'展示穿戴接触与遮挡关系',
    'structure':'展示指定部件及连接关系', 'material':'展示已核实的材质纹理',
    'color':'保持商品原色，区分环境色和商品色', 'function':'展示已核实的使用方式',
    'multi':'突出首要特征，按已核顺序展示其余特征', 'still':'纯静物，不出现人物或文案',
    'marketing':'主体清晰，为锁定文字区域留白',
}


def run(x, prior):
    facts = prior['M02']['facts']
    check(x['emphasis'] and set(x['emphasis']) <= set(facts['key_structures']), 'UNKNOWN_PART')
    check(any('structure' in r['inherit'] for r in prior['M03']['references']), 'STRUCTURE_SCOPE')
    return dict(display=dict(x, emphasis=unique(x['emphasis']), focus=FOCUS[prior['M01']['task']['scenario']]))
