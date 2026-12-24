"""`scripts/regenerate_adr_index.py` runs the generator the merge hook runs.

The decisions index names that script as the way to rebuild it, and the index is written by the
Praxion plugin's generator. The script once held a generator of its own, and the two disagreed.
These tests hold it to running the installed plugin's generator on this repository and to
refusing, with nothing written, when no installed plugin provides one.

Each test builds its own plugin registry under a scratch folder and a stand-in generator that
records how it was called: no test reads the machine's real registry or writes the real index.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "regenerate_adr_index.py"
INDEX_PATH = REPO_ROOT / ".ai-state" / "decisions" / "DECISIONS_INDEX.md"
GENERATOR = "regenerate_adr_index.py"

# A stand-in for the plugin's generator: it records its arguments and its working folder beside
# itself, then exits with the status its first line names.
STAND_IN = """\
import json, os, sys
from pathlib import Path
here = Path(__file__).resolve().parent
(here / "called.json").write_text(json.dumps({{"argv": sys.argv[1:], "cwd": os.getcwd()}}))
sys.exit({status})
"""


@pytest.fixture(scope="module")
def delegate() -> ModuleType:
    """Load the script as a module: `scripts/` is not an importable package."""
    spec = importlib.util.spec_from_file_location("regenerate_adr_index", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A machine whose home and Claude configuration folder are scratch folders with no registry."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-config"))
    return tmp_path


def a_plugin(root: Path, *, status: int = 0, with_generator: bool = True) -> Path:
    """An installed plugin's folder, with the stand-in generator unless told otherwise."""
    (root / "scripts").mkdir(parents=True)
    if with_generator:
        (root / "scripts" / GENERATOR).write_text(STAND_IN.format(status=status), encoding="utf-8")
    return root


def a_registry(folder: Path, plugins: dict[str, list[Path]]) -> None:
    """Claude Code's plugin registry under ``folder``, naming each plugin's install folders."""
    registry = folder / "plugins" / "installed_plugins.json"
    registry.parent.mkdir(parents=True)
    listed = {key: [{"installPath": str(root)} for root in roots] for key, roots in plugins.items()}
    registry.write_text(json.dumps({"version": 2, "plugins": listed}), encoding="utf-8")


def called(plugin: Path) -> dict[str, object]:
    return json.loads((plugin / "scripts" / "called.json").read_text(encoding="utf-8"))


def test_runs_the_installed_plugins_generator_on_this_repository_passing_its_arguments_on(
    delegate: ModuleType, machine: Path
) -> None:
    plugin = a_plugin(machine / "cache" / "praxion")
    a_registry(machine / "home" / ".claude", {"praxion@bit-agora": [plugin]})

    status = delegate.main(["--check"])

    assert status == 0
    assert called(plugin)["argv"] == ["--repo-root", str(REPO_ROOT), "--check"]


def test_the_generators_exit_status_is_the_scripts(delegate: ModuleType, machine: Path) -> None:
    plugin = a_plugin(machine / "cache" / "praxion", status=1)
    a_registry(machine / "home" / ".claude", {"praxion@bit-agora": [plugin]})

    assert delegate.main(["--check"]) == 1


def test_the_registry_of_the_claude_configuration_folder_is_read_before_the_homes(
    delegate: ModuleType, machine: Path
) -> None:
    configured = a_plugin(machine / "cache" / "configured")
    at_home = a_plugin(machine / "cache" / "at-home")
    a_registry(machine / "claude-config", {"praxion@bit-agora": [configured]})
    a_registry(machine / "home" / ".claude", {"praxion@bit-agora": [at_home]})

    delegate.main([])

    assert (configured / "scripts" / "called.json").exists()
    assert not (at_home / "scripts" / "called.json").exists()


def test_an_install_without_the_generator_is_passed_over_for_one_that_has_it(
    delegate: ModuleType, machine: Path
) -> None:
    bare = a_plugin(machine / "cache" / "bare", with_generator=False)
    whole = a_plugin(machine / "cache" / "whole")
    a_registry(machine / "home" / ".claude", {"praxion@bit-agora": [bare, whole]})

    assert delegate.main([]) == 0
    assert (whole / "scripts" / "called.json").exists()


def test_with_no_installed_plugin_it_refuses_naming_the_fix_and_writes_nothing(
    delegate: ModuleType, machine: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = INDEX_PATH.read_bytes()

    status = delegate.main([])

    said = capsys.readouterr().err
    assert status == 1
    assert "praxion@bit-agora" in said and "claude plugin install" in said
    assert INDEX_PATH.read_bytes() == before


def test_a_registry_that_is_not_json_is_read_as_naming_no_plugin(
    delegate: ModuleType, machine: Path
) -> None:
    registry = machine / "home" / ".claude" / "plugins" / "installed_plugins.json"
    registry.parent.mkdir(parents=True)
    registry.write_text("not json", encoding="utf-8")

    assert delegate.main([]) == 1


def test_the_script_run_as_a_program_refuses_the_same_way(machine: Path) -> None:
    run = subprocess.run(
        [sys.executable, str(SCRIPT_PATH)], capture_output=True, text=True, check=False
    )

    assert run.returncode == 1
    assert "praxion@bit-agora" in run.stderr
