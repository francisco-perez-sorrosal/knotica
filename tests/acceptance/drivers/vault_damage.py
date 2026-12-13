"""Damage what one recorded generation needs, and only that, in a vault built by the scenarios.

Each helper leaves the rest of the vault's history readable: a commit a generation
names is made off the default branch (so no later commit has it for a parent or
shares its folders), then its object, or one object below its tree, is damaged or
removed in the repository's object store. A tree can also be given an entry whose
name is not UTF-8, through git's index alone, so no filesystem has to hold that name.
A helper skips its scenario, naming why, where git keeps the object somewhere it
cannot be damaged alone (a pack).
"""

from __future__ import annotations

import hashlib
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from drivers.diagnostics import Corpus, Question, commit_corpus, golden_set_text
from drivers.diagnostics import _write_golden_set as write_golden_set
from drivers.entry_points import TOPIC, page_content
from support.vault import run_git

#: A folder of the topic that only the damaged commit holds.
ONLY_HERE = "only-at-this-commit"


def commit_corpus_off_the_branch(vault: Path, questions: Sequence[Question]) -> Corpus:
    """A corpus commit no branch reaches, holding a folder of its own; the branch is as before.

    Its golden set is the one ``questions`` give, so a generation naming it differs from
    one naming an earlier corpus of the same questions only in its commit.
    """
    corpus = commit_corpus(vault, questions, present=(f"{ONLY_HERE}/a page",))
    run_git(vault, "reset", "-q", "--hard", "HEAD~1")
    return corpus


def damage_commit_object(vault: Path, corpus: Corpus) -> None:
    """Overwrite the commit's stored object with bytes git cannot inflate."""
    stored = _loose_object(vault, corpus.sha)
    stored.chmod(0o644)
    stored.write_bytes(b"this is not a compressed git object\n")


def remove_an_object_below_the_topics_tree(vault: Path, corpus: Corpus) -> None:
    """Delete the stored tree of the topic's folder that only ``corpus`` holds."""
    tree = run_git(vault, "rev-parse", f"{corpus.sha}:{TOPIC}/{ONLY_HERE}").strip()
    _loose_object(vault, tree).unlink()


def _loose_object(vault: Path, sha: str) -> Path:
    stored = vault / ".git" / "objects" / sha[:2] / sha[2:]
    if not stored.is_file():
        pytest.skip(f"git keeps object {sha} in a pack here, so it cannot be damaged alone")
    return stored


#: A page name whose bytes are not UTF-8 (a lone 0xFF), as another tool than knotica could commit.
NOT_UTF8_NAME = b"not-utf8-\xff.md"


def commit_corpus_holding_a_name_not_utf8(vault: Path, questions: Sequence[Question]) -> Corpus:
    """Commit the golden set of ``questions`` and, under the topic, a file named ``NOT_UTF8_NAME``.

    The entry goes in through the index alone; the next commit that stages the working
    tree removes it, so only this commit holds it.
    """
    text = golden_set_text(questions)
    write_golden_set(vault, text, len(questions))
    run_git(vault, "add", "-A")
    blob = _git_bytes(vault, ["hash-object", "-w", "--stdin"], page_content(TOPIC, "a page"))
    path = TOPIC.encode("utf-8") + b"/" + NOT_UTF8_NAME
    record = b"100644 " + blob.strip() + b"\t" + path + b"\0"
    _git_bytes(vault, ["update-index", "-z", "--index-info"], record)
    run_git(vault, "commit", "-q", "-m", "evaluated corpus")
    listing = _git_bytes(vault, ["ls-tree", "-r", "-z", "--name-only", "HEAD"], b"")
    if path not in listing.split(b"\0"):
        pytest.skip(f"this platform's git did not commit the name {NOT_UTF8_NAME!r} as given")
    sha = run_git(vault, "rev-parse", "HEAD").strip()
    return Corpus(sha, hashlib.sha256(text.encode("utf-8")).hexdigest())


def _git_bytes(vault: Path, args: list[str], given: bytes | str) -> bytes:
    data = given.encode("utf-8") if isinstance(given, str) else given
    return subprocess.run(
        ["git", "-C", str(vault), *args], input=data, capture_output=True, check=True
    ).stdout
