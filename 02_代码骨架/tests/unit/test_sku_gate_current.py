"""Run the original SKU label assertions against the current pinned PC01 pair."""
from unittest.mock import patch

import test_sku_gate_r02_1 as legacy
from ecommerce_visual.product_facts import core_r09_5 as core
from ecommerce_visual.product_facts.task_facts_r03 import TaskFactRequirements


class CurrentSalesLabelCases(legacy.SalesLabelCases):
    def reader(self, repo=None):
        repo = repo or self.repo()
        return core.ProductFactReader.open(repository=repo, device_binding=self.binding), repo

    def read(self, fields=None, repo=None, **kwargs):
        reader, repo = self.reader(repo)
        return reader.read("P", fields=fields or (core.FactField("color", "/color"),),
                           expected_snapshot_id=repo.snapshot_id, **kwargs)

    def decide(self, *args, **kwargs):
        # Select the real R03 gate for the inherited assertions. The original
        # test expectations, review files and both versions' pins stay intact.
        with patch.object(legacy.existing, "Gate", new=TaskFactRequirements):
            return super().decide(*args, **kwargs)
