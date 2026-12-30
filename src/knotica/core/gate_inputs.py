"""Fingerprint of everything a source-gate verdict depends on.

A stamped ``gate_outcome`` is replayed rather than recomputed, which is right
for the case it was built for: re-submitting a byte-identical candidate must
not bill a second eval. It is wrong the moment any *input* to that verdict has
moved, and the record carried nothing that could tell the two apart -- the
suggestion id keyed the replay, and a suggestion id does not change when the
corpus, the bar, or the instrument does.

The observed failure: a candidate was rebuilt, the golden set was replaced
(9 -> 21 questions), and the baseline was corrected from 0.9548 to 0.6562. Every
subsequent submit -- in either mode -- returned the *original* verdict, quoting
the *original* baseline, indistinguishable from a fresh evaluation. Three
inputs had changed and none of them could invalidate anything.

This module makes the dependency explicit. Four components, each one a thing a
verdict is a function of:

* ``candidate_tree_sha`` -- what was evaluated. Git's tree object, so a rewrite
  that lands the same bytes correctly compares equal.
* ``golden_manifest_sha`` -- what it was evaluated *against*: the frozen golden
  set's content digest, straight from its ``MANIFEST.json``.
* ``baseline_scalar`` -- the bar it had to clear.
* ``harness_version`` -- the instrument that measured it. Already the codebase's
  authority on scalar comparability (``compute_gate`` returns ``unknown`` rather
  than rank two scalars from different harnesses); a verdict is no more
  replayable across an instrument change than a scalar is comparable across one.

**Unknown is never treated as unchanged.** :meth:`GateInputs.diff` reports a
component as changed when the two sides disagree *or* when exactly one side is
unknown, and :func:`from_record` yields ``None`` for a record that predates this
fingerprint entirely. Both push toward re-evaluating. That asymmetry is
deliberate and the cost is asymmetric too: a needless re-evaluation costs one
eval, while a wrongly-replayed verdict silently reports a measurement that was
never taken -- the incident above.

Cold-start safe: ``knotica.evals.golden`` keeps ``dspy`` behind ``TYPE_CHECKING``
and never touches ``anthropic``, so importing it here costs nothing on the MCP
cold-start path. :func:`current_harness_version` is the one component that can
genuinely be unavailable -- it folds in the installed ``dspy`` version, which a
lean install without the ``evals`` extra does not have -- so it is imported
lazily and degrades to ``None`` rather than breaking an install that can still
run a dry-run perfectly well.

A refusal by the floors is a function of other things than a reading is, so it has a
fingerprint of its own (:class:`FloorInputs`): the candidate's tree, and what the floors'
verdict was decided from besides it.

It also declares the closed list of reasons a content candidate is refused for, which a
verdict is stamped with beside its inputs.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any, Literal

from knotica.core.best_effort import best_effort
from knotica.evals.golden import golden_manifest_path
from knotica.store import VaultStore

if TYPE_CHECKING:
    from knotica.core.vcs import VaultVcs

__all__ = [
    "REFUSAL_REASON_KEY",
    "FloorInputs",
    "GateInputs",
    "RefusalReason",
    "capture",
    "capture_floor_inputs",
    "current_harness_version",
    "floor_inputs_from_record",
    "from_record",
]

#: Key the fingerprint is stamped under inside a ``gate_outcome`` record.
INPUTS_KEY = "inputs"

#: Key a refusal's reason is stamped under inside a ``gate_outcome`` record.
REFUSAL_REASON_KEY = "refusal_reason"

#: Why a work or a source candidate is refused. Vaults store these words, so one is never
#: renamed or removed.
RefusalReason = Literal[
    "floors_failed",
    "worse",
    "merge_guarded",
    "merge_conflicted",
    "evaluation_failed",
    "suggestion_not_approved",
]


@dataclass(frozen=True, slots=True)
class GateInputs:
    """The four values a source-gate verdict is a function of.

    Every field is optional because every one of them can genuinely be unknown
    -- an absent golden manifest, an unfrozen baseline, a lean install with no
    ``dspy``. See the module docstring for why unknown resolves toward
    re-evaluating rather than toward replay.
    """

    candidate_tree_sha: str | None = None
    golden_manifest_sha: str | None = None
    baseline_scalar: float | None = None
    harness_version: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready mapping, stamped into ``gate_outcome[INPUTS_KEY]``."""
        return asdict(self)

    def diff(self, other: "GateInputs") -> tuple[str, ...]:
        """Component names that differ between ``self`` and ``other``.

        A component counts as differing when the two sides hold unequal known
        values, **or** when exactly one side knows its value. Only
        both-sides-unknown compares equal: that is genuinely no evidence of
        change, whereas one-sided knowledge is a change in what can be verified
        and must not be waved through as sameness.
        """
        changed: list[str] = []
        for field in self.to_dict():
            mine = getattr(self, field)
            theirs = getattr(other, field)
            if mine is None and theirs is None:
                continue
            if mine is None or theirs is None or mine != theirs:
                changed.append(field)
        return tuple(changed)


@dataclass(frozen=True, slots=True)
class FloorInputs:
    """The two values a refusal by the floors is a function of.

    Neither is ever unknown: what cannot be read gives no instance, and with none a stored
    refusal is not given again.
    """

    candidate_tree_sha: str
    #: One digest of the wiki's state on the default branch, where the candidate's history parts
    #: from it, the rules' version and the switch.
    floors_sha: str

    def to_dict(self) -> dict[str, str]:
        """JSON-ready mapping, stamped into ``gate_outcome[INPUTS_KEY]``."""
        return asdict(self)


def capture_floor_inputs(vcs: VaultVcs, topic: str, tree_ref: str) -> FloorInputs | None:
    """What a refusal by the floors of the candidate at ``tree_ref`` follows from, as of now.

    The wiki and the switch are those of the default branch's tip. Where the two histories part
    counts too: once a part of the candidate was merged and taken back, the wiki reads as before
    and another merge would land. ``None`` when git cannot read one of them.
    """
    # Imported here: the floors' modules are no part of reading a stamp.
    from knotica.core.floors.switch import read_switches, state_of
    from knotica.core.floors.verdict import RULES_VERSION
    from knotica.core.trial_merge import wiki_digest

    captured: FloorInputs | None = None
    with best_effort():
        tree = vcs.ref_sha(f"{tree_ref}^{{tree}}")
        tip = vcs.ref_sha(vcs.default_ref())
        parts_at = sorted(vcs.merge_bases(tip, tree_ref))
        switch = state_of(read_switches(vcs, [topic])[topic])
        decided = "\0".join((wiki_digest(vcs, tip), *parts_at, str(RULES_VERSION), switch))
        captured = FloorInputs(tree, hashlib.sha256(decided.encode()).hexdigest())
    return captured


def floor_inputs_from_record(gate_outcome: object) -> FloorInputs | None:
    """The two values a refusal by the floors was stamped with, ``None`` unless both are there."""
    if not isinstance(gate_outcome, dict):
        return None
    raw = gate_outcome.get(INPUTS_KEY)
    if not isinstance(raw, dict):
        return None
    tree = _as_str(raw.get("candidate_tree_sha"))
    floors = _as_str(raw.get("floors_sha"))
    return None if tree is None or floors is None else FloorInputs(tree, floors)


def capture(
    store: VaultStore,
    topic: str,
    *,
    candidate_tree_sha: str | None,
    baseline_scalar: float | None,
) -> GateInputs:
    """Fingerprint the gate inputs as they stand right now.

    ``candidate_tree_sha`` and ``baseline_scalar`` are supplied by the caller
    because only it knows which candidate and which bar it means -- the gate
    stamps the tip it actually evaluated and the baseline it actually compared
    against, while a submit-time check reads whatever is current. The other two
    are read here.
    """
    return GateInputs(
        candidate_tree_sha=candidate_tree_sha,
        golden_manifest_sha=read_golden_manifest_sha(store, topic),
        baseline_scalar=None if baseline_scalar is None else float(baseline_scalar),
        harness_version=current_harness_version(),
    )


def from_record(gate_outcome: object) -> GateInputs | None:
    """Recover the fingerprint a ``gate_outcome`` was stamped with.

    ``None`` when the record carries no fingerprint at all -- a verdict stamped
    before this existed. Such a record cannot be shown to still apply, so its
    caller must re-evaluate; that is precisely the reported incident's record,
    and it should not be replayed.
    """
    if not isinstance(gate_outcome, dict):
        return None
    raw = gate_outcome.get(INPUTS_KEY)
    if not isinstance(raw, dict):
        return None
    baseline = raw.get("baseline_scalar")
    return GateInputs(
        candidate_tree_sha=_as_str(raw.get("candidate_tree_sha")),
        golden_manifest_sha=_as_str(raw.get("golden_manifest_sha")),
        baseline_scalar=float(baseline) if isinstance(baseline, (int, float)) else None,
        harness_version=_as_str(raw.get("harness_version")),
    )


def read_golden_manifest_sha(store: VaultStore, topic: str) -> str | None:
    """The frozen golden set's content digest from its sibling ``MANIFEST.json``.

    ``None`` for an absent, unreadable, or malformed manifest. Deliberately does
    not go through :func:`knotica.evals.golden.load`, which additionally
    verifies the digest against ``golden.jsonl``'s bytes and raises on a
    mismatch: a corrupt golden set is a real problem, but it is the eval's
    problem to report, not something a cache-key read should raise from.
    """
    path = golden_manifest_path(topic)
    if not store.exists(path):
        return None
    try:
        data = json.loads(store.read_text(path))
    except (ValueError, OSError):
        return None
    return _as_str(data.get("sha256")) if isinstance(data, dict) else None


def current_harness_version() -> str | None:
    """The instrument fingerprint an eval would run under right now.

    ``None`` on a lean install: ``harness_version`` folds in the installed
    ``dspy`` version, which the base install does not carry. Imported lazily for
    the same reason -- this module sits under the MCP cold-start path, where the
    ``evals`` extra may legitimately be absent.
    """
    try:
        from knotica.evals.config import harness_version
        from knotica.evals.judge import JUDGE_PROMPT_HASH

        return harness_version(JUDGE_PROMPT_HASH)
    except Exception:  # noqa: BLE001 -- an unavailable instrument is data, not a failure
        return None


def _as_str(value: object) -> str | None:
    """``value`` as a non-empty string, else ``None``."""
    return value if isinstance(value, str) and value else None
