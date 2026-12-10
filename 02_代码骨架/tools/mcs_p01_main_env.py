"""Build MAIN-only candidate environment from pinned archives and wheels.

Never imports the engine, launches a browser or changes existing environments.
Candidate reproducibility lock is not the missing original dependency lock.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import zipfile

PYTHON_SHA = "d297e5ff019966817ad8502465176139f2d3d840fa4ed84b13bed399a6ab1f15"
WHEELS = {
    "pillow-12.3.0-cp314-cp314-win_amd64.whl": ("pillow==12.3.0", "fdafc9cce40277e0f7a0feabce0ee50dd2fa1800f3b38015e51296b5e814048d"),
    "greenlet-3.5.6-cp314-cp314-win_amd64.whl": ("greenlet==3.5.6", "f8f0bd690e1a41294ac87905e8121c81a3761ec2583c768f13467428606c8c7a"),
    "playwright-1.65.3-py3-none-win_amd64.whl": ("playwright==1.65.3", "679ef01e2b5af0d46338945614abb1d9243bba6c89a541ea1683140f25582cb4"),
}

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()

def build(args):
    target=args.target.resolve(); evidence=args.evidence_dir.resolve()
    if target.exists() or evidence.is_relative_to(target):
        raise ValueError("NEW_INDEPENDENT_TARGET_REQUIRED")
    if digest(args.python_archive)!=PYTHON_SHA:
        raise ValueError("PYTHON_ARCHIVE_SHA_MISMATCH")
    for name,(_,sha) in WHEELS.items():
        if digest(args.wheel_dir/name)!=sha:
            raise ValueError("WHEEL_SHA_MISMATCH: "+name)
    evidence.mkdir(parents=True,exist_ok=True)
    lock=evidence/"candidate_requirements.lock"
    lock.write_text("# CANDIDATE, not original lock. pyee is not a dependency of this pinned set.\n"+
                    "".join(f"{spec} --hash=sha256:{sha}\n" for spec,sha in WHEELS.values()),encoding="utf-8")
    with zipfile.ZipFile(args.python_archive) as z:
        for info in z.infolist():
            rel=PurePosixPath(info.filename)
            if rel.is_absolute() or ".." in rel.parts or ":" in info.filename or "\\" in info.filename:
                raise ValueError("UNSAFE_ARCHIVE_MEMBER")
        target.mkdir(parents=True)
        z.extractall(target)
    (target/"python314._pth").write_text("python314.zip\n.\nLib/site-packages\nimport site\n",encoding="utf-8")
    command=[str(args.installer_python),"-B","-m","pip","--python",str(target/"python.exe"),
        "--isolated","--disable-pip-version-check","--no-input","install","--no-index",
        "--no-cache-dir","--only-binary=:all:","--no-deps","--require-hashes",
        "--find-links",str(args.wheel_dir),"-r",str(lock)]
    result=subprocess.run(command,capture_output=True,text=True,encoding="utf-8",timeout=120)
    (evidence/"install.stdout.txt").write_text(result.stdout,encoding="utf-8")
    (evidence/"install.stderr.txt").write_text(result.stderr,encoding="utf-8")
    record={"candidate_only":True,"original_lock_found":False,"python_archive_sha256":PYTHON_SHA,
            "wheel_pins":WHEELS,"command":command,"exit_code":result.returncode,
            "target":str(target),"existing_environment_modified":False,
            "pyee_decision":"NOT_REQUIRED_BY_PINNED_OFFICIAL_METADATA; no guessed version"}
    (evidence/"build_record.local.json").write_text(json.dumps(record,indent=2),encoding="utf-8")
    if result.returncode:
        raise RuntimeError("OFFLINE_INSTALL_FAILED; see installer evidence")
    return record

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--python-archive",type=Path,required=True)
    p.add_argument("--wheel-dir",type=Path,required=True)
    p.add_argument("--target",type=Path,required=True)
    p.add_argument("--installer-python",type=Path,required=True)
    p.add_argument("--evidence-dir",type=Path,required=True)
    print(json.dumps(build(p.parse_args())))
