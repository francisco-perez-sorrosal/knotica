"""A band, a topic with one in use, and a scripted evaluation: what the equality tests share.

Every test of a member's comparison needs the same three things: a band measured on the golden
set and the instrument the topic's baseline was taken on, a vault in which that band is in use
(the golden set frozen, the band adopted), and a pass whose evaluation returns a chosen scalar.
A prompt candidate to gate is opened with ``open_prompt_candidate``. The defaults agree with a
baseline set by hand through ``support.baseline_moved``, so a band built here is in use against
it until a test overrides the golden set or the instrument.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from support.baseline_moved import HARNESS, TOPIC
from support.bound import wrap_harness_result
from support.principal import TEST_PRINCIPAL
from support.vault import run_git

from knotica.core.band import Band
from knotica.core.loop_state import read_loop_state, write_loop_state
from knotica.core.operation_classes import TransactionOperation
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.transaction import VaultTransaction
from knotica.core.vcs import VaultVcs
from knotica.evals.golden import golden_manifest_path
from knotica.evals.harness import EvalRunResult
from knotica.store import LocalFSStore

GOLDEN = "a" * 64
SPREAD = 0.02


def band(**overrides: Any) -> Band:
    """A band measured on ``GOLDEN`` and ``HARNESS``, with the fields ``overrides`` name changed."""
    return Band(
        **{
            "spread": SPREAD,
            "repeats": 5,
            "questions": 20,
            "measurement_ids": ("20261208T100000Z-aaaaaaaa",),
            "harness_version": HARNESS,
            "golden_manifest_sha": GOLDEN,
            "adopted_at": "2026-12-08T10:30:00Z",
            "multiples": {},
            **overrides,
        }
    )


def put_a_band_in_use(vault: Path, *, golden_in_force: str = GOLDEN) -> None:
    """Freeze a golden set with the digest ``golden_in_force`` and adopt a band measured on ``GOLDEN``."""
    store = LocalFSStore(vault)
    with VaultTransaction(
        store,
        vault,
        TransactionOperation.LOOP_STATE,
        TOPIC,
        "freeze the golden set",
        principal=TEST_PRINCIPAL,
    ) as txn:
        txn.write(golden_manifest_path(TOPIC), json.dumps({"sha256": golden_in_force}))
    stored = read_loop_state(store, TOPIC)
    assert stored is not None
    write_loop_state(
        store,
        vault,
        stored.model_copy(update={"band": band()}),
        operation=TransactionOperation.BAND_ADOPT,
        principal=TEST_PRINCIPAL,
    )


def open_prompt_candidate(vault: Path, branch: str) -> None:
    """Land a plain prompt candidate on ``branch``, the path the gate decides by scalar."""
    vcs = VaultVcs(vault)
    default = vcs.default_branch()
    vcs.checkout_branch(default)
    vcs.create_branch(branch, default)
    vcs.checkout_branch(branch)
    prompt = vault / ".knotica" / "prompts" / "query.md"
    prompt.parent.mkdir(parents=True, exist_ok=True)
    prompt.write_text("# candidate query\n", encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: candidate query.md")
    vcs.checkout_branch(default)


def evaluating(
    scalar: float,
    *,
    harness_version: str = HARNESS,
    during: Callable[[], None] = lambda: None,
) -> Callable[..., object]:
    """An evaluation that commits its metrics on a clone, runs ``during``, returns ``scalar``."""

    def _evaluate(topic: str, source_root: Path, ref: str | None) -> object:
        clone = VaultVcs(source_root).clone_to(
            Path(tempfile.mkdtemp(prefix="knotica-scripted-eval-")), ref
        )
        marker = clone.root / TOPIC / ".knotica" / "loop-eval-marker.txt"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"scalar={scalar}\n", encoding="utf-8")
        run_git(clone.root, "add", "-A")
        run_git(clone.root, "commit", "-m", f"eval: record scalar {scalar}")
        record = MetricsRecord(
            topic=topic,
            timestamp="2026-12-08T00:00:00Z",
            generation=1,
            harness_version=harness_version,
            scalar=float(scalar),
            components=MetricsComponents(
                qa_accuracy=float(scalar),
                citation_validity=1.0,
                lint_violations=0.0,
                token_cost=0.0,
            ),
            n_examples=1,
            corpus_ref=f"git:{clone.head_sha()}",
            artifact_ref=None,
        )
        during()
        return wrap_harness_result(EvalRunResult(record=record, clone_root=clone.root))

    return _evaluate
