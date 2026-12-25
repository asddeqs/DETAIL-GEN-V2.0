"""Routing responsibilities only. Schema, order and requiredness are read from R04.2.2."""
from pathlib import Path
from types import MappingProxyType
import hashlib
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[6]
DELIVERY = ROOT / "03_交付产物"
FROZEN = DELIVERY / "V2_PROMPT_COMPILER_R04_2_2/source"
PINS = MappingProxyType({
    "compiler.py": "5820a2b5f0612ec0febc3bf520b16e48f458a31f139022d01fd6038349e0d9ed",
    "contracts.py": "254aa41b715ac810b7031afee129ccd0476c8e03cd7f050eb8efca7ef7136ea9",
    "core.py": "123aad60b10f7efb8665f6926a958e64a317d25321936d90415b98edc5dfcfd0",
    "source_bindings.json": "130ad3b5dfca7647b0a44caf634b08900a927b648d3d922b3cb435a866dc4088",
    "profiles/MAIN/zh.json": "310d559f8a53b86547a6a1003a378994f9f49392d98e86b463feaf0fda7a34b0",
    "profiles/index.json": "dd0fa843957b7a0b64ff018e5f4e8244cb99a231794485fb1eec912b157aa14a",
})
STYLE, VISUAL, PRODUCT, PERSON, COPY, IMAGE, TEXT, FINAL = (
    'SLOT-' + key for key in ('STYLE_CONFIRMATION', 'VISUAL_PARAMETER', 'PRODUCT_CONSTRAINT',
    'CHARACTER_ACTION_CONSTRAINT', 'COPY_LAYOUT_CONSTRAINT', 'IMAGE_GENERATION',
    'TEXT_LAYER_GENERATION', 'FINAL_IMAGE_OUTPUT'))
OWNERS = MappingProxyType({
    STYLE: ('M07',), VISUAL: ('M07','M04','M06','M09'), PRODUCT: ('M02','M03','M09'),
    PERSON: ('M05','M09'), COPY: ('M08','M09'), IMAGE: ('M01','M03','M10'), TEXT: (), FINAL: ()
})


def verify():
    for name, pin in PINS.items():
        if hashlib.sha256((FROZEN/name).read_bytes()).hexdigest() != pin:
            raise ValueError("FROZEN_DRIFT " + name)
    native = json.loads((FROZEN/'resources/native/registry.json').read_bytes())
    if {s['slot_id'] for s in native['slots']} != set(OWNERS):
        raise ValueError('SLOT_DRIFT')


def load_profile(production_line, language="zh"):
    """Read one frozen compiler Profile in a private, bounded process."""
    if type(production_line) is not str or type(language) is not str:
        raise ValueError("PROMPT_PROFILE_SCOPE_INVALID")
    verify()
    call = """
import json, sys
sys.path.insert(0, sys.argv[1])
import contracts
try:
    profile = contracts.load_profile(sys.argv[2], sys.argv[3])
except contracts.InputError as error:
    print(json.dumps({"error": error.code}))
else:
    print(json.dumps({"profile": profile}, ensure_ascii=True))
"""
    flags = ["-O"] if sys.flags.optimize else []
    try:
        reply = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "-X", "utf8", *flags,
             "-c", call, str(FROZEN), production_line, language],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=30)
    except subprocess.TimeoutExpired as error:
        raise ValueError("PROMPT_PROFILE_LOAD_TIMEOUT") from error
    except subprocess.CalledProcessError as error:
        raise ValueError("PROMPT_PROFILE_LOAD_FAILED") from error
    result = json.loads(reply.stdout)
    if "error" in result:
        raise ValueError(result["error"])
    profile = result["profile"]
    if profile["production_line"] != production_line or profile["language"] != language:
        raise ValueError("PROMPT_PROFILE_SCOPE_MISMATCH")
    return profile


if __name__ == '__main__':
    verify()
    print(json.dumps(dict(OWNERS)))
