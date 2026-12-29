"""The capability class of every unit of work knotica offers, declared once as immutable data.

A *unit* is what an access decision is made about: a published MCP tool that takes no
action, an action of a tool or of a lane-routed verb, a form of one action whose
arguments select acts of different classes, a command of the command line, a mode of
``improve loop``, ``improve eval``, ``improve freeze`` or ``tend doctor unattended``, or the
loop pass on its schedule. A lane tool is not a unit: a call through it is the unit it routes to, so a unit's class never depends
on the surface or the lane it came through.

Every unit has exactly one class, that of its strongest effect, from the weakest to the
strongest: ``read`` (no change, no spending), ``write`` (any other change), ``operate``
(spending money or running a loop pass), ``admin`` (which vaults knotica knows, how it
is set up on the machine) and ``instrument`` (what knowledge is measured against, whether
the loop may act on it unattended, and whether a failed floor refuses a candidate: a
baseline set by hand, the golden set, a topic's autonomy switch or its floors' switch). A
dry run shares its apply's class and both phases of a two-phase call share the second's,
with one exception: the plan form of the unattended revert is a read, because it only
reports what the apply would undo, while its apply is ``instrument``.

The module is standard library plus ``core.operation_classes``; nothing in it reads a
file, a clock or a vault. A test compares the keys of ``CLASSIFICATION`` with the live
server and the live parser tree both ways, so a unit added without a class, or a class
kept for a unit that is gone, fails the verification chain.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, assert_never

from knotica.core.operation_classes import TransactionOperation

CapabilityClass = Literal["read", "write", "operate", "admin", "instrument"]

#: From the weakest effect to the strongest.
CLASSES: tuple[CapabilityClass, ...] = ("read", "write", "operate", "admin", "instrument")

#: The mode of ``improve loop`` that runs when no mode flag is given.
WATCH_MODE = "watch"
#: The modes that act on a topic's canary: generating it, freezing it, evaluating it and measuring
#: it. The spelling is the flags the parser reads, so the classification and the parser cannot
#: name them differently. Freezing is a mode of ``improve freeze``, the other three of ``improve eval``.
CANARY_GENERATION_MODE = "--canary --bootstrap"
CANARY_FREEZE_MODE = "--canary"
CANARY_EVALUATION_MODE = "--canary"
CANARY_MEASUREMENT_MODE = "--canary --repeats"
#: The forms of ``loop cadence``: reading the setting, changing it.
CADENCE_READ = "read"
CADENCE_CHANGE = "change"
#: The forms of ``vault_health unattended``: the plan of the repair, and its apply.
UNATTENDED_PLAN = "plan"
UNATTENDED_APPLY = "apply"
#: The mode of ``tend doctor unattended`` that applies a plan.
UNATTENDED_APPLY_MODE = "--apply"


@dataclass(frozen=True)
class McpUnit:
    """A flat tool, a verb's action, or one form of an action; never a lane tool."""

    verb: str
    action: str | None = None
    form: str | None = None


@dataclass(frozen=True)
class CommandUnit:
    """A command of the command line, or one mode of ``improve loop``, ``improve eval`` or ``improve freeze``."""

    command: str
    mode: str | None = None


@dataclass(frozen=True)
class ScheduledPass:
    """The loop pass started by its schedule, a single value."""


SCHEDULED_PASS = ScheduledPass()

Unit = McpUnit | CommandUnit | ScheduledPass

#: Hand-set commits an ``instrument`` unit makes. The vault-history writer refuses
#: each of them to a principal that is not a person, whatever route reached it.
INSTRUMENT_OPERATIONS: frozenset[TransactionOperation] = frozenset(
    {
        TransactionOperation.REBASELINE,
        TransactionOperation.BASELINE_POLICY,
        TransactionOperation.BAND_ADOPT,
        TransactionOperation.GOLDEN_FREEZE,
        TransactionOperation.GOLDEN_REVIEW,
        TransactionOperation.CANARY_FREEZE,
        TransactionOperation.CANARY_RECORD,
        TransactionOperation.CANARY_NOISE_RECORD,
        TransactionOperation.AUTONOMY,
        TransactionOperation.UNATTENDED_REVERT,
        TransactionOperation.GOALS_APPROVE,
        TransactionOperation.VAULT_CHARTER_APPROVE,
        TransactionOperation.FLOORS_SWITCH,
    }
)

# Flat tools, and verbs reached only through a lane, that take no action.
_FLAT: Mapping[CapabilityClass, tuple[str, ...]] = {
    "read": (
        "home",
        "search",
        "read_page",
        "list_topics",
        "list_links",
        "lint_check",
        "read_protocol",
        "wiki_status",
        "metrics_read",
        "diagnostics_read",
        "prompt_diff",
        "gaps_read",
        "suggestions_read",
        "session_status",
        "ingest_activity_read",
        "open_dashboard",
    ),
    "write": (
        "create_topic",
        "store_source",
        "write_page",
        "curate_example",
        "note_capture",
        "gap_report",
        "review_gap",
        "ingest_progress",
        "baseline_probe",
        "source_ingest_open",
    ),
    # Each of these bills; the single-call ones have no preview phase to rely on.
    "operate": ("query", "gapfill_discover", "source_ingest_submit"),
}

# Verbs that take an action, by class. ``suggestions_review`` takes its own action
# like the dispatchers do, so its five transitions are five units.
_ACTIONS: Mapping[CapabilityClass, Mapping[str, tuple[str, ...]]] = {
    "read": {
        "arena": ("status", "history"),
        "branches": ("scoreboard",),
        "compile": ("status",),
        "datasets": ("inventory", "records"),
        "floors": ("read",),
        "goals": ("read",),
        "golden": ("load",),
        "hot": ("read",),
        "notes": ("list", "read", "drift"),
        "progress": ("read",),
        "session": ("begin",),
        "vault_health": ("doctor", "okf_check", "lint", "metadata_tree"),
        "vault": ("list", "overview", "status", "coverage", "charter_read"),
    },
    "write": {
        "branches": ("promote", "promote_loop", "delete"),
        "compile": ("promote",),
        "hot": ("write",),
        "notes": ("reanchor", "detach", "promote", "archive"),
        "progress": ("append",),
        "session": ("claim", "end"),
        "vault_health": ("repair", "okf_repair"),
        "suggestions_review": ("approve", "reject", "defer", "mark_ingested", "withdraw"),
        "vault": ("catalog_build",),
    },
    "operate": {
        "compile": ("run",),
        "datasets": ("bootstrap", "bootstrap_train"),
        "goals": ("check",),
        "loop": ("run_once", "run_eval"),
    },
    "admin": {"vault": ("use", "add", "create")},
    "instrument": {
        "datasets": ("freeze",),
        # Turned on, a failed floor refuses a candidate, so a person alone turns it either way.
        "floors": ("switch",),
        "goals": ("charter",),
        "golden": ("save",),
        "loop": ("set_baseline", "rebaseline", "baseline_policy", "adopt_band", "autonomy"),
        # Approving a vault's charter and creating the catalog are a person's acts.
        "vault": ("charter", "catalog_create"),
    },
}

# ``loop cadence`` reads with none of its change arguments and is an admin act with any.
_CADENCE: Mapping[str, CapabilityClass] = {CADENCE_READ: "read", CADENCE_CHANGE: "admin"}

# The plan of the unattended repair only reports what the apply would do; the apply moves a branch
# and commits as the person, so a person's confirm is the one thing that makes it.
_UNATTENDED: Mapping[str, CapabilityClass] = {
    UNATTENDED_PLAN: "read",
    UNATTENDED_APPLY: "instrument",
}

# A bare lane or group (``knotica improve``) prints its help or its rail: it reads.
_COMMANDS: Mapping[CapabilityClass, tuple[str, ...]] = {
    "read": (
        "desktop",
        "improve",
        "improve diagnose",
        "improve floors",
        "improve floors replay",
        "improve goals",
        "improve hot",
        "improve progress",
        "improve session",
        "tend",
        "fill",
        "service",
        "tend okf",
        "desktop status",
        "mcp",
        "status",
        "overview",
        "prompt",
        "home",
        "learn",
        "answer",
        "tend doctor",
        "tend doctor unattended",
        "tend okf check",
        "service status",
        "vault",
        "vault charter",
        "vault coverage",
    ),
    "write": (
        "improve hot write",
        "improve session claim",
        "improve session end",
        "improve promote",
        "tend doctor repair",
        "tend okf export",
        "tend okf repair",
        "tend migrate",
        "tend guillotine",
        "vault catalog",
    ),
    "operate": (
        "improve eval",
        "improve compile",
        "improve bootstrap-train",
        "improve goals check",
        "fill discover",
    ),
    "admin": ("init", "desktop install", "service install", "service uninstall"),
    "instrument": (
        "improve floors switch",
        "improve freeze",
        "vault charter approve",
        "vault catalog create",
    ),
}

# One entry per mode of ``improve loop``; each is a different act, so each has its own class.
_IMPROVE_LOOP_MODES: Mapping[str, CapabilityClass] = {
    "--once": "operate",
    WATCH_MODE: "operate",
    "--mark-observed": "write",
    "--set-baseline": "instrument",
    "--rebaseline": "instrument",
    "--baseline-policy": "instrument",
    "--adopt-band": "instrument",
    # Switching a topic's autonomy lets the loop act on it unattended, and a person alone may.
    "--autonomy": "instrument",
    # The pass's reading is the caller's, so a baseline it freezes is a value the caller chose.
    "--fake-scalar": "instrument",
}


# Without ``--apply`` the command prints the plan, which is a read.
_TEND_DOCTOR_UNATTENDED_MODES: Mapping[str, CapabilityClass] = {UNATTENDED_APPLY_MODE: "instrument"}


# A repeat run evaluates the topic several times: more spend than the command's one evaluation.
# Generating a canary, evaluating it and measuring it are a person's acts: they write what a topic
# is measured against, or what its canary reads.
_IMPROVE_EVAL_MODES: Mapping[str, CapabilityClass] = {
    "--repeats": "operate",
    CANARY_GENERATION_MODE: "instrument",
    CANARY_EVALUATION_MODE: "instrument",
    CANARY_MEASUREMENT_MODE: "instrument",
}

# Freezing the canary sets what the topic is measured against, as freezing the golden set does.
_IMPROVE_FREEZE_MODES: Mapping[str, CapabilityClass] = {CANARY_FREEZE_MODE: "instrument"}


def census_name(unit: Unit) -> str:
    """The one spelling of a unit, shared by the census document and its readers."""
    match unit:
        case McpUnit():
            name = unit.verb if unit.action is None else f"{unit.verb}.{unit.action}"
            return name if unit.form is None else f"{name} ({unit.form})"
        case CommandUnit():
            name = f"cli: {unit.command}"
            if unit.mode is None:
                return name
            return f"{name} ({unit.mode})" if unit.mode == WATCH_MODE else f"{name} {unit.mode}"
        case ScheduledPass():
            return "loop pass on its schedule"
        case _:
            assert_never(unit)


#: The census names of the units that act on a topic's canary. A refusal of one of them says so
#: (see ``core.access.Refusal.fix``); derived from the modes' spelling, so it cannot drift from them.
CANARY_UNITS: frozenset[str] = frozenset(
    {
        census_name(CommandUnit("improve eval", CANARY_GENERATION_MODE)),
        census_name(CommandUnit("improve eval", CANARY_EVALUATION_MODE)),
        census_name(CommandUnit("improve eval", CANARY_MEASUREMENT_MODE)),
        census_name(CommandUnit("improve freeze", CANARY_FREEZE_MODE)),
    }
)

#: The census names of the units that switch a topic's autonomy. A refusal of one of them says the
#: switch is a person's to make (see ``core.access.Refusal.fix``).
AUTONOMY_UNITS: frozenset[str] = frozenset(
    {
        census_name(McpUnit("loop", "autonomy")),
        census_name(CommandUnit("improve loop", "--autonomy")),
    }
)

#: The census names of the units that turn a topic's floors' switch. A refusal of one of them says
#: what the switch does and whose it is (see ``core.access.Refusal.fix``).
FLOORS_SWITCH_UNITS: frozenset[str] = frozenset(
    {
        census_name(McpUnit("floors", "switch")),
        census_name(CommandUnit("improve floors switch")),
    }
)


def _declared() -> Iterable[tuple[Unit, CapabilityClass]]:
    for cls, verbs in _FLAT.items():
        yield from ((McpUnit(verb), cls) for verb in verbs)
    for cls, by_verb in _ACTIONS.items():
        for verb, actions in by_verb.items():
            yield from ((McpUnit(verb, action), cls) for action in actions)
    yield from ((McpUnit("loop", "cadence", form), cls) for form, cls in _CADENCE.items())
    yield from (
        (McpUnit("vault_health", "unattended", form), cls) for form, cls in _UNATTENDED.items()
    )
    for cls, commands in _COMMANDS.items():
        yield from ((CommandUnit(command), cls) for command in commands)
    yield from (
        (CommandUnit("improve loop", mode), cls) for mode, cls in _IMPROVE_LOOP_MODES.items()
    )
    yield from (
        (CommandUnit("tend doctor unattended", mode), cls)
        for mode, cls in _TEND_DOCTOR_UNATTENDED_MODES.items()
    )
    yield from (
        (CommandUnit("improve eval", mode), cls) for mode, cls in _IMPROVE_EVAL_MODES.items()
    )
    yield from (
        (CommandUnit("improve freeze", mode), cls) for mode, cls in _IMPROVE_FREEZE_MODES.items()
    )
    yield SCHEDULED_PASS, "operate"


def _index(pairs: Iterable[tuple[Unit, CapabilityClass]]) -> Mapping[Unit, CapabilityClass]:
    """The read-only map of ``pairs``; a unit listed twice is a declaration error."""
    classified: dict[Unit, CapabilityClass] = {}
    for unit, cls in pairs:
        if unit in classified:
            raise ValueError(f"unit declared twice: {census_name(unit)}")
        classified[unit] = cls
    return MappingProxyType(classified)


CLASSIFICATION: Mapping[Unit, CapabilityClass] = _index(_declared())

#: The verbs whose action is part of the unit, derived so it cannot disagree with the keys.
ACTION_VERBS: frozenset[str] = frozenset(
    unit.verb for unit in CLASSIFICATION if isinstance(unit, McpUnit) and unit.action is not None
)
