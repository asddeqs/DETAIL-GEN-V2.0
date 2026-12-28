"""Build a local, offline M02 interpreter from verified official downloads.

No system installation, PATH/registry change, package resolution or version
relaxation. Download provenance is recorded separately; archives are pinned.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import zipfile

PYTHON_FILE = "python-3.14.7-embed-amd64.zip"
PYTHON_SHA = "d297e5ff019966817ad8502465176139f2d3d840fa4ed84b13bed399a6ab1f15"
PILLOW_FILE = "pillow-12.3.0-cp314-cp314-win_amd64.whl"
PILLOW_SHA = "fdafc9cce40277e0f7a0feabce0ee50dd2fa1800f3b38015e51296b5e814048d"


def verify(path, expected):
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("DOWNLOAD_SHA_MISMATCH: " + Path(path).name)


def unpack(archive, target):
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        if len(names) != len(set(names)):
            raise ValueError("DUPLICATE_ARCHIVE_MEMBER")
        for name in names:
            p = PurePosixPath(name)
            if p.is_absolute() or ".." in p.parts or "\\" in name or ":" in name:
                raise ValueError("UNSAFE_ARCHIVE_MEMBER")
        for entry in z.infolist():
            path = target / entry.filename
            if entry.is_dir():
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as stream:
                    stream.write(z.read(entry))


def build(downloads, target):
    downloads, target = Path(downloads).resolve(), Path(target).resolve()
    if target.exists():
        raise ValueError("NEW_ENVIRONMENT_REQUIRED")
    verify(downloads / PYTHON_FILE, PYTHON_SHA)
    verify(downloads / PILLOW_FILE, PILLOW_SHA)
    # Input archive trust has been established before any binary is executed.
    target.mkdir(parents=True)
    unpack(downloads / PYTHON_FILE, target)
    unpack(downloads / PILLOW_FILE, target / "Lib/site-packages")
    # Only this new portable environment is configured. Global paths and user
    # site remain outside the explicit search list.
    (target / "python314._pth").write_text(
        "python314.zip\n.\nLib/site-packages\nimport site\n", encoding="utf-8")
    code = ("import sys,json,importlib.metadata; from PIL import Image; "
            "print(json.dumps({'python':'.'.join(map(str,sys.version_info[:3])),"
            "'pillow':importlib.metadata.version('Pillow'), 'bytecode_disabled':sys.dont_write_bytecode,"
            "'isolated':bool(sys.flags.isolated),'image_import':True}))")
    run = subprocess.run([str(target / "python.exe"), "-B", "-c", code],
                         capture_output=True, text=True, timeout=45, check=True)
    observation = json.loads(run.stdout)
    if observation["python"] != "3.14.7" or observation["pillow"] != "12.3.0":
        raise ValueError("ENVIRONMENT_VERSION_MISMATCH")
    observation.update(python_archive_sha256=PYTHON_SHA, pillow_wheel_sha256=PILLOW_SHA,
                       python_executable_sha256=hashlib.sha256((target / "python.exe").read_bytes()).hexdigest(),
                       scope="M02_TEST_ONLY", production_authorized=False)
    with (target / "environment.json").open("x", encoding="utf-8") as stream:
        json.dump(observation, stream, indent=2)
    return observation


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--downloads", required=True, type=Path)
    parser.add_argument("--target", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.downloads, args.target), indent=2))
