"""Where the evaluation makes its scratch directories, and that one module owns the facility.

Three callers make a directory under the operating system's temp directory, and each keeps
its own prefix, lifetime and clean-up:

- ``run_eval`` makes ``knotica-eval-*`` to hold its clone when it is given no ``work_root``;
  the folder outlives the call (a caller discards it) and goes only when the run raises or is
  interrupted;
- ``score_set`` makes ``knotica-score-*`` for a look's clone and removes it on every exit;
- ``sources_at`` makes ``knotica-canary-*`` to read records at a commit and removes it on every
  exit.

The default judge cache is backed under ``<temp>/knotica-eval-cache/<corpus commit>``.

Every directory is resolved from the temp directory's default parent *when it is made*: the
suite redirects ``tempfile.tempdir`` for a session and for single tests, and each must
be honoured. The first half of this file characterizes those callers and was seen green on
the code that called ``tempfile`` directly; the second half pins the seam they now share.
"""

import ast
import tempfile
from pathlib import Path
from typing import Any

import pytest

from knotica.core.vcs import VaultVcs
from knotica.evals.canary.generate import sources_at
from knotica.evals.canary.seal import CitationKey
from knotica.evals.config import DEFAULT_CONFIG
from knotica.evals.golden import to_example
from knotica.evals.harness import run as harness_run
from knotica.evals.harness import score as harness_score
from knotica.evals.harness.run import discard_run_clone
from knotica.evals.harness.score import Scored, score_set
from support.bound import run_eval
from support.vault import git_head_sha
from test_evals_harness import (
    TOPIC,
    _golden_records,
    _routing_fake,
    _seed_source,
)

dspy = pytest.importorskip("dspy")

EVAL_PREFIX = "knotica-eval-"
SCORE_PREFIX = "knotica-score-"
CANARY_PREFIX = "knotica-canary-"
CACHE_DIRNAME = "knotica-eval-cache"
CLONE_DIRNAME = "clone"

EXITS = ("returned", "raised", "interrupted")


@pytest.fixture
def temp_parent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder every temporary directory is made in, so a leftover shows."""
    folder = tmp_path / "temp-parent"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


@pytest.fixture
def source(template_vault: Path) -> Path:
    """A source vault with a committed golden set of three invented questions."""
    _seed_source(template_vault, _golden_records())
    return template_vault


def _children(folder: Path) -> list[Path]:
    return sorted(folder.iterdir())


def _run_folders(folder: Path) -> list[Path]:
    """The folders a run made to hold its clone: the cache's root shares their prefix."""
    return [
        child
        for child in _children(folder)
        if child.name.startswith(EVAL_PREFIX) and child.name != CACHE_DIRNAME
    ]


class _Interrupted(KeyboardInterrupt):
    """Stands for a person's Ctrl-C, distinguishable from any other."""


# --------------------------------------------------------------------------- #
# run_eval: the folder that holds its clone, and the judge cache's root
# --------------------------------------------------------------------------- #


def _evaluate_into_a_made_folder(source: Path) -> Any:
    return run_eval(TOPIC, source_root=source, llm_client=_routing_fake(), cache=None)


def test_a_run_given_no_work_root_clones_into_a_prefixed_folder_under_the_temp_directory(
    source: Path, temp_parent: Path
) -> None:
    result = _evaluate_into_a_made_folder(source)

    assert _run_folders(temp_parent) == [result.scratch_root]
    assert result.clone_root == result.scratch_root / CLONE_DIRNAME
    assert result.clone_root.is_dir()


def test_that_folder_outlives_the_run_and_is_released_by_the_caller_alone(
    source: Path, temp_parent: Path
) -> None:
    result = _evaluate_into_a_made_folder(source)
    assert result.scratch_root is not None and result.scratch_root.is_dir()

    discard_run_clone(result)

    assert not result.scratch_root.exists()
    assert [child.name for child in _children(temp_parent)] == [CACHE_DIRNAME]


def test_a_run_given_a_work_root_makes_no_folder_of_its_own_and_discards_only_its_clone(
    source: Path, temp_parent: Path, tmp_path: Path
) -> None:
    result = run_eval(
        TOPIC,
        source_root=source,
        llm_client=_routing_fake(),
        work_root=tmp_path / "chosen",
        cache=None,
    )

    assert result.scratch_root is None
    assert [child.name for child in _children(temp_parent)] == [CACHE_DIRNAME]
    discard_run_clone(result)
    assert not (tmp_path / "chosen").exists()


def test_a_run_with_no_cache_given_backs_its_judge_cache_under_the_temp_directory_per_corpus(
    source: Path, temp_parent: Path
) -> None:
    corpus_sha = git_head_sha(source)

    _evaluate_into_a_made_folder(source)

    backing = temp_parent / CACHE_DIRNAME / corpus_sha
    assert backing.is_dir()
    assert any(backing.iterdir())
    assert [child.name for child in _children(temp_parent / CACHE_DIRNAME)] == [corpus_sha]


def test_a_run_given_a_cache_leaves_no_judge_cache_in_the_temp_directory(
    source: Path, temp_parent: Path, tmp_path: Path
) -> None:
    from knotica.evals.cache import ResponseCache

    result = run_eval(
        TOPIC,
        source_root=source,
        llm_client=_routing_fake(),
        cache=ResponseCache(),
    )

    assert not (temp_parent / CACHE_DIRNAME).exists()
    discard_run_clone(result)


@pytest.mark.parametrize("exit_kind", ["raised", "interrupted"])
def test_a_run_that_does_not_return_leaves_the_temp_directory_without_its_folder(
    source: Path, temp_parent: Path, monkeypatch: pytest.MonkeyPatch, exit_kind: str
) -> None:
    error: BaseException = RuntimeError("boom") if exit_kind == "raised" else _Interrupted()

    def fail(*_: object, **__: object) -> None:
        raise error

    monkeypatch.setattr(harness_run, "score_examples", fail)

    with pytest.raises(type(error)):
        _evaluate_into_a_made_folder(source)

    assert _run_folders(temp_parent) == []


# --------------------------------------------------------------------------- #
# score_set: a look's clone, removed on every exit
# --------------------------------------------------------------------------- #


def _scoring_that(
    monkeypatch: pytest.MonkeyPatch, temp_parent: Path, exit_kind: str, seen: list[list[str]]
) -> None:
    """Replace the scoring inside the clone with one that notes the temp folder, then exits."""

    def score(*_: object, **__: object) -> Scored:
        seen.append([child.name for child in _children(temp_parent)])
        if exit_kind == "raised":
            raise RuntimeError("boom")
        if exit_kind == "interrupted":
            raise _Interrupted()
        return Scored(results=(), breakdown=())

    monkeypatch.setattr(harness_score, "score_examples", score)


def _look(source: Path) -> Scored:
    client = _routing_fake()
    from knotica.evals.cache import ResponseCache
    from knotica.evals.harness.accounting import UsageAccountingClient
    from knotica.evals.runner import MessagesApiRunner

    accounting = UsageAccountingClient(client)  # type: ignore[arg-type]
    cache = ResponseCache()
    return score_set(
        TOPIC,
        source_root=source,
        ref=git_head_sha(source),
        examples=[to_example(record) for record in _golden_records()],
        runner=MessagesApiRunner(accounting, DEFAULT_CONFIG.worker_snapshot, cache=cache),
        client=accounting,
        cache=cache,
        config=DEFAULT_CONFIG,
    )


@pytest.mark.parametrize("exit_kind", EXITS)
def test_a_look_clones_into_one_prefixed_folder_under_the_temp_directory_and_removes_it(
    source: Path, temp_parent: Path, monkeypatch: pytest.MonkeyPatch, exit_kind: str
) -> None:
    seen: list[list[str]] = []
    _scoring_that(monkeypatch, temp_parent, exit_kind, seen)
    expected = {"returned": None, "raised": RuntimeError, "interrupted": _Interrupted}[exit_kind]

    if expected is None:
        _look(source)
    else:
        with pytest.raises(expected):
            _look(source)

    assert len(seen) == 1 and len(seen[0]) == 1 and seen[0][0].startswith(SCORE_PREFIX)
    assert _children(temp_parent) == []


# --------------------------------------------------------------------------- #
# sources_at: the records as a commit held them, read from a clone removed on every exit
# --------------------------------------------------------------------------- #


class _WatchedVcs:
    """A vault's git that notes where it is asked to clone, then clones, raises or is interrupted."""

    def __init__(self, vcs: VaultVcs, exit_kind: str) -> None:
        self._vcs = vcs
        self._exit_kind = exit_kind
        self.destinations: list[Path] = []

    def clone_to(self, destination: Path, ref: str) -> VaultVcs:
        self.destinations.append(destination)
        clone = self._vcs.clone_to(destination, ref)
        if self._exit_kind == "raised":
            raise RuntimeError("boom")
        if self._exit_kind == "interrupted":
            raise _Interrupted()
        return clone


@pytest.mark.parametrize("exit_kind", EXITS)
def test_reading_records_at_a_commit_clones_into_a_prefixed_folder_removed_on_every_exit(
    source: Path, temp_parent: Path, exit_kind: str
) -> None:
    watched = _WatchedVcs(VaultVcs(source), exit_kind)
    expected = {"returned": None, "raised": RuntimeError, "interrupted": _Interrupted}[exit_kind]

    def read() -> object:
        return sources_at(watched, git_head_sha(source), TOPIC)  # type: ignore[arg-type]

    if expected is None:
        assert CitationKey("wang2024awm") in read()  # type: ignore[operator]
    else:
        with pytest.raises(expected):
            read()

    (destination,) = watched.destinations
    assert destination.parent.parent == temp_parent
    assert destination.parent.name.startswith(CANARY_PREFIX)
    assert destination.name == "vault"
    assert _children(temp_parent) == []


# --------------------------------------------------------------------------- #
# the seam
# --------------------------------------------------------------------------- #


def _import_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


# The cache writes each entry through a sibling file of the entry it replaces (a path it is
# given), which is no temp directory: it keeps its own import of ``tempfile``.
IMPORTS_TEMPFILE_FOR_ITS_OWN_REASON = frozenset({"cache.py"})


def test_no_module_of_the_evaluation_but_the_scratch_seam_makes_a_temp_directory() -> None:
    import knotica.evals as evals_package

    root = Path(evals_package.__file__).parent
    importing = {
        str(path.relative_to(root))
        for path in root.rglob("*.py")
        if "tempfile" in _import_roots(path)
    }

    assert importing == {"harness/scratch.py"} | {
        name for name in IMPORTS_TEMPFILE_FOR_ITS_OWN_REASON
    }


def _seam() -> Any:
    from knotica.evals.harness import scratch

    return scratch


def test_a_scratch_directory_is_made_under_the_temp_directory_with_the_prefix_and_kept(
    temp_parent: Path,
) -> None:
    made = _seam().new_scratch_directory("knotica-x-")

    assert made.parent == temp_parent and made.name.startswith("knotica-x-")
    assert made.is_dir()


@pytest.mark.parametrize("exit_kind", EXITS)
def test_a_scoped_scratch_directory_is_handed_over_and_removed_on_every_exit(
    temp_parent: Path, exit_kind: str
) -> None:
    expected = {"returned": None, "raised": RuntimeError, "interrupted": _Interrupted}[exit_kind]
    inside: list[Path] = []

    def use() -> None:
        with _seam().scratch_directory("knotica-y-") as made:
            (made / "kept-while-open").write_text("x", encoding="utf-8")
            inside.append(made)
            if exit_kind == "raised":
                raise RuntimeError("boom")
            if exit_kind == "interrupted":
                raise _Interrupted()

    if expected is None:
        use()
    else:
        with pytest.raises(expected):
            use()

    (made,) = inside
    assert made.parent == temp_parent and made.name.startswith("knotica-y-")
    assert not made.exists()


def test_the_temp_directory_is_resolved_when_a_directory_is_made_never_at_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seam = _seam()
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()

    monkeypatch.setattr(tempfile, "tempdir", str(first))
    made_first = seam.new_scratch_directory("p-")
    root_first = seam.temp_storage_root("cache", "abc")
    monkeypatch.setattr(tempfile, "tempdir", str(second))
    made_second = seam.new_scratch_directory("p-")
    root_second = seam.temp_storage_root("cache", "abc")

    assert made_first.parent == first and made_second.parent == second
    assert root_first == first / "cache" / "abc" and root_second == second / "cache" / "abc"


def test_naming_a_storage_root_makes_nothing(temp_parent: Path) -> None:
    root = _seam().temp_storage_root("cache", "abc")

    assert root == temp_parent / "cache" / "abc"
    assert _children(temp_parent) == []
