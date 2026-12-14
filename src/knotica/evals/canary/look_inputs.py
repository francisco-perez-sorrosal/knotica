"""What the decision at a look reads of the vault, gathered from stored records.

A look is decided by :func:`knotica.core.canary_alarm.decide_at_look` from values its caller
read; this module is where the act reads them, the same way a report reads them to decide the
alarm again (``core.status_canary``), so the two cannot disagree about what is stored. Each
reader swallows what is missing or unreadable into the value that says so (no band, no loop
state, no paired line), as a report does: a damaged record makes a look unarmed, never
unreadable. Nothing here writes, and nothing holds a question or an answer.
"""

import json

from knotica.core.band import CanaryState, canary_band_status
from knotica.core.canary_alarm import PairedMain, StoredFacts
from knotica.core.canary_comparisons import EvaluationLine
from knotica.core.gate_inputs import read_golden_manifest_sha
from knotica.core.loop_state import read_loop_state
from knotica.core.status_canary import (
    main_evaluations,
    main_records,
    manifest_weights,
    read_state,
)
from knotica.core.status_noise import band_status_of
from knotica.store import VaultStore

__all__ = ["paired_main", "read_canary_state", "stored_facts"]

#: The key of an evaluation's manifest that holds the digest of the golden set it was scored on.
_GOLDEN_DIGEST_KEY = "dataset_sha256"


def read_canary_state(store: VaultStore, topic: str) -> CanaryState:
    """``state.json`` as stored; a missing, unreadable or malformed file is an empty state."""
    return read_state(store, topic)


def stored_facts(store: VaultStore, topic: str, *, canary_manifest_sha: str) -> StoredFacts:
    """Everything the decision reads that is stored, for the canary set in force."""
    state = read_canary_state(store, topic)
    status = canary_band_status(state, canary_manifest_sha=canary_manifest_sha)
    loop_state = read_loop_state(store, topic)
    lines, repeats = main_records(store, topic, loop_state, status)
    return StoredFacts(
        canary_status=status,
        canary_baseline=state.baseline,
        main_state=loop_state,
        main_status=band_status_of(loop_state, read_golden_manifest_sha(store, topic)),
        lines=lines,
        repeats=repeats,
    )


def paired_main(
    store: VaultStore, topic: str, *, generation: int, commit: str, instrument: str
) -> PairedMain | None:
    """The main evaluation line of ``generation`` at ``commit`` on ``instrument``, weighed.

    ``generation`` is the one the pairing function chose; None when the line cannot be weighed
    (its manifest is missing, unreadable or records no weights), since the main side's answer
    quality is then not derivable.
    """
    matching = [
        record
        for record in main_evaluations(store, topic)
        if (record.generation, record.corpus_ref, record.harness_version)
        == (generation, f"git:{commit}", instrument)
    ]
    if not matching:
        return None
    record = matching[-1]
    weights = manifest_weights(store, record.artifact_ref)
    if weights is None:
        return None
    return PairedMain(
        generation=generation,
        golden_sha=_golden_digest(store, record.artifact_ref),
        line=EvaluationLine(
            scalar=record.scalar,
            corpus_ref=record.corpus_ref,
            harness_version=record.harness_version,
            qa_accuracy=record.components.qa_accuracy,
            citation_validity=record.components.citation_validity,
            w_qa=weights[0],
            w_cite=weights[1],
        ),
    )


def _golden_digest(store: VaultStore, artifact_ref: str | None) -> str | None:
    """The golden set's digest the paired evaluation's manifest records, or None when it says none."""
    if artifact_ref is None:
        return None
    try:
        digest = json.loads(store.read_text(artifact_ref))[_GOLDEN_DIGEST_KEY]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return digest if isinstance(digest, str) else None
