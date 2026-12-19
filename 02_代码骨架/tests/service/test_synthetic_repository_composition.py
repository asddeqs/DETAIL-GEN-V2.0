"""Q01/Q42 actual approved repositories, only explicit synthetic sources/providers."""
from test_query_snapshot import QFixture
from ecommerce_visual.services.query_snapshot import MODE, assert_pins


class SyntheticRepositoryCompositionTests(QFixture):
    def test_Q01_actual_p1_p2_asset_and_provider_composition(self):
        self.setup_product(sku=True);ctx=self.context(sku=True,purpose='SIM_COLOR_REFERENCE')
        snapshot=self.make(records=[self.asset(sku_id='S1')],ctx=ctx);ev=snapshot.export_evidence()
        self.assertEqual(ev['test_layer'],'ACTUAL_COMPONENT_COMPOSITION');self.assertEqual(ev['mode'],MODE)
        self.assertIs(ev['production_ready'],False);self.assertEqual(ev['usable_total'],1)
        self.assertEqual(ev['input_bindings']['asset']['value']['assembly'],'ACTUAL_ASSET_C_WITH_FACTORY_READER_SYNTHETIC_DATA')
        self.assertEqual(ev['limitations']['color_applicability']['status'],'PINNED_SYNTHETIC_COLOR_COMPATIBLE')
        self.assertEqual(ev['limitations']['unverified_master_facts'],['packaging','size_or_spec'])
        self.assertEqual(ev['core_calls']['B:0']['authorization'],'NOT_EVALUATED')
        self.assertEqual(ev['product_evidence']['sku']['authorization'],'NOT_EVALUATED')
        self.assertEqual(self.usable(snapshot)['total'],1)

    def test_Q42_pins_evidence_and_count_layers(self):
        assert_pins();snapshot=self.make(records=[self.asset('A'),self.asset('B',permission='DENY')]);ev=snapshot.export_evidence()
        self.assertEqual(ev['candidate_total'],2);self.assertEqual(ev['decision_total'],2);self.assertEqual(ev['usable_total'],1)
        self.assertEqual(ev['decision_counts'],{'ALLOW':1,'DENY':1})
        self.assertTrue(ev['core_calls']);self.assertTrue(ev['input_bindings']['provider']['value']['raw_sha256'])
        self.assertTrue(ev['D'][0]['use_decisions'][0]['permission_result']['evidence'])
        self.assertFalse((self.root/'A.png').exists());self.assertFalse(ev['production_ready'])

    def test_C_query_pages_invalidate_on_config_change(self):
        snapshot=self.make();(self.root/'q_asset_device.json').write_bytes(b'{}')
        self.qerror('EVALUATION_INVALIDATED',lambda:self.usable(snapshot))
        self.assertTrue(snapshot.export_evidence()['invalidated'])
        self.assertFalse(snapshot.export_evidence()['production_ready'])
        self.capture_snapshot(snapshot,'C_config_invalidated')
