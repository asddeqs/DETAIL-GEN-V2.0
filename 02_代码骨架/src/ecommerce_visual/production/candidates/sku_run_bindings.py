"""Host-provided SKU assignments for one synthetic batch."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import re

from .mcs_identity import TaskError, TaskIdentity, validate_batch


@dataclass(frozen=True)
class SkuStyleAssignment:
    asset_id: str
    version: str
    sha256: str
    production_lines: tuple[str, ...]

    def __post_init__(self):
        if (not all(type(value) is str and value.strip() for value in (self.asset_id, self.version))
                or type(self.sha256) is not str or re.fullmatch(r"[0-9a-f]{64}", self.sha256) is None):
            raise TaskError("SKU_STYLE_REFERENCE_REQUIRED", "Expected an exact style ID, version and SHA256")
        if (type(self.production_lines) is not tuple
                or any(line not in ("MAIN", "CAROUSEL", "SKU") for line in self.production_lines)
                or "SKU" not in self.production_lines):
            raise TaskError("SKU_STYLE_SCOPE_REQUIRED", "Style assignment must include SKU")

    def reference(self):
        return {"asset_id": self.asset_id, "version": self.version, "sha256": self.sha256}

@dataclass(frozen=True, init=False)
class SkuRunBindings:
    """Keep the assigned identities separate from the identities on requests."""

    _assignments: tuple[TaskIdentity, ...]
    _styles: tuple[tuple[str, SkuStyleAssignment], ...]

    def __init__(
        self, assignments: Iterable[TaskIdentity], *,
        styles: Mapping[str, SkuStyleAssignment] | None = None,
    ):
        identities = tuple(assignments)
        if not identities or any(type(item) is not TaskIdentity or item.module != "SKU"
                                 for item in identities):
            raise TaskError("SKU_ASSIGNMENTS_REQUIRED", "Expected a nonempty batch of SKU assignments")
        validate_batch(identities)
        entries = tuple(styles.items()) if styles is not None else ()
        runs = {identity.run_id for identity in identities}
        if any(run not in runs or type(style) is not SkuStyleAssignment for run, style in entries):
            raise TaskError("SKU_STYLE_ASSIGNMENT_INVALID", "Style assignments must identify an assigned SKU run")
        object.__setattr__(self, "_assignments", identities)
        object.__setattr__(self, "_styles", entries)

    def resolve(self, requested: TaskIdentity) -> TaskIdentity:
        if type(requested) is not TaskIdentity or requested.module != "SKU":
            raise TaskError("SKU_IDENTITY_REQUIRED", "Expected a SKU task identity")
        for assigned in self._assignments:
            if assigned.run_id == requested.run_id:
                if assigned != requested:
                    raise TaskError("SKU_RUN_BINDING_MISMATCH", "Request differs from the assigned SKU run")
                return assigned
        raise TaskError("SKU_RUN_UNASSIGNED", "Run is outside the assigned SKU batch")

    def style_for(self, requested: TaskIdentity) -> SkuStyleAssignment:
        assigned = self.resolve(requested)
        for run_id, style in self._styles:
            if run_id == assigned.run_id:
                return style
        raise TaskError("SKU_STYLE_REFERENCE_REQUIRED", "No style reference was assigned to this Run")
