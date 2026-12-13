"""Run the canary's acts on the command line, and read what they report and record.

Bound to the names the specification fixes: ``improve eval`` with ``--canary`` (alone, with
``--repeats`` or with ``--bootstrap``), ``improve freeze --canary`` with
``--confirm-digest`` and ``--drop``, and ``improve loop --adopt-band ... --canary``. Each
runs in this process with a model stand-in in place, so nothing bills and no network is
opened, against the isolated home and the ``vault_config`` fixture's vault.

Reports are read over MCP: the ``canary`` object of a ``wiki_status`` summary row, the
``canary`` object of ``metrics_read``, and ``canary_alarm`` of the attention view.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from drivers.canary_models import CanaryAuthor, require_bound_replies
from drivers.canary_sets import json_at_head
from drivers.entry_points import TOPIC, Declaration, McpClient, _data
from drivers.evaluations import CliRun, command_text, run_knotica
from drivers.scripted_models import ScriptedModels

#: A confirmed amount no scripted canary act comes near.
GENEROUS_USD = "50"

NO_MODEL = ScriptedModels({})


def _base(*args: str) -> list[str]:
    return ["improve", *args, "--topic", TOPIC, "--json"]


# ---------------------------------------------------------------------------
# Generation, the summary and the freeze
# ---------------------------------------------------------------------------


def generate(
    author: CanaryAuthor,
    *flags: str,
    confirm_usd: str | None = None,
    declaration: Declaration | None = None,
    replies: bool = True,
) -> CliRun:
    """``improve eval --canary --bootstrap``; confirmed when ``confirm_usd`` is given.

    ``replies`` off is for a run expected to be refused before any request, which needs
    no reply from the stand-in.
    """
    if confirm_usd is not None and replies:
        require_bound_replies()
    args = [*_base("eval"), "--canary", "--bootstrap", *flags]
    if confirm_usd is not None:
        args += ["--confirm-usd", confirm_usd]
    return run_knotica(author, *args, declaration=declaration)  # type: ignore[arg-type]


def printed(run: CliRun) -> dict[str, Any]:
    """The one JSON object the run printed; a run that printed none fails, showing its output."""
    try:
        return run.json()
    except ValueError:
        raise AssertionError(f"the command printed no JSON object:\n{command_text(run)}") from None


def misuse_naming(run: CliRun, word: str) -> bool:
    """Exit 2 for a misuse the command understood and names, not for a flag it does not know."""
    output = run.stdout + run.stderr
    return run.exit_code == 2 and word in output and "unrecognized arguments" not in output


def generated(author: CanaryAuthor, *flags: str) -> dict[str, Any]:
    """A confirmed generation that reached its target; its printed summary."""
    run = generate(author, *flags, confirm_usd=GENEROUS_USD)
    assert run.exit_code == 0, f"generation did not reach its target:\n{command_text(run)}"
    return printed(run)


def freeze(
    *flags: str, confirm_digest: str | None = None, declaration: Declaration | None = None
) -> CliRun:
    """``improve freeze --canary``: the preview, or with ``confirm_digest`` the freeze."""
    args = [*_base("freeze"), "--canary", *flags]
    if confirm_digest is not None:
        args += ["--confirm-digest", confirm_digest]
    return run_knotica(NO_MODEL, *args, declaration=declaration)


def frozen_after_generation(author: CanaryAuthor, *flags: str) -> dict[str, Any]:
    """Generate, preview the freeze and confirm its digest; the freeze's preview summary."""
    generated(author, *flags)
    preview = freeze()
    assert preview.exit_code == 0, command_text(preview)
    summary = printed(preview)
    done = freeze(confirm_digest=str(summary["digest"]))
    assert done.exit_code == 0, command_text(done)
    return summary


# ---------------------------------------------------------------------------
# Evaluation, measurement and adoption
# ---------------------------------------------------------------------------


def evaluate(
    models: ScriptedModels,
    *flags: str,
    confirm_usd: str | None = GENEROUS_USD,
    declaration: Declaration | None = None,
) -> CliRun:
    """``improve eval --canary``; a preview when ``confirm_usd`` is ``None``."""
    args = [*_base("eval"), "--canary", *flags]
    if confirm_usd is not None:
        args += ["--confirm-usd", confirm_usd]
    return run_knotica(models, *args, declaration=declaration)


def reading_of(models: ScriptedModels, vault: Path, *flags: str) -> dict[str, Any]:
    """A confirmed canary evaluation that scored; the record it committed."""
    run = evaluate(models, *flags)
    assert run.exit_code == 0, f"the canary evaluation did not score:\n{command_text(run)}"
    return record_at(vault, run)


def measure(
    models: ScriptedModels,
    repeats: int,
    *flags: str,
    confirm_usd: str | None = GENEROUS_USD,
    declaration: Declaration | None = None,
) -> CliRun:
    """``improve eval --canary --repeats K``; a preview when ``confirm_usd`` is ``None``."""
    args = [*_base("eval"), "--canary", "--repeats", str(repeats), *flags]
    if confirm_usd is not None:
        args += ["--confirm-usd", confirm_usd]
    return run_knotica(models, *args, declaration=declaration)


def measured(models: ScriptedModels, vault: Path, repeats: int = 5, *flags: str) -> dict[str, Any]:
    """A canary measurement that kept every repeat; its committed record."""
    run = measure(models, repeats, *flags)
    assert run.exit_code == 0, f"the canary measurement did not complete:\n{command_text(run)}"
    return record_at(vault, run)


def adopt(
    models: ScriptedModels,
    vault: Path,
    measurement_ids: Sequence[str],
    *flags: str,
    declaration: Declaration | None = None,
) -> CliRun:
    """``improve loop --adopt-band <ids...> --canary`` with any further flags."""
    return run_knotica(
        models,
        "improve",
        "loop",
        "--topic",
        TOPIC,
        "--vault",
        str(vault),
        "--adopt-band",
        *measurement_ids,
        "--canary",
        *flags,
        declaration=declaration,
    )


def adopted(models: ScriptedModels, vault: Path, measurement_ids: Sequence[str]) -> None:
    """Put canary measurements into use with ``mean``; it must succeed."""
    run = adopt(models, vault, measurement_ids, "--baseline-from", "mean")
    assert run.exit_code == 0, f"the canary band was not put into use:\n{command_text(run)}"


def record_at(vault: Path, run: CliRun) -> dict[str, Any]:
    """The record whose path the run's JSON names, read from the default branch."""
    return json_at_head(vault, str(printed(run)["record_path"]))


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


def summary_row(topic: str = TOPIC) -> dict[str, Any]:
    """The topic's row of ``wiki_status view=summary`` for that one topic."""
    result = McpClient().call("wiki_status", {"view": "summary", "topic": topic})
    assert not result.is_error, result.payload
    rows = [row for row in _data(result.payload)["topics"] if row.get("topic", topic) == topic]
    assert rows, _data(result.payload)
    return dict(rows[0])


def canary_report(topic: str = TOPIC) -> dict[str, Any]:
    """The ``canary`` object of the topic's summary row."""
    return dict(summary_row(topic)["canary"])


def metrics_canary() -> dict[str, Any]:
    """The top-level ``canary`` object of ``metrics_read``."""
    result = McpClient().call("improve", {"action": "metrics_read", "topic": TOPIC})
    assert not result.is_error, result.payload
    return dict(_data(result.payload)["canary"])


def attention_rows() -> list[dict[str, Any]]:
    """The rows of the attention view (``wiki_status view=attention``), one per topic."""
    result = McpClient().call("wiki_status", {"view": "attention"})
    assert not result.is_error, result.payload
    data = _data(result.payload)
    rows = data.get("topics", data.get("rows", []))
    return [dict(row) for row in rows]


def attention_alarm(topic: str = TOPIC) -> Any:
    """The topic's ``canary_alarm`` in the attention view."""
    rows = [row for row in attention_rows() if row.get("topic") == topic]
    assert rows, attention_rows()
    return rows[0].get("canary_alarm", "absent")
