"""Per-parameter schema grounding -- one declaration per parameter *meaning*.

A tool description is the executable interface for a model, and until now it
carried the whole burden: every one of the surface's parameters published as
``{"title": "Suggestion Id", "type": "string"}``, a title auto-derived from the
name and carrying nothing the name did not already carry. The legal values of
``decision``, ``mode``, ``status``, ``target`` and ``verdict`` lived only in
prose, kilobytes away from the field they constrain.

This module is the fix's single declaration. Each alias is an
:data:`~typing.Annotated` type carrying a :class:`~pydantic.Field` with a
one-sentence ``description`` and, for a closed vocabulary, an **advisory**
``enum``. Handlers annotate their own parameters with these aliases, so the
grounding is attached at the seam
:func:`~knotica.mcp_server.tools_dispatch_lane_common._lane_signature` already
reads -- a lane's union call shape inherits it with no second declaration to
drift.

Three rules hold this together:

* **Advisory, never enforced.** The enum rides in ``json_schema_extra``, never
  as a :data:`~typing.Literal`. A ``Literal`` would have pydantic reject an
  unknown value with a raw validation string, replacing this surface's typed
  ``{code, message, fix, retryable}`` envelope and losing the
  ``record_rejected_action`` signal. Advertised in the schema, enforced at the
  handler, is what keeps both.
* **The vocabulary is referenced, never copied.** Every :func:`grounded` call
  that publishes an enum passes the constant its own validation already reads.
  A value added to ``_ACTIONS`` or ``VALID_STATUS_VIEWS`` reaches the published
  schema for free.
* **One meaning, one alias.** A parameter name that means the same thing in
  every verb that declares it gets exactly one alias here, so the lane union
  sees identical metadata and preserves it. A name whose meaning genuinely
  differs per verb (``mode``, ``status``, ``target``, ``intent``) is annotated
  *locally* in each owning module instead: the lane union then sees disagreeing
  metadata and degrades to the plain type rather than publishing one verb's
  semantics over another's. See ``tools_dispatch_lane_common._optional``.

The ``str`` exception that module documents is preserved here by construction:
an alias over ``str`` stays a ``str``-annotated pydantic field (``Annotated``
metadata does not change ``FieldInfo.annotation``), so FastMCP's
``pre_parse_json`` still leaves string arguments alone.

:func:`grounded` returns the ``Field`` -- the *metadata* -- rather than the
finished alias, so every definition below reads ``Annotated[X, grounded(...)]``.
That is a subscript expression a type checker accepts as a type alias; a helper
returning the whole alias would be a plain call, and mypy would reject each
alias as "not valid as a type".
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Annotated, Any, get_args

from pydantic import Field

from knotica.core.band import Multiples
from knotica.core.comparison import MAX_MULTIPLE, MIN_MULTIPLE
from knotica.core.floors.verdict import Outcome as FloorsOutcome
from knotica.core.goals.read import WHICH_VALUES as GOALS_WHICH_VALUES
from knotica.core.hot_layer import HARD_LIMIT_BYTES as HOT_LIMIT_BYTES
from knotica.core.operations.adopt_band import OUT_OF_USE
from knotica.core.operations.adopt_band import BaselineFrom as BaselineFromType
from knotica.core.operations.switch_floors import STATES as SWITCH_STATES
from knotica.core.progress_journal import BODY_MAX_BYTES, TITLE_MAX_CHARS, WORK_ITEM_MAX_CHARS
from knotica.core.session.work_item import Outcome

__all__ = [
    "BASELINE_FROM_VALUES",
    "VERDICT_VALUES",
    "AlarmMultiple",
    "Answer",
    "AuditSeed",
    "AuditedFailures",
    "BaselineFrom",
    "BetterMultiple",
    "Branch",
    "Candidate",
    "CharterDraft",
    "ClaimOutcome",
    "CitationKey",
    "Confirm",
    "Content",
    "Cursor",
    "EntryBody",
    "EntryTitle",
    "GoalId",
    "GoalList",
    "GoalsWhich",
    "HotText",
    "Intent",
    "Limit",
    "Measurements",
    "NoteId",
    "OptionalLimit",
    "Page",
    "PrincipalId",
    "PrincipalKind",
    "PrincipalSurface",
    "Query",
    "Question",
    "Quote",
    "Reason",
    "RetireIds",
    "RunId",
    "SuggestionId",
    "SwitchedState",
    "Title",
    "Topic",
    "Vault",
    "Verdict",
    "VerdictId",
    "VerdictOutcome",
    "WorkItem",
    "WorseMultiple",
    "WrongFailures",
    "grounded",
]

#: The closed vocabulary shared by ``verdict`` wherever it appears -- the two
#: values ``curate_example`` writes and ``notes action=promote`` re-uses.
VERDICT_VALUES: tuple[str, ...] = ("good", "bad")

#: The two baselines ``loop action=adopt_band`` can leave in use -- read from the operation's own type.
BASELINE_FROM_VALUES: tuple[str, ...] = get_args(BaselineFromType)

_MULTIPLE_DEFAULTS = Multiples()


def grounded(description: str, values: Iterable[str] | None = None) -> Any:
    """The :class:`~pydantic.Field` a parameter's ``Annotated`` metadata carries.

    Args:
        description: One sentence stating the parameter's meaning, its default,
            and its unit where it has one.
        values: The closed vocabulary to publish as an advisory ``enum``. Pass
            the constant the handler's own validation reads, never a restated
            list -- that is what keeps the published set and the enforced set
            from diverging. A set is sorted so the wire order is deterministic;
            a sequence is published in the order it declares.
    """
    if values is None:
        return Field(description=description)
    published = list(values) if isinstance(values, list | tuple) else sorted(values)
    return Field(description=description, json_schema_extra={"enum": published})


# ---------------------------------------------------------------------------
# The cross-verb aliases. One per parameter *meaning*; a name below is declared
# by two or more verbs and means the same thing in every one of them.
# ---------------------------------------------------------------------------

Topic = Annotated[
    str,
    grounded(
        "Topic to act in -- a directory name directly under the vault root, never "
        "a path. Required by verbs that write; where optional it defaults to "
        "empty, which the verb reads as vault-wide."
    ),
]

Vault = Annotated[
    str,
    grounded(
        "Configured vault name to act on; empty (the default) uses the configured default_vault."
    ),
]

#: Shared by ``Limit`` and ``OptionalLimit``: the lane union publishes a grounding only
#: when every contributing verb's metadata is equal, so the two must not drift apart.
_LIMIT_DESCRIPTION = (
    "Maximum records to return in this call. Each verb applies its own default "
    "and ceiling (20/50 for the gap, suggestion and note queues; 10 for search)."
)

Limit = Annotated[int, grounded(_LIMIT_DESCRIPTION)]

# For a verb whose default is "none sent" rather than a number: the lane forwards only
# the arguments that are set, so a default the verb owns cannot be seen from the lane.
OptionalLimit = Annotated[int | None, grounded(_LIMIT_DESCRIPTION)]

Cursor = Annotated[
    str,
    grounded(
        "Opaque pagination token from a previous call's next_cursor; empty (the "
        "default) starts at the first page. Filters must stay identical across a "
        "paginated walk or the cursor is invalid."
    ),
]

Page = Annotated[
    str,
    grounded(
        "Page within the topic -- a topic-relative name (agent-memory), a "
        "vault-relative path as returned by search, or a bare citation key for a "
        "stored source."
    ),
]

Question = Annotated[
    str,
    grounded(
        "The natural-language question, in the user's own words -- what the wiki "
        "is being asked, or what the gap leaves unanswered."
    ),
]

Answer = Annotated[
    str,
    grounded(
        "The answer text this record carries, verbatim -- what was actually said, "
        "not a summary of it."
    ),
]

Query = Annotated[
    str,
    grounded(
        "The query text: the search string for search, or the question the curated example answers."
    ),
]

Quote = Annotated[
    str,
    grounded(
        "Exact substring of the page this record anchors to; it must appear in the "
        "page verbatim or the anchor is refused."
    ),
]

Reason = Annotated[
    str,
    grounded(
        "Free-text justification recorded with the decision. Required where the "
        "decision is terminal (reject, dismiss); advisory otherwise."
    ),
]

Content = Annotated[
    str,
    grounded(
        "Full markdown body to write, including frontmatter where the target "
        "requires it. Sent verbatim -- never a diff or a patch."
    ),
]

Title = Annotated[str, grounded("Human-readable title for the record being written.")]

CitationKey = Annotated[
    str,
    grounded(
        "Stable citation key identifying one stored source within its topic "
        "(lowercase, hyphenated, no path separators)."
    ),
]

SuggestionId = Annotated[
    str,
    grounded(
        "Id of one proposed-source record in the topic's suggestion queue, as "
        "returned by suggestions_read."
    ),
]

NoteId = Annotated[
    str,
    grounded("Id of one note in the personal-notes overlay, as returned by notes action=list."),
]

RunId = Annotated[
    str,
    grounded(
        "Id grouping one ingest run's journal entries; empty (the default) reads "
        "or appends to the topic's most recent run."
    ),
]

Branch = Annotated[
    str,
    grounded(
        "Git branch name in the vault repository, as returned by branches "
        "action=scoreboard; empty (the default) lets the verb pick its own."
    ),
]

Candidate = Annotated[
    str,
    grounded(
        "The handle to write on instead of the live vault's default branch: an open claim's "
        "candidate (improve action=session session_action=claim) or an open ingest session's "
        "(fill action=source_ingest_open). Empty (the default) writes to the default branch."
    ),
]

Confirm = Annotated[
    str,
    grounded(
        "Single-use nonce returned by this same action's free preview call. Omit "
        "it to get the preview; pass it back to execute the billed run."
    ),
]

Intent = Annotated[
    str,
    grounded(
        "What the note is for -- a short free-text label (question, correction, "
        "todo, ...) used to filter and to gate promotion."
    ),
]

Verdict = Annotated[
    str,
    grounded(
        "Whether this example is a positive or a negative one; 'good' is the default.",
        VERDICT_VALUES,
    ),
]

# One description for the kind and id parameters, so they cannot drift apart.
# It is an instruction as much as a description: a model that fills the declaration
# in unprompted would record an owner-steered session as an agent's.
_PRINCIPAL_DECLARATION = (
    "Leave empty unless you were explicitly told to declare who is acting. "
    "Empty records the owner, a person, as the actor. "
    "Workers and scripts acting on their own set `agent` with an id."
)

PrincipalKind = Annotated[str, grounded(_PRINCIPAL_DECLARATION)]

PrincipalId = Annotated[str, grounded(_PRINCIPAL_DECLARATION)]

# Its own text: the surface takes only ``""``/``mcp`` or ``dashboard``, so the kind
# description's pointer to ``agent`` would send a caller to a refusal. Advisory only:
# the resolver enforces the set and answers anything else with the house
# INVALID_ARGUMENT envelope.
_PRINCIPAL_SURFACE = (
    "Leave empty unless you are the dashboard, which sets `dashboard`. "
    "Empty means the call came over MCP; an undeclared call still records the owner."
)

PrincipalSurface = Annotated[str, grounded(_PRINCIPAL_SURFACE)]

# ---------------------------------------------------------------------------
# The parameters of a topic's two switches, and of what the floors' one takes besides.
# ---------------------------------------------------------------------------

SwitchedState = Annotated[
    str,
    grounded(
        "The state to switch the topic to, 'on' or 'off'. Required by loop_action=autonomy, "
        "where it says whether the loop daemon may work on the topic unattended, and by "
        "floors_action=switch, where it says whether a failed floor refuses a candidate.",
        SWITCH_STATES,
    ),
]

AuditedFailures = Annotated[
    int | None,
    grounded(
        "For floors_action=switch: how many of the topic's failed verdicts the person audited, "
        "in the person's own count. Given together with wrong; omit both to state neither."
    ),
]

WrongFailures = Annotated[
    int | None,
    grounded(
        "For floors_action=switch: how many of the audited failed verdicts were wrong, that is, "
        "changes the person would have accepted. Given together with audited."
    ),
]

# ---------------------------------------------------------------------------
# The parameters of ``floors_action=read``; no other verb declares one of these names.
# ---------------------------------------------------------------------------

VerdictOutcome = Annotated[
    str,
    grounded(
        "For floors_action=read: list the recorded verdicts of one outcome alone. Empty (the "
        "default) lists every one.",
        [outcome.value for outcome in FloorsOutcome],
    ),
]

VerdictId = Annotated[
    str,
    grounded(
        "For floors_action=read: the id of one recorded verdict, to see it in full. Not given "
        "together with seed, outcome or cursor."
    ),
]

AuditSeed = Annotated[
    str,
    grounded(
        "For floors_action=read: any text, to draw the list of recorded verdicts a person audits; "
        "the same text draws the same list. Not given together with verdict_id, outcome or cursor."
    ),
]

# ---------------------------------------------------------------------------
# The parameters of ``loop action=adopt_band``; no other verb declares one of these names.
# ---------------------------------------------------------------------------

Measurements = Annotated[
    str,
    grounded(
        "Ids of the topic's noise measurements to put into use as its band, separated by "
        f"commas; or the single word '{OUT_OF_USE}' to take the band out of use. "
        "Required by loop_action=adopt_band."
    ),
]

BaselineFrom = Annotated[
    str,
    grounded(
        "Which baseline loop_action=adopt_band leaves in use: 'keep' (the default) the one "
        "stored, or 'mean' the mean of the measurements' repeats.",
        BASELINE_FROM_VALUES,
    ),
]


def _multiple(kind: str, default: float, meaning: str) -> Any:
    return grounded(
        f"The {kind} multiple of the band loop_action=adopt_band puts into use: {meaning}, in "
        f"standard errors of the comparison, from {MIN_MULTIPLE:g} to {MAX_MULTIPLE:g}. "
        f"Omit to keep the topic's, else the default ({default:g})."
    )


BetterMultiple = Annotated[
    float | None, _multiple("better", _MULTIPLE_DEFAULTS.better, "the margin to be better")
]

WorseMultiple = Annotated[
    float | None,
    _multiple("worse", _MULTIPLE_DEFAULTS.worse, "the margin to be worse at a one-time gate"),
]

AlarmMultiple = Annotated[
    float | None,
    _multiple(
        "alarm", _MULTIPLE_DEFAULTS.alarm, "the margin of the comparisons made on every pass"
    ),
]

# ---------------------------------------------------------------------------
# The parameters of the session layer: the hot layer and the progress journal.
# ---------------------------------------------------------------------------

HotText = Annotated[
    str,
    grounded(
        f"The whole text of the topic's hot layer, at most {HOT_LIMIT_BYTES:,} bytes of UTF-8; "
        "it replaces the stored layer. An empty text removes the layer. Required by "
        "hot_action=write."
    ),
]

EntryTitle = Annotated[
    str,
    grounded(
        f"One line of 1 to {TITLE_MAX_CHARS} characters naming what this session did. Required "
        "by progress_action=append and session_action=end."
    ),
]

EntryBody = Annotated[
    str,
    grounded(
        f"What happened, 1 to {BODY_MAX_BYTES:,} bytes of UTF-8, with no line that starts like "
        "an entry's heading ('## ' and a date). Required by progress_action=append and "
        "session_action=end."
    ),
]

WorkItem = Annotated[
    str,
    grounded(
        f"A work item's name, up to {WORK_ITEM_MAX_CHARS} characters of letters, digits and "
        ". _ / -; a goal's id or a gap's id names that goal or gap. progress_action=append and "
        "session_action=end file the entry under it; session_action=claim requires it and claims "
        "it; session_action=end also acts on its open claim. Empty (the default) names none."
    ),
]

ClaimOutcome = Annotated[
    str,
    grounded(
        "What session_action=end does with work_item's open claim: 'publish' hands its commits "
        "to the gate as one change, or removes the claim when it holds none; 'keep_open' leaves "
        "it exactly as it is for a later session. Required when work_item has an open claim, "
        "refused when it has none. Empty (the default) gives none: end never chooses for you.",
        [outcome.value for outcome in Outcome],
    ),
]

# ---------------------------------------------------------------------------
# The parameters of the goals verb. The last three are structured on purpose: the lane's
# generated call shape has to carry an object and two arrays to the handler as such.
# ---------------------------------------------------------------------------

GoalsWhich = Annotated[
    str,
    grounded(
        "Which of the topic's current goals to list: 'all' (the default), 'failing' (not yet "
        "passing) or 'passing'.",
        GOALS_WHICH_VALUES,
    ),
]

GoalId = Annotated[str, grounded("A goal's id in the topic, such as g-001.")]

CharterDraft = Annotated[
    dict[str, Any],
    grounded(
        "The topic's charter as an object with 'summary', 'covers', 'leaves_out' and "
        "'owner_words'; omitted keeps the stored charter."
    ),
]

GoalList = Annotated[
    list[dict[str, Any]],
    grounded(
        "The full ordered list of the topic's current goals, highest priority first; each item "
        "is an object with 'question', 'must_cite' and 'sibling', plus the 'id' of a goal kept "
        "unchanged; omitted keeps the stored goals."
    ),
]

RetireIds = Annotated[
    list[str],
    grounded(
        'Ids of current goals to retire, such as ["g-004"]; empty (the default) retires none.'
    ),
]
