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
import shlex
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
from knotica.core.attention_signals import SignalKind
from knotica.core.canary_words import nudge_clause
from knotica.core.config import ConfigState, ResolvedVault, diagnose
from knotica.core.hot_print import PRINT_BUDGET_BYTES, gather_layers, render_hot_section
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


#: The command that previews the repair of the two unattended kinds; ``{vault}`` is the vault's
#: name, quoted for the shell when the clause is worded.
_PREVIEW_REPAIR = "knotica tend doctor unattended --vault {vault}"

#: The nudge's clauses on either side of the canary's, in the order they are said. A clause is
#: a signal kind and its words; the count is the kind's ``count`` summed over the topics.
_CLAUSES_BEFORE_CANARY: tuple[tuple[SignalKind, str], ...] = (
    (
        SignalKind.BASELINE_UNREACHABLE,
        "{count} gate(s) blocked -- baseline unreachable, rebaseline needed",
    ),
    (SignalKind.REFUSED_REWORK, "{count} refused-awaiting-rework"),
    (SignalKind.ARENA_ABORTED, "{count} arena race(s) aborted"),
)
_CLAUSES_AFTER_CANARY: tuple[tuple[SignalKind, str], ...] = (
    (SignalKind.PENDING_SUGGESTIONS, "{count} pending suggestion(s)"),
    (SignalKind.GAPS_AWAITING_DISCOVERY, "{count} open gap(s) with no discovery run yet"),
    (
        SignalKind.GAPS_ANSWERED_IN_VAULT,
        "{count} open gap(s) the vault already answers -- fix retrieval/linking, or dismiss",
    ),
    (SignalKind.COMPILE_READY, "{count} topic(s) compile-ready"),
    (SignalKind.RUNNER_ACTIVE, "{count} runner(s) running"),
    (
        SignalKind.INSTRUMENT_CHANGED,
        "{count} instrument change(s) no person made -- preview the repair: " + _PREVIEW_REPAIR,
    ),
    (
        SignalKind.UNATTENDED_COMMITS,
        "{count} unattended commit(s) not pushed -- preview the repair: " + _PREVIEW_REPAIR,
    ),
)


def _signals_of_kind(topic: dict[str, Any], kind: SignalKind) -> list[dict[str, Any]]:
    """The topic's signal rows of ``kind``; a row without ``signals`` has none."""
    return [row for row in topic.get("signals") or () if row["kind"] == kind]


def _signal_total(topics: list[dict[str, Any]], kind: SignalKind) -> int:
    """The ``count`` of every row of ``kind``, summed over the topics."""
    return sum(row["count"] for topic in topics for row in _signals_of_kind(topic, kind))


def _fired_canary_alarms(topics: list[dict[str, Any]]) -> tuple[int, int]:
    """How many topics' fired canary alarms say the main answers rose, and how many say held.

    A topic counts when it carries a ``canary_alarm`` signal, and its word is read from the
    row's ``canary_alarm.word`` alone; a word that is neither counts in neither.
    """
    words = [
        (topic.get("canary_alarm") or {}).get("word")
        for topic in topics
        if _signals_of_kind(topic, SignalKind.CANARY_ALARM)
    ]
    return words.count("rose"), words.count("held")


def _clauses(
    topics: list[dict[str, Any]], clauses: tuple[tuple[SignalKind, str], ...], vault: str
) -> list[str]:
    """The words of each kind of ``clauses`` that some topic carries, in their order."""
    totals = ((template, _signal_total(topics, kind)) for kind, template in clauses)
    return [
        template.format(count=total, vault=shlex.quote(vault))
        for template, total in totals
        if total
    ]


def _attention_items(topics: list[dict[str, Any]], vault: str) -> list[str]:
    """Every clause of the ``Needs attention:`` line, from the server's ``signals`` alone."""
    items = _clauses(topics, _CLAUSES_BEFORE_CANARY, vault)
    rose, held = _fired_canary_alarms(topics)
    if rose or held:
        items.append(nudge_clause(rose, held))
    return items + _clauses(topics, _CLAUSES_AFTER_CANARY, vault)


def render_nudge(console: Console, payload: dict[str, Any], vault: ResolvedVault) -> None:
    """Print the SessionStart nudge: active KB, topic list, attention items, then hot layers.

    Leads with the active knowledge base (name + path) so every session states
    which vault is live -- the honest, ground-truth answer to "which KB am I on?"
    (the nudge only runs once a vault has resolved READY). Both callers
    (``home`` and ``status --nudge``) request ``view="attention"``.

    The attention items are the server's own ``signals`` of each topic row, counted
    and worded here and decided nowhere here: a row without ``signals`` says nothing,
    however its other fields read. The canary clause counts the topics carrying a
    ``canary_alarm`` signal by that row's ``canary_alarm.word``, never by its message.

    The hot layers of the vault's topics follow every base line, quoted and cut to what those
    lines leave of ``PRINT_BUDGET_BYTES``; their failure costs the section only.

    Two ``attention``-only fields are read defensively via ``.get`` so a
    ``summary`` payload (which never computes them) renders without them
    rather than raising: ``last_lint.stale`` (a staleness line only -- never a
    re-walked count) and ``drift`` (one unconditional line stating drift is
    not checked from the CLI -- there is no expand affordance here, so an
    anchor is never resolved). There is deliberately no drifted-notes item:
    the attention payload never computes ``totals.notes.drifted`` (resolving
    note anchors is exactly the cost dec-092's cheap view refuses to pay), so
    a clause reading it could never fire and would document a signal the
    nudge cannot deliver.
    """
    lines = _base_lines(payload, vault)
    for line in lines:
        console.data(line)
    _render_hot_section(console, payload, vault, lines)


def _base_lines(payload: dict[str, Any], vault: ResolvedVault) -> list[str]:
    """The lines the nudge printed before it carried the hot section, in their order."""
    lines = [f"Active KB: {vault.name} ({vault.path})"]
    topics = payload["topics"]
    names = [t["topic"] for t in topics]
    if names:
        lines.append(f"This vault covers topics: {', '.join(names)}")

    items = _attention_items(topics, vault.name)
    if items:
        lines.append("Needs attention: " + ", ".join(items))
    lines.extend(_human_touch_lines(payload))

    last_lint = payload.get("last_lint")
    if isinstance(last_lint, dict) and last_lint.get("stale"):
        lines.append(
            f"Last lint recorded {last_lint['date']} is stale ({last_lint['age_days']} day(s) old)."
        )

    if payload.get("drift") is not None:
        lines.append("Drift: not checked from the CLI -- expand it in the dashboard.")
    return lines


def _render_hot_section(
    console: Console, payload: dict[str, Any], vault: ResolvedVault, base_lines: list[str]
) -> None:
    """Print the vault's hot layers within what the base lines leave of the output's budget.

    Guarded on its own: whatever goes wrong reading or rendering the layers omits the section
    and nothing else, so the session start never loses the lines it always had nor its exit status.
    """
    budget = PRINT_BUDGET_BYTES - sum(len(line.encode("utf-8")) + 1 for line in base_lines)
    try:
        layers = gather_layers(LocalFSStore(vault.path), (t["topic"] for t in payload["topics"]))
        section = render_hot_section(vault.name, layers, budget)
    except Exception as error:  # the section is an extra; it must never cost the base
        console.debug(f"hot layers not printed: {error}")
        return
    for line in section:
        console.data(line)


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


def _human_touch_lines(payload: dict[str, Any]) -> list[str]:
    """The metric line; a payload without the block (an older shape) has none."""
    block = payload.get("human_touch")
    return [] if block is None else [render_touch_metric(touch_metric_from_payload(block))]


def _render_human_touch(console: Console, payload: dict[str, Any]) -> None:
    """Print the metric line, when the payload has one."""
    for line in _human_touch_lines(payload):
        console.data(line)
