"""B01 M02 readiness inspection. No generation, approval writes or native execution.

This is an integration preparation gate, not a replacement PRE/POST validator.
Existing authority blockers remain blockers. RuntimeProfile/TaskPlan are reused
without changing their contracts or promoting TEST_ONLY to production authority.
"""
from pathlib import Path

from ecommerce_visual.adapters.legacy.detail.adapter import DetailAdapter
from ecommerce_visual.adapters.legacy.detail.native_read_bridge import NativeReadBridge
from ecommerce_visual.production.detail.runtime_profile import load_runtime_profile, build_task_plan


def inspect_m02_test(*, config_path, config_sha256, preparation_root, routing_root,
                     input_relative_path, input_sha256, module="M02_T01"):
    """Collect independent failures; never suppress a failed check as success.

    All file arguments are explicit. A module mismatch is rejected before I/O.
    Native bridge preflight checks pinned dependencies without importing them.
    """
    if module != "M02_T01":
        raise ValueError("B01_M02_ONLY")
    result = {
        "batch": "B01-M02", "module": module, "status": "BLOCKED",
        "test_only": True, "production_authorized": False,
        "native_execution": False, "model_calls": 0,
        "pre": "NOT_EXECUTED", "post": "NOT_EXECUTED",
        "svg": None, "png": None, "checks": {}, "blockers": [],
    }

    def attempt(name, action):
        try:
            value = action()
            result["checks"][name] = {"status": "RETURNED", "value": value}
            return value
        except Exception as exc:
            failure = {"check": name, "type": type(exc).__name__, "message": str(exc)}
            result["checks"][name] = {"status": "ERROR", **failure}
            result["blockers"].append(failure)
            return None

    attempt("migrated_source", DetailAdapter.verify_migrated_source)
    prep = Path(preparation_root).resolve()
    profile = attempt("runtime_profile", lambda: load_runtime_profile(
        config_path, sha256=config_sha256, preparation_root=prep, routing_root=routing_root))
    if profile is not None:
        # Replace non-serializable objects with explicit observations, retaining issues.
        result["checks"]["runtime_profile"]["value"] = {
            "profile_sha256": profile.profile_sha256,
            "config_status": profile.config_status,
            "issues": [vars(x) for x in profile.issues],
        }
        result["blockers"].extend({"check": "runtime_profile", **vars(x)} for x in profile.issues)
        plan = attempt("task_plan", lambda: build_task_plan(profile, [input_relative_path]))
        if plan is not None:
            result["checks"]["task_plan"]["value"] = {
                "status": plan.status, "plan_sha256": plan.plan_sha256,
                "native_contract_status": plan.native_contract_status,
            }
            result["blockers"].extend({"check": "task_plan", **vars(x)} for x in plan.blockers)
        native_root = profile.engine_root
        runtime = profile.runtime_root
    else:
        # Diagnostic only: never treat this conventional location as trusted routing.
        native_root = prep / "runtime_v1" / "engine"
        runtime = prep / "runtime_v1"
        result["checks"]["task_plan"] = {"status": "NOT_RUN_PROFILE_UNAVAILABLE"}

    bridge = attempt("native_bridge", lambda: NativeReadBridge(native_root).preflight())
    if bridge is not None:
        result["blockers"].extend({"check": "native_bridge", "message": b}
                                  for b in bridge["blockers"])
    inspection = attempt("task_inspection", lambda: DetailAdapter({"B01_RUNTIME": runtime}).inspect_task(
        module=module, logical_root="B01_RUNTIME", relative_path=input_relative_path, sha256=input_sha256))
    if inspection is not None:
        task = inspection["job"]["task"]
        if task.get("is_mock") is not True or inspection["binding"].get("mode") != "MOCK_TEST":
            result["blockers"].append({"check": "task_inspection", "message": "TEST_ONLY_REQUIRED"})
    # This batch intentionally supplies no native execution permission. Existing
    # TaskPlan cannot establish an authoritative native contract yet.
    result["blockers"].append({"check": "execution", "message": "NATIVE_PRE_POST_INTEGRATION_NOT_VERIFIED"})
    return result


if __name__ == "__main__":
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--config-sha256", required=True)
    parser.add_argument("--preparation-root", required=True, type=Path)
    parser.add_argument("--routing-root", required=True, type=Path)
    parser.add_argument("--input", required=True)
    parser.add_argument("--input-sha256", required=True)
    args = parser.parse_args()
    report = inspect_m02_test(config_path=args.config, config_sha256=args.config_sha256,
        preparation_root=args.preparation_root, routing_root=args.routing_root,
        input_relative_path=args.input, input_sha256=args.input_sha256)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(2)  # BLOCKED is never a successful integration exit code.
