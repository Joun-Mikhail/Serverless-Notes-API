"""The pre-deployment check must reject a package without the application code."""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "deployment"))

from check_package import build_package, check_package  # noqa: E402

SOURCE = ROOT / "backend" / "src"
TEMPLATE = ROOT / "infrastructure" / "template.yaml"


def test_the_built_package_passes(tmp_path: Path) -> None:
    package = build_package(SOURCE, tmp_path / "function.zip")
    assert check_package(package, TEMPLATE, SOURCE) == []


def test_the_faulty_package_of_27_december_is_rejected(tmp_path: Path) -> None:
    """That package held the folder infrastructure/ instead of backend/src."""
    package = build_package(ROOT / "infrastructure", tmp_path / "faulty.zip")
    problems = check_package(package, TEMPLATE, SOURCE)
    assert any("notes_api.handlers.create_note" in problem for problem in problems)


def test_a_missing_module_is_found_by_the_import(tmp_path: Path) -> None:
    package = build_package(SOURCE, tmp_path / "function.zip")
    broken = tmp_path / "broken.zip"
    with zipfile.ZipFile(package) as source, zipfile.ZipFile(broken, "w") as target:
        for name in source.namelist():
            if name != "notes_api/pagination.py":
                target.writestr(name, source.read(name))
    problems = check_package(broken, TEMPLATE, SOURCE)
    assert any("notes_api/pagination.py" in problem for problem in problems)
    assert any("import" in problem for problem in problems)


@pytest.mark.parametrize("name", ["function.zip"])
def test_compiled_files_are_left_out(tmp_path: Path, name: str) -> None:
    with zipfile.ZipFile(build_package(SOURCE, tmp_path / name)) as package:
        assert not [n for n in package.namelist() if "__pycache__" in n]


def test_a_change_set_that_replaces_the_table_is_refused() -> None:
    from deploy_checked import dangerous

    change = {"ResourceType": "AWS::DynamoDB::Table", "LogicalResourceId": "NotesTable"}
    assert dangerous([{**change, "Action": "Modify", "Replacement": "False"}]) == []
    assert dangerous([{**change, "Action": "Modify", "Replacement": "Conditional"}])
    assert dangerous([{**change, "Action": "Remove"}])
