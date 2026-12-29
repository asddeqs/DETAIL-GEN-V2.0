"""Bounded private worker for the unmodified flat compiler package."""
import json
from hashlib import sha256
import subprocess
import sys

from .mapping import FROZEN, verify
from .registry import check, encode

# core, contracts and compiler are absolute imports in the frozen bundle.
# Do not change the application's import path or replace its loaded modules.
_CALL = """
import json, sys
sys.path.insert(0, sys.argv[1])
import compiler, contracts
ctx, slots = json.load(sys.stdin)
profile = contracts.load_profile('MAIN', 'zh')
print(json.dumps(compiler.compile_prompt(ctx, slots, profile), ensure_ascii=True))
"""


def _process_failure(context, code, *, timeout, returncode=None, stderr=b""):
    """Use the compiler result contract for a worker failure; never return prompt text."""
    return dict(
        **{key: context.get(key) for key in (
            "task_id", "product_id", "sku_id", "production_line",
            "image_slot_id", "module_id", "screen_id")},
        compile_status="BLOCKED", compiled_prompt="",
        compiled_prompt_sha256=sha256(b"").hexdigest(), missing_slots=[], warnings=[],
        slot_inputs={}, source_refs=[], source_sha256={}, variable_bindings=[],
        validation_errors=[dict(code=code, path="compiler_process")],
        error_class="COMPILER_PROCESS", retry_class="MANUAL_REVIEW",
        process=dict(status=code, timeout_seconds=timeout, exit_code=returncode,
                     stderr=(stderr or b"")[-2048:].decode("utf-8", errors="replace")))


def run_compiler_process(*, call, root, payload, context, timeout=60):
    """Run one worker, capture both streams and reap it on timeout or exit."""
    if type(timeout) not in (int, float) or not 0 < timeout <= 300:
        raise ValueError("PROMPT_COMPILER_TIMEOUT_INVALID")
    flags = ["-O"] if sys.flags.optimize else []
    command = [sys.executable, "-I", "-B", "-S", "-X", "utf8", *flags,
               "-c", call, str(root)]
    try:
        reply = subprocess.run(command, input=payload, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, check=False, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        # subprocess.run kills and waits for its direct child before raising.
        return _process_failure(context, "PROMPT_COMPILER_TIMEOUT", timeout=timeout,
                                stderr=error.stderr)
    except OSError:
        return _process_failure(context, "PROMPT_COMPILER_START_FAILED", timeout=timeout)
    if reply.returncode != 0:
        return _process_failure(context, "PROMPT_COMPILER_PROCESS_FAILED", timeout=timeout,
                                returncode=reply.returncode, stderr=reply.stderr)
    try:
        result = json.loads(reply.stdout)
        if (type(result) is not dict or result.get("compile_status") not in ("PASS", "WARNING", "FAIL", "BLOCKED")
                or type(result.get("compiled_prompt")) is not str
                or type(result.get("compiled_prompt_sha256")) is not str
                or not all(type(result.get(key)) is list for key in ("validation_errors", "warnings", "missing_slots"))):
            raise ValueError("Malformed compiler result")
    except (UnicodeDecodeError, ValueError):
        return _process_failure(context, "PROMPT_COMPILER_OUTPUT_INVALID", timeout=timeout,
                                returncode=reply.returncode, stderr=reply.stderr)
    return result


def compile_native(request):
    verify()
    result = run_compiler_process(call=_CALL, root=FROZEN,
        payload=encode([request["task_context"], request["slot_inputs"]]).encode("utf-8"),
        context=request["task_context"])
    check(result["compile_status"] == "PASS", "NATIVE " + str(result["validation_errors"] or result["warnings"]))
    return result