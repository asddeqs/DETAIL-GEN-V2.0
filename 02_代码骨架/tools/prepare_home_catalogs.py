"""Prepare local catalog copies for a checkout without changing source pins."""
from pathlib import Path
import hashlib
import json
import os


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SKELETON = PROJECT_ROOT / "01_项目骨架"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def prepare():
    for catalog_path in sorted(SKELETON.rglob("catalog.*.json")):
        if catalog_path.name.endswith(".home.local.json"):
            continue
        catalog = read(catalog_path)
        config_ref = catalog.get("device_config")
        if not isinstance(config_ref, str):
            continue
        source = (catalog_path.parent / config_ref).resolve()
        config = read(source)
        pinned = hashlib.sha256(source.read_bytes()).hexdigest()
        pin_field = next((key for key in ("expected_config_sha256", "device_sha256") if key in catalog), None)
        if pin_field is None or catalog[pin_field] != pinned:
            raise ValueError(f"Catalog or device config pin mismatch: {catalog_path}")
        old_root = Path(config["roots"]["PROJECT_ROOT"])
        for key, value in config["roots"].items():
            config["roots"][key] = str(PROJECT_ROOT / Path(value).relative_to(old_root))
        local_config = source.with_name(source.stem + ".home.local.json")
        write(local_config, config)
        catalog["device_config"] = Path(os.path.relpath(local_config, catalog_path.parent)).as_posix()
        catalog[pin_field] = hashlib.sha256(local_config.read_bytes()).hexdigest()
        local_catalog = catalog_path.with_name(catalog_path.stem + ".home.local.json")
        write(local_catalog, catalog)
        print(local_catalog.relative_to(PROJECT_ROOT))


if __name__ == "__main__":
    prepare()
