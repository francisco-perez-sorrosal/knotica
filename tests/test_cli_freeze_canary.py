"""``improve freeze --canary`` on the command line: the preview a person reads and the command they paste back.

The whole loop is driven through ``knotica.cli.main`` over a real temporary vault: a scripted model
generates the candidates (through the real client class, whose one network call is replaced), the
freeze previews them, and the command the preview prints is parsed with ``shlex`` and run, which
freezes. What is pinned is what a person meets: the misuse and the order it is met in, the
exit status of every ending, the one JSON object on standard output, the command that works when
pasted back, who is refused at the edge, and that neither stream ever holds the invented marker
words that stand for a question, an answer, a quote or a source. The plain golden freeze is the
unit tests' (``test_cli_canary_units``) and the existing golden files'.
"""

from __future__ import annotations

import json
import shlex
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

import pytest

import knotica.cli as cli_mod
from knotica.cli.common import (
    EXIT_ACCESS_DENIED,
    EXIT_ERROR,
    EXIT_MISUSE,
    EXIT_NOT_CONFIGURED,
    EXIT_SUCCESS,
)
from knotica.core.operations.create_topic import qa_dataset_path
from knotica.core.records import QARecord
from knotica.evals.canary import prompts
from knotica.evals.canary.seal import (
    CitationKey,
    CommitSha,
    Flag,
    Seed,
    StoppedBy,
    canary_id,
    canary_manifest_path,
    canary_set_path,
    sheet_path,
    staging_path,
)
from knotica.evals.canary.staging import (
    Accepted,
    Candidate,
    StagingFile,
    read_staging,
    render_staging,
    write_files,
)
from knotica.evals.canary.summary import ModelName, ModelPair, PrincipalId, PrincipalRef
from knotica.evals.llm import (
    API_KEY_ENV_VAR,
    OAUTH_TOKEN_ENV_VAR,
    AnthropicClient,
    Completion,
    Message,
    TokenUsage,
)
from knotica.store import LocalFSStore
from support.vault import run_git

TOPIC = "agentic-systems"
SEED = "0123456789abcdef0123456789abcdef"
BASE = ["improve", "eval", "--topic", TOPIC]
GENERATE = [*BASE, "--canary", "--bootstrap", "--seed", SEED, "--confirm-usd", "1000"]
FREEZE = ["improve", "freeze", "--topic", TOPIC, "--canary"]
NO_SUCH_ID = "canary-0000000000000000"
ACCEPT = json.dumps({"verdict": "accept"})

#: One invented word for each kind of text that must never reach a terminal.
SOURCE = "zzsourcewordzz"
QUESTION = "zzquestionwordzz"
ANSWER = "zzanswerwordzz"
SUPPORT = "zzsupportwordzz"
MARKERS = {"source": SOURCE, "question": QUESTION, "answer": ANSWER, "support": SUPPORT}
CREDENTIAL = "zzcredentialwordzz"
USAGE = TokenUsage(input_tokens=100, output_tokens=50)


@pytest.fixture(autouse=True)
def _blind_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's own git configuration out of what git ignores in these vaults."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    folder = template_vault / "sources" / TOPIC
    for key in ("alpha-s01-one", "alpha-s02-two", "beta-s01-one", "gamma-s01-one"):
        words = " ".join(f"{key.replace('-', '')}w{n}" for n in range(60))
        (folder / f"{key}.md").write_text(f"# {key}\n\n{SOURCE} {words}\n", encoding="utf-8")
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-q", "-m", "store the records")
    return template_vault


@dataclass
class Scripted:
    """The model: a numbered candidate for every generator call, an acceptance for every review."""

    drafted: int = 0

    def complete(self, *, system: str, **_call: object) -> Completion:
        if system != prompts.GENERATOR_INSTRUCTIONS:
            return Completion(text=ACCEPT, usage=USAGE)
        self.drafted += 1
        stem = f"item{self.drafted}"
        candidate = {
            "question": f"Which {QUESTION} {stem}a {stem}b {stem}c {stem}d figure is stated",
            "reference_answer": f"{ANSWER} {stem} states seven things",
            "support": f"{SUPPORT} {stem}",
        }
        return Completion(text=json.dumps(candidate), usage=USAGE)


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> Scripted:
    scripted = Scripted()
    monkeypatch.setenv(OAUTH_TOKEN_ENV_VAR, CREDENTIAL)
    monkeypatch.delenv(API_KEY_ENV_VAR, raising=False)

    def _complete(_self: object, *, messages: list[Message], **call: Any) -> Completion:
        return scripted.complete(**call)

    monkeypatch.setattr(AnthropicClient, "complete", _complete)
    return scripted


class Run:
    """One command's status and both streams, and what a person can read off them."""

    def __init__(self, status: int, out: str, err: str) -> None:
        self.status, self.out, self.err = status, out, err

    def document(self) -> dict[str, Any]:
        return json.loads(self.out)

    def leaks(self) -> list[str]:
        """The names of the markers found on either stream (never the streams themselves)."""
        return [name for name, word in MARKERS.items() if word in self.out + self.err]

    def pasted_command(self) -> list[str]:
        """The arguments of the command the preview printed to freeze what it showed."""
        (line,) = [line for line in self.out.splitlines() if "--confirm-digest" in line]
        words = shlex.split(line)
        assert words[0] == "knotica"
        return words[1:]


@pytest.fixture
def main(capsys: pytest.CaptureFixture[str]) -> Callable[..., Run]:
    def _main(*argv: str) -> Run:
        status = cli_mod.main(list(argv))
        captured = capsys.readouterr()
        return Run(status, captured.out, captured.err)

    return _main


@pytest.fixture
def staged(vault: Path, model: Scripted, main: Callable[..., Run]) -> Path:
    """A vault with two candidates generated and left in the two local files."""
    run = main(*GENERATE, "--size", "1")
    assert run.status == EXIT_SUCCESS, run.err
    return vault


def _history(vault: Path) -> list[str]:
    return run_git(vault, "log", "--all", "--format=%H").split()


def _written(vault: Path) -> tuple[str, str]:
    return run_git(vault, "rev-parse", "HEAD"), run_git(vault, "status", "--porcelain")


def _digest(main: Callable[..., Run], *flags: str) -> str:
    return str(main(*FREEZE, "--json", *flags).document()["digest"])


# --- the misuse, and the order it is met in -----------------------------------------------------


@pytest.fixture
def no_work_done(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make resolving the vault, and either freeze, a failure: a misused command must stop before them."""

    def _reached(*_a: object, **_k: object) -> NoReturn:
        raise AssertionError("a misused freeze did work")

    monkeypatch.setattr("knotica.cli.datasets.diagnose", _reached)
    monkeypatch.setattr("knotica.cli.datasets.freeze_reviewed_dataset", _reached)


@pytest.mark.parametrize(
    ("argv", "flag"),
    [
        pytest.param(["--confirm-digest", "0" * 64], "--confirm-digest", id="digest"),
        pytest.param(["--drop", NO_SUCH_ID], "--drop", id="drop"),
        pytest.param(
            ["--drop", NO_SUCH_ID, "--confirm-digest", "0" * 64], "--confirm-digest", id="both"
        ),
    ],
)
def test_a_flag_of_the_canary_freeze_without_the_canary_exits_2_naming_it_before_any_work(
    argv: list[str], flag: str, no_work_done: None, main: Callable[..., Run]
):
    run = main("improve", "freeze", "--topic", TOPIC, *argv)

    assert (run.status, run.out) == (EXIT_MISUSE, "")
    assert flag in run.err and "--canary" in run.err


@pytest.mark.parametrize("text", ["abc", "0" * 63, "g" * 64, "sha256:", ""])
def test_a_digest_that_is_not_64_hexadecimal_digits_is_refused_by_the_parser_naming_the_flag(
    text: str, vault: Path, capsys: pytest.CaptureFixture[str]
):
    before = _written(vault)

    with pytest.raises(SystemExit) as stopped:
        cli_mod.main([*FREEZE, "--confirm-digest", text])

    assert stopped.value.code == EXIT_MISUSE
    assert "--confirm-digest" in capsys.readouterr().err
    assert _written(vault) == before


def test_the_help_states_each_flags_default(capsys: pytest.CaptureFixture[str]):
    with pytest.raises(SystemExit):
        cli_mod.main(["improve", "freeze", "--help"])

    text = " ".join(capsys.readouterr().out.split())
    digest_help = text.split("--confirm-digest")[-1].split("--drop")[0]
    assert "default: none" in digest_help and "default: none" in text.split("--drop")[-1]


# --- who is refused ------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["agent", "gate", "policy"])
def test_a_principal_that_is_not_a_person_is_refused_at_the_edge_the_preview_the_freeze_and_the_rerun(
    kind: str, staged: Path, main: Callable[..., Run]
):
    digest = _digest(main)
    declared = ["--principal-kind", kind, "--principal-id", f"{kind}-1"]
    before = (_history(staged), _written(staged))

    runs = [
        main(*FREEZE, *declared),
        main(*FREEZE, "--confirm-digest", digest, *declared),
        main(*FREEZE, "--confirm-digest", "0" * 64, *declared),
    ]

    assert [run.status for run in runs] == [EXIT_ACCESS_DENIED] * 3
    assert all("instrument" in run.err and run.out == "" for run in runs)
    assert (_history(staged), _written(staged)) == before
    assert (staged / staging_path(TOPIC)).exists()


def test_without_a_configured_vault_the_freeze_exits_3(
    unconfigured_env: Path, main: Callable[..., Run]
):
    assert main(*FREEZE).status == EXIT_NOT_CONFIGURED


# --- the preview ----------------------------------------------------------------------------------


def test_a_preview_exits_0_writes_nothing_and_prints_the_command_that_freezes_what_it_shows(
    staged: Path, main: Callable[..., Run]
):
    before = (_history(staged), _written(staged))

    run = main(*FREEZE)

    assert (run.status, run.err) == (EXIT_SUCCESS, "")
    assert "Preview only: nothing was written." in run.out
    assert run.pasted_command()[:3] == ["improve", "freeze", "--canary"]
    assert (_history(staged), _written(staged)) == before
    assert (staged / staging_path(TOPIC)).exists() and (staged / sheet_path(TOPIC)).exists()


def test_the_json_preview_is_one_object_on_standard_output_and_nothing_else(
    staged: Path, main: Callable[..., Run]
):
    run = main(*FREEZE, "--json")

    document = run.document()
    assert (run.status, run.err) == (EXIT_SUCCESS, "")
    assert document["preview"] is True and len(document["digest"]) == 64
    assert document["confirm"].startswith("knotica improve freeze --canary")


def test_the_preview_of_a_generation_that_left_nothing_says_so_and_exits_1(
    vault: Path, main: Callable[..., Run]
):
    run = main(*FREEZE)

    assert (run.status, run.out) == (EXIT_ERROR, "")
    assert f"no canary staging file for {TOPIC}" in run.err and "To fix:" in run.err


def test_the_preview_of_a_replacement_says_how_many_records_of_the_canary_in_force_were_left_out(
    vault: Path, model: Scripted, main: Callable[..., Run]
):
    assert main(*GENERATE, "--size", "1").status == EXIT_SUCCESS
    assert main(*main(*FREEZE).pasted_command()).status == EXIT_SUCCESS
    model.drafted = (
        0  # the next generation asks again with the same words, and screens its first out
    )
    generated = main(*GENERATE, "--size", "1", "--json").document()

    previewed = main(*FREEZE, "--json").document()

    shared = ("corpus_ref", "seed", "size", "flags", "by_reason", "excluded_in_force")
    assert {key: previewed[key] for key in shared} == {key: generated[key] for key in shared}
    assert previewed["excluded_in_force"]["records"] == 1


# --- the loop a person follows ----------------------------------------------------------------------


def test_the_command_the_preview_prints_freezes_the_set_when_pasted_back(
    staged: Path, main: Callable[..., Run]
):
    preview = main(*FREEZE)
    digest = str(main(*FREEZE, "--json").document()["digest"])
    before = _history(staged)

    done = main(*preview.pasted_command())

    (commit,) = set(_history(staged)) - set(before)
    manifest = json.loads((staged / canary_manifest_path(TOPIC)).read_text(encoding="utf-8"))
    assert (done.status, done.err) == (EXIT_SUCCESS, "")
    assert "removed: " in done.out and manifest["sha256"] == digest
    assert "Knotica-Operation: canary-freeze" in run_git(
        staged, "show", "-s", "--format=%B", commit
    )
    assert not (staged / staging_path(TOPIC)).exists() and not (staged / sheet_path(TOPIC)).exists()


def test_a_drop_on_the_preview_is_carried_by_the_printed_command_and_freezes_the_same_digest(
    staged: Path, main: Callable[..., Run]
):
    spare = _candidate_ids(staged)[-1]
    preview = main(*FREEZE, "--drop", spare)

    command = preview.pasted_command()
    done = main(*command)

    shown = json.loads((staged / canary_manifest_path(TOPIC)).read_text(encoding="utf-8"))
    assert command[-2:] == ["--drop", spare]
    assert done.status == EXIT_SUCCESS, done.err
    assert shown["sha256"] in preview.out


def test_two_drops_given_apart_are_both_taken(staged: Path, main: Callable[..., Run]):
    first, second = _candidate_ids(staged)[:2]

    run = main(*FREEZE, "--json", "--drop", first, "--drop", second)

    assert run.document()["by_reason"]["person"] == 2
    assert run.document()["would_refuse"] == ["fewer-accepted-than-size"]


def _candidate_ids(vault: Path) -> list[str]:
    """The id of every staged candidate, in the order the generation wrote them."""
    staging = read_staging(LocalFSStore(vault), TOPIC)
    assert staging is not None
    return [str(candidate.candidate_id) for candidate in staging.candidates]


# --- every ending of the freeze -----------------------------------------------------------------------


def test_a_rerun_after_a_stop_between_the_commit_and_the_removal_only_removes_the_files(
    staged: Path, main: Callable[..., Run]
):
    command = main(*FREEZE).pasted_command()
    kept = (staged / staging_path(TOPIC)).read_bytes()
    assert main(*command).status == EXIT_SUCCESS
    (staged / staging_path(TOPIC)).write_bytes(kept)
    before = _history(staged)

    again = main(*command)

    assert (again.status, again.err) == (EXIT_SUCCESS, "")
    assert "already: the canary in force is sha256" in again.out
    assert _history(staged) == before and not (staged / staging_path(TOPIC)).exists()


def test_the_json_freeze_and_the_json_rerun_are_each_one_object_on_standard_output(
    staged: Path, main: Callable[..., Run]
):
    command = main(*FREEZE).pasted_command()
    kept = (staged / staging_path(TOPIC)).read_bytes()

    done = main(*command, "--json")
    (staged / staging_path(TOPIC)).write_bytes(kept)
    again = main(*command, "--json")

    assert (done.err, again.err) == ("", "")
    assert (done.document()["committed"], again.document()["committed"]) == (True, False)


def test_a_digest_with_its_sha256_prefix_is_taken_as_the_bare_digest(
    staged: Path, main: Callable[..., Run]
):
    digest = _digest(main)

    done = main(*FREEZE, "--confirm-digest", f"sha256:{digest.upper()}")

    assert done.status == EXIT_SUCCESS, done.err


def test_a_digest_that_differs_exits_1_naming_both_and_writes_nothing(
    staged: Path, main: Callable[..., Run]
):
    signed = _digest(main)
    before = (_history(staged), _written(staged))

    run = main(*FREEZE, "--confirm-digest", "0" * 64)

    assert (run.status, run.out) == (EXIT_ERROR, "")
    assert signed in run.err and "0" * 64 in run.err
    assert (_history(staged), _written(staged)) == before
    assert (staged / staging_path(TOPIC)).exists()


def test_a_drop_that_names_no_candidate_exits_2_naming_it_for_the_preview_and_the_freeze(
    staged: Path, main: Callable[..., Run]
):
    before = _history(staged)

    runs = [
        main(*FREEZE, "--drop", NO_SUCH_ID),
        main(*FREEZE, "--confirm-digest", _digest(main), "--drop", NO_SUCH_ID),
    ]

    assert [run.status for run in runs] == [EXIT_MISUSE, EXIT_MISUSE]
    assert all(NO_SUCH_ID in run.err and run.out == "" for run in runs)
    assert _history(staged) == before


def test_a_freeze_of_a_set_that_has_fewer_accepted_than_the_size_exits_1(
    staged: Path, main: Callable[..., Run]
):
    ids = _candidate_ids(staged)
    drops = [word for candidate in ids for word in ("--drop", candidate)]
    digest = str(main(*FREEZE, "--json", *drops).document()["digest"])
    before = _history(staged)

    run = main(*FREEZE, "--confirm-digest", digest, *drops)

    assert (run.status, run.out) == (EXIT_ERROR, "")
    assert "fewer than the size 1" in run.err and _history(staged) == before


def test_a_staged_question_equal_to_a_trainset_question_refuses_the_freeze_naming_the_set_only(
    staged: Path, main: Callable[..., Run]
):
    digest = _digest(main)
    _train_on_every_staged_question(staged)
    before = _history(staged)

    run = main(*FREEZE, "--confirm-digest", digest)

    assert (run.status, run.out) == (EXIT_ERROR, "")
    assert "trainset question" in run.err and _history(staged) == before


def _train_on_every_staged_question(vault: Path) -> None:
    staging = read_staging(LocalFSStore(vault), TOPIC)
    assert staging is not None
    lines = [_qa_line(candidate.question) for candidate in staging.candidates]
    path = vault / qa_dataset_path(TOPIC)
    path.write_text("".join(lines), encoding="utf-8")


def _qa_line(question: str) -> str:
    record = QARecord(
        id="qa-invented",
        topic=TOPIC,
        created="2026-01-01T00:00:00+00:00",
        query=question,
        pages_used=(),
        answer="an invented answer",
        citations=(),
        verdict="good",
        corrected_answer=None,
        source="curate_example",
        model="unknown",
    )
    return record.to_json_line() + "\n"


def test_a_staging_file_that_does_not_parse_exits_1_naming_its_line_and_no_text(
    staged: Path, main: Callable[..., Run]
):
    (staged / staging_path(TOPIC)).write_text(f'{{"zz": "{QUESTION}"}}\nnot json {QUESTION}\n')

    run = main(*FREEZE)

    assert (run.status, run.out) == (EXIT_ERROR, "")
    assert "does not parse" in run.err and run.leaks() == []


@pytest.mark.parametrize("confirm", [False, True])
def test_a_checked_out_branch_that_is_not_the_default_exits_1_for_the_preview_and_the_freeze(
    confirm: bool, staged: Path, main: Callable[..., Run]
):
    digest = _digest(main)
    run_git(staged, "checkout", "-q", "-b", "elsewhere")
    before = _history(staged)

    run = main(*FREEZE, *(["--confirm-digest", digest] if confirm else []))

    assert (run.status, run.out) == (EXIT_ERROR, "")
    assert "elsewhere" in run.err and "default branch" in run.err
    assert _history(staged) == before


# --- nothing of a question reaches a terminal -----------------------------------------------------------


def test_neither_stream_holds_anything_of_a_question_an_answer_a_quote_or_a_source(
    vault: Path, model: Scripted, main: Callable[..., Run]
):
    generated = main(*GENERATE, "--size", "1")
    preview = main(*FREEZE)
    json_preview = main(*FREEZE, "--json")
    differs = main(*FREEZE, "--confirm-digest", "0" * 64)
    unknown = main(*FREEZE, "--drop", NO_SUCH_ID)
    kept = (vault / staging_path(TOPIC)).read_bytes()
    done = main(*preview.pasted_command())
    (vault / staging_path(TOPIC)).write_bytes(kept)
    again = main(*preview.pasted_command())
    refused = main(*FREEZE)

    everything = [generated, preview, json_preview, differs, unknown, done, again, refused]
    assert [run.leaks() for run in everything] == [[]] * len(everything)
    assert all(CREDENTIAL not in run.out + run.err for run in everything)


def test_a_replacement_holding_a_question_of_the_canary_in_force_is_refused_naming_the_set_only(
    vault: Path, model: Scripted, main: Callable[..., Run]
):
    assert main(*GENERATE, "--size", "1").status == EXIT_SUCCESS
    assert main(*main(*FREEZE).pasted_command()).status == EXIT_SUCCESS
    in_force = _canary_questions(vault)[0]
    _stage_a_replacement_holding(vault, in_force)
    digest = _digest(main)
    before = _history(vault)

    run = main(*FREEZE, "--confirm-digest", digest)

    assert (run.status, run.out) == (EXIT_ERROR, "")
    assert "canary in force" in run.err and run.leaks() == []
    assert _history(vault) == before


def _canary_questions(vault: Path) -> list[dict[str, str]]:
    text = (vault / canary_set_path(TOPIC)).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def _stage_a_replacement_holding(vault: Path, held: dict[str, str]) -> None:
    """Leave a staging file, as a generation would have, whose one candidate is a question already frozen."""
    candidate = Candidate(
        candidate_id=canary_id(held["question"], held["reference_answer"]),
        question=held["question"],
        reference_answer=held["reference_answer"],
        support=held["support"],
        citation_key=CitationKey("beta-s01-one"),
        verdict=Accepted(),
        flags=frozenset[Flag](),
    )
    staging = StagingFile(
        principal=PrincipalRef(kind="human", id=PrincipalId("owner")),
        corpus_ref=CommitSha(run_git(vault, "rev-parse", "HEAD").strip()),
        seed=Seed(SEED),
        seed_drawn=False,
        size=1,
        models=ModelPair(generator=ModelName("m"), reviewer=ModelName("m")),
        stopped_by=StoppedBy.TARGET,
        spent_usd=0.0,
        excluded_documents=(),
        excluded_in_force=None,
        scrubbed=0,
        candidates=(candidate,),
    )
    write_files(LocalFSStore(vault), TOPIC, render_staging(staging), "a sheet")


# --- the golden freeze and the canary's never meet --------------------------------------------------------


def test_a_golden_freeze_never_reaches_the_canarys(
    vault: Path, monkeypatch: pytest.MonkeyPatch, main: Callable[..., Run]
):
    def _reached(*_a: object, **_k: object) -> NoReturn:
        raise AssertionError("the golden freeze reached the canary's")

    monkeypatch.setattr("knotica.evals.canary.freeze.freeze", _reached)
    monkeypatch.setattr("knotica.evals.canary.freeze.preview", _reached)

    run = main("improve", "freeze", "--topic", TOPIC)

    assert run.status == EXIT_ERROR and "canary" not in run.err


# --- Which vault, and what is not echoed ------------------------------------------------------------


def test_a_freeze_preview_and_its_json_name_the_vault_it_acted_on(
    staged: Path, main: Callable[..., Run]
) -> None:
    table = main(*FREEZE)
    document = main(*FREEZE, "--json").document()

    assert "  vault  " in table.out and str(staged) in table.out
    assert document["vault"]["path"] == str(staged)


def test_a_freeze_refusal_names_the_vault_on_its_last_line(
    vault: Path, main: Callable[..., Run]
) -> None:
    run = main(*FREEZE)

    assert run.status == EXIT_ERROR
    assert run.err.splitlines()[-1].startswith("Vault: ") and str(vault) in run.err


def test_a_drop_that_is_not_an_id_exits_2_before_any_work_and_is_not_echoed(
    staged: Path, main: Callable[..., Run]
) -> None:
    typed = "which-ferry-sails-at-dawn"
    before = (_history(staged), _written(staged))

    run = main(*FREEZE, "--drop", typed)

    assert (run.status, run.out) == (EXIT_MISUSE, "")
    assert typed not in run.err and "not a candidate id" in run.err and "Vault: " in run.err
    assert (_history(staged), _written(staged)) == before


def test_a_drop_with_the_shape_of_an_id_that_names_no_candidate_still_exits_2(
    staged: Path, main: Callable[..., Run]
) -> None:
    run = main(*FREEZE, "--drop", NO_SUCH_ID)

    assert run.status == EXIT_MISUSE and NO_SUCH_ID in run.err


def test_the_preview_after_a_freeze_says_the_canary_is_in_force_and_what_replaces_it(
    staged: Path, main: Callable[..., Run]
) -> None:
    assert main(*main(*FREEZE).pasted_command()).status == EXIT_SUCCESS

    run = main(*FREEZE)

    assert run.status == EXIT_ERROR
    assert "the canary in force is sha256" in run.err
    assert "generate candidates only to replace this canary" in run.err


def test_the_help_of_the_freeze_says_what_the_canary_form_does_and_which_vault_it_acts_on(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        cli_mod.main(["improve", "freeze", "--help"])

    text = " ".join(capsys.readouterr().out.split())
    assert "With --canary it acts on the topic's canary instead" in text
    assert "configuration's default vault: there is no flag to name another" in text
