"""Read and build a vault's git history from the outside, the way any git user can.

Reading uses only standard git: commit subjects, identities, and the trailer
block as ``git interpret-trailers --parse`` reads it back. Building forges
commits by hand (empty commits carrying whatever trailer block a scenario
needs), which is legitimate input: the principal is self-declared, so a commit
made by hand with valid trailers is read exactly like one knotica made.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from support.vault import run_git


def _isolated_git_env() -> dict[str, str]:
    """Blind git to the developer's global and system config, as ``run_git`` does."""
    return {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


PRINCIPAL_TRAILER_KEYS = (
    "Knotica-Principal-Kind",
    "Knotica-Principal-Id",
    "Knotica-Surface",
    "Knotica-Operation",
)

HUMAN_DECISION_OPERATIONS = frozenset(
    {
        "store-source",
        "write-page",
        "create-topic",
        "curate-example",
        "golden-freeze",
        "golden-review",
        "rebaseline",
        "baseline-policy",
        "arena-promote",
        "compile-promote",
        "loop-promote",
        "guillotine-verdict",
        "note-capture",
        "note-reanchor",
        "note-detach",
        "note-archive",
        "gap-review",
        "suggestion-review",
    }
)
NOT_HUMAN_DECISION_OPERATIONS = frozenset(
    {
        "loop-state",
        "quarantine-record",
        "merge-attribute",
        "arena-state",
        "compile-state",
        "eval-record",
        "metrics-record",
        "baseline-probe",
        "gap-record",
        "suggestion-propose",
        "seed-train",
        "gate-merge",
        "gate-outcome",
        "observe-merge",
        "migrate",
        "repair",
        "vault-init",
    }
)


@dataclass(frozen=True)
class Identity:
    name: str
    email: str


def principal_trailers(vault: Path, sha: str) -> list[tuple[str, str]]:
    """The commit's Knotica trailers, in the order git parses them back."""
    message = run_git(vault, "log", "-1", "--format=%B", sha)
    parsed = subprocess.run(
        ["git", "-C", str(vault), "interpret-trailers", "--parse"],
        input=message,
        capture_output=True,
        text=True,
        check=True,
        env=_isolated_git_env(),
    ).stdout
    pairs = [line.split(": ", 1) for line in parsed.splitlines() if ": " in line]
    return [(key, value) for key, value in pairs if key in PRINCIPAL_TRAILER_KEYS]


def principal(kind: str, principal_id: str, surface: str, operation: str) -> list[tuple[str, str]]:
    """The trailer block a commit is expected to carry, in the fixed order."""
    values = (kind, principal_id, surface, operation)
    return list(zip(PRINCIPAL_TRAILER_KEYS, values, strict=True))


def every_commit(vault: Path) -> set[str]:
    """Every commit reachable from any ref: branches, tags, the candidate namespaces."""
    return set(run_git(vault, "rev-list", "--all").split())


def commits_made_since(vault: Path, before: set[str]) -> set[str]:
    return every_commit(vault) - before


def head_sha(vault: Path) -> str:
    return run_git(vault, "rev-parse", "HEAD").strip()


def subject(vault: Path, sha: str) -> str:
    return run_git(vault, "log", "-1", "--format=%s", sha).strip()


def author_and_committer(vault: Path, sha: str) -> tuple[Identity, Identity]:
    fields = run_git(vault, "log", "-1", "--format=%an%x00%ae%x00%cn%x00%ce", sha).strip()
    author_name, author_email, committer_name, committer_email = fields.split("\x00")
    return Identity(author_name, author_email), Identity(committer_name, committer_email)


def messages_by_sha(vault: Path) -> dict[str, str]:
    """Every commit reachable from HEAD with its full raw message."""
    shas = run_git(vault, "rev-list", "HEAD").split()
    return {sha: run_git(vault, "log", "-1", "--format=%B", sha) for sha in shas}


def forge_commit(vault: Path, subject_line: str, trailers: list[tuple[str, str]]) -> str:
    """An empty commit on the current branch, with the given trailer block (or none)."""
    args = ["commit", "--allow-empty", "-m", subject_line]
    if trailers:
        args += ["-m", "\n".join(f"{key}: {value}" for key, value in trailers)]
    run_git(vault, *args)
    return head_sha(vault)


def forge_merged_branch(
    vault: Path,
    branch: str,
    branch_commits: list[tuple[str, list[tuple[str, str]]]],
    merge_subject: str,
    merge_trailers: list[tuple[str, str]],
) -> str:
    """Forge commits on ``branch``, then merge it into the current branch with ``--no-ff``."""
    default_branch = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    run_git(vault, "checkout", "-q", "-b", branch)
    for subject_line, trailers in branch_commits:
        forge_commit(vault, subject_line, trailers)
    run_git(vault, "checkout", "-q", default_branch)
    message = merge_subject + "\n\n" + "\n".join(f"{k}: {v}" for k, v in merge_trailers)
    run_git(vault, "merge", "--no-ff", "-q", "-m", message, branch)
    return head_sha(vault)


def make_history_unreadable(vault: Path) -> None:
    """Delete the root commit's object: HEAD and the tree still read, ``git log`` does not."""
    root = run_git(vault, "rev-list", "--max-parents=0", "HEAD").split()[0]
    loose_object = vault / ".git" / "objects" / root[:2] / root[2:]
    assert loose_object.is_file(), f"expected the root commit {root} as a loose object"
    loose_object.unlink()
    walk = subprocess.run(
        ["git", "-C", str(vault), "log", "--format=%H"],
        capture_output=True,
        text=True,
        env=_isolated_git_env(),
    )
    assert walk.returncode != 0, "the vault's history must be unreadable after the corruption"
