"""The staging file and the review sheet (``knotica.evals.canary.staging``).

The staging file is what a generation leaves for a person's freeze: a header line, then one
line per candidate in the selection order. It is parsed whole, once, and a line that does not
parse is named by its number and never quoted. The two local files are written and removed
outside the vault's writer, confined to the vault's root, and git ignores both. Every
question, answer and quote here is invented.
"""

import json
from collections.abc import Callable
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
    Dropped,
    StagingError,
    StagingFile,
    parse_staging,
    read_staging,
    remove_files,
    render_staging,
    write_files,
)
from knotica.evals.canary.summary import InForce, ModelName, ModelPair, PrincipalId, PrincipalRef
from knotica.store import LocalFSStore
from support.vault import git_is_ignored, git_status_porcelain, run_git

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


@pytest.fixture
def vault(template_vault: Path) -> Path:
    return template_vault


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
