from ..registry import check, validate


def run(x, prior):
    task = prior['M01']['task']
    rules = {}
    for row in x['rules']:
        validate(row, dict(rule_id='str',scope='str',target='str',text='str'))
        check(row['target'] in ('product','person','composition','scene','copy','task'), 'RULE_TARGET')
        check(row['scope'] in ('MAIN-01', task['task_id']) or row['scope'].startswith('edit/'), 'RULE_SCOPE')
        if row['scope'].startswith('edit/') and row['scope'] != 'edit/'+task.get('edit_scope',''):
            continue
        key = row['rule_id']
        check(key not in rules or rules[key]==row, 'RULE_CONFLICT')
        if row not in rules.values():
            rules[key] = row
    return dict(negative=list(rules.values()))
