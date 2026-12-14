"""``knotica status`` -- deterministic vault counts (the flywheel progress bar).

Reports, per topic, the counts that show self-improvement momentum: content
pages, curated examples, and how many more curated examples the topic needs to
reach the DSPy compile-ready floor. Vault-wide it reports the totals, the last
recorded lint, and the count of unpushed commits. Every number is a pure read
over the resolved vault -- **no LLM**, no mutation, config resolved per call.

Aggregation lives in :mod:`knotica.core.status` (shared with the ``wiki_status``
MCP tool); this module is the CLI adapter that renders the table / ``--json``.

Output discipline (``cli.common``): the table (or ``--json``) is the payload on
stdout; messages go to stderr. Exit ``0`` on success, ``3`` when the vault is
unconfigured (mirrors the tool ``NOT_CONFIGURED`` contract). ``--topic`` scopes
to one topic; ``--wide`` renders full width, ignoring ``$COLUMNS``.
"""

from __future__ import annotations

import argparse
import json
from typing import Any

from knotica.cli.common import (
    EXIT_ERROR,
    EXIT_NOT_CONFIGURED,
    EXIT_SUCCESS,
    Console,
    columns,
    common_parent,
    console_from_args,
    truncate,
    unconfigured,
)
from knotica.core.canary_words import nudge_clause
from knotica.core.config import ConfigState, ResolvedVault, diagnose
from knotica.core.page import TopicNotFoundError
from knotica.core.status import (
    COMPILE_READY_MIN_EXAMPLES,
    STATUS_SCHEMA_VERSION,
    gather_wiki_status,
)
from knotica.core.touch_metric import render_touch_metric, touch_metric_from_payload
from knotica.store import LocalFSStore

__all__ = [
    "COMPILE_READY_MIN_EXAMPLES",
    "STATUS_JSON_SCHEMA_VERSION",
    "configure",
    "render_nudge",
    "run",
]

#: Alias kept for CLI tests / external consumers of the previous name.
STATUS_JSON_SCHEMA_VERSION = STATUS_SCHEMA_VERSION


def configure(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register the ``status`` subcommand and its flags."""
    parser = subparsers.add_parser(
        "status",
        parents=[common_parent()],
        help="report deterministic vault counts",
        description="Report deterministic counts (pages, curated, unpushed) as a table or JSON.",
    )
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument("--topic", metavar="NAME", help="scope counts to one topic")
    parser.add_argument("--wide", action="store_true", help="show full output, ignoring $COLUMNS")
    parser.add_argument(
        "--nudge",
        action="store_true",
        help="emit a plain-text SessionStart nudge (topics + non-zero attention items)",
    )
    return parser


def run(args: argparse.Namespace) -> int:
    """Resolve config fresh, gather counts, render, and return the exit code."""
    console = console_from_args(args)
    diagnosis = diagnose()
    if diagnosis.vault is None:
        return _report_unconfigured(
            console, diagnosis.state, diagnosis.detail, diagnosis.remediation
        )

    vault = diagnosis.vault
    store = LocalFSStore(vault.path)
    # `--nudge` reads the cheap cross-topic inbox projection; the table/`--json`
    # views keep the full `summary` payload they have always rendered from.
    view = "attention" if args.nudge else "summary"
    try:
        payload = gather_wiki_status(store, vault.path, topic=args.topic or "", view=view)
    except TopicNotFoundError as error:
        console.error(str(error))
        return EXIT_ERROR

    if args.nudge:
        render_nudge(console, payload, vault)
    elif args.json:
        console.data(_cli_json(payload))
    else:
        _render_table(console, payload, args.wide)
    return EXIT_SUCCESS


def _report_unconfigured(
    console: Console, state: ConfigState, detail: str, remediation: str
) -> int:
    """Non-READY states all exit ``3``; render the state-specific remediation."""
    if state == ConfigState.UNCONFIGURED:
        return unconfigured(console)
    console.error(detail)
    if remediation:
        console.error(f"To fix: {remediation}")
    return EXIT_NOT_CONFIGURED


def _cli_json(payload: dict[str, Any]) -> str:
    """CLI ``--json``: the status-v1 field set, plus the gate and the loop with their band."""
    cli_payload = {
        "schema_version": payload["schema_version"],
        "vault": payload["vault"],
        "compile_ready_threshold": payload["compile_ready_threshold"],
        "topics": [
            {
                "topic": t["topic"],
                "pages": t["pages"],
                "curated": t["curated"],
                "to_compile_ready": t["to_compile_ready"],
                "band": t["band"],
                "canary": t["canary"],
            }
            for t in payload["topics"]
        ],
        "totals": {
            "topics": payload["totals"]["topics"],
            "pages": payload["totals"]["pages"],
            "curated": payload["totals"]["curated"],
        },
        "last_lint": payload["last_lint"],
        "unpushed": payload["unpushed"],
        "human_touch": payload["human_touch"],
        "gate": payload["gate"],
        "loop": payload["loop"],
    }
    return json.dumps(cli_payload, ensure_ascii=False, indent=2)


def _fired_canary_alarms(topics: list[dict[str, Any]]) -> tuple[int, int]:
    """How many fired canary alarms say the main answers rose, and how many say they held.

    Counted from each row's ``canary_alarm.word`` alone; a row with no alarm, and a word that
    is neither, count in neither.
    """
    words = [
        alarm["word"]
        for t in topics
        if isinstance(alarm := t.get("canary_alarm"), dict) and isinstance(alarm.get("word"), str)
    ]
    return words.count("rose"), words.count("held")


def render_nudge(console: Console, payload: dict[str, Any], vault: ResolvedVault) -> None:
    """Print the SessionStart nudge: active KB, topic list, then attention items.

    Leads with the active knowledge base (name + path) so every session states
    which vault is live -- the honest, ground-truth answer to "which KB am I on?"
    (the nudge only runs once a vault has resolved READY). Both callers
    (``home`` and ``status --nudge``) now request ``view="attention"``, so this
    reads the per-topic ``suggestions.pending`` / ``suggestions.refused_awaiting_rework``
    / ``compile_ready`` / ``runner.alive`` fields -- unchanged field names,
    computed identically in the ``summary`` view too, which is why a
    ``summary``-shaped payload still renders correctly here.

    Two ``attention``-only fields are read defensively via ``.get`` so a
    ``summary`` payload (which never computes them) renders without them
    rather than raising: ``last_lint.stale`` (a staleness line only -- never a
    re-walked count) and ``drift`` (one unconditional line stating drift is
    not checked from the CLI -- there is no expand affordance here, so an
    anchor is never resolved). A row's ``canary_alarm`` is read the same way: null
    or absent adds nothing, and a fired one adds one clause counted from its
    ``word``, never from its message. There is deliberately no drifted-notes item:
    the attention payload never computes ``totals.notes.drifted`` (resolving
    note anchors is exactly the cost dec-092's cheap view refuses to pay), so
    a clause reading it could never fire and would document a signal the
    nudge cannot deliver.
    """
    console.data(f"Active KB: {vault.name} ({vault.path})")
    topics = payload["topics"]
    names = [t["topic"] for t in topics]
    if names:
        console.data(f"This vault covers topics: {', '.join(names)}")

    pending = sum(t["suggestions"]["pending"] for t in topics)
    refused = sum(t["suggestions"]["refused_awaiting_rework"] for t in topics)
    # `or {}` rather than a `.get` default: a payload that nulls `runner`
    # explicitly hands back `None`, which `.get("runner", {})` would return and
    # then dereference.
    compile_ready = sum(1 for t in topics if t.get("compile_ready"))
    running = sum(1 for t in topics if (t.get("runner") or {}).get("alive"))
    # The four signals below mirror the dashboard Home inbox's derivations
    # exactly (`attentionRows.ts`) -- the CLI nudge once rendered only four of
    # the (then) seven attention signals, so a jammed gate or a rotting gap
    # queue was visible on one surface and silent on the other. All are read
    # defensively so an older payload renders one signal short rather than
    # raising.
    unreachable = sum(
        1 for t in topics if (t.get("gate") or {}).get("baseline_unreachable") is not None
    )
    aborted = sum(1 for t in topics if (t.get("arena") or {}).get("stage") == "aborted")
    undiscovered_gaps = sum(
        (t.get("gaps") or {}).get("open_total", 0)
        for t in topics
        if (t.get("gaps") or {}).get("open_total", 0)
        and not (t.get("suggestions") or {}).get("total", 0)
    )
    # A gap the last drain found every candidate for already stored in the
    # vault: acquisition is done, so the fault is retrieval or linking (or the
    # gap is stale and wants dismissing). Server-stamped on the gap record, so
    # this is a plain count read, never a discovery run.
    answered_gaps = sum((t.get("gaps") or {}).get("answered_in_vault", 0) for t in topics)
    items = []
    if unreachable:
        items.append(f"{unreachable} gate(s) blocked -- baseline unreachable, rebaseline needed")
    if refused:
        items.append(f"{refused} refused-awaiting-rework")
    if aborted:
        items.append(f"{aborted} arena race(s) aborted")
    rose, held = _fired_canary_alarms(topics)
    if rose or held:
        items.append(nudge_clause(rose, held))
    if pending:
        items.append(f"{pending} pending suggestion(s)")
    if undiscovered_gaps:
        items.append(f"{undiscovered_gaps} open gap(s) with no discovery run yet")
    if answered_gaps:
        items.append(
            f"{answered_gaps} open gap(s) the vault already answers -- "
            "fix retrieval/linking, or dismiss"
        )
    if compile_ready:
        items.append(f"{compile_ready} topic(s) compile-ready")
    if running:
        items.append(f"{running} runner(s) running")
    if items:
        console.data("Needs attention: " + ", ".join(items))
    _render_human_touch(console, payload)

    last_lint = payload.get("last_lint")
    if isinstance(last_lint, dict) and last_lint.get("stale"):
        console.data(
            f"Last lint recorded {last_lint['date']} is stale ({last_lint['age_days']} day(s) old)."
        )

    if payload.get("drift") is not None:
        console.data("Drift: not checked from the CLI -- expand it in the dashboard.")


def _render_table(console: Console, payload: dict[str, Any], wide: bool) -> None:
    """Print the counts table to stdout, truncating topic names to ``$COLUMNS``."""
    vault_path = payload["vault"]
    topics = payload["topics"]
    console.data(f"knotica status    vault: {vault_path}")
    console.data("")
    if not topics:
        console.data("no topics yet — create one with the create_topic tool")
    else:
        _render_rows(console, topics, wide)
    console.data("")
    _render_footer(console, payload)


def _render_rows(console: Console, topics: list[dict[str, Any]], wide: bool) -> None:
    """Render the aligned per-topic rows with a header."""
    fixed = len("  ") + len("  pages") + len("  curated") + len("  to-compile")
    budget = max(8, columns(wide) - fixed)
    name_width = min(budget, max(len("topic"), *(len(t["topic"]) for t in topics)))
    header = f"  {'topic'.ljust(name_width)}  pages  curated  to-compile"
    console.data(header)
    for topic in topics:
        name = truncate(topic["topic"], name_width)
        console.data(
            f"  {name.ljust(name_width)}  {topic['pages']:>5}  {topic['curated']:>7}"
            f"  {topic['to_compile_ready']:>10}"
        )


def _render_footer(console: Console, payload: dict[str, Any]) -> None:
    """Render the vault-wide totals and the lint/remote status lines."""
    totals = payload["totals"]
    last_lint = payload["last_lint"]
    unpushed = payload["unpushed"]
    console.data(
        f"{totals['topics']} topic(s), {totals['pages']} page(s), "
        f"{totals['curated']} curated example(s)"
    )
    console.data(f"last lint: {last_lint or 'never'}")
    if unpushed is None:
        console.data("unpushed commits: n/a (no upstream configured)")
    else:
        console.data(f"unpushed commits: {unpushed}")
    _render_human_touch(console, payload)


def _render_human_touch(console: Console, payload: dict[str, Any]) -> None:
    """Print the metric line; a payload without the block (an older shape) prints none."""
    block = payload.get("human_touch")
    if block is not None:
        console.data(render_touch_metric(touch_metric_from_payload(block)))
