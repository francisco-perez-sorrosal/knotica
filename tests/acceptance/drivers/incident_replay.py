"""Build a scratch vault that replays the shape of the incident of 2026-12-16.

Two topics and a local bare repository as the vault's upstream. The attributed history is
made by the current code through its own acts: a person creates the second topic, freezes
the first topic's golden set, a first pass freezes its baseline, ten repeats are measured
and a person puts them into use with the baseline as their mean; everything is pushed. Then,
standing in for a build older than stage 1, sixteen commits with no trailer block and none
pushed: on the second topic a failed observation's record and loop state; on the first an
evaluation record, the arena's state, four variants' prompts and evaluations, the arena's
state again, a promoted ``query.md``, the evaluation of the promoted prompt, and a loop state
rewritten without ``band``, ``baseline_runs`` and ``baseline_measurements``, its
``baseline_scalar`` kept. Each also appends to ``log.md``, as every write does.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from drivers.bands import adopt_over_mcp, band_returned
from drivers.entry_points import TOPIC, McpClient
from drivers.evaluations import (
    command_text,
    golden_questions,
    loop_pass,
    repeat_run,
    seed_golden_set,
)
from drivers.scripted_models import ScriptedModels, steady, wobbling
from drivers.unattended import PERSON
from drivers.vault_history import PRINCIPAL_TRAILER_KEYS
from support.vault import run_git

SECOND = "build-journal-like"
KNOTICA = f"{TOPIC}/.knotica"
LOOP_STATE = f"{KNOTICA}/loop-state.json"
METRICS = f"{KNOTICA}/metrics.jsonl"
PROMOTED_PROMPT = f"{KNOTICA}/prompts/query.md"
ARENA_STATE = f"{KNOTICA}/arena-state.json"
INSTRUMENT_FIELDS = ("band", "baseline_runs", "baseline_measurements")
UNATTENDED_COUNT = {TOPIC: 14, SECOND: 2}
#: A confirmed amount above the preview of ten scripted repeats; the stand-in spends cents.
TEN_REPEATS_USD = "500"


@dataclass(frozen=True)
class Incident:
    vault: Path
    upstream: Path
    branch: str
    pushed_head: str
    reference_loop_state: dict[str, Any]


def attributed_history(models: ScriptedModels, vault: Path, tmp_path: Path) -> Incident:
    created = McpClient().create_topic(SECOND, PERSON)
    assert not created.is_error, created.payload
    questions = golden_questions()
    seed_golden_set(vault, questions, _as_a_person("freeze the golden set", "golden-freeze"))
    models.script = steady(questions, 0.9)
    first = loop_pass(models, vault, "--no-arena")
    assert first.exit_code == 0, command_text(first)
    models.script = wobbling(questions)
    measured = repeat_run(models, 10, confirm_usd=TEN_REPEATS_USD)
    assert measured.exit_code == 0, command_text(measured)
    measurement_id = str(measured.json()["measurement_id"])
    models.script = steady(questions, 0.9)
    band = band_returned(adopt_over_mcp([measurement_id], baseline_from="mean"))
    assert band.get("state") == "in_use", band
    reference = _json(vault, LOOP_STATE)
    assert reference.get("baseline_runs") == 10, f"the fixture's baseline runs: {reference}"
    upstream = tmp_path / "upstream.git"
    run_git(tmp_path, "init", "-q", "--bare", str(upstream))
    run_git(vault, "remote", "add", "origin", str(upstream))
    run_git(vault, "push", "-q", "-u", "origin", "HEAD")
    branch = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    return Incident(vault, upstream, branch, _head(vault), reference)


def sixteen_unattended_commits(incident: Incident) -> list[str]:
    """The older build's sixteen commits, oldest first."""
    vault = incident.vault
    second_state = {
        **{k: v for k, v in incident.reference_loop_state.items() if k not in INSTRUMENT_FIELDS},
        "topic": SECOND,
        "stage": "failed",
        "last_error": "No golden set exists for this topic",
    }
    made = [
        _commit(vault, f"{SECOND}/.knotica/eval-runs/gen-1/manifest.json", '{"error": "no golden set"}'),
        _commit(vault, f"{SECOND}/.knotica/loop-state.json", json.dumps(second_state)),
        _commit(vault, METRICS, _metrics_with(vault, 0.9633)),
        _commit(vault, ARENA_STATE, json.dumps({"schema_version": 1, "topic": TOPIC, "stage": "racing"})),
    ]  # fmt: skip
    for variant in range(1, 5):
        made.append(_commit(vault, f"{KNOTICA}/arena/variant-{variant}.md", f"variant {variant}\n"))
        made.append(
            _commit(
                vault, f"{KNOTICA}/arena/variant-{variant}-eval.json", f'{{"scalar": 0.9{variant}}}'
            )
        )
    lost = {k: v for k, v in _json(vault, LOOP_STATE).items() if k not in INSTRUMENT_FIELDS}
    made += [
        _commit(vault, ARENA_STATE, json.dumps({"schema_version": 1, "topic": TOPIC, "stage": "done"})),
        _commit(vault, PROMOTED_PROMPT, "A promoted prompt.\n"),
        _commit(vault, METRICS, _metrics_with(vault, 0.9650)),
        _commit(vault, LOOP_STATE, json.dumps(lost)),
    ]  # fmt: skip
    assert len(made) == 16
    return made


def bare_refs(upstream: Path) -> str:
    return run_git(upstream, "for-each-ref", "--format=%(refname) %(objectname)")


def tracked_tree(vault: Path, ref: str) -> str:
    return run_git(vault, "rev-parse", f"{ref}^{{tree}}").strip()


def working_tree_matches_head(vault: Path) -> bool:
    return run_git(vault, "status", "--porcelain", "--untracked-files=no").strip() == ""


def _as_a_person(subject: str, operation: str) -> str:
    values = ("human", "owner", "cli", operation)
    block = "\n".join(f"{k}: {v}" for k, v in zip(PRINCIPAL_TRAILER_KEYS, values, strict=True))
    return f"{subject}\n\n{block}"


def _commit(vault: Path, path: str, content: str) -> str:
    target = vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content if content.endswith("\n") else content + "\n", encoding="utf-8")
    with (vault / "log.md").open("a", encoding="utf-8") as log:
        log.write(f"- loop wrote {path}\n")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "-m", f"loop: write {path}")
    return _head(vault)


def _metrics_with(vault: Path, scalar: float) -> str:
    """The topic's evaluation records with one more, as an older build appended it."""
    path = vault / METRICS
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    record = json.loads(lines[-1]) if lines else {"topic": TOPIC, "generation": 0}
    record.update(scalar=scalar, generation=int(record.get("generation", 0)) + 1)
    return "\n".join([*lines, json.dumps(record)])


def _json(vault: Path, path: str) -> dict[str, Any]:
    return dict(json.loads((vault / path).read_text(encoding="utf-8")))


def _head(vault: Path) -> str:
    return run_git(vault, "rev-parse", "HEAD").strip()
