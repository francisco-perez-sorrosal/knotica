"""The scoring core of an evaluation, taken out of ``run_eval`` so a look can score alone.

Two guarantees live here.

**The main evaluation did not move.** One full ``run_eval`` over a scripted client is
pinned to the byte: the metrics line, the per-run manifest, the files its commit
changed, the commit's trailer block, the instrument fingerprint, and the clone it
leaves for review. The only values replaced are the two a clock or a commit hash
decide (the line's timestamp and the corpus commit). The characterization was written
and seen green on the code before the scoring core moved, and no literal changed
after it.

**A look scores without persisting.** ``score_set`` clones the vault at a commit into a
temporary folder, scores the examples there, and removes the folder on every exit; it
composes no scalar and writes no metrics line, manifest, cache entry or file. The
caller owns the usage-accounting client, so tokens and cost are readable after any
exit, a raise included.
"""

import hashlib
import json
import re
import tempfile
from pathlib import Path

import pytest

from knotica.evals import judge
from knotica.evals.cache import ResponseCache
from knotica.evals.config import DEFAULT_CONFIG, HarnessConfig
from knotica.evals.golden import to_example
from knotica.evals.harness import EvalRunError, SpendCeilingExceededError
from knotica.evals.harness.accounting import (
    PACKAGED_PRICES,
    UsageAccountingClient,
    _MODEL_PRICING_USD_PER_MTOK,
    _UsageAccountingClient,
)
from knotica.evals.harness.score import Scored, score_set
from knotica.evals.runner import BaselineRunner, MessagesApiRunner, Prediction
from knotica.store import VaultStore
from support.bound import run_eval
from support.vault import git_head_sha, git_status_porcelain, run_git
from test_evals_harness import (
    TOPIC,
    _golden_records,
    _routing_fake,
    _seed_source,
    _unparseable_judge_completion,
)

dspy = pytest.importorskip("dspy")

#: What the clock decides in a metrics line; replaced so the line can be a literal.
_FIXED_TIMESTAMP = "2026-01-01T00:00:00+00:00"
#: Stands where the corpus commit's hash stands; a hash is decided by the commit time.
_CORPUS = "<corpus>"
#: The fingerprint of the instrument a run over the packaged defaults is stamped with.
_HARNESS_VERSION = "6d9a19b55b55b897f9f95edda5445282ff9b80ed536b13851beb704f8443362d"

_EXPECTED_METRICS_LINE = (
    '{"schema_version": 1, "topic": "agentic-systems", "timestamp": "2026-01-01T00:00:00+00:00", '
    '"generation": 1, "harness_version": "' + _HARNESS_VERSION + '", "scalar": 0.8809999999999999, '
    '"components": {"qa_accuracy": 0.8, "citation_validity": 1.0, "lint_violations": 0.0, '
    '"token_cost": 1.0}, "n_examples": 3, "corpus_ref": "git:<corpus>", '
    '"artifact_ref": "agentic-systems/.knotica/eval-runs/gen-1/manifest.json"}'
)

_EXPECTED_MANIFEST = """\
{
  "T": 180,
  "T_target": 234.0,
  "auth_mode": null,
  "ceilings": {
    "max_total_tokens": 5000000,
    "max_usd": 10.0
  },
  "corpus_ref": "git:<corpus>",
  "cost_factor": 1.0,
  "cost_usd": 0.00666,
  "dataset_sha256": "69670096d072e31140a5d760a0096eafa8ba4541fa9a55e6912a734ccff7f920",
  "deterministic": true,
  "evaluate": {
    "failure_score": 0.0,
    "num_threads": 4
  },
  "generation": 1,
  "harness_version": "6d9a19b55b55b897f9f95edda5445282ff9b80ed536b13851beb704f8443362d",
  "held_out_delta": null,
  "judge": {
    "cache_hit_rate": 0.5,
    "cache_hits": 3,
    "cache_misses": 3,
    "n_samples": 3,
    "prompt_hash": "e1eb3c2838701dab5f2ec7c23bef5626cbd34474442d88c772aca2b76e441ad8",
    "snapshot": "claude-sonnet-5"
  },
  "lambda": 0.3,
  "manifest_schema_version": 2,
  "n_examples": 3,
  "per_example": [
    {
      "citation_validity": 1.0,
      "id": "golden-0000",
      "pages": [
        "agent-workflow-memory",
        "workflow-induction",
        "agent-memory",
        "sources/agentic-systems/wang2024awm",
        "SCHEMA"
      ],
      "qa_accuracy": 0.8,
      "quality": 0.8599999999999999,
      "question": "What distinguishes an agentic workflow memory?",
      "total_tokens": 180
    },
    {
      "citation_validity": 1.0,
      "id": "golden-0001",
      "pages": [
        "agent-workflow-memory",
        "workflow-induction",
        "agent-memory",
        "sources/agentic-systems/wang2024awm"
      ],
      "qa_accuracy": 0.8,
      "quality": 0.8599999999999999,
      "question": "How are induced workflows reused across tasks?",
      "total_tokens": 180
    },
    {
      "citation_validity": 1.0,
      "id": "golden-0002",
      "pages": [
        "SCHEMA"
      ],
      "qa_accuracy": 0.8,
      "quality": 0.8599999999999999,
      "question": "What grounds a cited answer in the wiki?",
      "total_tokens": 180
    }
  ],
  "scalar": 0.8809999999999999,
  "scalar_formula_version": 2,
  "tau": 1.3,
  "token_usage": {
    "by_snapshot": {
      "claude-haiku-4-5-20251001": {
        "input_tokens": 360,
        "output_tokens": 180
      },
      "claude-sonnet-5": {
        "input_tokens": 1800,
        "output_tokens": 180
      }
    },
    "total": 2520
  },
  "topic": "agentic-systems",
  "weights": {
    "w_cite": 0.3,
    "w_lint": 0.15,
    "w_qa": 0.7
  },
  "worker": {
    "cache_hit_rate": 0.0,
    "cache_hits": 0,
    "cache_misses": 3,
    "snapshot": "claude-haiku-4-5-20251001"
  }
}
"""

_EXPECTED_COMMIT_MESSAGE = """\
knotica(eval): agentic-systems — generation 1

Knotica-Principal-Kind: human
Knotica-Principal-Id: test-owner
Knotica-Surface: cli
Knotica-Operation: eval-record"""

_EXPECTED_FILES_CHANGED = (
    "agentic-systems/.knotica/eval-runs/gen-1/manifest.json\n"
    "agentic-systems/.knotica/eval.toml\n"
    "agentic-systems/.knotica/metrics.jsonl\n"
    "log.md"
)

METRICS_PATH = f"{TOPIC}/.knotica/metrics.jsonl"


@pytest.fixture
def source(template_vault: Path) -> Path:
    """A source vault with a committed golden set of three invented questions."""
    _seed_source(template_vault, _golden_records())
    return template_vault


# --------------------------------------------------------------------------- #
# The main evaluation, pinned to the byte
# --------------------------------------------------------------------------- #


def _normalized(text: str, corpus_sha: str) -> str:
    """``text`` with the two clock- and hash-decided values replaced by fixed ones."""
    dated = re.sub(r'"timestamp": "[^"]+"', f'"timestamp": "{_FIXED_TIMESTAMP}"', text)
    return dated.replace(corpus_sha, _CORPUS)


def _evaluated(source: Path, tmp_path: Path) -> tuple[Path, str]:
    """Run ``run_eval`` once over scripted clients; return its clone and the corpus commit."""
    corpus_sha = git_head_sha(source)
    result = run_eval(
        TOPIC,
        source_root=source,
        llm_client=_routing_fake(),
        work_root=tmp_path / "clone",
        cache=ResponseCache(),
    )
    assert result.record.artifact_ref is not None
    return result.clone_root, corpus_sha


def test_a_full_evaluation_writes_the_same_metrics_line_byte_for_byte(
    source: Path, tmp_path: Path
) -> None:
    clone, corpus_sha = _evaluated(source, tmp_path)

    line = (clone / METRICS_PATH).read_text(encoding="utf-8")

    assert _normalized(line, corpus_sha) == _EXPECTED_METRICS_LINE + "\n"


def test_a_full_evaluation_writes_the_same_manifest_byte_for_byte(
    source: Path, tmp_path: Path
) -> None:
    clone, corpus_sha = _evaluated(source, tmp_path)

    manifest = (clone / f"{TOPIC}/.knotica/eval-runs/gen-1/manifest.json").read_text("utf-8")

    assert _normalized(manifest, corpus_sha) == _EXPECTED_MANIFEST


def test_a_full_evaluation_commits_the_same_files_with_the_same_trailer_block(
    source: Path, tmp_path: Path
) -> None:
    clone, _ = _evaluated(source, tmp_path)

    changed = run_git(clone, "show", "--name-only", "--format=", "HEAD").strip()
    message = run_git(clone, "log", "-1", "--format=%B").strip()

    assert changed == _EXPECTED_FILES_CHANGED
    assert message == _EXPECTED_COMMIT_MESSAGE


def test_a_full_evaluation_leaves_a_clean_clone_for_review_and_the_source_untouched(
    source: Path, tmp_path: Path
) -> None:
    source_head = git_head_sha(source)

    clone, _ = _evaluated(source, tmp_path)

    assert git_status_porcelain(clone) == ""
    assert run_git(clone, "rev-list", "--count", "HEAD").strip() == (
        str(int(run_git(source, "rev-list", "--count", "HEAD").strip()) + 1)
    )
    assert git_head_sha(source) == source_head
    assert git_status_porcelain(source) == ""


def test_the_instrument_fingerprint_stamped_on_a_run_is_the_pinned_one(
    source: Path, tmp_path: Path
) -> None:
    clone, _ = _evaluated(source, tmp_path)

    stamped = json.loads((clone / METRICS_PATH).read_text(encoding="utf-8"))["harness_version"]

    assert stamped == _HARNESS_VERSION


# --------------------------------------------------------------------------- #
# A look: score at a commit, persist nothing
# --------------------------------------------------------------------------- #

_CITED_SOURCE = "sources/agentic-systems/wang2024awm.md"


@pytest.fixture
def scratch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder every temporary directory is made in, so a leftover shows."""
    folder = tmp_path / "scratch"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


class _WatchedRunner:
    """A runner that notes the clone's git status after each answer, and can be interrupted.

    ``interrupt_after`` answers it raises ``KeyboardInterrupt``, as a person's Ctrl-C
    reaches a runner that is mid-question.
    """

    def __init__(self, inner: BaselineRunner, *, interrupt_after: int | None = None) -> None:
        self._inner = inner
        self._interrupt_after = interrupt_after
        self._answers = 0
        self.clone_statuses: list[str] = []

    def run(self, store: VaultStore, topic: str, question: str) -> Prediction:
        if self._interrupt_after is not None and self._answers >= self._interrupt_after:
            raise KeyboardInterrupt
        self._answers += 1
        prediction = self._inner.run(store, topic, question)
        clone = Path(str(getattr(store, "root")))
        self.clone_statuses.append(run_git(clone, "status", "--porcelain", "--ignored"))
        return prediction


def _look(
    source: Path,
    *,
    llm: object | None = None,
    config: HarnessConfig = DEFAULT_CONFIG,
    interrupt_after: int | None = None,
    ref: str | None = None,
    cache: ResponseCache | None = None,
) -> tuple[Scored, UsageAccountingClient, _WatchedRunner]:
    """``score_set`` over the three invented questions; returns what the caller keeps."""
    client = UsageAccountingClient(llm if llm is not None else _routing_fake())  # type: ignore[arg-type]
    shared = cache if cache is not None else ResponseCache()
    runner = _WatchedRunner(
        MessagesApiRunner(client, config.worker_snapshot, cache=shared),
        interrupt_after=interrupt_after,
    )
    scored = score_set(
        TOPIC,
        source_root=source,
        ref=ref if ref is not None else git_head_sha(source),
        examples=[to_example(record) for record in _golden_records()],
        runner=runner,
        client=client,
        cache=shared,
        config=config,
    )
    return scored, client, runner


def _tree(root: Path) -> dict[str, str]:
    """Every file under ``root`` (git's own included) with a digest of its bytes."""
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _ceiling_exceeded() -> HarnessConfig:
    return DEFAULT_CONFIG.with_overrides(max_total_tokens=1)


def _unparseable_judge() -> object:
    return _routing_fake(judge=_unparseable_judge_completion())


def test_a_look_returns_the_results_and_the_breakdown_of_every_example(
    source: Path, scratch: Path
) -> None:
    scored, _, _ = _look(source)

    assert [item.id for item in scored.breakdown] == ["golden-0000", "golden-0001", "golden-0002"]
    assert len(scored.results) == 3
    assert {item.qa_accuracy for item in scored.breakdown} == {0.8}


def test_a_scored_look_cannot_be_changed_once_returned(source: Path, scratch: Path) -> None:
    scored, _, _ = _look(source)

    with pytest.raises(AttributeError):
        scored.breakdown = ()  # type: ignore[misc]


def test_a_look_leaves_the_temporary_folder_empty_when_it_returns(
    source: Path, scratch: Path
) -> None:
    _look(source)

    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize(
    ("llm", "config", "raised"),
    [
        pytest.param(None, _ceiling_exceeded(), SpendCeilingExceededError, id="spend-ceiling"),
        pytest.param(_unparseable_judge(), DEFAULT_CONFIG, EvalRunError, id="instrument-failure"),
    ],
)
def test_a_look_that_raises_leaves_the_temporary_folder_empty_and_the_usage_readable(
    source: Path,
    scratch: Path,
    llm: object | None,
    config: HarnessConfig,
    raised: type[Exception],
) -> None:
    client = UsageAccountingClient(llm if llm is not None else _routing_fake())  # type: ignore[arg-type]
    cache = ResponseCache()

    with pytest.raises(raised):
        score_set(
            TOPIC,
            source_root=source,
            ref=git_head_sha(source),
            examples=[to_example(record) for record in _golden_records()],
            runner=MessagesApiRunner(client, config.worker_snapshot, cache=cache),
            client=client,
            cache=cache,
            config=config,
        )

    assert list(scratch.iterdir()) == []
    assert client.total_tokens > 0


def test_a_look_interrupted_mid_question_leaves_the_temporary_folder_empty_and_the_usage_readable(
    source: Path, scratch: Path
) -> None:
    client = UsageAccountingClient(_routing_fake())
    cache = ResponseCache()
    config = DEFAULT_CONFIG.with_overrides(num_threads=1)
    runner = _WatchedRunner(
        MessagesApiRunner(client, config.worker_snapshot, cache=cache), interrupt_after=1
    )

    with pytest.raises(KeyboardInterrupt):
        score_set(
            TOPIC,
            source_root=source,
            ref=git_head_sha(source),
            examples=[to_example(record) for record in _golden_records()],
            runner=runner,
            client=client,
            cache=cache,
            config=config,
        )

    assert list(scratch.iterdir()) == []
    assert client.total_tokens > 0


@pytest.mark.parametrize(
    ("llm", "config"),
    [
        pytest.param(None, _ceiling_exceeded(), id="spend-ceiling"),
        pytest.param(_unparseable_judge(), DEFAULT_CONFIG, id="instrument-failure"),
    ],
)
def test_a_look_raises_the_error_run_eval_raises_over_the_same_inputs(
    source: Path, scratch: Path, tmp_path: Path, llm: object | None, config: HarnessConfig
) -> None:
    with pytest.raises((SpendCeilingExceededError, EvalRunError)) as from_run_eval:
        run_eval(
            TOPIC,
            source_root=source,
            llm_client=llm if llm is not None else _routing_fake(),
            work_root=tmp_path / "clone",
            cache=ResponseCache(),
            config=config,
        )

    with pytest.raises(type(from_run_eval.value)) as from_look:
        _look(source, llm=llm, config=config)

    assert str(from_look.value) == str(from_run_eval.value)


def test_a_look_holds_the_tokens_the_caller_can_read_after_it_returns(
    source: Path, scratch: Path
) -> None:
    _, client, _ = _look(source)

    assert client.total_tokens == 2520


def test_a_look_changes_nothing_in_the_vault_it_scores(source: Path, scratch: Path) -> None:
    before = _tree(source)

    _look(source)

    assert _tree(source) == before


def test_a_look_writes_nothing_into_the_clone_it_scores_in(source: Path, scratch: Path) -> None:
    _, _, runner = _look(source)

    assert runner.clone_statuses == ["", "", ""]


def test_a_look_uses_the_cache_it_is_given_and_leaves_no_cache_on_disk(
    source: Path, scratch: Path
) -> None:
    cache = ResponseCache()

    _look(source, cache=cache)

    assert cache.stats_for(judge.JUDGE_CACHE_NAMESPACE).misses == 3
    assert list(scratch.iterdir()) == []


def test_a_look_scores_the_wiki_as_it_stood_at_the_commit_it_names(
    source: Path, scratch: Path
) -> None:
    before_the_loss = git_head_sha(source)
    run_git(source, "rm", "-q", _CITED_SOURCE)
    run_git(source, "commit", "-q", "-m", "drop the cited source")

    at_old_commit, _, _ = _look(source, ref=before_the_loss)
    at_new_commit, _, _ = _look(source)

    assert {item.citation_validity for item in at_old_commit.breakdown} == {1.0}
    assert {item.citation_validity for item in at_new_commit.breakdown} == {0.0}


def test_the_public_accounting_names_are_the_ones_the_harness_has_always_used() -> None:
    assert UsageAccountingClient is _UsageAccountingClient
    assert PACKAGED_PRICES is _MODEL_PRICING_USD_PER_MTOK
    assert {DEFAULT_CONFIG.judge_snapshot, DEFAULT_CONFIG.worker_snapshot} <= set(PACKAGED_PRICES)
