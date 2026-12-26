"""Put claims of the floors' vault on trial, and record who applied each trial.

Bound at the base: a trial is ``knotica tend guillotine`` as its reference documents it, run in
this process. Its artifacts are ``<topic>/reports/guillotine/<date>-<claim>.{md,diff,json}``;
the ``.md`` names the verdict and the run's status in its frontmatter, the ``.json`` names them
as ``recommendation``, ``run_status`` and ``status``. A trial is named here by its artifacts'
common stem.

Two shapes the command itself never leaves are made by recommitting what it left: a trial whose
commit names no principal, as an older knotica or a hand could leave, and an applied trial whose
verdict is ``KEEP``, which the command refuses to apply.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from drivers.entry_points import Declaration
from drivers.evaluations import run_knotica
from drivers.floors_world import Edit, commit, head
from drivers.scripted_models import ScriptedModels
from drivers.session_world import TOPIC
from drivers.vault_history import principal
from support.vault import run_git

PERSON = Declaration("human", "owner")
A_PERSONS_TRIAL = tuple(principal("human", "owner", "cli", "guillotine-verdict"))

#: The claim whose passage cites the source that only it cites, and a statement whose passage
#: cites no source at all.
ON_THE_CITED_CLAIM = "Dropping old rows always keeps the balance"
ON_AN_UNCITED_STATEMENT = "Remarks always rest on no source at all"


def trial(
    vault: Path,
    claim: str = ON_THE_CITED_CLAIM,
    *,
    verdict: str = "retract",
    applied: bool = True,
    declaration: Declaration = PERSON,
) -> str:
    """Try ``claim`` and commit the trial, applied or as a dry run; the trial's name."""
    mode = "--apply" if applied else "--dry-run"
    args = ["tend", "guillotine", claim, "--topic", TOPIC, "--verdict", verdict, "--json", mode]
    before = head(vault)
    run = run_knotica(ScriptedModels({}), *args, declaration=declaration)
    assert run.exit_code == 0, run.stdout + run.stderr
    return _trial_brought_since(vault, before)


def _trial_brought_since(vault: Path, before: str) -> str:
    changed = run_git(vault, "diff", "--name-only", before, "HEAD").splitlines()
    (report,) = [p for p in changed if "/reports/guillotine/" in p and p.endswith(".md")]
    return Path(report).stem


def recommitted_since(
    vault: Path,
    before: str,
    *,
    trailers: Sequence[tuple[str, str]],
    also: Edit | None = None,
) -> str:
    """Everything committed since ``before``, with ``also`` on top, as one commit carrying
    ``trailers``; the new commit."""
    run_git(vault, "reset", "-q", "--soft", before)
    if also is not None:
        also(vault)
    return commit(vault, "a trial recorded by hand", trailers=trailers)


def reads_keep(name: str) -> Edit:
    """An edit of the trial ``name`` that makes its recorded verdict ``KEEP``."""

    def edit(root: Path) -> None:
        folder = root / TOPIC / "reports" / "guillotine"
        for suffix, old, new in (
            (".md", "verdict: retract", "verdict: keep"),
            (".json", '"recommendation": "RETRACT"', '"recommendation": "KEEP"'),
        ):
            path = folder / f"{name}{suffix}"
            text = path.read_text(encoding="utf-8")
            assert old in text, f"the trial's {suffix} does not hold {old!r}"
            path.write_text(text.replace(old, new), encoding="utf-8")

    return edit
