"""MCS-01 candidate identity boundary, not a production/approval contract.

Origin: company checkout c95c2b5; version 0.1.0. No host calls, READY
creation, Registry changes, template admission or DETAIL dependencies.
The frozen bytes are a content checksum, not proof of authorization.
"""
from dataclasses import dataclass
import hashlib
import json
import re


class TaskError(ValueError):
    def __init__(self, code, reason):
        self.code = code
        super().__init__(f"{code}: {reason}")


def _required(value, name):
    if type(value) is not str or not value.strip():
        raise TaskError("IDENTITY_MISSING", name)
    return value


@dataclass(frozen=True)
class TaskIdentity:
    product_id: str
    task_id: str
    run_id: str
    module: str
    slot: str
    sku_id: str | None = None

    def __post_init__(self):
        for name in ("product_id", "task_id", "run_id", "module", "slot"):
            _required(getattr(self, name), name)
        if self.module not in ("MAIN", "CAROUSEL", "SKU"):
            raise TaskError("MODULE_INVALID", self.module)
        valid = (self.slot == "MAIN-01" if self.module == "MAIN" else
                 self.slot in ("CAR-01", "CAR-02", "CAR-03", "CAR-04")
                 if self.module == "CAROUSEL" else
                 re.fullmatch(r"SKU-(?:0[1-9]|[1-9][0-9]+)", self.slot))
        if not valid:
            raise TaskError("SLOT_INVALID", self.slot)
        if self.module == "SKU":
            _required(self.sku_id, "sku_id")
        elif self.sku_id is not None:
            raise TaskError("SKU_BINDING_INVALID", "SKU identity on non-SKU task")

    def to_dict(self):
        return dict(vars(self))


def validate_batch(identities):
    """Validate identities without executing or coupling individual runs."""
    tasks, runs, slots = set(), set(), set()
    for item in identities:
        if not isinstance(item, TaskIdentity):
            raise TaskError("IDENTITY_INVALID", "Expected TaskIdentity")
        slot = (item.product_id, item.module, item.sku_id, item.slot)
        if item.task_id in tasks or item.run_id in runs or slot in slots:
            raise TaskError("IDENTITY_DUPLICATE", "Task, run or product slot reused")
        tasks.add(item.task_id)
        runs.add(item.run_id)
        slots.add(slot)


def _encode(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise TaskError("PAYLOAD_INVALID", str(exc)) from exc


@dataclass(frozen=True)
class FrozenTask:
    payload: bytes
    sha256: str

    def read(self):
        if hashlib.sha256(self.payload).hexdigest() != self.sha256:
            raise TaskError("FREEZE_CHANGED", "Frozen bytes differ from checksum")
        try:
            value = json.loads(self.payload)
            TaskIdentity(**value["identity"])
        except (ValueError, TypeError, KeyError) as exc:
            raise TaskError("FREEZE_INVALID", str(exc)) from exc
        return value


def freeze_candidate(identity, inputs):
    """Snapshot opaque inputs including original refs; never authorize them.

    Production callers must first supply separately verified READY, facts,
    Registry permissions and template admission. This candidate cannot issue
    an executable host request or assert those checks have passed.
    """
    if not isinstance(identity, TaskIdentity) or type(inputs) is not dict:
        raise TaskError("PAYLOAD_INVALID", "Identity and input object required")
    payload = _encode({"candidate_version": "mcs-identity/0.1.0",
                       "identity": identity.to_dict(), "inputs": inputs})
    return FrozenTask(payload, hashlib.sha256(payload).hexdigest())


def verify_return_identity(frozen, returned):
    """Correlation check only; does not authenticate a host or approve QA."""
    expected = frozen.read()["identity"]
    if type(returned) is not dict or returned.get("identity") != expected:
        raise TaskError("RETURN_IDENTITY_MISMATCH", "Full identity differs")
    if returned.get("frozen_sha256") != frozen.sha256:
        raise TaskError("RETURN_FREEZE_MISMATCH", "Result refers to another snapshot")
    return {"identity_match": True, "host_authenticated": False,
            "production_status": "BLOCKED"}
