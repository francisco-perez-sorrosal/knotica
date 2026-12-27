"""Whole trees, objects and a branch's own line, read from git by id.

Every case builds a real repository: what the reads must hold against is git itself, with the
bytes it stores, the names it allows and the settings a user may have given it.
"""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest

from knotica.core.operation_classes import (
    MergeOperation,
    RecordedCommit,
    TransactionOperation,
    render_trailer_block,
)
from knotica.core.principal import Principal
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_trees import LineCommit, PathWriter, TreeEntry
from support.vault import git_head_sha, git_status_porcelain, run_git

CARRIAGE_RETURNS = b"one\r\ntwo\rthree\n"
NOT_UTF8 = b"\xff\xfe\x00\x80 not text"
UNKNOWN_ID = "a" * 40

PERSON = Principal("human", "owner", "cli")
AGENT = Principal("agent", "worker-7", "mcp")
RECORD = "record.json"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return _new_repo(tmp_path / "repo")


def _new_repo(root: Path) -> Path:
    root.mkdir()
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "config", "user.name", "Tester")
    run_git(root, "config", "user.email", "tester@example.invalid")
    return root


def _write(repo: Path, name: str, content: str | bytes) -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)


def _commit(repo: Path, subject: str = "a change", principal: Principal | None = None) -> str:
    run_git(repo, "add", "-A")
    body = [] if principal is None else ["-m", _block(principal)]
    run_git(repo, "commit", "-q", "--allow-empty", "-m", subject, *body)
    return git_head_sha(repo)


def _block(principal: Principal) -> str:
    return render_trailer_block(principal, TransactionOperation.GUILLOTINE_VERDICT)


def _applied_by(principal: Principal) -> RecordedCommit:
    """What ``_block`` says, once read back."""
    return RecordedCommit(principal, TransactionOperation.GUILLOTINE_VERDICT)


def _object_id(repo: Path, name: str) -> str:
    return run_git(repo, "rev-parse", f"HEAD:{name}").strip()


def _empty_blob(repo: Path) -> str:
    return run_git(repo, "hash-object", "-w", os.devnull).strip()


def _forget(repo: Path, object_id: str) -> None:
    (repo / ".git" / "objects" / object_id[:2] / object_id[2:]).unlink()


def _damage(repo: Path, object_id: str, *, keep: int) -> None:
    """Keep the first ``keep`` bytes of the object's file; a negative count drops the last ones."""
    stored = repo / ".git" / "objects" / object_id[:2] / object_id[2:]
    content = stored.read_bytes()
    stored.chmod(0o644)
    stored.write_bytes(content[:keep])


# --- the entries of a tree --------------------------------------------------------------------


def test_every_entry_of_a_tree_is_listed_with_its_kind_and_a_link_is_not_followed(
    repo: Path,
) -> None:
    _write(repo, "topic/page.md", "a page\n")
    _write(repo, "tool.sh", "echo\n")
    os.symlink("topic/page.md", repo / "link.md")
    os.symlink("topic", repo / "linked-folder")
    run_git(repo, "add", "-A")
    run_git(repo, "update-index", "--chmod=+x", "tool.sh")
    # Staged last: ``add -A`` would drop an entry with no repository behind it.
    run_git(repo, "update-index", "--add", "--cacheinfo", f"160000,{UNKNOWN_ID},other")
    run_git(repo, "commit", "-q", "-m", "a world")

    entries = VaultVcs(repo).tree_entries(git_head_sha(repo))

    assert entries == {
        "link.md": TreeEntry("link", _object_id(repo, "link.md")),
        "linked-folder": TreeEntry("link", _object_id(repo, "linked-folder")),
        "other": TreeEntry("submodule", UNKNOWN_ID),
        "tool.sh": TreeEntry("file", _object_id(repo, "tool.sh")),
        "topic/page.md": TreeEntry("file", _object_id(repo, "topic/page.md")),
    }


def test_a_tree_is_read_at_its_commit_whatever_the_work_tree_holds(repo: Path) -> None:
    _write(repo, "a.md", "first\n")
    first = _commit(repo)
    _write(repo, "b.md", "second\n")
    _commit(repo)
    _write(repo, "c.md", "not committed\n")

    assert list(VaultVcs(repo).tree_entries(first)) == ["a.md"]


def test_a_name_arrives_as_git_stored_it(repo: Path) -> None:
    names = [
        "caf\u00e9.md",
        "cafe\u0301 two.md",
        "a\ttab.md",
        'a "quote".md',
        "a\nbreak.md",
        "\nfirst.md",
    ]
    blob = _empty_blob(repo)
    for name in names:
        run_git(
            repo,
            "-c",
            "core.precomposeunicode=false",
            "update-index",
            "--add",
            "--cacheinfo",
            f"100644,{blob},{name}",
        )
    run_git(repo, "commit", "-q", "-m", "names")

    vcs = VaultVcs(repo)

    assert set(vcs.tree_entries(git_head_sha(repo))) == set(names)
    assert vcs.line_commits("main")[0].paths == set(names)


def test_a_name_that_is_not_utf8_reads_the_same_in_a_tree_and_on_the_line(repo: Path) -> None:
    blob = _empty_blob(repo)
    listing = f"100644 blob {blob}\t".encode() + b"caf\xe9.md\n"
    tree = VaultVcs(repo)._run_bytes(["mktree"], listing).decode().strip()
    commit = run_git(repo, "commit-tree", tree, "-m", "a name").strip()

    vcs = VaultVcs(repo)

    assert list(vcs.tree_entries(commit)) == ["caf\\xe9.md"]
    assert vcs.line_commits(commit)[0].paths == {"caf\\xe9.md"}


def test_a_tree_git_cannot_list_raises(repo: Path) -> None:
    _write(repo, "a.md", "text\n")
    _commit(repo)

    with pytest.raises(GitError):
        VaultVcs(repo).tree_entries(UNKNOWN_ID)


# --- the bytes of objects ---------------------------------------------------------------------


def test_objects_come_back_as_the_exact_bytes_git_stored(repo: Path) -> None:
    contents = {
        "returns.md": CARRIAGE_RETURNS,
        "binary.md": NOT_UTF8,
        "empty.md": b"",
        "no-line-end.md": b"last line",
        "looks-like-a-header.md": f"{UNKNOWN_ID} missing\n{UNKNOWN_ID} blob 3\n".encode(),
    }
    for name, content in contents.items():
        _write(repo, name, content)
    _commit(repo)
    ids = {name: _object_id(repo, name) for name in contents}

    read = VaultVcs(repo).read_objects(ids.values())

    assert read == {ids[name]: content for name, content in contents.items()}


def test_an_object_git_no_longer_has_is_missing_and_the_others_still_answer(repo: Path) -> None:
    _write(repo, "kept.md", "kept\n")
    _write(repo, "lost.md", "lost\n")
    _write(repo, "after.md", "after\n")
    _commit(repo)
    kept, lost, after = (_object_id(repo, f"{name}.md") for name in ("kept", "lost", "after"))
    _forget(repo, lost)

    read = VaultVcs(repo).read_objects([kept, lost, after])

    assert read == {kept: b"kept\n", lost: None, after: b"after\n"}


def test_an_object_that_breaks_off_part_way_is_missing_and_the_others_still_answer(
    repo: Path,
) -> None:
    names = ("before", "half", "between", "no-checksum", "after")
    for name in names:
        _write(repo, f"{name}.md", f"{name}\n" + os.urandom(2000).hex())
    _commit(repo)
    ids = {name: _object_id(repo, f"{name}.md") for name in names}
    _damage(repo, ids["half"], keep=1000)
    _damage(repo, ids["no-checksum"], keep=-4)

    read = VaultVcs(repo).read_objects(ids.values())

    damaged = {"half", "no-checksum"}
    assert read == {
        ids[name]: None if name in damaged else (repo / f"{name}.md").read_bytes() for name in names
    }


def test_a_damaged_object_of_a_pack_is_missing_and_the_others_still_answer(repo: Path) -> None:
    names = ("before", "damaged", "after")
    for name in names:
        _write(repo, f"{name}.md", os.urandom(2000))
    _commit(repo)
    ids = {name: _object_id(repo, f"{name}.md") for name in names}
    run_git(repo, "gc", "-q")
    (pack,) = (repo / ".git" / "objects" / "pack").glob("*.pack")
    listed = run_git(repo, "verify-pack", "-v", str(pack)).splitlines()
    # ``<id> <type> <size> <size in the pack> <offset>``
    (offset,) = (int(line.split()[4]) for line in listed if line.startswith(ids["damaged"]))
    content = bytearray(pack.read_bytes())
    content[offset + 1000] ^= 0xFF
    pack.chmod(0o644)
    pack.write_bytes(content)

    read = VaultVcs(repo).read_objects(ids.values())

    assert read == {
        ids[name]: None if name == "damaged" else (repo / f"{name}.md").read_bytes()
        for name in names
    }


def test_a_failure_that_names_no_object_raises_and_marks_none_missing(
    repo: Path, tmp_path: Path
) -> None:
    _write(repo, "a.md", "text\n")
    _commit(repo)
    outside = tmp_path / "no-repository"
    outside.mkdir()

    with pytest.raises(GitError):
        VaultVcs(outside).read_objects([_object_id(repo, "a.md")])


def test_asking_for_no_object_starts_no_process(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vcs = VaultVcs(repo)
    monkeypatch.setattr(vcs, "_run_bytes", lambda *_: pytest.fail("git was started"))

    assert vcs.read_objects([]) == {}


def test_an_object_a_partial_clone_left_out_is_missing_and_is_not_fetched(
    repo: Path, tmp_path: Path
) -> None:
    _write(repo, "a.md", "text\n")
    _commit(repo)
    run_git(repo, "config", "uploadpack.allowFilter", "true")
    run_git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    clone = tmp_path / "clone"
    source = f"file://{repo}"
    run_git(tmp_path, "clone", "-q", "--no-checkout", "--filter=blob:none", source, str(clone))
    left_out = _object_id(repo, "a.md")
    before = _files_of_git(clone)

    assert VaultVcs(clone).read_objects([left_out]) == {left_out: None}
    assert _files_of_git(clone) == before


# --- the first-parent line --------------------------------------------------------------------


def test_the_line_gives_each_commit_with_its_first_parent_and_what_it_changed(repo: Path) -> None:
    _write(repo, "a.md", "one\n")
    _write(repo, "gone.md", "one\n")
    first = _commit(repo, "the first", PERSON)
    run_git(repo, "rm", "-q", "gone.md")
    _write(repo, "a.md", "two\n")
    second = _commit(repo, "the second", AGENT)
    third = _commit(repo, "nothing changed")

    line = VaultVcs(repo).line_commits("main")

    assert [commit.sha for commit in line] == [third, second, first]
    assert line[1] == LineCommit(
        sha=second,
        first_parent=first,
        committed_at=VaultVcs(repo).commit_timestamp(second),
        subject="the second",
        principal=AGENT,
        paths=frozenset({"a.md", "gone.md"}),
    )
    assert (line[2].first_parent, line[2].principal) == (None, PERSON)
    assert line[2].paths == {"a.md", "gone.md"}
    assert (line[0].paths, line[0].principal) == (frozenset(), None)


def _merged_world(repo: Path) -> tuple[str, str]:
    """A side branch of two commits merged while the default branch moved; the merge and the
    commit it was made on."""
    _write(repo, "a.md", "one\n")
    _commit(repo)
    run_git(repo, "checkout", "-q", "-b", "side")
    _write(repo, "side-1.md", "side\n")
    _commit(repo, "side one")
    _write(repo, "side-2.md", "side\n")
    _commit(repo, "side two")
    run_git(repo, "checkout", "-q", "main")
    _write(repo, "a.md", "two\n")
    before = _commit(repo, "on the line")
    run_git(repo, "merge", "-q", "--no-ff", "-m", "bring the side in", "side")
    return git_head_sha(repo), before


@pytest.mark.parametrize(
    "setting",
    [
        "log.diffMerges=off",
        "log.diffMerges=combined",
        "log.showRoot=false",
        "color.ui=always",
        "core.quotepath=true",
        "i18n.logOutputEncoding=ISO-8859-1",
        "log.date=relative",
    ],
)
def test_a_merge_is_one_commit_read_against_its_first_parent_whatever_the_users_settings(
    repo: Path, setting: str
) -> None:
    merge, before = _merged_world(repo)
    run_git(repo, "config", *setting.split("="))

    line = VaultVcs(repo).line_commits("main")

    assert [commit.subject for commit in line] == ["bring the side in", "on the line", "a change"]
    assert (line[0].sha, line[0].first_parent) == (merge, before)
    assert line[0].paths == {"side-1.md", "side-2.md"}
    assert line[2].paths == {"a.md"}


def test_both_names_of_a_renamed_file_are_changed(repo: Path) -> None:
    _write(repo, "old.md", "the same words\n")
    _commit(repo)
    run_git(repo, "config", "diff.renames", "copies")
    run_git(repo, "mv", "old.md", "new.md")
    _commit(repo)

    assert VaultVcs(repo).line_commits("main")[0].paths == {"old.md", "new.md"}


def test_a_subject_is_read_whole_whatever_characters_it_holds(repo: Path) -> None:
    run_git(repo, "config", "i18n.logOutputEncoding", "ISO-8859-1")
    subject = "fix\x1e the\x1f caf\u00e9 \u2014 a.md"
    _write(repo, "a.md", "text\n")
    commit = _commit(repo, subject)

    (only,) = VaultVcs(repo).line_commits("main")

    assert (only.sha, only.subject, only.paths) == (commit, subject, {"a.md"})


def test_a_signed_commit_is_read_without_its_signature_being_checked(
    repo: Path, tmp_path: Path
) -> None:
    _write(repo, "a.md", "text\n")
    unsigned = _commit(repo, "a change")
    checker = tmp_path / "checker"
    checker.write_text("#!/bin/sh\necho 'a word on the signature' >&2\nexit 1\n", encoding="utf-8")
    checker.chmod(0o755)
    run_git(repo, "config", "gpg.program", str(checker))
    run_git(repo, "config", "log.showSignature", "true")
    header, _, message = run_git(repo, "cat-file", "commit", unsigned).partition("\n\n")
    signature = "gpgsig -----BEGIN PGP SIGNATURE-----\n \n abc\n -----END PGP SIGNATURE-----"
    (tmp_path / "signed").write_text(f"{header}\n{signature}\n\n{message}", encoding="utf-8")
    signed = run_git(repo, "hash-object", "-t", "commit", "-w", str(tmp_path / "signed")).strip()

    vcs = VaultVcs(repo)

    assert [commit.sha for commit in vcs.line_commits(signed)] == [signed]
    assert vcs.last_writer(signed, "a.md") == PathWriter(signed, None)


def test_the_line_of_a_name_that_is_no_commit_raises(repo: Path) -> None:
    _write(repo, "a.md", "text\n")
    _commit(repo)

    for ref in ("nowhere", "--all", "main..main", "HEAD^{tree}"):
        with pytest.raises(GitError):
            VaultVcs(repo).line_commits(ref)


def _child_with_date(repo: Path, name: str, date: str) -> str:
    """A commit that writes ``name``, with ``date`` as all that follows its committer's address."""
    _write(repo, name, f"dated {date!r}\n")
    _commit(repo, "a broken date")
    vcs = VaultVcs(repo)
    head, _, rest = vcs._run_bytes(["cat-file", "commit", "HEAD"]).partition(b"\ncommitter ")
    who, _, message = rest.partition(b"\n")
    committer = who[: who.index(b">") + 1] + date.encode()
    broken = b"\n".join([head, b"committer " + committer, message])
    store = ["hash-object", "-t", "commit", "-w", "--stdin", "--literally"]
    commit = vcs._run_bytes(store, broken).decode().strip()
    run_git(repo, "update-ref", "refs/heads/main", commit)
    return commit


@pytest.mark.parametrize("date", ["", " -5 +0000", " yesterday +0000"])
def test_a_commit_with_no_date_git_can_read_is_on_the_line_without_one(
    repo: Path, date: str
) -> None:
    _write(repo, "a.md", "one\n")
    first = _commit(repo)
    broken = _child_with_date(repo, "b.md", date)
    _write(repo, "c.md", "one\n")
    last = _commit(repo)

    line = VaultVcs(repo).line_commits("main")

    assert [commit.sha for commit in line] == [last, broken, first]
    assert [commit.committed_at is None for commit in line] == [False, True, False]
    assert (line[1].first_parent, line[1].subject, line[1].paths) == (
        first,
        "a broken date",
        {"b.md"},
    )


@pytest.mark.parametrize("lost", ["HEAD~2^{tree}", "HEAD~2:folder"], ids=["whole", "folder"])
def test_a_lost_tree_hides_what_changed_of_the_two_commits_that_need_it_alone(
    repo: Path, lost: str
) -> None:
    for number in range(7):
        _write(repo, "folder/a.md", f"{number}\n")
        _commit(repo, f"number {number}", AGENT)
    whole = VaultVcs(repo).line_commits("main")
    _forget(repo, run_git(repo, "rev-parse", lost).strip())

    line = VaultVcs(repo).line_commits("main")

    unknown = [replace(commit, paths=None) for commit in whole[1:3]]
    assert line == [whole[0], *unknown, *whole[3:]]


def test_a_line_whose_commit_is_lost_cannot_be_walked_and_raises(repo: Path) -> None:
    for number in range(4):
        _write(repo, "a.md", f"{number}\n")
        _commit(repo)
    _forget(repo, run_git(repo, "rev-parse", "HEAD~2").strip())

    with pytest.raises(GitError):
        VaultVcs(repo).line_commits("main")


def test_a_sound_line_is_read_in_one_log(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for number in range(4):
        _write(repo, "a.md", f"{number}\n")
        _commit(repo)
    vcs, asked = VaultVcs(repo), []
    run_bytes = vcs._run_bytes
    monkeypatch.setattr(vcs, "_run_bytes", lambda *given: asked.append(given) or run_bytes(*given))

    assert len(vcs.line_commits("main")) == 4
    assert len(asked) == 1


# --- who wrote a path last --------------------------------------------------------------------


def test_the_last_writer_is_the_newest_commit_that_changed_the_path(repo: Path) -> None:
    _write(repo, RECORD, "dry run\n")
    first = _commit(repo, principal=AGENT)
    _write(repo, RECORD, "applied\n")
    second = _commit(repo, principal=PERSON)
    _write(repo, "other.md", "text\n")
    _commit(repo, principal=AGENT)

    vcs = VaultVcs(repo)

    assert vcs.last_writer("main", RECORD) == PathWriter(second, _applied_by(PERSON))
    assert vcs.last_writer(first, RECORD) == PathWriter(first, _applied_by(AGENT))
    assert vcs.last_writer("main", "missing.json") is None


def test_the_last_writer_of_a_path_a_merge_brought_in_is_the_branchs_own_commit(
    repo: Path,
) -> None:
    _write(repo, "a.md", "one\n")
    _commit(repo)
    run_git(repo, "checkout", "-q", "-b", "side")
    _write(repo, RECORD, "applied\n")
    applied = _commit(repo, principal=AGENT)
    run_git(repo, "checkout", "-q", "main")
    _write(repo, "a.md", "two\n")
    _commit(repo)
    run_git(repo, "merge", "-q", "--no-ff", "-m", "merge", "-m", _block(PERSON), "side")

    assert VaultVcs(repo).last_writer("main", RECORD) == PathWriter(applied, _applied_by(AGENT))


@pytest.mark.parametrize("follow", ["false", "true"])
def test_the_side_a_merge_settled_on_wrote_the_path_though_the_other_wrote_later(
    repo: Path, follow: str
) -> None:
    run_git(repo, "config", "log.follow", follow)
    _write(repo, RECORD, "dry run\n")
    _commit(repo)
    run_git(repo, "checkout", "-q", "-b", "side")
    _write(repo, RECORD, "applied by a person\n")
    kept = _commit(repo, principal=PERSON)
    run_git(repo, "checkout", "-q", "main")
    _write(repo, RECORD, "applied by an agent\n")
    _commit(repo, principal=AGENT)
    run_git(repo, "merge", "-q", "--no-ff", "-X", "theirs", "-m", "merge", "side")

    assert VaultVcs(repo).last_writer("main", RECORD) == PathWriter(kept, _applied_by(PERSON))


def test_a_commit_that_renames_a_file_onto_the_path_wrote_it(repo: Path) -> None:
    _write(repo, "draft.json", "applied\n")
    _commit(repo, principal=PERSON)
    run_git(repo, "mv", "draft.json", RECORD)
    renamed = _commit(repo, principal=AGENT)

    assert VaultVcs(repo).last_writer("main", RECORD) == PathWriter(renamed, _applied_by(AGENT))


def test_the_last_writer_says_which_operation_its_commit_names(repo: Path) -> None:
    _write(repo, RECORD, "applied\n")
    run_git(repo, "add", "-A")
    restored = render_trailer_block(PERSON, TransactionOperation.UNATTENDED_REVERT)
    run_git(repo, "commit", "-q", "-m", "restore a record", "-m", restored)

    assert VaultVcs(repo).last_writer("main", RECORD) == PathWriter(
        git_head_sha(repo), RecordedCommit(PERSON, TransactionOperation.UNATTENDED_REVERT)
    )


def test_a_block_that_is_not_complete_names_no_principal(repo: Path) -> None:
    _write(repo, RECORD, "applied\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "by hand", "-m", "Knotica-Principal-Kind: human")

    written = VaultVcs(repo).last_writer("main", RECORD)

    assert written == PathWriter(git_head_sha(repo), None)


def test_the_commit_where_a_shallow_history_is_cut_names_no_one(repo: Path, tmp_path: Path) -> None:
    _write(repo, RECORD, "applied\n")
    _commit(repo, principal=AGENT)
    _write(repo, "a.md", "text\n")
    cut = _commit(repo, principal=PERSON)
    clone = tmp_path / "clone"
    run_git(tmp_path, "clone", "-q", "--depth", "1", f"file://{repo}", str(clone))

    # Git shows the cut as if that commit had written every file it holds.
    assert VaultVcs(clone).last_writer("main", RECORD) == PathWriter(cut, None)


# --- who a message names, when a squash may have joined several -------------------------------


def _named(repo: Path) -> Principal | None:
    """Who the newest commit names, by both reads: they may never differ."""
    vcs = VaultVcs(repo)
    writer = vcs.last_writer("main", RECORD)
    assert writer is not None
    assert writer.commit == git_head_sha(repo), "the case is about who wrote the record"
    named = None if writer.recorded is None else writer.recorded.principal
    assert vcs.line_commits("main")[0].principal == named
    return named


def _commit_message(repo: Path, message: str) -> None:
    _write(repo, RECORD, "applied\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", message)


def _an_agent_applies_then_a_person_writes(repo: Path) -> None:
    _write(repo, "a.md", "one\n")
    _commit(repo)
    _write(repo, RECORD, "applied\n")
    _commit(repo, "apply a trial", AGENT)
    _write(repo, "a.md", "two\n")
    _commit(repo, "write a page", PERSON)


def test_an_agents_commit_squashed_with_a_persons_names_no_one(repo: Path, tmp_path: Path) -> None:
    _an_agent_applies_then_a_person_writes(repo)
    editor = tmp_path / "squash-the-second"
    editor.write_text(
        '#!/bin/sh\nsed "2s/^pick/squash/" "$1" > "$1.new" && mv "$1.new" "$1"\n',
        encoding="utf-8",
    )
    editor.chmod(0o755)
    run_git(
        repo,
        *("-c", f"sequence.editor='{editor}'", "-c", "core.editor=true"),
        *("rebase", "-q", "-i", "HEAD~2"),
    )
    assert run_git(repo, "rev-list", "--count", "HEAD").strip() == "2"

    assert _named(repo) is None


def test_a_merge_that_joins_the_messages_of_a_branch_names_no_one(repo: Path) -> None:
    _write(repo, "a.md", "one\n")
    base = _commit(repo)
    run_git(repo, "checkout", "-q", "-b", "side")
    _an_agent_applies_then_a_person_writes(repo)
    joined = run_git(repo, "log", "--reverse", "--format=* %B", f"{base}..side")
    run_git(repo, "checkout", "-q", "main")
    run_git(repo, "merge", "-q", "--squash", "side")
    run_git(repo, "commit", "-q", "-m", "Bring the side in (#7)", "-m", joined)

    assert _named(repo) is None


def test_gits_own_listing_of_a_squashed_branch_above_a_persons_block_names_no_one(
    repo: Path,
) -> None:
    _write(repo, "a.md", "one\n")
    _commit(repo)
    run_git(repo, "checkout", "-q", "-b", "side")
    _write(repo, RECORD, "applied\n")
    _commit(repo, "apply a trial", AGENT)
    run_git(repo, "checkout", "-q", "main")
    run_git(repo, "merge", "-q", "--squash", "side")
    listing = (repo / ".git" / "SQUASH_MSG").read_text(encoding="utf-8")
    assert "    Knotica-Principal-Kind: agent\n" in listing, "git indents what it lists"
    run_git(repo, "commit", "-q", "-m", listing, "-m", "write a page", "-m", _block(PERSON))

    assert _named(repo) is None


SIGNED_OFF = "Signed-off-by: Tester <tester@example.invalid>"


@pytest.mark.parametrize(
    "earlier",
    [
        pytest.param(_block(PERSON), id="the-same-block-twice"),
        pytest.param(f"{_block(AGENT)}\n{SIGNED_OFF}", id="signed-off"),
        pytest.param(f"By hand.\n{_block(AGENT)}\n{SIGNED_OFF}", id="prose-git-lets-pass"),
        pytest.param(_block(AGENT).replace(":", " :"), id="a-space-before-the-colon"),
        pytest.param(_block(AGENT).replace("\n", "\r\n"), id="carriage-returns"),
        pytest.param("Knotica-Principal-Kind: agent", id="a-block-cut-short"),
    ],
)
def test_a_persons_block_below_another_block_names_no_one(repo: Path, earlier: str) -> None:
    _commit_message(repo, f"one\n\n{earlier}\n\ntwo\n\n{_block(PERSON)}")

    assert _named(repo) is None


@pytest.mark.parametrize("principal", [AGENT, PERSON], ids=["agent", "person"])
def test_a_commit_with_one_block_names_its_principal(repo: Path, principal: Principal) -> None:
    _write(repo, RECORD, "applied\n")
    _commit(repo, "a change\n\nWhy: a body may look\nlike a trailer.", principal)

    assert _named(repo) == principal


def test_a_merge_names_the_principal_who_merged(repo: Path) -> None:
    _write(repo, "a.md", "one\n")
    _commit(repo)
    run_git(repo, "checkout", "-q", "-b", "side")
    _write(repo, RECORD, "applied\n")
    _commit(repo, principal=AGENT)
    run_git(repo, "checkout", "-q", "main")

    vcs = VaultVcs(repo)
    vcs.merge_branch("side", principal=PERSON, operation=MergeOperation.LOOP_PROMOTE, no_ff=True)

    assert vcs.line_commits("main")[0].principal == PERSON


def test_a_commit_picked_from_elsewhere_and_signed_off_names_its_principal(repo: Path) -> None:
    _write(repo, "a.md", "one\n")
    _commit(repo)
    run_git(repo, "checkout", "-q", "-b", "side")
    _write(repo, RECORD, "applied\n")
    picked = _commit(repo, principal=AGENT)
    run_git(repo, "checkout", "-q", "main")
    run_git(repo, "cherry-pick", "-x", "-s", picked)
    message = run_git(repo, "log", "-1", "--format=%B")
    assert f"(cherry picked from commit {picked})\n{SIGNED_OFF}" in message

    assert _named(repo) == AGENT


@pytest.mark.parametrize(
    "quoted",
    [
        pytest.param(f"A commit ends in\n{_block(PERSON)}\nand so on.", id="in-a-paragraph"),
        pytest.param(f"```\n{_block(PERSON)}\n```", id="fenced"),
        pytest.param("> " + _block(PERSON).replace("\n", "\n> "), id="marked-as-a-quotation"),
    ],
)
def test_a_block_quoted_in_a_body_is_no_block(repo: Path, quoted: str) -> None:
    _commit_message(repo, f"a change\n\n{quoted}\n\nThe end.")
    assert _named(repo) is None

    _write(repo, RECORD, "applied again\n")
    _commit(repo, f"a change\n\n{quoted}\n\nThe end.", AGENT)
    assert _named(repo) == AGENT


# --- what every read leaves -------------------------------------------------------------------


def _files_of_git(repo: Path) -> dict[str, bytes]:
    root = repo / ".git"
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_the_reads_change_nothing_and_wait_for_no_lock(repo: Path) -> None:
    merge, _ = _merged_world(repo)
    _write(repo, "a.md", "an edit that is not committed\n")
    (repo / ".git" / "index.lock").write_bytes(b"")
    before = _files_of_git(repo)
    vcs = VaultVcs(repo)

    entries = vcs.tree_entries(merge)
    vcs.read_objects(entry.object_id for entry in entries.values())
    vcs.line_commits("main")
    vcs.last_writer("main", "a.md")

    assert _files_of_git(repo) == before
    (repo / ".git" / "index.lock").unlink()
    assert git_status_porcelain(repo) == " M a.md\n"
