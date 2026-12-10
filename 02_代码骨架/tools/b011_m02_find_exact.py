"""B01.1: find and copy only byte-identical missing M02 dependencies.

Read-only searches of explicit roots, including ZIP members. Does not rebuild
redacted originals, normalize bytes, execute dependencies or change authority.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import zipfile


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def find_exact(inventory, search_roots, output):
    output = Path(output).resolve()
    if output.exists():
        raise ValueError("NEW_OUTPUT_REQUIRED")
    records = json.loads(Path(inventory).read_text("utf-8"))["copies"]
    targets = {}
    for row in records:
        if row["status"] == "EXACT_COPY":
            continue
        relative = PurePosixPath(row["destination"]).relative_to("review_only")
        if relative.is_absolute() or ".." in relative.parts or ":" in str(relative):
            raise ValueError("UNSAFE_TARGET")
        targets[str(relative)] = {"expected_sha256": row["expected_original_sha256"],
                                  "matches": []}
    names = {PurePosixPath(k).name for k in targets}
    folded_names = {name.casefold() for name in names}
    hashes = {r["expected_sha256"] for r in targets.values()}
    roots = [Path(r).resolve() for r in search_roots]
    command = ["rg", "--files", "--hidden", "--no-ignore"]
    for name in sorted(names | {"*.zip"} | {h + "*" for h in hashes}):
        command.extend(["--iglob", name])
    command.extend(str(r) for r in roots)
    scan = subprocess.run(command, capture_output=True)
    candidates = scan.stdout.decode("utf-8").splitlines()
    errors = []
    archive_count = file_count = member_count = 0
    recovered = {}

    def check(raw, source):
        h = digest(raw)
        for target, row in targets.items():
            if h == row["expected_sha256"]:
                row["matches"].append(source)
                recovered.setdefault(target, raw)

    for name in candidates:
        path = Path(name)
        try:
            if path.suffix.lower() == ".zip":
                archive_count += 1
                with zipfile.ZipFile(path) as z:
                    for member in z.infolist():
                        member_path = PurePosixPath(member.filename.replace("\\", "/"))
                        if (member_path.name.casefold() in folded_names
                                or member_path.stem.casefold() in hashes):
                            member_count += 1
                            check(z.read(member), {"file": str(path), "member": member.filename})
            else:
                file_count += 1
                check(path.read_bytes(), {"file": str(path)})
        except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as exc:
            errors.append({"file": str(path), "type": type(exc).__name__, "message": str(exc)})
    output.mkdir(parents=True)
    for target, raw in recovered.items():
        destination = output / "exact" / target
        if not destination.resolve().is_relative_to(output):
            raise ValueError("OUTPUT_ESCAPE")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(raw)
        if digest(destination.read_bytes()) != targets[target]["expected_sha256"]:
            raise ValueError("COPY_SHA_MISMATCH")
    report = {"roots": [str(r) for r in roots], "rg_exit": scan.returncode,
              "rg_stderr": scan.stderr.decode("utf-8", errors="replace"),
              "files_hashed": file_count, "archives_opened": archive_count,
              "archive_members_hashed": member_count, "errors": errors,
              "targets": targets, "recovered_count": len(recovered),
              "search_complete": scan.returncode in (0, 1) and not errors and not scan.stderr,
              "production_authorized": False}
    with (output / "search.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--search-root", required=True, action="append", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = find_exact(args.inventory, args.search_root, args.output)
    print(json.dumps({k: report[k] for k in ("files_hashed", "archives_opened",
        "archive_members_hashed", "recovered_count", "search_complete")}, ensure_ascii=False))
