from ..registry import check, unique


def run(x, prior):
    include, exclude = [unique(x.get(k, [])) for k in ('elements','exclude')]
    check(not set(include) & set(exclude), 'SCENE_CONFLICT')
    check(all(type(t) is str and t.strip() for t in include+exclude), 'SCENE_ELEMENT')
    return dict(environment=dict(scene=x['scene'], elements=include, exclude=exclude))
