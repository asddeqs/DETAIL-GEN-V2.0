"""Read-only asset task entry point using the shared Registry intake."""

from ecommerce_visual.adapters.resources.library_refs import inspect_asset_ref
from ecommerce_visual.services.asset_registry_intake import open_asset_registry
from ecommerce_visual.services.asset_registry_preflight import RegistryPreflightError


def run_asset_task(*, library_id, asset_id, registry_file, registry_ref, device_config,
                   expected_config_sha256, expected_device_id, expected_registry_sha256=None,
                   legacy_trial=None):
    """Select the Registry route and return the existing adapter's inspection result."""
    if legacy_trial is not None and legacy_trial.asset_id != asset_id:
        raise RegistryPreflightError("LEGACY_TASK_ASSET_MISMATCH", "Task and conversion target different assets")
    intake = open_asset_registry(
        source_path=registry_file, registry_ref=registry_ref, device_config=device_config,
        expected_config_sha256=expected_config_sha256, expected_device_id=expected_device_id,
        expected_source_sha256=expected_registry_sha256, legacy_trial=legacy_trial,
    )
    return inspect_asset_ref(
        repository=intake.repository, library_id=library_id, asset_id=asset_id, verify_sha=True,
    )
