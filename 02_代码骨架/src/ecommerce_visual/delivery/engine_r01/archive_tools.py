"""Parameterized adaptation of the migration baseline ZIP verification algorithm."""
import hashlib
from pathlib import Path
import stat
import zipfile
from .legacy_files import BaselineError, relative_name


def build_zip(path, root, records):
    # Explicit whitelist; never recurse arbitrary directories into the archive.
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for record in records:
            name = relative_name(record["path"])
            archive.write(Path(root) / name, name)


def verify_zip(path, records):
    names = [relative_name(r["path"]) for r in records]
    if len(names) != len(set(n.casefold() for n in names)):
        raise BaselineError("ZIP_EXPECTED_LIST_DUPLICATE")
    expected = {r["path"]: r for r in records}
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        actual = [relative_name(i.filename) for i in infos]
        if actual != names or len(actual) != len(set(n.casefold() for n in actual)):
            raise BaselineError("ZIP_INVENTORY_OR_ORDER_MISMATCH")
        for info in infos:
            record = expected[info.filename]
            if info.orig_filename != info.filename or stat.S_ISLNK(info.external_attr >> 16):
                raise BaselineError("ZIP_UNSAFE_MEMBER")
            if info.file_size != record["bytes"]:
                raise BaselineError("ZIP_MEMBER_SIZE_MISMATCH")
        if archive.testzip() is not None:
            raise BaselineError("ZIP_CRC_MISMATCH")
        for record in records:
            raw = archive.read(record["path"])
            if hashlib.sha256(raw).hexdigest() != record["sha256"] or len(raw) != record["bytes"]:
                raise BaselineError("ZIP_MEMBER_SHA_MISMATCH: " + record["path"])
    return {"crc_verified": True, "member_sha_verified": True, "member_count": len(records)}
