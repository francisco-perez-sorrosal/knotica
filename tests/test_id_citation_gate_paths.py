"""The identifier-citation check excludes folders inside the repository, never the repository itself.

Its exclusions are path fragments such as ``/tmp/``. Matched against an absolute path, a
repository that merely sits under a folder of that name was excluded whole: the check scanned no
file and passed. They are matched against the path relative to the repository's root.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_id_citation_discipline.py"
#: Built here from parts, so this file holds no identifier the check itself would flag.
CITATION = "# covers " + "REQ" + "-01\n"


@pytest.fixture(scope="module")
def check() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_id_citation_discipline", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _repository(root: Path) -> Path:
    (root / "src").mkdir(parents=True)
    (root / "src" / "module.py").write_text(CITATION, encoding="utf-8")
    (root / "tmp").mkdir()
    (root / "tmp" / "scratch.py").write_text(CITATION, encoding="utf-8")
    return root


def test_a_repository_under_a_folder_named_tmp_is_scanned(
    check: ModuleType, tmp_path: Path
) -> None:
    root = _repository(tmp_path / "tmp" / "lanes" / "clone")

    scanned = {path.relative_to(root).as_posix() for path in check.iter_code_files(root)}

    assert "src/module.py" in scanned


def test_a_file_under_the_repositorys_own_tmp_folder_is_left_out(
    check: ModuleType, tmp_path: Path
) -> None:
    root = _repository(tmp_path / "tmp" / "lanes" / "clone")

    scanned = {path.relative_to(root).as_posix() for path in check.iter_code_files(root)}

    assert "tmp/scratch.py" not in scanned


def test_a_file_named_on_the_command_line_is_judged_the_same_way(
    check: ModuleType, tmp_path: Path
) -> None:
    root = _repository(tmp_path / "tmp" / "lanes" / "clone")

    kept = check.filter_files([root / "src" / "module.py", root / "tmp" / "scratch.py"], root)

    assert [path.relative_to(root).as_posix() for path in kept] == ["src/module.py"]
