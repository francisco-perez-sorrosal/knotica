"""Dataset helpers — trainset cold-start and golden freeze.

Both verbs register directly into the Improve lane (``knotica improve
bootstrap-train`` / ``knotica improve freeze``): they are already unique
there, so this module's own group level would name the lane twice. The
namespace still carries a ``datasets_command`` marker, set by each leaf, so
the dispatch below reads the chosen verb without knowing which lane routed it.

``bootstrap-train`` synthesizes seeded train examples from the topic's own
pages (LLM-grounded, ``source: seed_train`` — the cold-start scaffold that real
curation progressively displaces). ``freeze`` promotes human-reviewed golden
candidates into the held-out set; with ``--canary`` it is the canary's freeze instead: without
``--confirm-digest`` a free preview of the set a person would sign and the exact command that
freezes it, with it the one commit, and a rerun that only removes the local files a stop left.

Exit statuses of the canary's freeze: ``0`` a preview, a freeze or a rerun; ``1`` every closed
refusal (no staging file, one that does not parse, a digest other than the staged set's, fewer
accepted than the size, a question another set holds, a checked-out branch that is not the
default, a failure); ``2`` misuse, including a ``--drop`` that names no candidate; ``3`` not
configured. Everything it prints is :func:`knotica.evals.canary.output.render`'s.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from knotica.cli.common import (
    EXIT_ERROR,
    EXIT_MISUSE,
    EXIT_NOT_CONFIGURED,
    EXIT_SUCCESS,
    common_parent,
    console_from_args,
    principal_from_args,
    vault_not_ready,
)
from knotica.core.config import ResolvedVault, diagnose
from knotica.core.datasets_inventory import freeze_reviewed_dataset
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.principal import Principal
from knotica.core.vcs import VaultVcs
from knotica.evals.canary import freeze as canary_freeze
from knotica.evals.canary.freeze import FreezeRefusal, refusal_value
from knotica.evals.canary.output import (
    Act,
    ActOutput,
    BranchName,
    FreezePreview,
    Frozen,
    LocalPath,
    Refused,
    VaultName,
    VaultRef,
    refusal_for_failure,
    render,
)
from knotica.evals.canary.quiet import sealed_channels
from knotica.evals.canary.refusals import RefusalReason, is_candidate_id
from knotica.evals.canary.seal import CandidateId, Digest, canary_in_force, other_sets_held
from knotica.evals.canary.signing import Provenance
from knotica.evals.canary.staging import StagingError, read_staging
from knotica.evals.canary.walk import staged_provenance
from knotica.evals.golden import GoldenCandidateError, GoldenSetContaminationError
from knotica.store import LocalFSStore

__all__ = ["configure", "run"]

_DIGEST = re.compile(r"(?:sha256:)?([0-9a-fA-F]{64})")
#: What a checked-out branch is called when the vault's head is detached.
_DETACHED = BranchName("HEAD")


def configure(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register ``bootstrap-train`` and ``freeze`` into the caller's subparsers."""
    boot = subparsers.add_parser(
        "bootstrap-train",
        parents=[common_parent(nested=True)],
        help="synthesize seeded train examples from the topic's own pages (LLM)",
        description=(
            "Generate query-style QA pairs grounded in the topic's entity pages "
            "and append them to qa.jsonl with source seed_train. Bridges the "
            "cold start toward compile-ready; curated examples displace seeds "
            "in demo selection as the flywheel fills. Needs LLM credentials "
            "(CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY)."
        ),
    )
    boot.add_argument("--topic", required=True, metavar="NAME", help="topic to bootstrap")
    boot.add_argument(
        "--target", type=int, default=30, metavar="N", help="records to generate (default: 30)"
    )
    boot.add_argument(
        "--vault",
        metavar="NAME",
        help="a configured vault's name (default: the configured default vault)",
    )
    boot.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    boot.set_defaults(datasets_command="bootstrap-train")
    freeze_cmd = subparsers.add_parser(
        "freeze",
        parents=[common_parent(nested=True)],
        help="freeze reviewed golden candidates into held-out golden.jsonl",
        description=(
            "Promote golden.staging.reviewed.jsonl into golden.jsonl + MANIFEST.json "
            "(one commit). Refuses questions that overlap the trainset. With --canary it acts "
            "on the topic's canary instead: with no --confirm-digest it previews the set a "
            "generation staged and prints the command that freezes it, or says what stands in "
            "the way; with one it freezes that set in one canary-freeze commit and removes the "
            "two local files. It acts on the configuration's default vault unless --vault names "
            "another."
        ),
    )
    freeze_cmd.add_argument("--topic", required=True, metavar="NAME", help="topic to freeze")
    freeze_cmd.add_argument(
        "--canary",
        action="store_true",
        help="act on the topic's canary instead of its golden set (default: off)",
    )
    freeze_cmd.add_argument(
        "--confirm-digest",
        type=_digest,
        metavar="SHA256",
        help=(
            "with --canary: the digest the preview printed, with or without a sha256: prefix; "
            "freezes the staged set if it is the one that would be stored (default: none, "
            "which only previews)"
        ),
    )
    freeze_cmd.add_argument(
        "--drop",
        nargs="+",
        action="extend",
        metavar="ID",
        help=(
            "with --canary: full candidate ids to leave out of the set, as the preview's "
            "command line repeats them; give the same ones again when confirming "
            "(default: none)"
        ),
    )
    freeze_cmd.add_argument(
        "--vault",
        metavar="NAME",
        help="a configured vault's name (default: the configured default vault)",
    )
    freeze_cmd.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    freeze_cmd.set_defaults(datasets_command="freeze")
    return boot


def _digest(text: str) -> Digest:
    """A digest as typed, with or without its ``sha256:`` prefix, as the bare lowercase hex."""
    found = _DIGEST.fullmatch(text)
    if found is None:
        raise argparse.ArgumentTypeError(
            "a digest is 64 hexadecimal digits, with or without a sha256: prefix"
        )
    return Digest(found[1].lower())


def run(args: argparse.Namespace) -> int:
    console = console_from_args(args)
    command = getattr(args, "datasets_command", None)
    if command == "bootstrap-train":
        return _run_bootstrap_train(console, args)
    if command == "freeze":
        return _run_freeze(console, args)
    console.error("usage: knotica improve {bootstrap-train,freeze} --topic NAME")
    return EXIT_ERROR


def _run_bootstrap_train(console: Any, args: argparse.Namespace) -> int:
    principal = principal_from_args(args)
    diagnosis = diagnose(vault=args.vault)
    if diagnosis.vault is None:
        return vault_not_ready(console, diagnosis, named=args.vault is not None)

    vault = diagnosis.vault
    store = LocalFSStore(vault.path)
    try:
        from knotica.evals.config import WORKER_SNAPSHOT
        from knotica.evals.llm import AnthropicClient
        from knotica.evals.train_bootstrap import bootstrap_trainset

        result = bootstrap_trainset(
            store,
            vault.path,
            args.topic,
            AnthropicClient(),
            WORKER_SNAPSHOT,
            target_n=max(1, args.target),
            on_page=lambda current, total, page: console.info(
                f"synthesizing {current}/{total} — {page}"
            ),
            principal=principal,
        )
    except KnoticaError as error:
        console.error(str(error))
        if error.fix:
            console.error(f"To fix: {error.fix}")
        return EXIT_NOT_CONFIGURED if error.code is ErrorCode.NOT_CONFIGURED else EXIT_ERROR

    if args.json:
        console.data(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        console.data(
            f"bootstrap-train topic={result['topic']} appended={result['appended']} "
            f"pages_read={result['pages_read']} source={result['source']}"
        )
    return EXIT_SUCCESS


def _run_freeze(console: Any, args: argparse.Namespace) -> int:
    # First of all, so that a misused canary flag does no work and a canary freeze can never
    # fall through into the golden one.
    if (problem := _freeze_misuse(args)) is not None:
        console.error(problem)
        return EXIT_MISUSE
    if args.canary:
        return _run_canary_freeze(console, args)
    principal = principal_from_args(args)
    diagnosis = diagnose(vault=args.vault)
    if diagnosis.vault is None:
        return vault_not_ready(console, diagnosis, named=args.vault is not None)

    vault = diagnosis.vault
    store = LocalFSStore(vault.path)
    try:
        result = freeze_reviewed_dataset(store, vault.path, args.topic, principal)
    except (KnoticaError, GoldenSetContaminationError, GoldenCandidateError) as error:
        console.error(str(error))
        fix = getattr(error, "fix", None)
        if fix:
            console.error(f"To fix: {fix}")
        return (
            EXIT_NOT_CONFIGURED
            if getattr(error, "code", None) is ErrorCode.NOT_CONFIGURED
            else EXIT_ERROR
        )

    if args.json:
        console.data(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        console.data(
            f"freeze topic={result['topic']} n_frozen={result['n_frozen']} "
            f"commit={result['commit_sha'][:8]} below_floor={result['below_floor']}"
        )
    return EXIT_SUCCESS


# --- The canary's freeze ----------------------------------------------------------------


def _freeze_misuse(args: argparse.Namespace) -> str | None:
    """The first canary-only flag given without ``--canary``, said as a sentence naming it."""
    given = (("--confirm-digest", args.confirm_digest), ("--drop", args.drop))
    for flag, value in given:
        if value is not None and not args.canary:
            return f"{flag} needs --canary: it belongs to the canary's freeze."
    return None


def _run_canary_freeze(console: Any, args: argparse.Namespace) -> int:
    """Preview the staged set, or freeze it when its digest is confirmed; print what the renderer builds."""
    principal = principal_from_args(args)
    diagnosis = diagnose(vault=args.vault)
    if diagnosis.vault is None:
        return vault_not_ready(console, diagnosis, named=args.vault is not None)
    outcome = _canary_outcome(diagnosis.vault, args, principal)
    printed = render(outcome, args.json)
    if printed.stdout:
        console.data(printed.stdout)
    if printed.stderr:
        console.error(printed.stderr)
    return _exit_status(outcome)


_MISUSE_REASONS = frozenset({RefusalReason.UNKNOWN_DROP_ID, RefusalReason.MALFORMED_DROP_ID})


def _exit_status(outcome: ActOutput) -> int:
    """``0`` for a preview, a freeze and a rerun; ``2`` for a ``--drop`` that is no id or names no candidate; ``1`` for any other refusal."""
    if not isinstance(outcome, Refused):
        return EXIT_SUCCESS
    return EXIT_MISUSE if outcome.reason in _MISUSE_REASONS else EXIT_ERROR


def _canary_outcome(
    vault: ResolvedVault, args: argparse.Namespace, principal: Principal
) -> ActOutput:
    """Do the act inside the one sealed span; a failure in it becomes a closed refusal, and each names the vault."""
    try:
        with sealed_channels():
            outcome = _canary_freeze(vault.path, args, principal)
    except (Exception, KeyboardInterrupt) as failure:
        outcome = refusal_for_failure(failure, Act.FREEZE)
    if isinstance(outcome, Refused | FreezePreview | Frozen):
        ref = VaultRef(
            name=VaultName(vault.name),
            path=LocalPath(str(vault.path)),
            chosen_by="default" if args.vault is None else "flag",
        )
        return replace(outcome, vault=ref)
    return outcome


def _canary_freeze(root: Path, args: argparse.Namespace, principal: Principal) -> ActOutput:
    drops = _drops_given(args.drop)
    if isinstance(drops, Refused):
        return drops
    vcs, store = VaultVcs(root), LocalFSStore(root)
    default, checked_out = vcs.default_branch(), vcs.current_branch() or _DETACHED
    if checked_out != default:
        return Refused(
            reason=RefusalReason.BRANCH_NOT_DEFAULT,
            ids=(BranchName(checked_out), BranchName(default)),
        )
    provenance = _staged_provenance(vcs, store, args.topic)
    if args.confirm_digest is None:
        previewed = canary_freeze.preview(store, args.topic, drops, provenance)
        return (
            _refused(previewed, store, args.topic)
            if isinstance(previewed, FreezeRefusal)
            else previewed
        )
    done = canary_freeze.freeze(
        store,
        root,
        args.topic,
        confirmed=args.confirm_digest,
        drops=drops,
        provenance=provenance,
        principal=principal,
        today=datetime.now(UTC).date(),
    )
    return _refused(done, store, args.topic) if isinstance(done, FreezeRefusal) else done


def _drops_given(given: list[str] | None) -> tuple[CandidateId, ...] | Refused:
    """The ids given with ``--drop``, once each has the shape of one; a value that has not is counted, never echoed."""
    values = given or ()
    malformed = sum(not is_candidate_id(value) for value in values)
    if malformed:
        return Refused(reason=RefusalReason.MALFORMED_DROP_ID, counts=(malformed,))
    return tuple(CandidateId(value) for value in values)


def _staged_provenance(vcs: VaultVcs, store: LocalFSStore, topic: str) -> Provenance:
    """Who stored each record the staged generation drew; none when no staging file can be read.

    The freeze says why when it cannot read it, so nothing is said here.
    """
    try:
        staging = read_staging(store, topic)
    except StagingError:
        return {}
    return {} if staging is None else staged_provenance(vcs, topic, staging)


def _refused(refusal: FreezeRefusal, store: LocalFSStore, topic: str) -> Refused:
    """The closed refusal the renderer words, for one the freeze library returned."""
    in_force = canary_in_force(store, topic, other_sets_held(store, topic))
    return refusal_value(refusal, topic, in_force)
