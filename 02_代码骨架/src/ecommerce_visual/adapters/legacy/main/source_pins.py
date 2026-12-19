"""B1: read-only pins for reviewed V1 assets; never import V1 code.

The source and SVG roots are separate arguments. SVG paths retain their
reviewed ``templates/`` prefix, so the original V1 tree can serve as both
roots. Font paths are relative to a separately supplied font directory.
This is a static byte check, not a guarantee against later file changes.
"""

from dataclasses import dataclass
import hashlib
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Literal


@dataclass(frozen=True, slots=True)
class AssetPin:
    asset_id: str
    root_kind: Literal["source", "svg", "font"]
    relative_path: str
    expected_sha256: str


SOURCE_PINS = (
    AssetPin("source:api.py", "source", "api.py", "e0c630c2624b2bc682c42457af7c942b8e331a37750812a099fddaf6040684ee"),
    AssetPin("source:functions.py", "source", "functions.py", "bd8378b67914d35f45f6a50879d48f71436a86e4da6accba318be085defd0b30"),
    AssetPin("source:modules/template_io.py", "source", "modules/template_io.py", "c0f1e4fd3b9b29df1fe417e4b27c4988c1b20d08d4341a9b3d767bf252727bba"),
    AssetPin("source:modules/image_fill.py", "source", "modules/image_fill.py", "47d124a4726ff42c14bc3229bbeff15daf408f68f572be1947cf4bc1e673297b"),
    AssetPin("source:modules/text_fill.py", "source", "modules/text_fill.py", "abd732501cf1e498eff897ecfe5cd712320d2278ee82bd6037b16abfa207b309"),
    AssetPin("source:modules/composition.py", "source", "modules/composition.py", "d97b3ce0f76eeaab00ac86c2c087830e8f97d1524f3810b4917795fce52e8b57"),
    AssetPin("source:modules/browser_render.py", "source", "modules/browser_render.py", "2b0aaf75314c808bea812790aba0723e020ba380021d14a4c047497a2d77dc1d"),
    AssetPin("source:modules/png_output.py", "source", "modules/png_output.py", "e6398e03714190a480ecf4f0268da6f8c9c2320e5ecb0a26b63921a10fead30d"),
    AssetPin("svg:MAIN-01", "svg", "templates/main/MAIN-01.svg", "fba74134f4cc62cffe98116b6fbe5089c81d8c54ef0f4d1c8e7ae7b3df42b488"),
    AssetPin("svg:CAR-01", "svg", "templates/carousel/CAR-01.svg", "1fb9384b5216a11de54e90159eaf00ee2268ab649030176ef47de0db88ab84c2"),
    AssetPin("svg:CAR-02", "svg", "templates/carousel/CAR-02.svg", "2cf052af4db79327c88211d07272d16dd16839e72b4702830929320de897002b"),
    AssetPin("svg:CAR-03", "svg", "templates/carousel/CAR-03.svg", "a09eeea534a39dc6ec3ce61f1ebdc248e369eb48e6692a21eb0049c62165a1bf"),
    AssetPin("svg:CAR-04", "svg", "templates/carousel/CAR-04.svg", "bfbdc5aadbec445955888c9c5241cac9f55dbae490bbf01a2efca20c834eb203"),
    AssetPin("font:regular", "font", "HarmonyOS_Sans_SC_Regular.ttf", "297b088424be212207df2ce8b98e335468b782aa6b96832af0b8b773d711e2b1"),
    AssetPin("font:bold", "font", "HarmonyOS_Sans_SC_Bold.ttf", "43a424b85e47fb53a17b3b32026a71801f86f8e022ca6798d186b47d39fa5f01"),
    AssetPin("font:license", "font", "LICENSE.txt", "b2ffec0e6269ee41c3b5fc0345ab37600b46d66ebea6c9c58ff37f517bdfa164"),
)


@dataclass(frozen=True, slots=True)
class VerificationResult:
    asset_id: str
    relative_path: str
    expected_sha256: str
    actual_sha256: str | None
    status: Literal["PASS", "SHA_MISMATCH", "MISSING", "PATH_ESCAPE", "READ_ERROR"]


@dataclass(frozen=True, slots=True)
class VerificationReport:
    results: tuple[VerificationResult, ...]

    @property
    def status(self) -> str:
        return "PASS" if len(self.results) == 16 and all(
            item.status == "PASS" for item in self.results
        ) else "BLOCKED"


def _contained_path(root: Path, relative_path: str) -> Path:
    """Reject absolute paths, traversal and resolved symlink/junction escapes."""
    posix = PurePosixPath(relative_path)
    windows = PureWindowsPath(relative_path)
    if (not relative_path or posix.is_absolute() or windows.drive
            or windows.root or "\\" in relative_path or ":" in relative_path
            or ".." in posix.parts):
        raise ValueError("PATH_ESCAPE")
    resolved_root = root.resolve()
    candidate = (resolved_root / relative_path).resolve()
    if not candidate.is_relative_to(resolved_root):
        raise ValueError("PATH_ESCAPE")
    return candidate


def verify_asset(pin: AssetPin, root: str | Path) -> VerificationResult:
    """Read one file and compare its digest with the supplied immutable pin."""
    actual = None
    try:
        candidate = _contained_path(Path(root), pin.relative_path)
        with candidate.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        status = "PASS" if actual == pin.expected_sha256 else "SHA_MISMATCH"
    except ValueError:
        status = "PATH_ESCAPE"
    except FileNotFoundError:
        status = "MISSING"
    except (OSError, RuntimeError):
        status = "READ_ERROR"
    return VerificationResult(
        pin.asset_id, pin.relative_path, pin.expected_sha256, actual, status,
    )


def verify_sources(*, source_root: str | Path, svg_root: str | Path,
                   font_root: str | Path) -> VerificationReport:
    """Verify all 16 fixed pins without short-circuiting on individual failures."""
    roots = {"source": source_root, "svg": svg_root, "font": font_root}
    return VerificationReport(tuple(
        verify_asset(pin, roots[pin.root_kind]) for pin in SOURCE_PINS
    ))
