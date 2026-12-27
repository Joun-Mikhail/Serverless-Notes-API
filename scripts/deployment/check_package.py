#!/usr/bin/env python3
"""Check a Lambda package before it is deployed.

    python scripts/deployment/check_package.py build/function.zip

Every file of backend/src must be in the zip, and every handler named in the template must
import from the unpacked zip and be callable. The import runs in a new interpreter that sees
only the unpacked folder and the installed libraries, not the source tree.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# The module must come from the unpacked folder: an installed copy of the source would
# otherwise hide a package without the code.
_IMPORT = """
import importlib, pathlib, sys
folder = pathlib.Path(sys.argv[1]).resolve()
sys.path.insert(0, str(folder))
module = importlib.import_module(sys.argv[2])
assert pathlib.Path(module.__file__).resolve().is_relative_to(folder), "not from the package"
assert callable(getattr(module, sys.argv[3]))
"""


def _sources(folder: Path) -> dict[str, Path]:
    return {
        path.relative_to(folder).as_posix(): path
        for path in sorted(folder.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    }


def build_package(source: Path, target: Path) -> Path:
    """Zip `source` with fixed time stamps, so the same code gives the same file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, path in _sources(source).items():
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            archive.writestr(info, path.read_bytes(), zipfile.ZIP_DEFLATED)
    return target


def handlers_of(template: Path) -> list[str]:
    return re.findall(r"^\s+Handler:\s*(\S+)\s*$", template.read_text(encoding="utf-8"), re.M)


def check_package(package: Path, template: Path, source: Path) -> list[str]:
    """Return the problems found; an empty list means the package may be deployed."""
    handlers = handlers_of(template)
    if not handlers:
        return ["the template names no handler"]
    with zipfile.ZipFile(package) as archive, tempfile.TemporaryDirectory() as unpacked:
        names = set(archive.namelist())
        problems = [f"missing file: {name}" for name in _sources(source) if name not in names]
        for name in sorted(names & set(_sources(source))):
            if archive.read(name) != (source / name).read_bytes():
                problems.append(f"different file: {name}")
        archive.extractall(unpacked)  # noqa: S202 - a package built by this repository
        env = {**os.environ, "AWS_DEFAULT_REGION": "eu-north-1", "PYTHONDONTWRITEBYTECODE": "1"}
        env.pop("AWS_LAMBDA_FUNCTION_NAME", None)
        env.pop("PYTHONPATH", None)
        for handler in handlers:
            module, function = handler.rsplit(".", 1)
            run = subprocess.run(  # noqa: S603
                [sys.executable, "-I", "-c", _IMPORT, unpacked, module, function],
                capture_output=True,
                text=True,
                cwd=unpacked,
            )
            if run.returncode:
                reason = run.stderr.strip().splitlines()[-1]
                problems.append(f"cannot import {handler}: {reason}")
    return problems


def main() -> int:
    package = Path(sys.argv[1])
    template = ROOT / "infrastructure" / "template.yaml"
    problems = check_package(package, template, ROOT / "backend" / "src")
    for problem in problems:
        print(f"FAIL  {problem}")
    if problems:
        print(f"Package check FAILED ({len(problems)} problems). Nothing may be deployed.")
        return 1
    print(f"Package check passed: {len(handlers_of(template))} handlers import.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
