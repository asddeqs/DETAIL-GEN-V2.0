"""Provider-neutral detector boundary; no detector is registered by default."""
from typing import Any, Protocol


class Detector(Protocol):
    @property
    def descriptor(self) -> dict[str, str]:
        """Required id, version, code_sha256; source hash is provenance, not authorization."""
        ...

    def check(self, rule_id: str, snapshot: dict[str, Any],
              task_context: dict[str, Any], binding: dict[str, str]) -> dict[str, Any]:
        """Return status/code/reason/evidence plus image/asset/slot/context/profile bindings.

        snapshot.image_bytes is the exact decoded/hash-checked byte snapshot. The
        adapter must use those bytes, rather than reopening image_path. No claim of
        implementation is made by this structural typing protocol.
        """
        ...
