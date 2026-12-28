"""P01 candidate binding. Explicit trusted pins are required, not approval itself."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import subprocess

FILES = ("api.py", "functions.py", "modules/template_io.py", "modules/image_fill.py",
         "modules/text_fill.py", "modules/composition.py", "modules/browser_render.py", "modules/png_output.py")
REQUIRED_ENV = {"python": "3.14.7", "pillow": "12.3.0", "freetype": "2.14.3", "raqm": False}

class BindingError(ValueError):
    def __init__(self, code, reason):
        self.code = code
        super().__init__(f"{code}: {reason}")

def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

@dataclass(frozen=True)
class RuntimeBinding:
    root: str
    python: str
    source_pins: tuple[tuple[str, str], ...]
    interpreter_sha256: str
    browser: str
    browser_sha256: str
    profile_json: str
    provenance: str
    version: str = "mcs-p01/0.1.0-candidate"

    def verify(self):
        root = Path(self.root)
        if not root.is_absolute() or not root.is_dir() or "portable_review" in root.parts:
            raise BindingError("RUNTIME_ROOT_INVALID", self.root)
        if not self.provenance.strip():
            raise BindingError("SOURCE_PROVENANCE_MISSING", "Trusted source record required")
        pins = dict(self.source_pins)
        if len(self.source_pins) != len(FILES) or set(pins) != set(FILES):
            raise BindingError("SOURCE_SET_INVALID", "Exactly eight engine source files required")
        for name in FILES:
            path = root / name
            if not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
                raise BindingError("SOURCE_MISSING_OR_ESCAPE", name)
            data = path.read_bytes()
            if b"DEVICE_PATH_REMOVED" in data:
                raise BindingError("DERIVATIVE_SOURCE_REJECTED", name)
            if hashlib.sha256(data).hexdigest() != pins[name]:
                raise BindingError("SOURCE_SHA_MISMATCH", name)
        for path, digest, label in ((self.python, self.interpreter_sha256, "PYTHON"),
                                    (self.browser, self.browser_sha256, "BROWSER")):
            if not Path(path).is_absolute() or not Path(path).is_file():
                raise BindingError(label + "_MISSING", path)
            if sha(path) != digest:
                raise BindingError(label + "_SHA_MISMATCH", path)
        try:
            profile = json.loads(self.profile_json)
        except ValueError as exc:
            raise BindingError("PROFILE_INVALID", str(exc)) from exc
        if (profile.get("browser_executable") != self.browser
                or profile.get("browser_sha256") != self.browser_sha256):
            raise BindingError("PROFILE_BROWSER_MISMATCH", "Profile must bind the pinned browser")
        probe = "import sys,json,PIL; from PIL import features; print(json.dumps(dict(python='.'.join(map(str,sys.version_info[:3])),pillow=PIL.__version__,freetype=features.version_module('freetype2'),raqm=features.check_feature('raqm'))))"
        try:
            result = subprocess.run([self.python, "-I", "-B", "-c", probe], cwd=root,
                                    capture_output=True, text=True, encoding="utf-8", timeout=30)
            observed = json.loads(result.stdout) if result.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            raise BindingError("ENVIRONMENT_PROBE_FAILED", str(exc)) from exc
        if observed != REQUIRED_ENV:
            raise BindingError("ENVIRONMENT_MISMATCH", repr(observed))
        return {"binding_version": self.version, "source_pins": pins,
                "environment": observed, "profile": profile, "provenance": self.provenance}
