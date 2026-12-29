"""``knotica improve floors``: the replay and the switch as a person and a program read them.

Every case builds a real repository and runs the command through the command line's entry
function. For the replay, two floors are stood in by ones that read a word of the lines a change adds, so the
text and the document are told apart from what a floor finds.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from knotica.cli import main
from knotica.cli.common import UNCONFIGURED_MESSAGE
from knotica.core.floors import judge as judging
from knotica.core.floors.change import Change, Text
from knotica.core.floors.switch import floors_switch_path
from knotica.core.floors.verdict import RULES_VERSION, Finding, Floor, FloorResult, Outcome
from knotica.core.lock import vault_lock
from knotica.core.operation_classes import (
    TransactionOperation,
    read_trailer_block,
    render_trailer_block,
)
from knotica.core.principal import Principal
from support.vault import git_head_sha, run_git

TOPIC, VAULT = "memory-core", "scratch"
PAGE, LONG, SHORT = f"{TOPIC}/page.md", f"{TOPIC}/long.md", f"{TOPIC}/short.md"
NIGHT_RUN = Principal("agent", "night-run", "mcp")
PROG = "knotica improve floors replay"
SWITCH = "knotica improve floors switch"

PAGE_AT_FIRST = "# Page\n\nA line that stays.\n"
WITH_A_CLAIM = PAGE_AT_FIRST + "BAD nobody measured this\n"
WITH_A_DOUBT = WITH_A_CLAIM + "MAYBE found elsewhere\n"
SOUND = WITH_A_DOUBT + "A sound line.\n"
#: 1,000 and 10,000 bytes, so that a share lost can be read off the bytes left.
LONG_AT_FIRST, SHORT_AT_FIRST = "x" * 999 + "\n", "y" * 9_999 + "\n"


def _added(change: Change, word: str) -> list[tuple[str, str]]:
    """The page and line of each line the change adds that holds ``word``."""
    found = []
    for page in change.after.pages(change.topic):
        before, after = change.base.read(page), change.after.read(page)
        old = before.raw.splitlines() if isinstance(before, Text) else []
        assert isinstance(after, Text)
        found += [(page, ln) for ln in after.raw.splitlines() if word in ln and ln not in old]
    return found


def _floor_that_reads(word: str, outcome: Outcome, reason: str):
    def check(change: Change) -> FloorResult:
        findings = tuple(
            Finding(outcome, page, line, reason) for page, line in _added(change, word)
        )
        touched = len(set(change.touched_paths) & set(change.after.pages(change.topic)))
        return FloorResult(examined=touched, findings=findings)

    return check


@pytest.fixture(autouse=True)
def _floors(monkeypatch: pytest.MonkeyPatch) -> None:
    stood = {
        Floor.TRACEABILITY: _floor_that_reads("BAD", Outcome.FAILED, "It cites no source."),
        Floor.QUOTATIONS: _floor_that_reads("MAYBE", Outcome.DOUBTFUL, "Found elsewhere."),
        Floor.STRUCTURE: lambda _change: FloorResult(examined=0),
        Floor.SOURCE_PRESERVATION: lambda _change: FloorResult(examined=0),
    }
    for floor, check in stood.items():
        monkeypatch.setitem(judging.FLOOR_CHECKS, floor, check)


@pytest.fixture
def vault(isolated_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A scratch vault of one commit, configured as the default."""
    root = tmp_path / "vault"
    root.mkdir()
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "config", "user.name", "Tester")
    run_git(root, "config", "user.email", "tester@example.invalid")
    config = tmp_path / "config.toml"
    config.write_text(
        f'schema_version = 1\ndefault_vault = "{VAULT}"\n\n[vaults.{VAULT}]\npath = "{root}"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("KNOTICA_CONFIG", str(config))
    files = {"SCHEMA.md": "# Schema\n", PAGE: PAGE_AT_FIRST}
    commit(root, {**files, LONG: LONG_AT_FIRST, SHORT: SHORT_AT_FIRST}, "The first", day=1)
    return root


def commit(
    vault: Path,
    files: dict[str, str],
    subject: str = "a change",
    principal: Principal | None = None,
    *,
    day: int = 2,
) -> str:
    """One commit dated the ``day`` of one month that writes ``files``; its id."""
    for name, content in files.items():
        path = vault / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    run_git(vault, "add", "-A")
    body = []
    if principal is not None:
        body = ["-m", render_trailer_block(principal, TransactionOperation.WRITE_PAGE)]
    with pytest.MonkeyPatch.context() as dated:
        for variable in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
            dated.setenv(variable, f"2026-03-{day:02d}T09:12:44+00:00")
        run_git(vault, "commit", "-q", "--allow-empty", "-m", subject, *body)
    return git_head_sha(vault)


def replay_cli(*argv: str) -> int:
    return main(["improve", "floors", "replay", *argv])


def printed(capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    assert replay_cli(*argv) == 0
    return capsys.readouterr().out


def answered(capsys: pytest.CaptureFixture[str], *argv: str) -> dict:
    return json.loads(printed(capsys, "--json", *argv))


# --- the text -----------------------------------------------------------------------------------


@pytest.fixture
def history(vault: Path) -> dict[str, str]:
    """One change of each sort, by name: its commit id."""
    return {
        "first": git_head_sha(vault),
        "fails": commit(vault, {PAGE: WITH_A_CLAIM}, "Add a claim", NIGHT_RUN, day=2),
        "doubts": commit(vault, {PAGE: WITH_A_DOUBT}, "Add a remark", day=3),
        "shrinks": commit(vault, {LONG: "x" * 129 + "\n"}, "Cut the long page", day=4),
        "trims": commit(vault, {SHORT: "y" * 8_000 + "\n"}, "Trim the short page", day=5),
    }


def test_the_text_names_each_verdict_to_read_and_each_page_that_lost_text(
    history: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    ids = {name: f"{TOPIC}.{sha[:12]}" for name, sha in history.items()}

    text = printed(capsys, "--seed", "7")

    assert text == "\n".join(
        [
            f"Replay of the floors over {VAULT}",
            f"tip {history['trims'][:12]}, rules 3, "
            "a page is marked when it loses 20% of its text or more",
            "",
            TOPIC,
            "  commits   5 on the line, 4 judged, 1 not judged",
            "  verdicts  1 failed, 2 doubtful, 1 passed, 0 not applicable",
            "",
            "  floor                failed  doubtful  passed  not applicable",
            "  traceability              1         0       3               0",
            "  quotations                0         1       3               0",
            "  structure                 0         0       0               4",
            "  source preservation       0         0       0               4",
            "",
            "  FAILED",
            f"  {ids['fails']}",
            "    2026-03-02T09:12:44Z  agent night-run  Add a claim",
            f"    git diff {history['first'][:12]} {history['fails'][:12]}",
            "    traceability failed, 1 examined",
            f"      {PAGE}",
            "        BAD nobody measured this",
            "        It cites no source.",
            "",
            "  DOUBTFUL",
            f"  {ids['doubts']}  quotations doubtful: Found elsewhere",
            f"  {ids['shrinks']}  1 page marked for size",
            "",
            "  PAGES THAT SHRANK",
            f"  {ids['shrinks']}  87.0%  marked  {LONG}",
            f"  {ids['trims']}  19.9%  {SHORT}",
            "",
            "  AUDIT LIST, seed 7",
            "  failed, 1 of 1",
            f"    {ids['fails']}  traceability",
            "  passed, 1 of 1",
            f"    {ids['trims']}",
            "",
        ]
    )


def test_an_empty_section_is_left_out_and_with_no_seed_no_list_is_given(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    commit(vault, {PAGE: PAGE_AT_FIRST + "A sound line.\n"})

    text = printed(capsys)

    assert "1 passed" in text
    for heading in ("FAILED", "DOUBTFUL", "PAGES THAT SHRANK", "AUDIT LIST"):
        assert heading not in text


def test_a_failed_floor_is_shown_with_every_finding_and_what_did_not_fail_says_so(
    vault: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    findings = (
        Finding(Outcome.DOUBTFUL, PAGE, "a quotation", "Found elsewhere."),
        Finding(Outcome.FAILED, None, "rivera2021tides", "No page cites it."),
    )
    monkeypatch.setitem(
        judging.FLOOR_CHECKS,
        Floor.SOURCE_PRESERVATION,
        lambda _change: FloorResult(examined=3, findings=findings),
    )
    commit(vault, {PAGE: PAGE_AT_FIRST + "A sound line.\n"})

    text = printed(capsys)

    assert (
        "    source preservation failed, 3 examined\n"
        "      (no single page)\n"
        "        rivera2021tides\n"
        "        No page cites it.\n"
        f"      {PAGE}\n"
        "        a quotation\n"
        "        doubtful: Found elsewhere.\n"
    ) in text


def test_a_control_character_is_printed_as_its_escape(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    commit(vault, {PAGE: "BAD red\x1b[31m and \x07 rung\n"}, "a \x1b[2J subject")

    text = printed(capsys)

    assert "\x1b" not in text and "\x07" not in text
    assert r"a \x1b[2J subject" in text and r"BAD red\x1b[31m and \x07 rung" in text


def test_two_seeds_never_print_the_same_heading(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    commit(vault, {PAGE: PAGE_AT_FIRST + "A sound line.\n"})
    line_feed, backslash_n = "a\nb", r"a\nb"

    shown = [
        [line for line in printed(capsys, "--seed", seed).splitlines() if "AUDIT LIST" in line]
        for seed in (line_feed, backslash_n)
    ]

    assert shown == [[r"  AUDIT LIST, seed a\nb"], [r"  AUDIT LIST, seed a\\nb"]]


def test_every_topic_is_shown_when_none_is_named_and_one_when_it_is(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    commit(vault, {"tides/tide.md": "a tide\n"})

    every = [topic["topic"] for topic in answered(capsys)["topics"]]
    one = [topic["topic"] for topic in answered(capsys, "--topic", "tides")["topics"]]

    assert (every, one) == ([TOPIC, "tides"], ["tides"])
    assert "\n\ntides\n  commits   2 on the line, 1 judged" in printed(capsys)


# --- the document ---------------------------------------------------------------------------------


def test_the_document_lists_the_verdicts_oldest_first_with_what_each_commit_says(
    history: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    document = answered(capsys)

    assert list(document) == [
        "schema_version",
        "vault",
        "tip",
        "rules_version",
        "shrink_threshold",
        "within_minutes",
        "topics",
    ]
    assert document["within_minutes"] == 0
    assert (document["vault"], document["tip"]) == (VAULT, history["trims"])
    (topic,) = document["topics"]
    assert list(topic) == [
        "topic",
        "commits",
        "verdicts_by_outcome",
        "floors_by_outcome",
        "verdicts",
        "audit",
    ]
    assert topic["commits"] == {"on_line": 5, "judged": 4, "not_judged": 1}
    assert topic["verdicts_by_outcome"] == {
        "failed": 1,
        "doubtful": 2,
        "passed": 1,
        "not_applicable": 0,
    }
    assert topic["audit"] is None
    first, second, *_ = topic["verdicts"]
    assert [v["commit"] for v in topic["verdicts"]] == list(history.values())[1:]
    assert (first["committed_at"], first["subject"], first["principal"]) == (
        "2026-03-02T09:12:44Z",
        "Add a claim",
        {"kind": "agent", "id": "night-run"},
    )
    assert second["principal"] is None
    assert "commits" not in first
    assert topic["verdicts"][3]["page_sizes"][0]["lost_share"] == pytest.approx(0.1999)


def test_the_document_draws_the_list_the_text_ends_with(
    history: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    (topic,) = answered(capsys, "--seed", "07")["topics"]

    assert topic["audit"] == {
        "seed": "07",
        "failed": [f"{TOPIC}.{history['fails'][:12]}"],
        "passed": [f"{TOPIC}.{history['trims'][:12]}"],
    }


# --- commits joined -------------------------------------------------------------------------------

#: The commits of ``history`` stand a day apart.
A_DAY = str(24 * 60)


def test_the_text_says_of_each_verdict_shown_how_many_commits_it_covers(
    vault: Path, history: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    passes = commit(vault, {PAGE: SOUND}, "Add a sound line", day=10)
    shrinks = commit(vault, {LONG: "x" * 100 + "\n"}, "Cut it again", day=20)
    run = f"{TOPIC}.{history['trims'][:12]} (4 commits)"

    text = printed(capsys, "--within", A_DAY, "--seed", "7")

    head, _, rest = text.partition("  FAILED\n")
    assert head.splitlines()[2:7] == [
        "commits of a topic at most 1440 min apart are judged as one change",
        "",
        TOPIC,
        "  commits   7 on the line, 6 judged, 1 not judged",
        "  verdicts  1 failed, 1 doubtful, 1 passed, 0 not applicable",
    ]
    assert rest == "\n".join(
        [
            f"  {run}",
            "    2026-03-05T09:12:44Z  Trim the short page",
            f"    git diff {history['first'][:12]} {history['trims'][:12]}",
            "    traceability failed, 3 examined",
            f"      {PAGE}",
            "        BAD nobody measured this",
            "        It cites no source.",
            "",
            "  DOUBTFUL",
            f"  {TOPIC}.{shrinks[:12]} (1 commit)  1 page marked for size",
            "",
            "  PAGES THAT SHRANK",
            f"  {run}  87.0%  marked  {LONG}",
            f"  {TOPIC}.{shrinks[:12]} (1 commit)  22.3%  marked  {LONG}",
            f"  {run}  19.9%  {SHORT}",
            "",
            "  AUDIT LIST, seed 7",
            "  failed, 1 of 1",
            f"    {run}  traceability",
            "  passed, 1 of 1",
            f"    {TOPIC}.{passes[:12]} (1 commit)",
            "",
        ]
    )


def test_the_document_counts_the_commits_of_each_verdict_and_states_the_minutes(
    vault: Path, history: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    passes = commit(vault, {PAGE: SOUND}, "Add a sound line", day=10)

    document = answered(capsys, "--within", A_DAY)

    (topic,) = document["topics"]
    assert document["within_minutes"] == 1440
    assert topic["commits"] == {"on_line": 6, "judged": 5, "not_judged": 1}
    assert [(v["commit"], v["commits"]) for v in topic["verdicts"]] == [
        (history["trims"], 4),
        (passes, 1),
    ]
    assert sum(topic["verdicts_by_outcome"].values()) == len(topic["verdicts"])
    run = topic["verdicts"][0]
    assert (run["base"], run["committed_at"], run["subject"], run["principal"]) == (
        history["first"],
        "2026-03-05T09:12:44Z",
        "Trim the short page",
        None,
    )


@pytest.mark.parametrize("value", ["-1", "ten", "1.5", "", "+5", " 5", "1_0", "٣"])
def test_minutes_that_are_no_whole_number_of_zero_or_more_are_a_misuse(
    vault: Path, capsys: pytest.CaptureFixture[str], value: str
) -> None:
    with pytest.raises(SystemExit) as refused:
        replay_cli("--within", value)

    said = capsys.readouterr()
    assert refused.value.code == 2
    assert said.out == ""
    assert "argument --within: must be a whole number of minutes, 0 or more" in said.err


# --- progress -------------------------------------------------------------------------------------


def test_progress_goes_to_standard_error_and_quiet_silences_it(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for _ in range(100):
        run_git(vault, "commit", "-q", "--allow-empty", "-m", "bookkeeping")

    assert replay_cli() == 0
    told = capsys.readouterr().err
    assert replay_cli("--quiet") == 0
    quiet = capsys.readouterr().err

    assert told == f"replaying {TOPIC}\n{TOPIC}: 100 of 101 commits done\n"
    assert quiet == ""


def test_with_standard_error_closed_the_document_stands_alone_on_standard_output(
    vault: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = ("--json", "--seed", "7")
    document = printed(capsys, *asked)
    # What Python makes of a standard error the shell closed: ``print`` then takes the other.
    monkeypatch.setattr(sys, "stderr", None)

    assert printed(capsys, *asked) == document


def test_with_standard_error_closed_a_refusal_prints_nothing_on_standard_output(
    vault: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "stderr", None)

    assert replay_cli("--topic", "x", "--json") == 1
    assert capsys.readouterr().out == ""


# --- refusals -------------------------------------------------------------------------------------


def test_the_bare_group_with_no_topic_says_how_it_is_used(
    unconfigured_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["improve", "floors"]) == 2

    said = capsys.readouterr()
    assert said.out == "" and "usage: knotica improve floors" in said.err
    assert "replay" in said.err and "switch" in said.err


@pytest.mark.parametrize("argv", [(), ("--json",)], ids=["text", "json"])
def test_with_nothing_configured_the_shared_message_stands_alone_on_its_line(
    unconfigured_env: Path, capsys: pytest.CaptureFixture[str], argv: tuple[str, ...]
) -> None:
    assert replay_cli(*argv) == 3

    said = capsys.readouterr()
    assert said.out == ""
    assert said.err == f"{UNCONFIGURED_MESSAGE}\n{PROG}: NOT_CONFIGURED\n"


def test_a_vault_name_that_names_none_is_said_with_its_fix(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert replay_cli("--vault", "nope") == 3

    said = capsys.readouterr()
    refusal, fix = said.err.splitlines()
    assert said.out == ""
    assert refusal.startswith(f"{PROG}: NOT_CONFIGURED: ") and "nope" in refusal
    assert fix.startswith("To fix: ")


def test_an_unknown_topic_is_refused_with_the_vaults_name(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert replay_cli("--topic", "x", "--json") == 1

    said = capsys.readouterr()
    assert said.out == ""
    assert said.err == (
        f"{PROG}: TOPIC_NOT_FOUND: vault '{VAULT}' holds no topic 'x'.\n"
        "To fix: pass a topic the vault holds; knotica status lists them.\n"
    )


def test_a_history_that_cannot_be_read_is_said_without_the_vaults_place(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_git(vault, "checkout", "-q", "--orphan", "empty")
    run_git(vault, "branch", "-q", "-D", "main")

    assert replay_cli() == 1

    said = capsys.readouterr()
    assert said.out == ""
    assert said.err.startswith(f"{PROG}: ") and str(vault) not in said.err


def test_an_empty_seed_is_a_misuse(vault: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as refused:
        replay_cli("--seed", "")

    said = capsys.readouterr()
    assert refused.value.code == 2
    assert said.out == "" and "--seed" in said.err


# --- the switch -----------------------------------------------------------------------------------


def switch_cli(*argv: str, topic: str = TOPIC, state: str = "on") -> int:
    return main(["improve", "floors", "switch", "--topic", topic, "--state", state, *argv])


def test_a_switch_is_a_preview_that_says_what_it_would_do_and_what_is_not_checked(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = git_head_sha(vault)

    assert switch_cli() == 0

    said = capsys.readouterr()
    assert git_head_sha(vault) == before and not (vault / floors_switch_path(TOPIC)).exists()
    assert said.err == ""
    first, *rest = said.out.splitlines()
    assert first == (
        f"The floors' switch of {TOPIC} reads off. Turned on, a candidate that fails a floor"
        " is refused."
    )
    assert "  not checked  planted faults" in rest
    assert "  not stated  audits" in rest
    assert "  not checked  installs" in rest
    assert any("0 failed" in line for line in rest)
    assert rest[-1] == "Nothing was written. Pass --apply to make this change."


def test_the_document_is_the_tools_answer(vault: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert switch_cli("--json", "--audited", "2", "--wrong", "0") == 0

    said = capsys.readouterr()
    answer = json.loads(said.out)
    assert said.err == ""
    assert (answer["topic"], answer["mode"], answer["asked"]) == (TOPIC, "dry-run", "on")
    audits = next(one for one in answer["conditions"] if one["name"] == "audits")
    assert (audits["state"], audits["audited"], audits["wrong"]) == ("met", 2, 0)


def test_an_apply_makes_one_commit_with_the_numbers_stated_and_says_so(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = git_head_sha(vault)

    assert switch_cli("--apply", "--audited", "2", "--wrong", "0") == 0

    said = capsys.readouterr()
    assert said.out.splitlines()[-1] == f"Committed {git_head_sha(vault)}."
    assert run_git(vault, "rev-parse", "HEAD~1").strip() == before
    message = run_git(vault, "log", "-1", "--format=%B")
    commit = read_trailer_block(message)
    assert f"floors switched on: 2 audited, 0 wrong, rules {RULES_VERSION}" in message
    assert commit is not None and commit.principal.surface == "cli"

    assert switch_cli("--apply") == 0
    assert "Nothing to commit." in capsys.readouterr().out


def test_the_topic_may_stand_before_the_group_as_the_lane_takes_it(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["improve", "--topic", TOPIC, "floors", "switch", "--state", "off", "--json"]

    assert main(argv) == 0
    assert json.loads(capsys.readouterr().out)["topic"] == TOPIC


@pytest.mark.parametrize(
    "argv",
    [
        ("--topic", TOPIC),
        ("--state", "on"),
        ("--topic", TOPIC, "--state", "maybe"),
        ("--topic", TOPIC, "--state", "on", "--audited", "two", "--wrong", "0"),
    ],
    ids=["no state", "no topic", "another state", "no number"],
)
def test_a_switch_the_parser_cannot_read_is_a_misuse(
    vault: Path, capsys: pytest.CaptureFixture[str], argv: tuple[str, ...]
) -> None:
    with pytest.raises(SystemExit) as refused:
        main(["improve", "floors", "switch", *argv])

    said = capsys.readouterr()
    assert refused.value.code == 2 and said.out == ""
    assert f"usage: {SWITCH}" in said.err


@pytest.mark.parametrize(
    "stated",
    [("--audited", "2"), ("--wrong", "0"), ("--audited", "1", "--wrong", "2")],
    ids=" ".join,
)
def test_numbers_that_do_not_fit_are_a_misuse_even_with_nothing_configured(
    unconfigured_env: Path, capsys: pytest.CaptureFixture[str], stated: tuple[str, ...]
) -> None:
    assert switch_cli(*stated) == 2

    said = capsys.readouterr()
    refusal, fix = said.err.splitlines()
    assert said.out == ""
    assert refusal.startswith(f"{SWITCH}: INVALID_ARGUMENT: ") and fix.startswith("To fix: ")


def test_a_switch_with_nothing_configured_names_its_own_command(
    unconfigured_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert switch_cli() == 3
    assert capsys.readouterr().err == f"{UNCONFIGURED_MESSAGE}\n{SWITCH}: NOT_CONFIGURED\n"


def test_a_switch_of_an_unknown_topic_is_refused_as_the_replay_refuses_one(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert switch_cli(topic="x") == 1
    assert capsys.readouterr().err == (
        f"{SWITCH}: TOPIC_NOT_FOUND: vault '{VAULT}' holds no topic 'x'.\n"
        "To fix: pass a topic the vault holds; knotica status lists them.\n"
    )


def test_a_switch_refused_by_the_vault_prints_its_code_and_what_to_do(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with vault_lock(vault):
        assert switch_cli("--apply", "--json") == 1

    said = capsys.readouterr()
    refusal, fix = said.err.splitlines()
    assert said.out == ""
    assert refusal.startswith(f"{SWITCH}: LOCK_BUSY: ") and fix.startswith("To fix: ")


def test_a_switch_on_a_history_git_cannot_read_is_refused_by_a_code(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_git(vault, "update-ref", "-d", "HEAD")

    assert switch_cli() == 1

    said = capsys.readouterr()
    assert said.err.startswith(f"{SWITCH}: GIT_ERROR: ") and str(vault) not in said.err


def test_a_switch_is_a_persons_on_the_command_line_too(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert switch_cli("--principal-kind", "agent", "--principal-id", "night-run") == 6

    said = capsys.readouterr()
    assert said.out == "" and "ask the person to make this call" in said.err
