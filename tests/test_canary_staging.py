"""The staging file and the review sheet (``knotica.evals.canary.staging``).

The staging file is what a generation leaves for a person's freeze: a header line, then one
line per candidate in the selection order. It is parsed whole, once, and a line that does not
parse is named by its number and never quoted. The two local files are written and removed
outside the vault's writer, confined to the vault's root, and git ignores both. Every
question, answer and quote here is invented.
"""

import json
import os
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from knotica.evals.canary.output import LocalFile
from knotica.evals.canary.seal import (
    CandidateId,
    CitationKey,
    CommitSha,
    Digest,
    DocumentKey,
    DropReason,
    Flag,
    NoCanary,
    OtherSets,
    Seed,
    StoppedBy,
    canary_folder,
    canary_id,
    canary_in_force,
    sheet_path,
    staging_path,
)
from knotica.evals.canary.staging import (
    Accepted,
    Candidate,
    IGNORE_PATTERNS,
    Dropped,
    IgnoreRuleError,
    StagingError,
    StagingFile,
    Unrowed,
    ensure_ignored,
    parse_staging,
    read_staging,
    remove_files,
    render_staging,
    write_files,
)
from knotica.evals.canary.summary import InForce, ModelName, ModelPair, PrincipalId, PrincipalRef
from knotica.store import LocalFSStore
from support.vault import git_head_sha, git_is_ignored, git_status_porcelain, run_git

TOPIC = "memory-core"
NO_OTHERS = OtherSets(golden=frozenset(), trainset=frozenset())
COMMIT = CommitSha("0123456789abcdef0123456789abcdef01234567")
SOME_TEXT = ("ferry", "harbour", "timetable")


def a_candidate(
    number: int,
    *,
    verdict: Accepted | Dropped | None = None,
    flags: frozenset[Flag] = frozenset(),
) -> Candidate:
    question = f"Which ferry timetable did the harbour office publish for season {number}?"
    answer = f"The harbour office published timetable {number} for the ferry."
    return Candidate(
        candidate_id=canary_id(question, answer),
        question=question,
        reference_answer=answer,
        support=f"timetable {number} was published",
        citation_key=CitationKey(f"harbour2024-s{number:02d}"),
        verdict=Accepted() if verdict is None else verdict,
        flags=flags,
    )


def a_staging(*candidates: Candidate, **changes: Any) -> StagingFile:
    fields: dict[str, Any] = {
        "principal": PrincipalRef(kind="human", id=PrincipalId("an-invented-person")),
        "corpus_ref": COMMIT,
        "seed": Seed("00112233445566778899aabbccddeeff"),
        "seed_drawn": True,
        "size": 2,
        "models": ModelPair(generator=ModelName("model-a"), reviewer=ModelName("model-b")),
        "stopped_by": StoppedBy.TARGET,
        "spent_usd": 0.4375,
        "excluded_documents": (DocumentKey("ferry2023"),),
        "excluded_in_force": None,
        "scrubbed": 0,
        "candidates": candidates or (a_candidate(1), a_candidate(2), a_candidate(3)),
    }
    return StagingFile(**{**fields, **changes})


@pytest.fixture(autouse=True)
def _blind_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's own git configuration out of what git ignores in these vaults."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)


@pytest.fixture
def vault(template_vault: Path) -> Path:
    return template_vault


@pytest.fixture
def older_vault(template_vault: Path) -> Iterator[Path]:
    """A vault made before the template ignored the two files: its ``.gitignore`` lacks them."""
    ignore = template_vault / ".gitignore"
    kept = [
        line for line in ignore.read_text(encoding="utf-8").splitlines() if "canary" not in line
    ]
    ignore.write_text("\n".join(kept) + "\n", encoding="utf-8")
    run_git(template_vault, "commit", "-q", "-am", "an older vault")
    yield template_vault


def _exclude(vault: Path) -> Path:
    return vault / ".git" / "info" / "exclude"


def _rules(vault: Path) -> list[str]:
    """The exclude file's rules: its lines but the comments git's own template put there."""
    return [line for line in _exclude_text(vault).splitlines() if line and line[0] != "#"]


def _exclude_text(vault: Path) -> str:
    return _exclude(vault).read_text(encoding="utf-8") if _exclude(vault).exists() else ""


def _store(vault: Path) -> LocalFSStore:
    return LocalFSStore(vault)


def _staged_text(vault: Path) -> str:
    return (vault / staging_path(TOPIC)).read_text(encoding="utf-8")


# --- The file's format -------------------------------------------------------------


def test_a_staging_file_reads_back_as_it_was_rendered() -> None:
    staging = a_staging(
        a_candidate(1),
        a_candidate(2, verdict=Dropped(DropReason.TRIVIAL), flags=frozenset({Flag.NEAR_DUPLICATE})),
        a_candidate(3, flags=frozenset({Flag.QUOTE_NOT_FOUND, Flag.REFERS_TO_DOCUMENT})),
    )

    text = render_staging(staging)

    assert text.count("\n") == 1 + 3 and text.endswith("\n")
    assert json.loads(text.split("\n")[0])["seed"] == staging.seed
    assert parse_staging(text) == staging


@pytest.mark.parametrize("kind", ["human", "agent", "gate", "policy", "unknown"])
def test_every_kind_of_principal_survives_the_round_trip(kind: Any) -> None:
    principal = PrincipalRef(kind=kind, id=None if kind == "unknown" else PrincipalId("someone"))

    assert parse_staging(render_staging(a_staging(principal=principal))).principal == principal


@pytest.mark.parametrize("reason", list(DropReason))
def test_every_drop_reason_survives_the_round_trip(reason: DropReason) -> None:
    staging = a_staging(a_candidate(1, verdict=Dropped(reason)))

    assert parse_staging(render_staging(staging)).candidates[0].verdict == Dropped(reason)


@pytest.mark.parametrize("stopped_by", list(StoppedBy))
def test_every_stop_survives_the_round_trip(stopped_by: StoppedBy) -> None:
    assert parse_staging(render_staging(a_staging(stopped_by=stopped_by))).stopped_by is stopped_by


def test_the_counts_of_replies_that_left_no_row_survive_the_round_trip() -> None:
    staging = a_staging(unrowed=Unrowed(unparseable=3, equal_text=2))

    again = parse_staging(render_staging(staging))

    assert again.unrowed == Unrowed(unparseable=3, equal_text=2)
    assert again.unrowed.total == 5


def test_the_header_spells_the_counts_by_the_reasons_name_and_holds_no_row_for_them() -> None:
    staging = a_staging(unrowed=Unrowed(unparseable=1, equal_text=4))

    text = render_staging(staging)

    assert json.loads(text.split("\n")[0])["left_no_row"] == {"unparseable": 1, "equal-text": 4}
    assert text.count("\n") == 1 + len(staging.candidates)


def test_a_header_written_before_the_replies_were_counted_parses_with_zeros() -> None:
    lines = render_staging(a_staging()).split("\n")
    old_header = {k: v for k, v in json.loads(lines[0]).items() if k != "left_no_row"}

    again = parse_staging("\n".join([json.dumps(old_header), *lines[1:]]))

    assert again.unrowed == Unrowed(unparseable=0, equal_text=0)
    assert again.candidates == a_staging().candidates


def test_a_file_built_with_no_counts_has_none_and_the_default_is_zero() -> None:
    assert a_staging().unrowed == Unrowed()
    assert Unrowed().total == 0


@pytest.mark.parametrize("counts", [{"unparseable": -1}, {"equal_text": -1}])
def test_a_negative_count_of_replies_cannot_be_built(counts: dict[str, int]) -> None:
    with pytest.raises(ValueError, match="not negative"):
        Unrowed(**counts)


@pytest.mark.parametrize(
    "counts",
    [
        pytest.param("three", id="not-an-object"),
        pytest.param({"unparseable": 1}, id="lacks-a-reason"),
        pytest.param({"unparseable": "1", "equal-text": 0}, id="count-not-a-number"),
        pytest.param({"unparseable": True, "equal-text": 0}, id="boolean-for-a-number"),
        pytest.param({"unparseable": -1, "equal-text": 0}, id="negative"),
    ],
)
def test_counts_in_the_header_that_are_not_two_whole_numbers_are_a_line_that_does_not_parse(
    counts: Any,
) -> None:
    lines = render_staging(a_staging()).split("\n")
    header = {**json.loads(lines[0]), "left_no_row": counts}

    with pytest.raises(StagingError) as raised:
        parse_staging("\n".join([json.dumps(header), *lines[1:]]))

    assert raised.value.line_number == 1


def test_the_canary_in_force_that_was_left_out_survives_the_round_trip() -> None:
    held = InForce(sha256=Digest("ab" * 32), records=7)

    staging = a_staging(excluded_in_force=held, seed_drawn=False, scrubbed=2)

    assert parse_staging(render_staging(staging)) == staging


def test_a_candidate_in_a_file_keeps_its_place_in_the_selection_order() -> None:
    staging = a_staging(a_candidate(3), a_candidate(1), a_candidate(2))

    again = parse_staging(render_staging(staging))

    assert [c.citation_key for c in again.candidates] == [
        "harbour2024-s03",
        "harbour2024-s01",
        "harbour2024-s02",
    ]


def test_a_dropped_candidate_cannot_be_built_without_a_reason() -> None:
    with pytest.raises(TypeError):
        Dropped()  # type: ignore[call-arg]


def test_a_candidate_whose_id_is_not_its_texts_cannot_be_built() -> None:
    with pytest.raises(ValueError, match="id"):
        Candidate(
            candidate_id=CandidateId("canary-0000000000000000"),
            question="Which ferry left first?",
            reference_answer="The red one.",
            support="the red ferry left first",
            citation_key=CitationKey("harbour2024-s01"),
            verdict=Accepted(),
            flags=frozenset(),
        )


def test_a_staging_file_with_one_candidate_twice_cannot_be_built() -> None:
    with pytest.raises(ValueError, match="twice"):
        a_staging(a_candidate(1), a_candidate(1))


# --- A line that does not parse -----------------------------------------------------


def _replacing(number: int, build: Callable[[dict[str, Any]], object]) -> tuple[int, Any]:
    """Line ``number`` becomes ``build`` of what it held, as JSON text unless given a string."""

    def edit(lines: list[str]) -> str:
        edited = build(json.loads(lines[number - 1]))
        return edited if isinstance(edited, str) else json.dumps(edited)

    return number, edit


def _without(key: str) -> Callable[[dict[str, Any]], object]:
    return lambda data: {name: value for name, value in data.items() if name != key}


def _with(**changes: object) -> Callable[[dict[str, Any]], object]:
    return lambda data: {**data, **changes}


BROKEN_LINES = [
    pytest.param(*_replacing(1, lambda _: "not json harbour ferry"), id="header-not-json"),
    pytest.param(*_replacing(1, lambda _: ["harbour"]), id="header-not-an-object"),
    pytest.param(*_replacing(1, _without("seed")), id="header-lacks-a-field"),
    pytest.param(*_replacing(1, _with(size="two")), id="header-field-of-the-wrong-type"),
    pytest.param(*_replacing(1, _with(size=True)), id="header-boolean-for-a-number"),
    pytest.param(*_replacing(1, _with(stopped_by="elsewhere")), id="header-stop-not-in-the-set"),
    pytest.param(*_replacing(1, _with(principal={"kind": "robot", "id": "x"})), id="header-kind"),
    pytest.param(*_replacing(2, lambda _: "{ harbour"), id="candidate-not-json"),
    pytest.param(*_replacing(2, lambda _: ""), id="candidate-line-blank"),
    pytest.param(*_replacing(3, _without("support")), id="candidate-lacks-a-field"),
    pytest.param(*_replacing(3, _with(question=7)), id="candidate-text-not-a-string"),
    pytest.param(*_replacing(3, _with(question="")), id="candidate-text-empty"),
    pytest.param(
        *_replacing(3, _with(id="canary-0000000000000000")), id="candidate-id-not-its-own"
    ),
    pytest.param(*_replacing(3, _with(verdict="drop", reason=None)), id="drop-without-reason"),
    pytest.param(*_replacing(3, _with(verdict="drop", reason="whim")), id="drop-reason-not-in-set"),
    pytest.param(
        *_replacing(3, _with(verdict="accept", reason="trivial")), id="accept-with-reason"
    ),
    pytest.param(*_replacing(3, _with(verdict="maybe")), id="verdict-not-in-set"),
    pytest.param(*_replacing(3, _with(flags=["nonsense"])), id="flag-not-in-set"),
    pytest.param(*_replacing(3, _with(flags="quote-not-found")), id="flags-not-a-list"),
    pytest.param(*_replacing(4, lambda _: "x"), id="last-line"),
]


@pytest.mark.parametrize(("number", "edit"), BROKEN_LINES)
def test_a_line_that_does_not_parse_is_named_by_number_and_never_quoted(
    number: int, edit: Callable[[list[str]], str]
) -> None:
    lines = render_staging(a_staging()).split("\n")
    lines[number - 1] = edit(lines)

    with pytest.raises(StagingError) as raised:
        parse_staging("\n".join(lines))

    assert raised.value.line_number == number
    assert str(number) in str(raised.value)
    assert not any(word in str(raised.value) for word in SOME_TEXT)


def test_a_line_that_repeats_a_candidate_is_named_by_its_number() -> None:
    lines = render_staging(a_staging()).split("\n")
    lines[3] = lines[1]

    with pytest.raises(StagingError) as raised:
        parse_staging("\n".join(lines))

    assert raised.value.line_number == 4


def test_the_first_line_that_does_not_parse_is_the_one_named() -> None:
    lines = render_staging(a_staging()).split("\n")
    lines[2], lines[3] = "{", "}"

    with pytest.raises(StagingError) as raised:
        parse_staging("\n".join(lines))

    assert raised.value.line_number == 3


def test_a_line_that_repeats_a_key_does_not_parse() -> None:
    lines = render_staging(a_staging()).split("\n")
    lines[1] = lines[1][:-1] + ', "question": "another ferry"}'

    with pytest.raises(StagingError) as raised:
        parse_staging("\n".join(lines))

    assert raised.value.line_number == 2


def test_an_empty_file_has_no_header_to_parse() -> None:
    with pytest.raises(StagingError) as raised:
        parse_staging("")

    assert raised.value.line_number == 1


def test_a_file_that_is_not_text_is_named_by_the_line_the_bad_byte_is_on(vault: Path) -> None:
    write_files(_store(vault), TOPIC, render_staging(a_staging()), "# sheet\n")
    path = vault / staging_path(TOPIC)
    lines = path.read_bytes().split(b"\n")
    lines[2] = b"\xff\xfe"
    path.write_bytes(b"\n".join(lines))

    with pytest.raises(StagingError) as raised:
        read_staging(_store(vault), TOPIC)

    assert raised.value.line_number == 3


# --- Reading, writing and removing the two local files --------------------------------


def test_the_staging_file_a_generation_wrote_is_the_one_the_freeze_reads(vault: Path) -> None:
    staging = a_staging()

    write_files(_store(vault), TOPIC, render_staging(staging), "# the sheet\n")

    assert read_staging(_store(vault), TOPIC) == staging


def test_a_topic_with_no_staging_file_reads_none(vault: Path) -> None:
    assert read_staging(_store(vault), TOPIC) is None


def test_writing_makes_the_canary_folder_and_both_files(vault: Path) -> None:
    assert not (vault / canary_folder(TOPIC)).exists()

    write_files(_store(vault), TOPIC, "staged\n", "the sheet\n")

    assert (vault / staging_path(TOPIC)).read_text(encoding="utf-8") == "staged\n"
    assert (vault / sheet_path(TOPIC)).read_text(encoding="utf-8") == "the sheet\n"


def test_writing_replaces_the_files_of_an_earlier_generation(vault: Path) -> None:
    write_files(_store(vault), TOPIC, "first\n", "first sheet\n")

    write_files(_store(vault), TOPIC, "second\n", "second sheet\n")

    assert _staged_text(vault) == "second\n"
    assert (vault / sheet_path(TOPIC)).read_text(encoding="utf-8") == "second sheet\n"


def test_removing_takes_both_files_and_says_which(vault: Path) -> None:
    write_files(_store(vault), TOPIC, "staged\n", "the sheet\n")

    removed = remove_files(_store(vault), TOPIC)

    assert removed == (LocalFile.STAGING, LocalFile.SHEET)
    assert not (vault / staging_path(TOPIC)).exists()
    assert not (vault / sheet_path(TOPIC)).exists()


def test_removing_takes_what_remains_and_says_only_that(vault: Path) -> None:
    write_files(_store(vault), TOPIC, "staged\n", "the sheet\n")
    (vault / staging_path(TOPIC)).unlink()

    assert remove_files(_store(vault), TOPIC) == (LocalFile.SHEET,)
    assert remove_files(_store(vault), TOPIC) == ()


def test_removing_leaves_the_frozen_files_beside_them(vault: Path) -> None:
    write_files(_store(vault), TOPIC, "staged\n", "the sheet\n")
    kept = vault / canary_folder(TOPIC) / "canary.jsonl"
    kept.write_text("a frozen line\n", encoding="utf-8")

    remove_files(_store(vault), TOPIC)

    assert kept.read_text(encoding="utf-8") == "a frozen line\n"


def test_a_canary_folder_holding_only_the_two_local_files_has_no_canary_in_force(
    vault: Path,
) -> None:
    write_files(_store(vault), TOPIC, render_staging(a_staging()), "the sheet\n")

    assert canary_in_force(_store(vault), TOPIC, NO_OTHERS) == NoCanary()


@pytest.mark.parametrize("topic", ["../escape", "../../escape", "a/../../escape"])
def test_a_topic_that_aims_the_write_outside_the_vault_is_refused(
    vault: Path, tmp_path: Path, topic: str
) -> None:
    with pytest.raises(ValueError, match="escapes the vault"):
        write_files(_store(vault), topic, "staged\n", "the sheet\n")

    assert not (tmp_path / "escape").exists()


def test_a_canary_folder_that_is_a_link_out_of_the_vault_is_refused(
    vault: Path, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    machine = vault / TOPIC / ".knotica"
    machine.mkdir(parents=True)
    (machine / "canary").symlink_to(elsewhere, target_is_directory=True)

    with pytest.raises(ValueError, match="escapes the vault"):
        write_files(_store(vault), TOPIC, "staged\n", "the sheet\n")

    assert list(elsewhere.iterdir()) == []


def test_a_removal_that_aims_outside_the_vault_is_refused(vault: Path, tmp_path: Path) -> None:
    outside = tmp_path / "escape" / ".knotica" / "canary"
    outside.mkdir(parents=True)
    (outside / "canary.staging.jsonl").write_text("not yours\n", encoding="utf-8")

    with pytest.raises(ValueError, match="escapes the vault"):
        remove_files(_store(vault), "../escape")

    assert (outside / "canary.staging.jsonl").exists()


def test_a_store_with_no_place_on_disk_is_refused() -> None:
    class Rootless:
        pass

    with pytest.raises(TypeError, match="rooted"):
        write_files(Rootless(), TOPIC, "staged\n", "the sheet\n")  # type: ignore[arg-type]


# --- Git ignores both files ------------------------------------------------------------


def test_git_ignores_both_local_files_in_a_vault_made_from_the_template(vault: Path) -> None:
    assert git_is_ignored(vault, staging_path(TOPIC))
    assert git_is_ignored(vault, sheet_path(TOPIC))


def test_adding_everything_leaves_the_two_local_files_out_of_the_index(vault: Path) -> None:
    write_files(_store(vault), TOPIC, "staged\n", "the sheet\n")

    run_git(vault, "add", "-A")

    assert run_git(vault, "ls-files", "--cached", "--", canary_folder(TOPIC)) == ""
    assert git_status_porcelain(vault) == ""


def test_the_rule_ignores_the_two_local_files_and_nothing_else_in_the_folder(vault: Path) -> None:
    write_files(_store(vault), TOPIC, "staged\n", "the sheet\n")
    folder = vault / canary_folder(TOPIC)
    (folder / "canary.jsonl").write_text("a frozen line\n", encoding="utf-8")
    (folder / "MANIFEST.json").write_text("{}\n", encoding="utf-8")

    run_git(vault, "add", "-A")

    assert run_git(vault, "ls-files", "--cached", "--", canary_folder(TOPIC)).split() == [
        f"{canary_folder(TOPIC)}/MANIFEST.json",
        f"{canary_folder(TOPIC)}/canary.jsonl",
    ]


# --- A vault made before the template ignored the two files ----------------------------


def test_the_template_holds_the_two_patterns_the_exclude_rule_appends() -> None:
    template = (Path(__file__).parent.parent / "vault-template" / ".gitignore").read_text(
        encoding="utf-8"
    )

    assert set(IGNORE_PATTERNS) <= set(template.splitlines())


def test_in_an_older_vault_nothing_ignores_the_two_files_until_the_rule_is_made(
    older_vault: Path,
) -> None:
    assert not git_is_ignored(older_vault, staging_path(TOPIC))
    assert not git_is_ignored(older_vault, sheet_path(TOPIC))


def test_after_the_first_write_in_an_older_vault_git_lists_neither_file(older_vault: Path) -> None:
    write_files(_store(older_vault), TOPIC, "staged\n", "the sheet\n")

    assert git_status_porcelain(older_vault) == ""
    assert git_is_ignored(older_vault, staging_path(TOPIC))
    assert git_is_ignored(older_vault, sheet_path(TOPIC))


def test_the_rule_is_one_line_for_each_pattern_in_the_vaults_own_exclude_file(
    older_vault: Path,
) -> None:
    write_files(_store(older_vault), TOPIC, "staged\n", "the sheet\n")

    assert _rules(older_vault).count(IGNORE_PATTERNS[0]) == 1
    assert _rules(older_vault).count(IGNORE_PATTERNS[1]) == 1


def test_a_second_write_adds_no_second_line(older_vault: Path) -> None:
    write_files(_store(older_vault), TOPIC, "staged\n", "the sheet\n")
    after_the_first = _exclude_text(older_vault)

    write_files(_store(older_vault), TOPIC, "again\n", "the sheet again\n")

    assert _exclude_text(older_vault) == after_the_first


def test_the_rule_changes_no_tracked_file_and_commits_nothing(older_vault: Path) -> None:
    head = git_head_sha(older_vault)
    ignore = (older_vault / ".gitignore").read_bytes()

    write_files(_store(older_vault), TOPIC, "staged\n", "the sheet\n")

    assert git_head_sha(older_vault) == head
    assert (older_vault / ".gitignore").read_bytes() == ignore
    assert run_git(older_vault, "diff", "--stat", "HEAD") == ""
    assert run_git(older_vault, "status", "--porcelain", "--untracked-files=all") == ""


def test_a_vault_that_already_ignores_the_files_gets_no_line(vault: Path) -> None:
    before = _exclude_text(vault)

    write_files(_store(vault), TOPIC, "staged\n", "the sheet\n")

    assert _exclude_text(vault) == before


def test_a_vault_that_ignores_one_of_the_files_gets_the_line_of_the_other(
    older_vault: Path,
) -> None:
    with (older_vault / ".gitignore").open("a", encoding="utf-8") as handle:
        handle.write(f"{IGNORE_PATTERNS[1]}\n")
    run_git(older_vault, "commit", "-q", "-am", "ignores the sheet")

    ensure_ignored(_store(older_vault), TOPIC)

    assert _rules(older_vault) == [IGNORE_PATTERNS[0]]


def test_the_rule_starts_a_new_line_after_an_exclude_file_that_does_not_end_in_one(
    older_vault: Path,
) -> None:
    _exclude(older_vault).write_text("*.scratch", encoding="utf-8")

    ensure_ignored(_store(older_vault), TOPIC)

    assert _exclude_text(older_vault).splitlines() == ["*.scratch", *IGNORE_PATTERNS]


def test_the_rule_makes_the_exclude_folder_when_the_repository_has_none(older_vault: Path) -> None:
    shutil.rmtree(older_vault / ".git" / "info")

    ensure_ignored(_store(older_vault), TOPIC)

    assert _rules(older_vault) == list(IGNORE_PATTERNS)


def test_in_a_linked_worktree_the_rule_lands_where_git_reads_it(
    older_vault: Path, tmp_path: Path
) -> None:
    linked = tmp_path / "linked"
    run_git(older_vault, "worktree", "add", "-q", "-b", "side", str(linked))
    assert (linked / ".git").is_file()

    write_files(_store(linked), TOPIC, "staged\n", "the sheet\n")

    assert git_status_porcelain(linked) == ""
    assert _rules(older_vault) == list(IGNORE_PATTERNS)


def test_a_rule_that_cannot_be_written_refuses_before_any_file_is_written(
    older_vault: Path,
) -> None:
    shutil.rmtree(older_vault / ".git" / "info")
    (older_vault / ".git" / "info").write_text("a file where a folder belongs", encoding="utf-8")

    with pytest.raises(IgnoreRuleError) as raised:
        write_files(_store(older_vault), TOPIC, "staged\n", "the sheet\n")

    assert not (older_vault / canary_folder(TOPIC)).exists()
    assert all(pattern in str(raised.value) for pattern in IGNORE_PATTERNS)
    assert not any(word in str(raised.value) for word in SOME_TEXT)


def test_a_rule_a_negation_would_undo_is_a_refusal_not_a_silent_failure(older_vault: Path) -> None:
    with (older_vault / ".gitignore").open("a", encoding="utf-8") as handle:
        handle.write(f"!{IGNORE_PATTERNS[0]}\n")
    run_git(older_vault, "commit", "-q", "-am", "a negation")

    with pytest.raises(IgnoreRuleError):
        write_files(_store(older_vault), TOPIC, "staged\n", "the sheet\n")

    assert not (older_vault / staging_path(TOPIC)).exists()


def test_a_vault_that_is_not_a_repository_is_a_refusal(tmp_path: Path) -> None:
    folder = tmp_path / "plain"
    folder.mkdir()

    with pytest.raises(IgnoreRuleError):
        write_files(LocalFSStore(folder), TOPIC, "staged\n", "the sheet\n")

    assert not (folder / canary_folder(TOPIC)).exists()


# --- A header nobody wrote by program --------------------------------------------------


def _with_header(**fields: Any) -> str:
    lines = render_staging(a_staging()).split("\n")
    return "\n".join([json.dumps({**json.loads(lines[0]), **fields}), *lines[1:]])


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"seed": "not hexadecimal zz"}, id="seed"),
        pytest.param({"corpus_ref": "a question typed by hand"}, id="commit"),
        pytest.param({"models": {"generator": "a model\nwith lines", "reviewer": "m"}}, id="model"),
        pytest.param({"principal": {"kind": "human", "id": "who typed this?"}}, id="principal"),
        pytest.param({"excluded_documents": ["a document key with spaces"]}, id="document"),
        pytest.param({"excluded_in_force": {"sha256": "typed", "records": 1}}, id="digest"),
    ],
)
def test_a_header_field_that_has_not_the_shape_of_what_it_names_is_a_line_that_does_not_parse(
    fields: dict[str, Any],
) -> None:
    with pytest.raises(StagingError) as refused:
        parse_staging(_with_header(**fields))

    assert refused.value.line_number == 1
    assert "typed" not in str(refused.value) and "spaces" not in str(refused.value)


def test_a_header_a_generation_wrote_has_every_shape_the_parse_asks_for() -> None:
    assert parse_staging(_with_header()) == a_staging()
