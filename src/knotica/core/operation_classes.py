"""The closed set of operations that make a commit, and the trailer block that records one.

Every commit knotica makes ends in a block of four ``Key: value`` lines naming who
acted and the exact operation performed. The operation is a member of a closed
type, so a writer cannot commit an operation that is not declared here, and each
member carries its own class (a person's *decision*, or a *record* of what a run
produced), which is how a count of human decisions reads recorded data instead
of guessing from a title or a branch name.

Three enums keep a wrong pairing unrepresentable: a transaction takes a
``TransactionOperation`` (whose ``subject_op`` is the name the commit subject has
always carried, derived here so the two cannot drift), a merge takes a
``MergeOperation``, and the initial commit takes ``InitOperation``.

Evolution is additive: a trailer value, once written into history, is never
renamed or removed. A retired operation keeps its member, marked deprecated in a
comment. The module imports only the standard library and ``knotica.core.principal``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Literal

from knotica.core.principal import Principal, PrincipalError, parse_declaration

OperationClass = Literal["decision", "record"]

KIND_KEY = "Knotica-Principal-Kind"
ID_KEY = "Knotica-Principal-Id"
SURFACE_KEY = "Knotica-Surface"
OPERATION_KEY = "Knotica-Operation"

# The order the writer emits the four lines in; a reader accepts any order.
_BLOCK_KEYS = (KIND_KEY, ID_KEY, SURFACE_KEY, OPERATION_KEY)


class TransactionOperation(Enum):
    """An operation a ``VaultTransaction`` commits: ``(trailer, subject_op, class)``.

    ``subject_op`` is the operation name today's commit subjects carry, several
    members sharing one (`loop`, `arena` and `curate_example` each cover more than
    one exact operation), which is why the trailer exists.
    """

    trailer: str
    subject_op: str
    cls: OperationClass

    def __init__(self, trailer: str, subject_op: str, cls: OperationClass) -> None:
        self.trailer = trailer
        self.subject_op = subject_op
        self.cls = cls

    # A person's decisions.
    STORE_SOURCE = ("store-source", "store_source", "decision")
    WRITE_PAGE = ("write-page", "write_page", "decision")
    CREATE_TOPIC = ("create-topic", "create_topic", "decision")
    CURATE_EXAMPLE = ("curate-example", "curate_example", "decision")
    GOLDEN_FREEZE = ("golden-freeze", "curate_example", "decision")
    GOLDEN_REVIEW = ("golden-review", "golden_review", "decision")
    REBASELINE = ("rebaseline", "loop", "decision")
    BASELINE_POLICY = ("baseline-policy", "loop", "decision")
    BAND_ADOPT = ("band-adopt", "loop", "decision")
    CANARY_FREEZE = ("canary-freeze", "canary_freeze", "decision")
    ARENA_PROMOTE = ("arena-promote", "arena", "decision")
    GUILLOTINE_VERDICT = ("guillotine-verdict", "guillotine", "decision")
    NOTE_CAPTURE = ("note-capture", "note_capture", "decision")
    NOTE_REANCHOR = ("note-reanchor", "note_reanchor", "decision")
    NOTE_DETACH = ("note-detach", "note_detach", "decision")
    NOTE_ARCHIVE = ("note-archive", "note_archive", "decision")
    GAP_REVIEW = ("gap-review", "gap_review", "decision")
    SUGGESTION_REVIEW = ("suggestion-review", "suggestion_review", "decision")
    AUTONOMY = ("autonomy", "autonomy", "decision")
    UNATTENDED_REVERT = ("unattended-revert", "unattended_revert", "decision")
    GOALS_APPROVE = ("goals-approve", "goals_approve", "decision")
    HOT_WRITE = ("hot-write", "hot_write", "decision")
    VAULT_CHARTER_APPROVE = ("vault-charter-approve", "vault_charter_approve", "decision")
    FLOORS_SWITCH = ("floors-switch", "floors_switch", "decision")

    # Records of what a run produced or where it stands, and vault upkeep.
    LOOP_STATE = ("loop-state", "loop", "record")
    QUARANTINE_RECORD = ("quarantine-record", "loop", "record")
    GATE_OUTCOME = ("gate-outcome", "suggestion_review", "record")
    MERGE_ATTRIBUTE = ("merge-attribute", "loop", "record")
    ARENA_STATE = ("arena-state", "arena", "record")
    COMPILE_STATE = ("compile-state", "compile", "record")
    EVAL_RECORD = ("eval-record", "eval", "record")
    NOISE_RECORD = ("noise-record", "noise_record", "record")
    CANARY_RECORD = ("canary-record", "canary_record", "record")
    CANARY_NOISE_RECORD = ("canary-noise-record", "canary_noise_record", "record")
    METRICS_RECORD = ("metrics-record", "compile", "record")
    BASELINE_PROBE_RECORD = ("baseline-probe", "baseline_probe", "record")
    GAP_RECORD = ("gap-record", "gap_record", "record")
    SUGGESTION_PROPOSE = ("suggestion-propose", "suggestion_propose", "record")
    SEED_TRAIN = ("seed-train", "seed_train", "record")
    MIGRATE = ("migrate", "migrate", "record")
    REPAIR = ("repair", "repair", "record")
    GOAL_VERDICT = ("goal-verdict", "goal_verdict", "record")
    PROGRESS_APPEND = ("progress-append", "progress_append", "record")
    CATALOG_BUILD = ("catalog-build", "catalog_build", "record")
    FLOORS_VERDICT = ("floors-verdict", "floors_verdict", "record")


class MergeOperation(Enum):
    """An operation that merges a branch: ``(trailer, class)``."""

    trailer: str
    cls: OperationClass

    def __init__(self, trailer: str, cls: OperationClass) -> None:
        self.trailer = trailer
        self.cls = cls

    COMPILE_PROMOTE = ("compile-promote", "decision")
    LOOP_PROMOTE = ("loop-promote", "decision")
    GATE_MERGE = ("gate-merge", "record")
    OBSERVE_MERGE = ("observe-merge", "record")
    SOURCE_REFRESH = ("source-refresh", "record")


class InitOperation(Enum):
    """The commit that initializes a new vault: ``(trailer, class)``."""

    trailer: str
    cls: OperationClass

    def __init__(self, trailer: str, cls: OperationClass) -> None:
        self.trailer = trailer
        self.cls = cls

    VAULT_INIT = ("vault-init", "record")


CommitOperation = TransactionOperation | MergeOperation | InitOperation


def _index_by_trailer(
    operations: Iterable[CommitOperation],
) -> Mapping[str, CommitOperation]:
    """Index members by trailer value, refusing two members that share one."""
    index: dict[str, CommitOperation] = {}
    for operation in operations:
        if operation.trailer in index:
            raise AssertionError(f"trailer value {operation.trailer!r} is declared twice")
        index[operation.trailer] = operation
    return MappingProxyType(index)


OPERATION_BY_TRAILER: Mapping[str, CommitOperation] = _index_by_trailer(
    (*TransactionOperation, *MergeOperation, *InitOperation)
)


@dataclass(frozen=True)
class RecordedCommit:
    """What a commit's trailer block says: who acted, and the exact operation."""

    principal: Principal
    operation: CommitOperation


def render_trailer_block(principal: Principal, operation: CommitOperation) -> str:
    """Render the four ``Key: value`` lines, in the fixed order, without a trailing newline."""
    values = (principal.kind, principal.id, principal.surface, operation.trailer)
    return "\n".join(f"{key}: {value}" for key, value in zip(_BLOCK_KEYS, values, strict=True))


def read_trailer_block(text: str) -> RecordedCommit | None:
    """Read a commit message's trailer block; ``None`` when it is not a complete, valid one.

    Total: a missing or repeated key, a value that does not parse, or an operation
    outside the closed set reads as ``None`` (the commit is "unknown"), never as an
    error. A key anywhere in the message counts, so a forged second block cannot win.
    """
    found = _collect_keys(text)
    if found is None:
        return None
    try:
        principal = _parse_principal(found)
    except PrincipalError:
        return None
    operation = OPERATION_BY_TRAILER.get(found[OPERATION_KEY])
    return None if operation is None else RecordedCommit(principal, operation)


def _collect_keys(text: str) -> dict[str, str] | None:
    """The value of each of the four keys, or ``None`` when one is missing or repeated."""
    found: dict[str, str] = {}
    for line in text.split("\n"):
        key, separator, value = line.partition(":")
        if not separator or key not in _BLOCK_KEYS:
            continue
        if key in found:
            return None
        # Only spaces and tabs are trimmed: a stray carriage return must reach the parser.
        found[key] = value.strip(" \t")
    return found if len(found) == len(_BLOCK_KEYS) else None


def _parse_principal(found: Mapping[str, str]) -> Principal:
    kind, id_ = found[KIND_KEY], found[ID_KEY]
    # ``parse_declaration`` fills a missing kind or id with a default; a record must name both.
    if not kind or not id_:
        raise PrincipalError("a recorded principal names both a kind and an id")
    return parse_declaration(kind, id_, surface=found[SURFACE_KEY])
