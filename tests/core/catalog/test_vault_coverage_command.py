"""``knotica vault coverage`` and the bare ``knotica vault``: the check's answer, read by a person.

Each end-to-end test builds a machine of its own: knowledge vaults alpha and beta and a catalog
whose newest commit is a build listing them, then asks the real check, never a model. The
configuration is a scratch file named by ``KNOTICA_CONFIG``. The command is run as ``knotica vault``
would run it, through a private parser. The text's layout is also pinned on answers built by hand,
so a layout is tested without a machine behind it.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git

from knotica.cli import vault as vault_cli
from knotica.core.catalog.listing import (
    Chartered,
    CharterCoverage,
    ListedTopic,
    Listing,
    ReadVault,
    folder_of,
)
from knotica.core.catalog.render import render
from knotica.core.errors import transport_safe
from knotica.mcp_server.tools_dispatch_vault_catalog import coverage_payload

from .worlds import (
    World,
    build_commit,
    catalogued_machine,
    commit_all,
    configure,
    hand_commit,
    knowledge_vault,
    tip_of,
)

CATALOG = "knotica-catalog"
REBUILT_AT = "2026-12-03T10:00:00Z"
T1_QUESTION = " ".join(f"floorword{n}" for n in range(10))
ALPHA_QUESTION = " ".join(f"alphaword{n}" for n in range(10))
NOWHERE_QUESTION = " ".join(f"nowhereword{n}" for n in range(10))
# One word t2 holds beside two no page holds: close by its score, never covering by share.
T2_CLOSE_QUESTION = "cacti nowhereword0 nowhereword1"
BUILD_COMMAND = "knotica vault catalog --apply"
GROUP_COMMANDS = [
    "charter --vault NAME",
    "charter approve --vault NAME",
    "catalog",
    "catalog create --name NAME --path PATH",
    "coverage QUESTION",
]


# --- the world ----------------------------------------------------------------------------------


def a_vault(name: str, commit: str, covers: str, *topics: tuple[str, str]) -> ReadVault:
    listed = tuple(
        ListedTopic(
            topic, folder_of(topic), CharterCoverage(f"About {topic}", (words,)), None, (), ()
        )
        for topic, words in sorted(topics)
    )
    charter = Chartered("subject", f"What {name} holds", (covers,), ())
    return ReadVault(name, folder_of(name), charter, None, commit, listed)


def listed(world: World) -> Listing:
    """``alpha`` and ``beta`` at their tips."""
    alpha = a_vault(
        "alpha",
        tip_of(world.vaults["alpha"]),
        ALPHA_QUESTION,
        ("t1", T1_QUESTION),
        ("t2", "cacti and succulents"),
    )
    beta = a_vault(
        "beta", tip_of(world.vaults["beta"]), "ships at sea", ("b1", "rigging and sails")
    )
    listing = Listing.of((alpha, beta))
    assert isinstance(listing, Listing), listing
    return listing


@pytest.fixture
def world(vault_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    """A machine whose catalog's newest commit is a build listing alpha and beta at their tips."""
    made = catalogued_machine(vault_seed, tmp_path / "machine", {"alpha": {}, "beta": {}}, CATALOG)
    for path, text in render(listed(made)).items():
        (made.catalog / path).parent.mkdir(parents=True, exist_ok=True)
        (made.catalog / path).write_text(text, encoding="utf-8")
    build_commit(made.catalog, made.stamp, REBUILT_AT)
    monkeypatch.setenv("KNOTICA_CONFIG", str(made.config))
    return made


def written(world: World) -> dict[str, bytes]:
    """Every file's bytes under the machine's folder, git's own included."""
    root = world.catalog.parent
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def parse(*argv: str) -> argparse.Namespace:
    """The arguments as a private parser holding only the coverage command reads them."""
    parser = argparse.ArgumentParser(prog="knotica vault")
    vault_cli.add_coverage_command(parser.add_subparsers(dest="command"))
    return parser.parse_args(["coverage", *argv])


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = vault_cli.run_coverage(parse(*argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def run_group(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    """``knotica vault`` with ``argv``, parsed as the registered group parses it."""
    parser = argparse.ArgumentParser(prog="knotica")
    vault_cli.configure(parser.add_subparsers(dest="command"))
    code = vault_cli.run(parser.parse_args(["vault", *argv]))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def answer_of(question: str) -> dict[str, Any]:
    return transport_safe(coverage_payload(question))


def wide(text: str) -> bool:
    return all(len(line) <= 80 for line in text.splitlines())


def a_hand_made_answer(**changes: Any) -> dict[str, Any]:
    """An answered ``uncovered`` check with one entry, to be changed field by field."""
    answer: dict[str, Any] = {
        "state": "answered",
        "verdict": "uncovered",
        "message": "Nothing covers this question. The nearest vault is alpha.",
        "covered_by": None,
        "home": None,
        "nearest": "alpha",
        "entries": [
            {
                "vault": "alpha",
                "topic": "t2",
                "level": "close",
                "score": 1.0412,
                "share": 0.2181,
                "configured": True,
                "unread_reason": None,
            }
        ],
        "further_entries": 0,
        "thresholds": {"cover_share": 0.6, "close": 0.95},
        "catalog": {
            "name": CATALOG,
            "state": "current",
            "built_at": "2026-12-19T10:00:00Z",
            "commit": "a1b2c3d4e5f6",
            "changed_by_hand": False,
            "listed_older": [],
            "not_listed": [],
            "no_longer_configured": [],
            "message": None,
        },
        "gap_report": {
            "vault": "alpha",
            "topic": "t2",
            "question": "how does the gate judge published work",
            "reason": "vault coverage: nothing covers it; the nearest vault is alpha.",
        },
        "wanted": "none",
        "next": {"act": "search_first", "message": "Search alpha first."},
    }
    return {**answer, **changes}


def an_unconfigured_entry(vault: str, topic: str) -> dict[str, Any]:
    return {
        "vault": vault,
        "topic": topic,
        "level": "close",
        "score": 1.0,
        "share": 0.5,
        "configured": False,
        "unread_reason": None,
    }


def an_unread_entry(vault: str, reason: str) -> dict[str, Any]:
    """The vault's own entry when the build could not read the vault, for ``reason``."""
    return {
        "vault": vault,
        "topic": None,
        "level": "close",
        "score": 1.0,
        "share": 0.5,
        "configured": True,
        "unread_reason": reason,
    }


# --- each verdict's text ------------------------------------------------------------------------


def test_a_covered_question_prints_its_verdict_the_entry_the_thresholds_the_catalog_and_where_to_open(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    answer = answer_of(T1_QUESTION)
    (entry,) = answer["entries"]

    code, out, err = run(capsys, T1_QUESTION)

    assert (code, err) == (0, "")
    assert out.splitlines() == [
        "covered: t1 of alpha covers this question.",
        f"  covers {entry['score']:7.4f}  share {entry['share']:.4f}  alpha / t1",
        f"thresholds: covers from a share of {answer['thresholds']['cover_share']:.4f},"
        f" close from a score of {answer['thresholds']['close']:.4f}",
        f"catalog {CATALOG}: current, built 2026-12-03 {tip_of(world.catalog)[:8]}",
        "next: open alpha: vault=alpha topic=t1",
    ]


def test_a_covered_question_prints_no_gap_report(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    _, out, _ = run(capsys, T1_QUESTION)

    assert "gap report" not in out


def test_a_vault_that_covers_with_no_topic_prints_its_home_and_the_ready_report(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(capsys, ALPHA_QUESTION)

    lines = out.splitlines()
    assert code == 0
    assert lines[0].startswith("no topic: alpha is this question's home, and none of its topics")
    at = lines.index("ready gap report (filed only on a person's go-ahead, with gap_report):")
    assert lines[at - 1] == "next: search first: vault=alpha"
    assert lines[at + 1 : at + 3] == ["  vault     alpha", "  topic     (none)"]
    assert (
        lines[-1] == "  reason    vault coverage: alpha is its home and no topic of it covers it."
    )
    assert "  question  alphaword0" in lines[at + 3]


def test_an_uncovered_question_prints_the_nearest_vault_and_a_report_naming_a_topic(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(capsys, T2_CLOSE_QUESTION)

    assert code == 0
    assert out.startswith("uncovered: nothing covers this question. The nearest vault is alpha.")
    assert "next: search first: vault=alpha" in out.splitlines()
    assert out.splitlines()[-4:] == [
        "  vault     alpha",
        "  topic     t2",
        f"  question  {T2_CLOSE_QUESTION}",
        "  reason    vault coverage: nothing covers it; the nearest vault is alpha.",
    ]


def test_a_question_nothing_is_close_to_lists_no_entry_and_names_no_vault_in_its_report(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(capsys, NOWHERE_QUESTION)

    lines = out.splitlines()
    assert code == 0
    assert lines[0].startswith("uncovered: nothing covers this question, and no vault is close.")
    assert not [line for line in lines if line.startswith(("  covers", "  close"))]
    assert "  vault     (none)" in lines
    assert "  topic     (none)" in lines
    assert lines[-1] == "  reason    vault coverage: nothing covers it, and no vault is close."
    assert not [line for line in lines if line.startswith("next:")]


def test_a_verdict_with_no_vault_near_says_it_is_not_answered_here_within_eighty_columns(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    _, out, _ = run(capsys, NOWHERE_QUESTION)

    assert "It is not answered here: do not answer it from a vault as if it were covered." in (
        " ".join(line.strip() for line in out.splitlines())
    )
    assert wide(out)


# --- the entries, the thresholds and the catalog's lines ----------------------------------------


def test_an_entry_line_is_the_level_the_score_the_share_and_the_vault_with_its_topic() -> None:
    answer = a_hand_made_answer(
        entries=[
            {
                "vault": "alpha",
                "topic": None,
                "level": "covers",
                "score": 2.5,
                "share": 1.0,
                "configured": True,
                "unread_reason": None,
            },
            {
                "vault": "beta",
                "topic": "gates",
                "level": "close",
                "score": 0.96,
                "share": 0.25,
                "configured": True,
                "unread_reason": None,
            },
        ]
    )

    lines = vault_cli.coverage_lines(answer)

    assert lines[1:3] == [
        "  covers  2.5000  share 1.0000  alpha",
        "  close   0.9600  share 0.2500  beta / gates",
    ]


def test_an_entry_of_a_vault_no_longer_configured_says_so() -> None:
    answer = a_hand_made_answer(entries=[an_unconfigured_entry("beta", "b1")])

    assert vault_cli.coverage_lines(answer)[1] == (
        "  close   1.0000  share 0.5000  beta / b1 (not configured)"
    )


def test_an_entry_of_a_vault_the_build_could_not_read_says_why() -> None:
    answer = a_hand_made_answer(entries=[an_unread_entry("gamma", "missing")])

    assert vault_cli.coverage_lines(answer)[1] == (
        "  close   1.0000  share 0.5000  gamma (not read: missing)"
    )


def test_an_entry_neither_configured_nor_read_says_both_and_keeps_its_columns() -> None:
    long_name = "a-vault-with-a-name-far-longer-than-the-line-can-hold-beside-its-two-marks"
    entry = {**an_unread_entry(long_name, "unreadable"), "configured": False}

    line = vault_cli.coverage_lines(a_hand_made_answer(entries=[entry]))[1]

    assert len(line) <= 80
    assert line.endswith("(not configured) (not read: unreadable)")


def test_a_name_too_long_for_the_line_is_cut_and_the_line_keeps_its_columns() -> None:
    long_name = "v" * 120
    answer = a_hand_made_answer(entries=[an_unconfigured_entry(long_name, "t")])

    line = vault_cli.coverage_lines(answer)[1]

    assert len(line) == 80
    assert line.startswith("  close   1.0000  share 0.5000  vvvv")
    assert "…" in line
    assert line.endswith("(not configured)")


def test_entries_past_the_twenty_listed_are_counted() -> None:
    lines = vault_cli.coverage_lines(a_hand_made_answer(further_entries=3))

    assert lines[2] == "  and 3 more, covering or close"


def test_the_thresholds_are_stated_as_a_share_and_a_score_with_four_decimals() -> None:
    lines = vault_cli.coverage_lines(a_hand_made_answer())

    assert "thresholds: covers from a share of 0.6000, close from a score of 0.9500" in lines


@pytest.mark.parametrize(
    "named",
    [
        {"verdict": "no_topic", "home": "gamma", "nearest": None},
        {"verdict": "uncovered", "home": None, "nearest": "gamma"},
    ],
    ids=["home", "nearest"],
)
def test_the_vault_to_search_first_is_named_on_one_line_before_the_report(
    named: dict[str, Any],
) -> None:
    lines = vault_cli.coverage_lines(a_hand_made_answer(**named))

    at = lines.index("next: search first: vault=gamma")
    assert lines[at + 1].startswith("ready gap report")


def test_an_act_other_than_searching_first_names_no_vault_to_search() -> None:
    answer = a_hand_made_answer(
        nearest=None, next={"act": "offer_new_vault", "message": "Offer it."}
    )

    assert not [line for line in vault_cli.coverage_lines(answer) if line.startswith("next:")]


def test_a_long_name_of_the_vault_to_search_stays_inside_eighty_columns() -> None:
    lines = vault_cli.coverage_lines(a_hand_made_answer(nearest="v" * 120))

    assert wide("\n".join(lines))


def test_long_names_of_the_vault_and_topic_to_open_stay_inside_eighty_columns() -> None:
    found = {"vault": "personal-knowledge", "topic": "reinforcement-learning"}
    answer = a_hand_made_answer(verdict="covered", covered_by=found, nearest=None)

    lines = vault_cli.coverage_lines(answer)

    at = lines.index("next: open personal-knowledge: vault=personal-knowledge")
    assert lines[at + 1 :] == ["  topic=reinforcement-learning"]
    assert wide("\n".join(lines))


def test_a_long_name_of_the_catalog_wraps_its_line_inside_eighty_columns() -> None:
    answer = a_hand_made_answer()
    answer["catalog"] = {**answer["catalog"], "name": "a-catalog-with-a-very-long-name-of-its-own"}

    lines = vault_cli.coverage_lines(answer)

    at = lines.index(
        "catalog a-catalog-with-a-very-long-name-of-its-own: current, built 2026-12-19"
    )
    assert lines[at + 1] == "  a1b2c3d4"
    assert wide("\n".join(lines))


def test_a_stale_catalog_names_what_a_build_refreshes_and_the_command(
    world: World, vault_seed: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    commit_all(world.vaults["alpha"], "a later commit")
    delta = knowledge_vault(vault_seed, world.catalog.parent, "delta")
    configure(
        world.config,
        {"alpha": world.vaults["alpha"], "delta": delta, CATALOG: world.catalog},
        "alpha",
        CATALOG,
    )

    _, out, _ = run(capsys, T1_QUESTION)

    lines = out.splitlines()
    at = lines.index(f"catalog {CATALOG}: stale, built 2026-12-03 {tip_of(world.catalog)[:8]}")
    said = " ".join(line.strip() for line in lines[at + 1 : -1])
    assert said == (
        "listed at an older commit: alpha; not listed: delta; no longer configured: beta."
        f" A build refreshes them: {BUILD_COMMAND}"
    )
    assert all(line.startswith("  ") for line in lines[at + 1 : -1])
    assert wide(out)


def test_a_catalog_changed_by_hand_says_so_and_that_a_build_restores_it(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    hand_commit(world.catalog, "2026-12-04T10:00:00Z")

    _, out, _ = run(capsys, T1_QUESTION)

    lines = out.splitlines()
    built = run_git(world.catalog, "rev-parse", "HEAD~1").strip()
    at = lines.index(f"catalog {CATALOG}: changed by hand, built 2026-12-03 {built[:8]}")
    assert " ".join(line.strip() for line in lines[at + 1 : -1]) == (
        f"Changed by hand since its newest build. A build restores it: {BUILD_COMMAND}"
    )


def test_a_long_list_of_vaults_wraps_inside_eighty_columns() -> None:
    names = [f"a-vault-with-a-long-name-{n:02d}" for n in range(20)]
    answer = a_hand_made_answer()
    answer["catalog"] = {**answer["catalog"], "state": "stale", "not_listed": names}

    lines = vault_cli.coverage_lines(answer)

    assert wide("\n".join(lines))
    assert names[-1] in " ".join(lines)


def test_a_long_question_wraps_in_the_report_inside_eighty_columns() -> None:
    question = " ".join(f"word{n}" for n in range(200))
    answer = a_hand_made_answer()
    answer["gap_report"] = {**answer["gap_report"], "question": question}

    text = "\n".join(vault_cli.coverage_lines(answer))

    assert wide(text)
    assert "word199" in text


# --- with no catalog ----------------------------------------------------------------------------


def test_with_no_catalog_it_says_none_is_built_prints_the_offer_and_where_to_look_and_exits_0(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    configure(world.config, world.vaults, default="alpha")
    answer = answer_of(T1_QUESTION)
    proposed = answer["offer"]["proposed"]

    code, out, err = run(capsys, T1_QUESTION)

    assert (code, err) == (0, "")
    lines = out.splitlines()
    assert lines[:4] == [
        "no catalog: none is built on this machine.",
        answer["offer"]["question"],
        f"  name    {proposed['name']}",
        f"  folder  {proposed['path']}",
    ]
    assert " ".join(lines[4:]) == f"{answer['offer']['note']} {answer['next']['message']}"
    assert wide("\n".join(lines[4:]))


def test_with_no_vault_folder_to_sit_beside_there_is_no_offer(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    configure(world.config, {"alpha": None}, default="alpha")

    code, out, _ = run(capsys, T1_QUESTION)

    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "no catalog: none is built on this machine."
    assert " ".join(lines[1:]) == answer_of(T1_QUESTION)["next"]["message"]


def test_a_catalog_that_cannot_be_read_is_named_with_where_to_look(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    shutil.rmtree(world.catalog)

    code, out, _ = run(capsys, T1_QUESTION)

    assert code == 0
    lines = out.splitlines()
    assert lines[0] == f"no catalog: {CATALOG} cannot be read."
    assert " ".join(lines[1:]) == answer_of(T1_QUESTION)["next"]["message"]


# --- json, the bounds of a question and the exit statuses ---------------------------------------


@pytest.mark.parametrize("question", [T1_QUESTION, ALPHA_QUESTION, NOWHERE_QUESTION])
def test_with_json_the_tools_answer_is_printed_alone_as_indented_json(
    world: World, capsys: pytest.CaptureFixture[str], question: str
) -> None:
    code, out, err = run(capsys, question, "--json")

    assert (code, err) == (0, "")
    assert out == json.dumps(answer_of(question), indent=2, ensure_ascii=False) + "\n"


def test_with_json_and_no_catalog_the_no_catalog_answer_is_printed_and_the_exit_is_0(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    shutil.rmtree(world.catalog)

    code, out, _ = run(capsys, T1_QUESTION, "--json")

    assert code == 0
    assert json.loads(out)["state"] == "no_catalog"


@pytest.mark.parametrize(
    ("question", "message"),
    [
        ("", "vault action=coverage failed because the question is empty."),
        ("   ", "vault action=coverage failed because the question holds only spaces."),
        ("q" * 1001, "vault action=coverage failed because the question is 1,001 characters"),
    ],
    ids=["empty", "spaces", "too-long"],
)
def test_a_question_breaking_its_rule_is_refused_with_its_fix_and_exit_1(
    world: World, capsys: pytest.CaptureFixture[str], question: str, message: str
) -> None:
    code, out, err = run(capsys, question)

    assert (code, out) == (1, "")
    first, fix = err.splitlines()
    assert first.startswith(message)
    assert fix == "To fix: Pass the user's question in their own words, 1 to 1,000 characters."


def test_a_question_of_a_thousand_characters_is_answered(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(capsys, "q" * 1000)

    assert code == 0
    assert out.startswith("uncovered:")


def test_a_refusal_under_json_prints_no_document(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(capsys, "", "--json")

    assert (code, out) == (1, "")
    assert "To fix:" in err


def test_with_no_question_the_parser_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exited:
        parse()

    assert exited.value.code == 2
    assert "QUESTION" in capsys.readouterr().err


def test_with_no_vault_configured_the_command_exits_3_naming_the_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("KNOTICA_CONFIG", str(tmp_path / "absent.toml"))

    code, out, err = run(capsys, T1_QUESTION)

    assert (code, out) == (3, "")
    assert "To fix:" in err


@pytest.mark.parametrize("question", [T1_QUESTION, ALPHA_QUESTION, "cacti", NOWHERE_QUESTION])
@pytest.mark.parametrize("flags", [(), ("--json",)], ids=["text", "json"])
def test_asking_writes_nothing_on_the_machine(
    world: World, capsys: pytest.CaptureFixture[str], question: str, flags: tuple[str, ...]
) -> None:
    before = written(world)

    run(capsys, question, *flags)

    assert written(world) == before


# --- the bare group and its dispatch ------------------------------------------------------------


def test_the_bare_group_prints_its_five_commands_and_writes_nothing(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    before = written(world)

    code, out, err = run_group(capsys)

    assert (code, err) == (0, "")
    commands = [line.strip().split("  ")[0] for line in out.splitlines()[1:]]
    assert commands == GROUP_COMMANDS
    assert wide(out)
    assert written(world) == before


def test_the_group_runs_the_coverage_command_as_the_command_alone_does(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_group(capsys, "coverage", T1_QUESTION) == run(capsys, T1_QUESTION)


def test_the_group_runs_the_charter_command(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run_group(capsys, "charter", "--vault", "alpha")

    assert code == 0
    assert out.startswith("alpha  ")


def test_the_group_runs_the_build(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run_group(capsys, "catalog")

    assert code == 0
    assert out.startswith(f"catalog {CATALOG}  dry run, nothing written")


def test_a_principal_declared_before_the_command_is_not_lost_on_the_way_to_it(
    world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "another-catalog-folder"

    code, out, err = run_group(
        capsys,
        "--principal-kind",
        "agent",
        "--principal-id",
        "claude",
        "catalog",
        "create",
        "--name",
        "other-catalog",
        "--path",
        str(folder),
        "--apply",
    )

    assert code == 6
    assert not folder.exists()
