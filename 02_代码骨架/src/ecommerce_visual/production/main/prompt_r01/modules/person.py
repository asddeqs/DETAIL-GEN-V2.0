from ..registry import check, validate


def run(x, prior):
    person = x['person']
    fields = 'audience pose limb_action hand_structure wearing_method person_product_relation anatomy_limits'
    validate(person, dict.fromkeys(fields.split(), 'str'))
    check(prior['M04']['display'].get('relation')==person['person_product_relation'], 'LOCKED_RELATION')
    return dict(person=person)
