"""The step's names on the surfaces around the acts: the census rows, the operations, the
merge guard's entry, the plugin's command text, the server's instructions, the dashboard's
words, and the falsifier's script and record.

What the base publishes is frozen here, counted from the code at the step's base
(``e0de76c``), so no collection reads git history. What the step adds is read as the
difference from that base: the new values of ``Knotica-Operation`` and the merge guard's new
entry are whatever the code holds beyond the base's, and a scenario asserts how many there are
and where each is carried. The census spells the eleven new units as the design names them
(the ``vault`` tool's five new actions, the five commands under ``knotica vault`` and the bare
``knotica vault``), and the texts are read for the design's words for each act.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[3]

#: The census at the step's base, by class (148 units).
BASE_CENSUS = {"admin": 8, "instrument": 21, "operate": 18, "read": 62, "write": 39}
#: What the step adds to the census, by class.
STEP_UNITS = {"read": 5, "write": 2, "instrument": 4}
#: The one top-level command the step adds: the ``vault`` tool's twin, holding the five acts.
STEP_COMMAND = "vault"
BASE_OPERATIONS = 46
BASE_OPERATION_TRAILERS = frozenset({
    "arena-promote", "arena-state", "autonomy", "band-adopt", "baseline-policy",
    "baseline-probe", "canary-freeze", "canary-noise-record", "canary-record",
    "compile-promote", "compile-state", "create-topic", "curate-example", "eval-record",
    "gap-record", "gap-review", "gate-merge", "gate-outcome", "goal-verdict", "goals-approve",
    "golden-freeze", "golden-review", "guillotine-verdict", "hot-write", "loop-promote",
    "loop-state", "merge-attribute", "metrics-record", "migrate", "noise-record",
    "note-archive", "note-capture", "note-detach", "note-reanchor", "observe-merge",
    "progress-append", "quarantine-record", "rebaseline", "repair", "seed-train",
    "store-source", "suggestion-propose", "suggestion-review", "unattended-revert",
    "vault-init", "write-page",
})  # fmt: skip
BASE_ERROR_CODES = 23
BASE_ERROR_CODE_NAMES = frozenset({
    "ACCESS_DENIED", "ANCHOR_DEGRADED", "CLAIM_HELD", "GIT_ERROR", "GOAL_NOT_FOUND",
    "INVALID_ARGUMENT", "INVALID_CURSOR", "INVALID_FRONTMATTER", "LLM_API_ERROR", "LOCK_BUSY",
    "NOTE_NOT_FOUND", "NOT_CONFIGURED", "PAGE_NOT_FOUND", "RECORD_UNREADABLE", "RESERVED_NAME",
    "SEARCH_API_ERROR", "SECRET_SCRUBBED", "SOURCE_EXISTS", "SUGGESTION_NOT_APPROVED",
    "SUGGESTION_NOT_FOUND", "TOPIC_NOT_FOUND", "UNCLEAN_EXIT", "WRITER_FLOOR",
})  # fmt: skip
BASE_PUBLISHED_TOOLS = 21
BASE_PLUGIN_COMMANDS = 18  # every commands/*.md but the directory guide
BASE_COMMAND_NAMES = ("init", "desktop", "mcp", "status", "overview", "prompt", "home", "learn",
                      "answer", "improve", "fill", "tend", "service")  # fmt: skip
BASE_MERGE_GUARD = frozenset({"autonomy", "canary", "charter", "format", "goals",
                              "golden-review", "golden-set", "loop-state", "measurement"})  # fmt: skip
#: The sentence the dashboard says of a vault managed on its own at the base.
LATER_SENTENCE = "Connecting a vault to a catalog comes later."


# ---------------------------------------------------------------------------
# The census, the operations and the merge guard
# ---------------------------------------------------------------------------


def new_census_units() -> dict[str, str]:
    """The step's eleven units as the census spells them (``drivers.census``), with their class."""
    return {
        "vault.charter": "instrument",
        "vault.charter_read": "read",
        "vault.catalog_create": "instrument",
        "vault.catalog_build": "write",
        "vault.coverage": "read",
        "cli: vault": "read",
        "cli: vault charter": "read",
        "cli: vault charter approve": "instrument",
        "cli: vault catalog": "write",
        "cli: vault catalog create": "instrument",
        "cli: vault coverage": "read",
    }


def new_operations() -> frozenset[str]:
    """The values of ``Knotica-Operation`` the code holds beyond the base's."""
    return frozenset(operations()) - BASE_OPERATION_TRAILERS


def merge_guard_entries() -> frozenset[str]:
    from typing import get_args

    from knotica.core.vault_layout import MachineRecord

    return frozenset(get_args(MachineRecord))


def vault_charter_guard_entry() -> str:
    """The merge guard's one entry beyond the base's; a guard with none, or with several,
    fails the scenario saying so."""
    added = merge_guard_entries() - BASE_MERGE_GUARD
    assert len(added) == 1, f"the merge guard holds {sorted(added)} beyond the base's entries"
    return next(iter(added))


def operations() -> dict[str, Any]:
    from knotica.core.operation_classes import OPERATION_BY_TRAILER

    return dict(OPERATION_BY_TRAILER)


def error_codes() -> set[str]:
    from knotica.core.errors import ErrorCode

    return {code.value for code in ErrorCode}


def published_tools() -> int:
    from support.dispatch import build_full_server, list_tools

    return len(list_tools(build_full_server()))


def command_names() -> tuple[str, ...]:
    from knotica.cli import COMMAND_NAMES

    return tuple(COMMAND_NAMES)


def plugin_commands() -> list[Path]:
    return sorted(p for p in (REPO / "commands").glob("*.md") if p.name != "CLAUDE.md")


# ---------------------------------------------------------------------------
# Texts: the plugin's charter command, the server's instructions, the dashboard
# ---------------------------------------------------------------------------


def charter_command_text() -> str:
    return (REPO / "commands" / "charter.md").read_text(encoding="utf-8")


@dataclass(frozen=True)
class ActSpellings:
    """How a client's text calls each act: the words that call the vault charter's act in
    dry run and with apply, its read, and the build."""

    charter_dry_run: str
    charter_apply: str
    charter_read: str
    build: str


def act_spellings() -> ActSpellings:
    return ActSpellings(
        charter_dry_run="vault action=charter mode=dry-run",
        charter_apply="vault action=charter mode=apply",
        charter_read="vault action=charter_read",
        build="vault action=catalog_build",
    )


def check_spelling() -> str:
    """The name by which the server's instructions name the check."""
    return "vault action=coverage"


def server_instructions() -> str:
    from knotica.mcp_server.server import build_server

    return build_server().instructions or ""


def routing_passage() -> str:
    """The instructions' passage on where a question goes: from its routing clause to its last
    decision."""
    text = server_instructions()
    start = text.index("Route into knotica")
    return text[start : text.index("answer normally.", start)]


def dashboard_sources() -> dict[str, str]:
    """Every source file of the dashboard (not its tests) and its committed build, by path."""
    roots = [REPO / "dashboard" / "src"]
    texts: dict[str, str] = {}
    for root in roots:
        for path in sorted(root.rglob("*")):
            if path.is_file() and "__tests__" not in path.parts and path.suffix in {".ts", ".tsx"}:
                texts[str(path.relative_to(REPO))] = path.read_text(encoding="utf-8")
    return texts


@dataclass(frozen=True)
class DashboardWords:
    """The dashboard's words for each knowledge vault state and reason, the act that changes a
    vault on its own, the stale vault's build command, and the catalog's card heading."""

    states: dict[str, str]
    reasons: dict[str, str]
    acts: dict[str, str]
    build_command: str
    catalog_heading: str


def dashboard_words() -> DashboardWords:
    """The words of the overview's vault cards and catalog card, as the design gives them."""
    return DashboardWords(
        states={"connected": "connected", "stale": "stale", "on its own": "standalone"},
        reasons={
            "no charter": "cannot speak for a vault with no approved charter",
            "charter unreadable": "its charter cannot be read",
            "no catalog": "this machine has no catalog",
            "catalog unreadable": "the registered catalog cannot be read",
            "not listed": "the catalog was built before this vault was configured",
        },
        acts={
            "a person approving the charter": "/knotica:charter --vault",
            "a person creating the catalog": "knotica vault catalog create",
            "a build": "knotica vault catalog --apply",
        },
        build_command="knotica vault catalog --apply",
        catalog_heading="Catalog",
    )


# ---------------------------------------------------------------------------
# The falsifier
# ---------------------------------------------------------------------------

FALSIFIER_SCRIPT = REPO / "scripts" / "measure_catalog_routing.py"
FALSIFIER_RECORD = REPO / ".ai-state" / "measurements" / "CATALOG_FALSIFIER.md"
COVER_SHARE_RECORD = REPO / ".ai-state" / "measurements" / "CATALOG_COVER_SHARE.md"


def falsifier_argv() -> list[str]:
    """The measurement script, run with its own fixed seed; like the house's other
    measurement scripts it makes and removes its throwaway folder under the temporary
    directory it is given."""
    assert FALSIFIER_SCRIPT.is_file(), f"there is no measurement script at {FALSIFIER_SCRIPT}"
    return [str(FALSIFIER_SCRIPT)]


CANNOT_TELL, FIRED, NOT_FIRED = "cannot tell", "fired", "not fired"
VERDICTS = frozenset({CANNOT_TELL, FIRED, NOT_FIRED})
_SIZES = {100: r"100", 1000: r"1,?000", 10000: r"10,?000"}


@dataclass(frozen=True)
class Reading:
    """A printed reading in the specification's words: the verdict it gives at each size of
    100, 1,000 and 10,000 pages (``None`` where it gives none), and whether it names the
    cover threshold it set."""

    verdicts: dict[int, str | None]
    names_the_cover_threshold: bool


def reading(printed: str) -> Reading:
    """The verdict on the first line naming each size in pages, and whether the cover
    threshold is named."""
    verdicts: dict[int, str | None] = {}
    for size, spelled in _SIZES.items():
        found = re.search(
            rf"(?im)^.*(?<![\d,]){spelled}\s*pages\b.*?\b(not fired|fired|cannot tell)\b", printed
        )
        verdicts[size] = found.group(1).lower() if found else None
    return Reading(verdicts, "cover threshold" in printed.lower())


def record_cover_threshold() -> float:
    """The cover threshold the measurement record's first reading states it set."""
    assert FALSIFIER_RECORD.is_file(), f"there is no measurement record at {FALSIFIER_RECORD}"
    text = FALSIFIER_RECORD.read_text(encoding="utf-8")
    found = re.search(r"(?i)cover threshold[^.\n]{0,60}?(\d+\.\d+)", text)
    assert found, f"{FALSIFIER_RECORD.name} states no cover threshold as a number"
    return float(found.group(1))


def record_first_reading() -> str:
    """The script's whole output as the measurement record's first reading quotes it."""
    _, _, after = FALSIFIER_RECORD.read_text(encoding="utf-8").partition("\n## Reading\n")
    found = re.search(r"(?s)```\n(.*?)```", after)
    assert found, f"{FALSIFIER_RECORD.name} quotes no reading"
    return found.group(1)


def record_cover_share() -> float:
    """The cover share its record fixes, in the row of its parameters."""
    text = COVER_SHARE_RECORD.read_text(encoding="utf-8")
    found = re.search(r"(?m)^\| Cover share \| (\d\.\d+) \|$", text)
    assert found, f"{COVER_SHARE_RECORD.name} fixes no cover share"
    return float(found.group(1))


def python() -> str:
    return sys.executable
