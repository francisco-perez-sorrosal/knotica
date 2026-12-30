"""CI runs the suite in parts: together they are every test file, each once."""

from __future__ import annotations

import importlib.util
import re
from collections.abc import Callable
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"


@pytest.fixture(scope="module")
def shard() -> Callable[..., list[str]]:
    spec = importlib.util.spec_from_file_location("shard", REPO_ROOT / "scripts/test_shard.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.shard


def _parts_ci_runs() -> list[tuple[int, int]]:
    told = re.search(r"part: \[([^]]+)\]", WORKFLOW.read_text(encoding="utf-8"))
    assert told is not None, "ci.yml names no parts"
    return [(int(p), int(n)) for p, n in re.findall(r"(\d+)/(\d+)", told.group(1))]


def test_the_parts_ci_runs_are_every_test_file_each_once(shard: Callable[..., list[str]]) -> None:
    dealt = sorted(name for part, parts in _parts_ci_runs() for name in shard(part, parts))

    folder = REPO_ROOT / "tests"
    every = sorted(p.relative_to(REPO_ROOT).as_posix() for p in folder.rglob("test_*.py"))
    assert dealt == every


@pytest.mark.parametrize("part", [0, 5])
def test_a_part_that_does_not_exist_is_refused(
    part: int, tmp_path: Path, shard: Callable[..., list[str]]
) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        shard(part, 4, tmp_path)
