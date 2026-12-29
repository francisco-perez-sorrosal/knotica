"""Single source of truth for the loop's branch-name namespaces.

The self-improvement loop and its source-gate/ingest satellites route every
piece of in-flight work through one of five branch-prefix families:

* ``loop/c/`` -- candidate (a proposed change awaiting the gate); also the
  publish target of a source-ingest session. Exported under two historical
  names: ``DEFAULT_BRANCH_PREFIX`` (the loop's own) and
  ``CANDIDATE_BRANCH_PREFIX`` (source-ingest's) -- the *same* namespace, so
  the loop's candidate scan and a source publish never disagree.
* ``loop/r/`` -- result/audit pointer for a completed cycle.
* ``loop/x/`` -- quarantine for a refused source candidate (kept, never
  deleted, as an audit trail).
* ``loop/wip/`` -- a private, in-progress ingest session's branch, renamed to
  its public ``loop/c/`` name at publish.
* ``compile/<topic>/`` -- a reviewed compile branch awaiting human promotion.

A session's work item adds a sixth family, outside the loop's scans except for its published
form: ``work/claim/`` (an open claim), ``loop/c/<topic>/work-<item>.<sha12>`` (published, awaiting
the gate), ``work/refused/`` and ``work/failed/`` (kept for rework, never under ``loop/x/``, whose
prune deletes all but the newest few).

These literals -- and the classify/parse helpers built on top of them -- were
historically declared independently across ``core/loop.py``,
``core/source_ingest.py``, ``core/source_gate.py`` and
``core/compile_promote.py``. This module owns them once; those four modules
import (and re-export) from here so every emitted branch string stays
byte-identical to a single definition.

Imports only from :mod:`knotica.core.errors` (a leaf), so it introduces no
import cycle among the modules that consume it.
"""

from __future__ import annotations

import re
from typing import Literal

from knotica.core.errors import ErrorCode, KnoticaError

__all__ = [
    "CANDIDATE_BRANCH_PREFIX",
    "COMPILE_BRANCH_PREFIX",
    "DEFAULT_BRANCH_PREFIX",
    "QUARANTINE_BRANCH_PREFIX",
    "RESULT_BRANCH_PREFIX",
    "WIP_BRANCH_PREFIX",
    "WORK_CLAIM_PREFIX",
    "WORK_FAILED_PREFIX",
    "WORK_LEAF_PREFIX",
    "WORK_REFUSED_PREFIX",
    "candidate_branch_name",
    "candidate_topic",
    "claim_branch",
    "claim_topic",
    "classify_candidate",
    "compile_branch_prefix",
    "failed_branch",
    "published_branch",
    "quarantine_branch_name",
    "refused_branch",
    "rework_item_from_leaf",
    "set_aside_branch_name",
    "suggestion_id_from_branch",
    "wip_branch_name",
    "work_item_from_leaf",
]

#: The candidate namespace -- ``DEFAULT_BRANCH_PREFIX`` (loop) and
#: ``CANDIDATE_BRANCH_PREFIX`` (source-ingest) are two names for one literal.
CANDIDATE_BRANCH_PREFIX = "loop/c/"
DEFAULT_BRANCH_PREFIX = CANDIDATE_BRANCH_PREFIX

#: Result/audit pointer for a completed loop cycle.
RESULT_BRANCH_PREFIX = "loop/r/"

#: A refused source candidate is renamed here (kept, never deleted) -- invisible
#: to the loop's ``loop/c/`` candidate scan, but preserved as an audit trail.
QUARANTINE_BRANCH_PREFIX = "loop/x/"

#: A private, in-progress ingest session's branch, published to ``loop/c/``.
WIP_BRANCH_PREFIX = "loop/wip/"

#: Base of the compile-review namespace; :func:`compile_branch_prefix` appends
#: the (validated) topic.
COMPILE_BRANCH_PREFIX = "compile/"

#: An open claim on a work item, outside ``loop/`` so no sweep or scan of the loop reaches it.
WORK_CLAIM_PREFIX = "work/claim/"

#: Work the gate refused, and work whose evaluation failed: each kept for rework under its own
#: root, because ``loop/x/`` is pruned.
WORK_REFUSED_PREFIX = "work/refused/"
WORK_FAILED_PREFIX = "work/failed/"

#: The infix marking a published work item's leaf under ``loop/c/<topic>/``.
WORK_LEAF_PREFIX = "work-"

#: The infix marking a branch leaf as a source candidate (vs. a prompt
#: candidate, which carries no such convention) and the id truncation the WIP
#: and candidate prefixes share.
_SOURCE_INFIX = "source-"
_ID_INFIX_LENGTH = 8

#: A work branch ends in ``.<sha12>``: the first twelve characters of the tip it holds.
_SHA_LENGTH = 12
_SHA12 = re.compile(r"[0-9a-f]{12}")


def compile_branch_prefix(topic: str) -> str:
    """Return the required ``compile/<topic>/`` prefix for promote targets."""
    cleaned = topic.strip().strip("/")
    if not cleaned or "/" in cleaned:
        raise KnoticaError(
            ErrorCode.TOPIC_NOT_FOUND,
            f"compile promote failed because topic {topic!r} is invalid",
        )
    return f"{COMPILE_BRANCH_PREFIX}{cleaned}/"


def wip_branch_name(topic: str, suggestion_id: str) -> str:
    """The private branch an ingest session writes to before it is submitted."""
    return f"{WIP_BRANCH_PREFIX}{_branch_leaf(topic, suggestion_id)}"


def candidate_branch_name(topic: str, suggestion_id: str) -> str:
    """The public candidate branch name a submitted ingest publishes to."""
    return f"{CANDIDATE_BRANCH_PREFIX}{_branch_leaf(topic, suggestion_id)}"


def quarantine_branch_name(topic: str, suggestion_id: str) -> str:
    """Where a refused source candidate is kept as its audit trail.

    Same ``<topic>/source-<id8>`` leaf as the WIP and candidate names, so one
    suggestion's three lifecycle refs differ only by prefix -- which is what
    lets a submit locate the quarantined tree of a candidate whose WIP branch is
    gone, and a resume branch a fresh session from it.
    """
    return f"{QUARANTINE_BRANCH_PREFIX}{_branch_leaf(topic, suggestion_id)}"


def set_aside_branch_name(kept: str, tip: str) -> str:
    """Where the older ``tip`` of a refused source's ``kept`` name goes: ``<kept>.<sha12>``.

    No reader takes it for the source's current name: each asks for
    :func:`quarantine_branch_name` exactly.
    """
    return _rework_leaf(kept, tip)


def classify_candidate(branch: str) -> Literal["source", "prompt", "work"] | None:
    """Classify a candidate branch by name alone (no state, no git read).

    Returns ``"source"`` for a ``loop/c/<topic>/source-<id8>`` branch, ``"work"`` for a
    ``loop/c/<topic>/work-<item>.<sha12>`` branch, ``"prompt"`` for any other ``loop/c/*``
    tip (today's arena/keep/discard candidate), and ``None`` for a branch that is not a
    candidate at all.
    """
    if not branch.startswith(CANDIDATE_BRANCH_PREFIX):
        return None
    topic, sep, leaf = branch.removeprefix(CANDIDATE_BRANCH_PREFIX).partition("/")
    if sep and topic and leaf.startswith(_SOURCE_INFIX) and leaf.removeprefix(_SOURCE_INFIX):
        return "source"
    if sep and topic and _is_work_leaf(leaf):
        return "work"
    return "prompt"


def candidate_topic(branch: str) -> str | None:
    """The ``<name>`` a candidate ``loop/c/<name>/<leaf>`` carries, or ``None`` when it carries none.

    By name alone: whether ``<name>`` is a topic of the vault is the caller's question. A
    candidate with no segment before a leaf (``loop/c/<leaf>``) carries none.
    """
    if not branch.startswith(CANDIDATE_BRANCH_PREFIX):
        return None
    name, slash, leaf = branch.removeprefix(CANDIDATE_BRANCH_PREFIX).partition("/")
    return name if name and slash and leaf else None


def claim_branch(topic: str, item: str) -> str:
    """The branch of an open claim on ``item``."""
    return f"{WORK_CLAIM_PREFIX}{topic}/{item}"


def claim_topic(branch: str) -> str | None:
    """The topic a claim's ``branch`` names, or ``None`` when it is not a claim's branch.

    A topic is one path segment, so it is what stands between the claims' root and the next
    ``/``; a name with no item after the topic is no claim.
    """
    if not branch.startswith(WORK_CLAIM_PREFIX):
        return None
    topic, slash, item = branch.removeprefix(WORK_CLAIM_PREFIX).partition("/")
    return topic if topic and slash and item else None


def published_branch(topic: str, item: str, tip: str) -> str:
    """Where a session's work on ``item`` waits for the gate, named for the tip it holds."""
    return f"{CANDIDATE_BRANCH_PREFIX}{topic}/{WORK_LEAF_PREFIX}{_rework_leaf(item, tip)}"


def refused_branch(topic: str, item: str, tip: str) -> str:
    """Where work the gate refused is kept for rework."""
    return f"{WORK_REFUSED_PREFIX}{topic}/{_rework_leaf(item, tip)}"


def failed_branch(topic: str, item: str, tip: str) -> str:
    """Where work whose evaluation failed is kept for rework."""
    return f"{WORK_FAILED_PREFIX}{topic}/{_rework_leaf(item, tip)}"


def work_item_from_leaf(leaf: str) -> tuple[str, str]:
    """The item and sha12 of a published work leaf (``work-<item>.<sha12>``, after the topic).

    Raises ``ValueError`` for a leaf of any other shape.
    """
    if not leaf.startswith(WORK_LEAF_PREFIX):
        raise ValueError(f"leaf {leaf!r} is not a published work leaf")
    return rework_item_from_leaf(leaf.removeprefix(WORK_LEAF_PREFIX))


def rework_item_from_leaf(leaf: str) -> tuple[str, str]:
    """The item and sha12 of a refused or failed work leaf (``<item>.<sha12>``, after the topic).

    The sha is taken from the right, since an item may hold dots and may itself end in
    what looks like a sha. Raises ``ValueError`` for a leaf of any other shape.
    """
    item, dot, sha = leaf.rpartition(".")
    if not (dot and item and _SHA12.fullmatch(sha)):
        raise ValueError(f"leaf {leaf!r} is not '<item>.<sha12>'")
    return item, sha


def _is_work_leaf(leaf: str) -> bool:
    try:
        work_item_from_leaf(leaf)
    except ValueError:
        return False
    return True


def _rework_leaf(item: str, tip: str) -> str:
    """``<item>.<sha12>``: the tail every work branch name but a claim's ends in."""
    sha = tip[:_SHA_LENGTH]
    if not _SHA12.fullmatch(sha):
        raise ValueError(f"tip {tip!r} does not start with {_SHA_LENGTH} lowercase hex characters")
    return f"{item}.{sha}"


def suggestion_id_from_branch(branch: str) -> str:
    """Recover the ``id8`` a source candidate branch encodes.

    The branch carries the linked suggestion's id truncated to its infix length
    (``suggestion_id[:8]``); the full id is resolved against ``suggestions.jsonl``
    at gate time. Raises ``ValueError`` for a branch that is not a source
    candidate.
    """
    _topic, id8 = _parse_candidate_branch(branch)
    return id8


def _parse_candidate_branch(branch: str) -> tuple[str, str]:
    """Parse ``loop/c/<topic>/source-<id8>`` into ``(topic, id8)``.

    Raises ``ValueError`` for any branch that is not a source candidate.
    """
    if not branch.startswith(CANDIDATE_BRANCH_PREFIX):
        raise ValueError(f"{branch!r} is not a source candidate branch")
    topic, sep, leaf = branch.removeprefix(CANDIDATE_BRANCH_PREFIX).partition("/")
    id8 = leaf.removeprefix(_SOURCE_INFIX)
    if not (sep and topic and leaf.startswith(_SOURCE_INFIX) and id8):
        raise ValueError(f"{branch!r} is not a source candidate branch")
    return topic, id8


def _parse_wip_branch(candidate: str) -> tuple[str, str]:
    """Parse ``loop/wip/<topic>/source-<id8>`` into ``(topic, id8)``."""
    malformed = KnoticaError(
        ErrorCode.SUGGESTION_NOT_FOUND,
        f"{candidate!r} is not a well-formed ingest handle "
        f"(expected {WIP_BRANCH_PREFIX!r} + '<topic>/{_SOURCE_INFIX}<id8>').",
        fix="Call `fill action=source_ingest_open` first to obtain a candidate handle.",
    )
    if not candidate.startswith(WIP_BRANCH_PREFIX):
        raise malformed
    topic, _, leaf = candidate.removeprefix(WIP_BRANCH_PREFIX).partition("/")
    if not topic or not leaf.startswith(_SOURCE_INFIX):
        raise malformed
    id8 = leaf.removeprefix(_SOURCE_INFIX)
    if not id8:
        raise malformed
    return topic, id8


def _branch_leaf(topic: str, suggestion_id: str) -> str:
    """The ``<topic>/source-<id8>`` suffix shared by the WIP and candidate names."""
    return f"{topic}/{_SOURCE_INFIX}{_id8(suggestion_id)}"


def _id8(suggestion_id: str) -> str:
    """Truncate a full ``suggestion_id`` to the branch-name infix length."""
    return suggestion_id[:_ID_INFIX_LENGTH]
