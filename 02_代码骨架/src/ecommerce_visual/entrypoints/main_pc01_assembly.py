"""Select the versioned PC01/P2 pairing for local MAIN review only."""

import json
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ecommerce_visual.production.candidates.mcs_identity import TaskError


PROFILE = "pc01-r09.4-p2-833acf-local-review/1"
ROOT = Path(__file__).resolve().parents[1]
CORE = "product_facts/core.py"
OLD_PIN = b"f7498af826f91fcc6ba5d342d3d5482c47b2324b54f39c6e5f447f7e22e069b3"
PINS = {
    CORE: "be74b02bc31b25b380ce2a6753747b2d1b14b5b8ae7435ce85995d6a7132d4bd",
    "product_facts/__init__.py": "fac31d412c31cf3146c9030a80fb4c9dd1110697307416407a93e8409937dc18",
    "repositories/product/repository.py": "833acf3477b1b91e7f989308dfa58a45a8b670af00a5254674b212d1839c81e4",
    "repositories/product/reader.py": "9c081a79408bc0e8dfe25db89299592fcd3bd0522d42eaec2a54c6e72d511002",
    "repositories/product/sku_source.py": "7e8dcac7213595e29d1215a3ab69a63eeae7768893ad3f30a1901db743117a81",
    "infrastructure/paths/path_resolver.py": "3cdb742de4971a8aca617f4fa2db17f411c2e85454d9c32e0ea8162a9263ca35",
    "schemas/asset/registry.v2.schema.json": "d0f64ec17e4e910eebcd4207b2ce2343f559ddba3d0037b04f357c7c2d240bc7",
}

_WORKER = """
import json
from pathlib import Path
import sys
sys.path[:0] = sys.argv[1:3]
from ecommerce_visual.product_facts import core
from ecommerce_visual.entrypoints.main_imagegen_daily import _read_pc01
from ecommerce_visual.production.candidates.mcs_identity import TaskError
if Path(core.__file__).resolve() != Path(sys.argv[1], 'ecommerce_visual/product_facts/core.py').resolve():
    raise RuntimeError('Isolated PC01 reader was not loaded')
try:
    reply = {'result': _read_pc01(json.load(sys.stdin), _fact_core=core)}
except TaskError as error:
    reply = {'code': error.code, 'message': str(error)}
print(json.dumps(reply, ensure_ascii=True))
"""


def read_with_local_assembly(host):
    """Read with exact candidate bytes without changing the process-wide PC01 pin."""
    if host["pc01_assembly"] != PROFILE or host["device_binding"].get("scope") != "SYNTHETIC_TEST_ONLY":
        raise TaskError("MAIN_PC01_ASSEMBLY_SCOPE_INVALID", "This PC01 pairing is enabled only for local review tests")

    with TemporaryDirectory(prefix="main-pc01-") as temporary:
        package = Path(temporary) / "ecommerce_visual"
        for relative_path, expected in PINS.items():
            raw = (ROOT / relative_path).read_bytes()
            if sha256(raw).hexdigest() != expected:
                raise TaskError("MAIN_PC01_ASSEMBLY_CHANGED", f"Expected reviewed source bytes for {relative_path}")
            if relative_path == CORE:
                if raw.count(OLD_PIN) != 1:
                    raise TaskError("MAIN_PC01_ASSEMBLY_CHANGED", "Expected exactly one repository pin")
                raw = raw.replace(OLD_PIN, PINS["repositories/product/repository.py"].encode("ascii"))
            target = package / relative_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        command = [sys.executable, "-B", "-s", "-X", "utf8"]
        if sys.flags.optimize:
            command.append("-O")
        execution = subprocess.run([*command, "-c", _WORKER, str(package.parent), str(ROOT.parent)],
            input=json.dumps(host, ensure_ascii=True), capture_output=True, encoding="utf-8", check=False)
    if execution.returncode:
        raise TaskError("MAIN_PC01_ASSEMBLY_FAILED", execution.stderr.strip() or "The local PC01 worker failed")
    reply = json.loads(execution.stdout)
    if "code" in reply:
        raise TaskError(reply["code"], reply["message"])
    return dict(reply["result"], pc01_assembly=PROFILE)
