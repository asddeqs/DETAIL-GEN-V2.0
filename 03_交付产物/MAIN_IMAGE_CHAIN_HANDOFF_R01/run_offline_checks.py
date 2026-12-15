"""Run the MAIN handoff unit tests and synthetic local delivery from a checkout."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest


def main():
    package = Path(__file__).resolve().parent
    repo = package.parents[1]
    sys.path[:0] = [str(repo / "02_代码骨架/src"), str(package / "source"), str(package)]
    from verify_structure_delivery import exercise

    suite = unittest.defaultTestLoader.discover(str(package / "tests"), pattern="test_*.py")
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
        return 1
    with TemporaryDirectory(prefix="main-image-chain-smoke-") as directory:
        result = exercise(Path(directory).resolve())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
