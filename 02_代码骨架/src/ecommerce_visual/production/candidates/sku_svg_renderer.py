"""Local SVG rasterization for the synthetic SKU render route."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import subprocess

from .mcs_identity import FrozenTask, TaskError


_RENDER = """
const fs = require('fs');
const { Resvg } = require(process.argv[1]);
const svg = fs.readFileSync(0);
const png = new Resvg(svg, {font: {loadSystemFonts: false}}).render().asPng();
process.stdout.write(png);
"""


@dataclass(frozen=True)
class SkuSvgRenderer:
    """Use a host-configured Node and local resvg package with the frozen SVG bytes."""

    node: Path
    resvg: Path
    timeout_seconds: float = 30

    def __call__(self, frozen: FrozenTask, svg: bytes) -> dict:
        request = frozen.read()
        inputs = request["inputs"]
        if request["identity"]["module"] != "SKU" or inputs.get("mode") != "SYNTHETIC_TEST_ONLY":
            raise TaskError("SKU_RENDER_SCOPE_INVALID", "Expected a synthetic SKU render request")
        if type(svg) is not bytes or sha256(svg).hexdigest() != inputs.get("template_sha256"):
            raise TaskError("SKU_RENDER_TEMPLATE_MISMATCH", "SVG bytes differ from the frozen template")
        if not (self.node.is_absolute() and self.node.is_file()
                and self.resvg.is_absolute() and self.resvg.is_dir()):
            raise TaskError("SKU_RENDERER_UNAVAILABLE", "Configure local Node and resvg paths")

        try:
            result = subprocess.run(
                [str(self.node), "-e", _RENDER, str(self.resvg)],
                input=svg, capture_output=True, check=True, timeout=self.timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise TaskError("SKU_RENDER_TIMEOUT", "Local SVG rendering timed out") from exc
        except subprocess.CalledProcessError as exc:
            detail = exc.stderr.decode("utf-8", errors="replace").strip()[-600:]
            raise TaskError("SKU_RENDER_FAILED", detail or f"Renderer exited with code {exc.returncode}") from exc
        except OSError as exc:
            raise TaskError("SKU_RENDERER_UNAVAILABLE", "Could not start the local renderer") from exc
        return {
            "identity": request["identity"],
            "frozen_sha256": frozen.sha256,
            "png": result.stdout,
        }
