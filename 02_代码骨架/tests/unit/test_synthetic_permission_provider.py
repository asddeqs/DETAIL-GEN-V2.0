"""Q1 provider foundation uses pinned synthetic files, no approval library."""
from copy import deepcopy
from dataclasses import asdict
from test_query_snapshot import QFixture
from ecommerce_visual.services.query_snapshot import MODE
from ecommerce_visual.services.synthetic_permission_provider import SyntheticPermissionProvider, required_facts, POLICY_VERSION


class PermissionFoundationTests(QFixture):
    def test_Q1_provider_explicit_binding(self):
        self.setup_product();self.setup_assets();ctx=self.context();provider=self.policy(ctx);binding=provider.binding()
        result=provider.evaluate(self.records[0],ctx,ctx['uses'][0],asdict(self.master_refs['master_0.json']),expected_binding=binding)
        self.assertEqual(result['decision'],'ALLOW');self.assertEqual(result['mode'],MODE);self.assertIs(result['production_ready'],False)
        binding['epoch']=999;self.assertNotEqual(provider.binding(),binding)

    def test_Q1_provider_missing_and_mismatched_evidence(self):
        self.setup_product();self.setup_assets();ctx=self.context();p=self.policy(ctx,grant_ids=[])
        self.assertEqual(p.evaluate(self.records[0],ctx,ctx['uses'][0],{},expected_binding=p.binding())['decision'],'INDETERMINATE')
        p=self.policy(ctx,mutate_rule=lambda r:r.update(record_digest='0'*64))
        self.assertEqual(p.evaluate(self.records[0],ctx,ctx['uses'][0],asdict(self.master_refs['master_0.json']),expected_binding=p.binding())['decision'],'BLOCKED')

    def test_Q1_policy_mode_and_epoch_pin(self):
        self.setup_product();self.setup_assets();ctx=self.context();p=self.policy(ctx)
        (self.root/'q_policy.json').write_bytes(b'{}');self.qerror('SOURCE_SHA_MISMATCH',p.binding)
        bad=self.ref('real_policy.json',dict(version=POLICY_VERSION,mode='REAL',epoch=0,rules=[]),POLICY_VERSION)
        self.qerror('POLICY_INVALID',lambda:SyntheticPermissionProvider.open(source_ref=bad,device_binding=self.binding))

    def test_Q1_requirement_minimum_not_caller_reducible(self):
        use=dict(role='REFERENCE',kind='PRODUCT_FACT',purpose='SIM_PACKAGE_FACT',object_id='O',required_master_facts=[])
        self.assertEqual(required_facts(use),{'packaging'})
        use['required_master_facts']=['size_or_spec'];self.assertEqual(required_facts(use),{'packaging','size_or_spec'})
