"""Vault-fixture test spine — shared fixtures for every knotica test.

The spine that every mutation test builds on (helpers live in
``tests/support/vault.py``):

- ``managed_tempdir`` (session, autouse) — pins ``tempfile``'s default parent
  under pytest's own reaped base temp dir, so a bare ``mkdtemp()`` anywhere in
  the suite is garbage-collected instead of leaking into the real ``TMPDIR``.
- ``vault_seed`` (session) — the repo's ``vault-template/`` instantiated once
  per session into a temp dir with ``git init`` + identity + initial commit.
  Never handed to tests directly: it is the copy-source cache that makes
  per-test instantiation a cheap ``copytree``.
- ``template_vault`` (function) — a fresh, isolated, git-initialized vault per
  test, copied from the seed (``.git`` included). Mutate it freely; baseline
  state is exactly one non-knotica commit and a clean tree.
- ``isolated_home`` (function) — redirects ``HOME``/``XDG_CONFIG_HOME`` into
  ``tmp_path`` and clears ``KNOTICA_CONFIG`` so no test can ever read or write
  the real ``~/.config/knotica`` or any real vault.
- ``unconfigured_env`` (function) — ``isolated_home`` with no ``config.toml``
  anywhere: the unconfigured state, for error-envelope tests.
- ``vault_config`` (function) — writes a ``config.toml`` under the isolated
  home whose ``default_vault`` points at ``template_vault``, and exports
  ``KNOTICA_CONFIG`` with the config-file path so either config-discovery
  mechanism (home-relative or env override) lands on the same file.

Zero network; a fixture instantiation is a local copytree (well under 1 s).
"""

import os
import shutil
import stat
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from support.vault import remove_floor_record, run_git

from knotica.core import format_level, writer_floor
from knotica.core.kept_whole import Absent

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = REPO_ROOT / "vault-template"


def pytest_configure(config: pytest.Config) -> None:
    """Register custom markers so ``@pytest.mark.slow`` never warns as unknown."""
    config.addinivalue_line(
        "markers",
        "slow: heavier integration test (real clones, threads, barrier-synced "
        "contention) — deterministic but multi-second; safe to deselect for a fast loop.",
    )


@pytest.fixture(scope="session", autouse=True)
def managed_tempdir(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Reparent every bare ``tempfile`` allocation under pytest's reaped basetemp.

    ``tempfile.mkdtemp()`` carries no cleanup contract: the directory outlives
    the process unless the caller removes it. The loop tests cannot use
    ``tmp_path`` for their clone destinations -- those allocations happen inside
    the injected ``_evaluate`` closure, whose signature is fixed by
    ``EvaluateFn``, so no fixture is in scope there. Left alone, each such call
    leaks one directory into the real ``TMPDIR`` on every run, forever.

    Pointing ``tempfile.tempdir`` at ``tmp_path_factory.getbasetemp()`` moves
    those allocations inside the tree pytest already garbage-collects (it keeps
    the last three sessions), which bounds the growth without touching a single
    call site -- and makes the guarantee hold for tests not yet written. This is
    the same redirect-the-global tactic ``isolated_home`` uses for ``HOME``.

    It also stops the suite writing the developer's real judge cache, which
    ``evals.harness`` roots at ``tempfile.gettempdir()``.
    """
    previous = tempfile.tempdir
    tempfile.tempdir = str(tmp_path_factory.getbasetemp())
    try:
        yield
    finally:
        tempfile.tempdir = previous


@pytest.fixture(scope="session")
def vault_seed(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Copy-source cache: template + format record + git init + initial commit, once per session.

    Tests must never mutate the seed — request ``template_vault`` for a
    mutable instance.
    """
    seed = tmp_path_factory.mktemp("vault-seed") / "vault"
    shutil.copytree(TEMPLATE_DIR, seed)
    # A vault knotica creates holds its format record from the first commit; model that.
    record = seed / writer_floor.FLOOR_PATH
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(
        writer_floor.floor_document(Absent(), format_level.FORMAT_LEVEL), encoding="utf-8"
    )
    run_git(seed, "init")
    run_git(seed, "config", "user.name", "knotica-tests")
    run_git(seed, "config", "user.email", "tests@knotica.invalid")
    run_git(seed, "config", "commit.gpgsign", "false")
    run_git(seed, "add", "-A")
    run_git(seed, "commit", "-m", "vault: instantiate template")
    return seed


@pytest.fixture
def template_vault(vault_seed: Path, tmp_path: Path) -> Path:
    """A fresh throwaway git vault instantiated from the template — mutate freely."""
    vault = tmp_path / "vault"
    shutil.copytree(vault_seed, vault)
    return vault


@pytest.fixture
def no_floor(template_vault: Path) -> None:
    """Make the requested ``template_vault`` a vault from before the format record existed."""
    remove_floor_record(template_vault)


@pytest.fixture(scope="session", autouse=True)
def no_ambient_config(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Point ``KNOTICA_CONFIG`` at a file that does not exist, for every test.

    A test that asks for neither ``isolated_home`` nor ``vault_config`` would
    otherwise resolve the developer's own ``config.toml`` and, through it, a real
    vault: a command wired to a test that forgot the fixture then reads that
    vault, or commits to it. With the variable set to a missing file such a test
    sees the unconfigured state, as it does on CI, where no configuration exists.

    ``isolated_home`` still clears the variable and ``vault_config`` still sets
    its own; ``monkeypatch`` restores this value after each of them.
    """
    previous = os.environ.get("KNOTICA_CONFIG")
    os.environ["KNOTICA_CONFIG"] = str(
        tmp_path_factory.getbasetemp() / "no-ambient-config" / "config.toml"
    )
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("KNOTICA_CONFIG", None)
        else:
            os.environ["KNOTICA_CONFIG"] = previous


#: What a model client would take from the developer's shell to make a billed call.
_MODEL_CREDENTIALS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")


@pytest.fixture(scope="session", autouse=True)
def no_ambient_model_credentials() -> Iterator[None]:
    """Take the model credentials out of the environment, for every test.

    A test that lets the gate merge a source reaches the step that grows the training set,
    which calls a model when it finds a key: on a developer's machine that is a billed call.
    A test that needs a credential plants its own with ``monkeypatch``. ``litellm``, which the
    evaluation libraries import, loads the ``.env`` of any folder above its own unless it is told
    it runs in production: without that, a key in a checkout's ``.env`` came back mid-run.
    """
    held = {name: os.environ.pop(name) for name in _MODEL_CREDENTIALS if name in os.environ}
    mode = os.environ.get("LITELLM_MODE")
    os.environ["LITELLM_MODE"] = "PRODUCTION"
    try:
        yield
    finally:
        os.environ.update(held)
        if mode is None:
            os.environ.pop("LITELLM_MODE", None)
        else:
            os.environ["LITELLM_MODE"] = mode


@pytest.fixture
def isolated_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """A fake HOME under tmp_path — the real user config can never be touched."""
    home = tmp_path / "home"
    (home / ".config").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.delenv("KNOTICA_CONFIG", raising=False)
    return home


@pytest.fixture
def unconfigured_env(isolated_home: Path) -> Path:
    """The unconfigured state: an isolated home with no config.toml anywhere."""
    return isolated_home


@pytest.fixture
def vault_config(
    isolated_home: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """A config.toml pointing the default vault at ``template_vault``.

    Lives at ``<isolated_home>/.config/knotica/config.toml`` and is also
    exported as ``KNOTICA_CONFIG`` (absolute file path), so the fixture works
    regardless of which discovery mechanism the config layer implements.
    Returns the config-file path.
    """
    config_dir = isolated_home / ".config" / "knotica"
    config_dir.mkdir(parents=True)
    config_path = config_dir / "config.toml"
    config_path.write_text(
        f'schema_version = 1\ndefault_vault = "main"\n\n[vaults.main]\npath = "{template_vault}"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("KNOTICA_CONFIG", str(config_path))
    return config_path


# ---------------------------------------------------------------------------
# CLI process-isolation fixture (shared by the init and desktop CLI tests)
# ---------------------------------------------------------------------------


def _make_executable(path: Path) -> None:
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


@pytest.fixture
def hermetic_bin(tmp_path: Path) -> Path:
    """A lone PATH directory: real ``git`` symlinked, everything else inert.

    ``uvx`` prints a version (init pre-warms with ``uvx --version``) and resolves
    to an absolute path (so the Desktop patch has a real absolute command to
    write); ``uv``/``claude``/``gh`` exit 0 so init's optional registration and
    remote steps are no-ops that touch nothing real.
    """
    bin_dir = tmp_path / "hermetic-bin"
    bin_dir.mkdir()
    git = shutil.which("git")
    assert git is not None, "git must be installed to exercise knotica init"
    (bin_dir / "git").symlink_to(git)
    (bin_dir / "uvx").write_text("#!/bin/sh\necho 'uvx 0.0.0'\nexit 0\n", encoding="utf-8")
    (bin_dir / "uv").write_text("#!/bin/sh\necho 'uv 0.0.0'\nexit 0\n", encoding="utf-8")
    for name in ("claude", "gh"):
        (bin_dir / name).write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    for stub in bin_dir.iterdir():
        if not stub.is_symlink():
            _make_executable(stub)
    return bin_dir
