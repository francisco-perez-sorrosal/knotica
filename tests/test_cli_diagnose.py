"""``knotica improve diagnose``: its two tables, then the command around them.

The tables are pure functions over the answer: every table case builds a real answer
with the diagnostic's own ``render`` (the object ``--json`` prints), then reads the
table back as plain text, so no vault, process or terminal is involved, and a table
cannot disagree with the JSON by construction.

The command's cases run ``main`` in process against a configured scratch vault with
real git history, and read its exit status and both streams.
"""

import io
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from knotica.cli import build_parser, main
from knotica.cli.common import UNCONFIGURED_MESSAGE, columns
from knotica.cli.diagnose import SKIP_GLOSS, render_detail_table, render_window_table
from knotica.core.errors import transport_safe
from knotica.core.retrieval_diagnostics import (
    SKIP_REASONS,
    Detail,
    Diagnosed,
    GenerationDiagnosis,
    Outcome,
    ParsedEntry,
    ParsedManifest,
    QuestionRow,
    SkipReason,
    Skipped,
    Window,
    diagnose_question,
    render,
)
from knotica.core.retrieval_diagnostics_read import read_diagnostics
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore
from test_retrieval_diagnostics_read import TOPIC as RECORDED_TOPIC
from test_retrieval_diagnostics_read import commit_corpus, entry, manifest, record

TOPIC = "decision-making"
MAX_WINDOW_LINE = 79
HEADER = "knotica improve diagnose    topic: decision-making"
COLUMN_LINE = "   gen  questions  recall    mrr  lost  absent  not-ret  synth  unclass  missed"
DIGEST_A = "a" * 64
DIGEST_B = "b" * 64

#: How a question must be graded and traced to land on each outcome (page ``p`` is cited).
_QUESTIONS: dict[Outcome, dict[str, Any]] = {
    "full_marks": {"trace": ("p",)},
    "missed_without_loss": {"trace": ("p",), "cited": ("p", "q")},
    "synthesis_wrong": {"trace": ("x", "p"), "qa": 0.5},
    "not_retrieved": {"trace": ("x",), "qa": 0.5},
    "knowledge_absent": {"trace": ("x",), "qa": 0.5, "present": ()},
    "unclassified": {"trace": ("x",), "qa": 0.5, "cited": ()},
}


def _row(entry_id: str, outcome: Outcome, question: str = "a question") -> QuestionRow:
    spec = _QUESTIONS[outcome]
    cited = spec.get("cited", ("p",))
    entry = ParsedEntry(
        id=entry_id,
        question=question,
        qa_accuracy=spec.get("qa", 1.0),
        citation_validity=1.0,
        trace=spec["trace"],
    )
    golden = {entry_id: cited} if cited else {}
    return diagnose_question(entry, golden, frozenset(spec.get("present", cited)))


def _generation(
    number: int, outcomes: Sequence[Outcome] = ("full_marks",), digest: str = DIGEST_A
) -> Diagnosed:
    rows = tuple(_row(f"q-{n}", outcome) for n, outcome in enumerate(outcomes))
    manifest = ParsedManifest(
        corpus_ref="git:" + "1" * 40,
        commit="1" * 40,
        dataset_sha256=digest,
        entries=tuple(row.entry for row in rows),
    )
    return Diagnosed(generation=number, manifest=manifest, rows=rows)


def _skipped(number: int, reason: SkipReason = "manifest_unreadable") -> Skipped:
    return Skipped(generation=number, reason=reason)


def _window(*entries: GenerationDiagnosis, has_more: bool = False) -> dict[str, Any]:
    return dict(render(Window(topic=TOPIC, entries=entries, has_more=has_more)))


def _detail(entry: GenerationDiagnosis, topic: str = TOPIC) -> dict[str, Any]:
    return dict(render(Detail(topic=topic, entry=entry)))


def _lines(table: str) -> list[str]:
    return table.split("\n")


def _marked(table: str) -> list[str]:
    """The generation numbers a ``*`` follows, read off the window table's rows."""
    rows = [line for line in _lines(table) if line.startswith("  ") and line[2:6].strip().isdigit()]
    return [line[2:6].strip() for line in rows if line[6] == "*"]


# --- the window table ---------------------------------------------------------


def test_the_window_table_prints_the_header_a_blank_line_the_column_line_and_a_row_per_generation() -> (
    None
):
    table = render_window_table(
        _window(
            _generation(1, ("full_marks", "synthesis_wrong", "not_retrieved", "knowledge_absent"))
        )
    )

    assert _lines(table)[:4] == [
        HEADER,
        "",
        COLUMN_LINE,
        "     1          4   0.500  0.375     3       1        1      1        0       0",
    ]


def test_the_window_table_lists_generations_in_the_answers_ascending_order() -> None:
    table = render_window_table(_window(_generation(2), _generation(10), _generation(11)))

    numbers = [line[2:6].strip() for line in _lines(table)[3:6]]
    assert numbers == ["2", "10", "11"]


def test_the_column_line_and_every_row_are_aligned_and_79_columns_wide() -> None:
    table = render_window_table(_window(_generation(23, ("missed_without_loss",) * 3)))

    column_line, row = _lines(table)[2:4]
    assert (len(column_line), len(row)) == (MAX_WINDOW_LINE, MAX_WINDOW_LINE)


def test_every_line_of_the_window_table_is_at_most_79_columns_wide() -> None:
    answer = _window(
        _generation(1, ("knowledge_absent",) * 12),
        _skipped(2, "golden_set_unavailable"),
        _generation(3, ("synthesis_wrong",), digest=DIGEST_B),
        has_more=True,
    )

    widest = max(len(line) for line in _lines(render_window_table(answer)))
    assert widest <= MAX_WINDOW_LINE


def test_a_null_mean_prints_a_dash_and_a_zero_count_prints_zero() -> None:
    table = render_window_table(_window(_generation(1, ("unclassified",))))

    assert (
        _lines(table)[3]
        == "     1          1       -      -     1       0        0      0        1       0"
    )


# --- the golden-set mark ------------------------------------------------------


def test_the_first_generation_is_never_marked_and_a_changed_digest_marks_the_later_one() -> None:
    table = render_window_table(
        _window(_generation(1), _generation(2, digest=DIGEST_B), _generation(3, digest=DIGEST_B))
    )

    assert _marked(table) == ["2"]


def test_a_skipped_entry_between_two_digests_does_not_stop_the_later_one_being_marked() -> None:
    table = render_window_table(
        _window(_generation(1), _skipped(2), _generation(3, digest=DIGEST_B))
    )

    assert _marked(table) == ["3"]


def test_a_skipped_entry_between_two_entries_of_one_digest_marks_neither() -> None:
    table = render_window_table(_window(_generation(1), _skipped(2), _generation(3)))

    assert _marked(table) == []


def test_a_skipped_entry_does_not_reset_the_digest_a_change_is_measured_from() -> None:
    table = render_window_table(
        _window(
            _generation(1),
            _skipped(2),
            _generation(3, digest=DIGEST_B),
            _skipped(4),
            _generation(5, digest=DIGEST_B),
        )
    )

    assert _marked(table) == ["3"]


def test_a_skipped_first_entry_leaves_the_first_diagnosed_one_unmarked() -> None:
    table = render_window_table(_window(_skipped(1), _generation(2, digest=DIGEST_B)))

    assert _marked(table) == []


# --- skipped lines ------------------------------------------------------------

_GLOSSES = {
    "manifest_unreadable": "its manifest cannot be read",
    "no_trace": "its manifest holds no retrieval trace",
    "commit_unavailable": "its commit is not in this vault",
    "golden_set_unavailable": "its golden set cannot be read",
}


def test_every_skip_reason_has_one_gloss_and_no_other_gloss_exists() -> None:
    assert dict(SKIP_GLOSS) == _GLOSSES
    assert set(SKIP_GLOSS) == set(SKIP_REASONS)


@pytest.mark.parametrize("reason", SKIP_REASONS)
def test_a_skipped_generation_prints_its_number_its_reason_and_its_gloss_in_at_most_72_columns(
    reason: SkipReason,
) -> None:
    table = render_window_table(_window(_skipped(7, reason)))

    line = _lines(table)[3]
    assert line == f"     7  skipped: {reason} — {_GLOSSES[reason]}"
    assert len(line) <= 72


# --- the footer and the empty topic -------------------------------------------


def test_the_key_lines_follow_the_rows_after_a_blank_line() -> None:
    lines = _lines(render_window_table(_window(_generation(1))))

    assert lines[4:] == [
        "",
        "  * scored on a different golden set than the diagnosed generation above it.",
        "  lost: answer or citation score below 1, split by cause into absent",
        "  (knowledge_absent), not-ret, synth, unclass. missed: missed_without_loss.",
        "  About 1 question in 5 changes score between unchanged runs.",
    ]


def test_older_generations_are_announced_after_the_key_lines_only_when_there_are_some() -> None:
    more = _lines(render_window_table(_window(_generation(1), has_more=True)))
    none = _lines(render_window_table(_window(_generation(1), has_more=False)))

    assert more[-1] == "  older generations exist beyond this window; read one with --generation N"
    assert more[:-1] == none


def test_a_topic_with_no_generation_prints_the_header_and_the_command_that_records_one() -> None:
    table = render_window_table(_window())

    assert _lines(table) == [
        HEADER,
        "",
        "no evaluation recorded for this topic. Record one with:",
        "  knotica improve eval --topic decision-making",
    ]


# --- the detail table ---------------------------------------------------------

_DETAIL_OUTCOMES: tuple[Outcome, ...] = ("full_marks", "missed_without_loss", "not_retrieved")


def test_the_detail_table_prints_the_header_the_summary_and_a_line_per_question_in_manifest_order() -> (
    None
):
    table = render_detail_table(_detail(_generation(23, _DETAIL_OUTCOMES)), 80)

    assert _lines(table) == [
        "knotica improve diagnose    topic: decision-making    generation: 23",
        "",
        "  questions 3   lost 1   missed_without_loss 1",
        "  recall 0.500   mrr 0.667   k 1",
        "  knowledge_absent 0  not_retrieved 1  synthesis_wrong 0  unclassified 0",
        "  corpus git:111111111111   golden set sha256:aaaaaaaaaaaa",
        "",
        "  id                       recall  rank     qa   cite  outcome",
        "  q-0                       1.000     1  1.000  1.000  full_marks",
        "  q-1                       0.500     1  1.000  1.000  missed_without_loss",
        "  q-2                       0.000     -  0.500  1.000  not_retrieved",
    ]


def test_the_detail_header_and_summary_lines_are_at_most_72_columns_wide() -> None:
    table = render_detail_table(_detail(_generation(23, _DETAIL_OUTCOMES)), 80)

    assert max(len(line) for line in _lines(table)[:6]) <= 72


def test_an_unmeasured_question_prints_dashes_for_its_recall_and_rank() -> None:
    table = render_detail_table(_detail(_generation(1, ("unclassified",))), 80)

    assert (
        _lines(table)[-1] == "  q-0                           -     -  0.500  1.000  unclassified"
    )


def test_an_id_longer_than_its_column_widens_the_column_and_is_never_truncated() -> None:
    long_id = "golden-" + "0123456789abcdef" * 3
    generation = _generation(1)
    answer = _detail(generation)
    answer["generations"][0]["per_question"][0]["id"] = long_id

    table = render_detail_table(answer, 80)

    column_line, row = _lines(table)[-2:]
    assert (
        row.startswith(f"  {long_id}   1.000")
        and column_line.index("recall") == row.index("1.000") - 1
    )


@pytest.mark.parametrize("width", [80, 99])
def test_the_question_column_is_absent_below_100_columns(width: int) -> None:
    table = render_detail_table(_detail(_generation(1)), width)

    assert "question" not in _lines(table)[-2] and "a question" not in table


def test_at_100_columns_or_more_each_line_gains_its_question_and_none_reaches_the_width() -> None:
    table = render_detail_table(_detail(_generation(1)), 100)

    column_line, row = _lines(table)[-2:]
    assert column_line.index("question") == row.index("a question")
    assert max(len(line) for line in _lines(table)) < 100


def test_a_question_longer_than_the_room_left_is_cut_with_an_ellipsis_and_the_line_never_wraps() -> (
    None
):
    generation = _generation(1)
    answer = _detail(generation)
    answer["generations"][0]["per_question"][0]["question"] = "why " * 60

    table = render_detail_table(answer, 120)

    row = _lines(table)[-1]
    assert (row.endswith("…"), len(row)) == (True, 119)


def test_the_question_column_is_dropped_when_a_long_id_leaves_no_room_for_it() -> None:
    answer = _detail(_generation(1))
    answer["generations"][0]["per_question"][0]["id"] = "i" * 90

    table = render_detail_table(answer, 100)

    assert "a question" not in table


@pytest.mark.parametrize(("id_length", "kept"), [(36, True), (37, False)])
def test_the_question_column_survives_with_ten_characters_of_room_and_not_with_nine(
    id_length: int, kept: bool
) -> None:
    answer = _detail(_generation(1))
    answer["generations"][0]["per_question"][0]["id"] = "i" * id_length
    answer["generations"][0]["per_question"][0]["question"] = "q" * 40

    table = render_detail_table(answer, 100)

    assert ("question" in _lines(table)[-2], "q" in _lines(table)[-1]) == (kept, kept)


@pytest.mark.parametrize("reason", SKIP_REASONS)
def test_a_skipped_generation_in_detail_prints_its_header_and_its_gloss(reason: SkipReason) -> None:
    table = render_detail_table(_detail(_skipped(7, reason)), 80)

    assert _lines(table) == [
        "knotica improve diagnose    topic: decision-making    generation: 7",
        f"  skipped: {reason} — {_GLOSSES[reason]}",
    ]


# --- plain text, whatever the terminal ----------------------------------------


def _escaped(*tables: str) -> list[str]:
    return [table for table in tables if "\x1b" in table]


def test_no_table_holds_an_escape_sequence_even_when_the_manifest_carries_one() -> None:
    hostile = "\x1b[31mred\x1b[0m"
    generation = _generation(1)
    answer = _detail(generation)
    answer["generations"][0]["per_question"][0]["question"] = hostile
    answer["generations"][0]["per_question"][0]["id"] = hostile
    answer["generations"][0]["dataset_sha256"] = "\x1b[2Jabcdefghijkl"

    tables = (
        render_detail_table(answer, 120),
        render_detail_table(_detail(_generation(1), topic=hostile), 120),
        render_window_table(_window(_generation(1), _skipped(2), has_more=True)),
        render_window_table(dict(_window(), topic=hostile)),
    )

    assert _escaped(*tables) == []


# --- the command --------------------------------------------------------------

DIAGNOSE = ("improve", "diagnose")
PROG = "knotica improve diagnose"


@pytest.fixture
def recorded(template_vault: Path, vault_config: Path) -> Path:
    """The configured default vault: generation 1 diagnosed (one loss), generation 2 unreadable."""
    corpus = commit_corpus(template_vault, {"q1": ["alpha"], "q2": ["beta"]}, pages=["alpha"])
    entries = [entry("q1", ["alpha"]), entry("q2", ["x"], qa=0.5)]
    record(template_vault, 1, manifest(corpus, entries))
    record(template_vault, 2, "not a manifest")
    return template_vault


def _run(capsys: pytest.CaptureFixture[str], *flags: str) -> tuple[int, str, str]:
    """The command's exit status, standard output and standard error."""
    exit_code = main([*DIAGNOSE, *flags])
    captured = capsys.readouterr()
    return exit_code, captured.out, captured.err


def _answer(vault: Path, **arguments: Any) -> dict[str, Any]:
    """What the read unit answers over the same vault, rendered as ``--json`` prints it."""
    return dict(
        render(read_diagnostics(LocalFSStore(vault), VaultVcs(vault), RECORDED_TOPIC, **arguments))
    )


@pytest.fixture
def help_text(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> str:
    """The command's help, in a terminal wide enough that no option entry wraps."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as raised:
        main([*DIAGNOSE, "--help"])
    assert raised.value.code == 0
    return capsys.readouterr().out


def _option_line(help_text: str, flag: str) -> str:
    return next(line for line in help_text.split("\n") if line.lstrip().startswith(f"{flag} "))


def test_the_help_lists_every_flag_of_the_command(help_text: str) -> None:
    flags = ("--topic NAME", "--vault NAME", "--generation N", "--limit N", "--json")

    assert [flag for flag in flags if f"  {flag}" not in help_text] == []


@pytest.mark.parametrize(
    ("flag", "default"),
    [
        ("--vault", "(default: the configured default vault)"),
        ("--generation", "(default: none, a window of generations)"),
        ("--limit", "1 to 100 (default: 100); not with --generation"),
        ("--json", "(default: off, a table)"),
    ],
)
def test_each_optional_flags_help_states_its_default(
    flag: str, default: str, help_text: str
) -> None:
    assert default in _option_line(help_text, flag)


def test_the_help_ends_with_three_examples_each_on_its_own_line(help_text: str) -> None:
    assert help_text.rstrip("\n").split("\n")[-4:] == [
        "examples:",
        "  knotica improve diagnose --topic decision-making",
        "  knotica improve diagnose --topic decision-making --generation 23",
        "  knotica improve diagnose --topic decision-making --limit 10 --json",
    ]


def test_generation_and_limit_are_unset_when_not_passed_so_both_together_can_be_told_apart() -> (
    None
):
    parser, _ = build_parser()

    args = parser.parse_args([*DIAGNOSE, "--topic", "t"])

    assert (args.generation, args.limit, args.vault, args.json) == (None, None, None, False)


def test_the_help_says_the_command_is_read_only(help_text: str) -> None:
    assert "Read-only: no commit, no file written, no model called" in help_text


@pytest.mark.parametrize(
    ("flags", "message"),
    [
        pytest.param(
            ("--limit", "0"), "--limit must be a whole number from 1 to 100, got 0", id="limit-0"
        ),
        pytest.param(
            ("--limit", "101"),
            "--limit must be a whole number from 1 to 100, got 101",
            id="limit-101",
        ),
        pytest.param(
            ("--generation", "0"),
            "--generation must be a whole number of 1 or more, got 0",
            id="generation-0",
        ),
        pytest.param(
            ("--generation", "3", "--limit", "5"),
            "--generation and --limit cannot be used together: --generation reads one "
            "generation, --limit sizes a window",
            id="both",
        ),
        pytest.param(
            ("--generation", "0", "--limit", "500"),
            "--generation and --limit cannot be used together: --generation reads one "
            "generation, --limit sizes a window",
            id="both-each-out-of-range",
        ),
    ],
)
def test_a_misuse_exits_2_naming_the_flag_on_standard_error_and_nothing_on_standard_output(
    flags: tuple[str, ...], message: str, recorded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = _run(capsys, "--topic", RECORDED_TOPIC, *flags)

    assert run == (2, "", f"{PROG}: error: {message}\n")


def test_a_misuse_is_refused_before_the_configuration_is_read(
    unconfigured_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code, _, _ = _run(capsys, "--topic", RECORDED_TOPIC, "--limit", "0")

    assert exit_code == 2


def test_a_topic_the_vault_does_not_hold_exits_1_with_the_message_and_a_fix_on_standard_error(
    recorded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code, out, err = _run(capsys, "--topic", "no-such-topic")

    assert (exit_code, out) == (1, "")
    assert err.split("\n")[0] == "No topic directory named 'no-such-topic' at the vault root."
    assert err.split("\n")[1].startswith("To fix: ")


def test_a_generation_with_no_folder_exits_1_naming_it_and_the_call_that_lists_them(
    recorded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = _run(capsys, "--topic", RECORDED_TOPIC, "--generation", "7")

    assert run == (
        1,
        "",
        f"diagnostics_read failed because topic '{RECORDED_TOPIC}' has no recorded generation 7\n"
        f"To fix: run knotica improve diagnose --topic {RECORDED_TOPIC} without --generation "
        "to list the recorded generations.\n",
    )


def test_with_no_vault_configured_the_command_exits_3_with_the_shared_text(
    unconfigured_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = _run(capsys, "--topic", RECORDED_TOPIC)

    assert run == (3, "", f"{UNCONFIGURED_MESSAGE}\n")


def test_a_vault_flag_naming_no_configured_vault_exits_3_with_nothing_on_standard_output(
    recorded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code, out, err = _run(capsys, "--topic", RECORDED_TOPIC, "--vault", "no-such-vault")

    assert (exit_code, out, err != "") == (3, "", True)


def test_a_configured_vault_whose_path_holds_no_vault_exits_3_with_the_detail_and_a_fix(
    isolated_home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing = tmp_path / "missing"
    config = isolated_home / "config.toml"
    config.write_text(
        f'schema_version = 1\ndefault_vault = "main"\n\n[vaults.main]\npath = "{missing}"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("KNOTICA_CONFIG", str(config))

    exit_code, out, err = _run(capsys, "--topic", RECORDED_TOPIC)

    assert (exit_code, out) == (3, "")
    assert err.split("\n")[0].startswith(f"Vault 'main' points at {missing}, but ")
    assert err.split("\n")[1].startswith("To fix: Fix the path for vault 'main' in ")


@pytest.mark.parametrize(
    ("flags", "arguments"),
    [
        pytest.param((), {}, id="window"),
        pytest.param(("--limit", "1"), {"limit": 1}, id="limit"),
        pytest.param(("--generation", "1"), {"generation": 1}, id="generation"),
        pytest.param(("--generation", "2"), {"generation": 2}, id="skipped-generation"),
        pytest.param(("--vault", "main"), {}, id="named-vault"),
    ],
)
def test_json_prints_exactly_the_rendered_answer_and_nothing_else_on_standard_output(
    flags: tuple[str, ...],
    arguments: dict[str, Any],
    recorded: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code, out, _ = _run(capsys, "--topic", RECORDED_TOPIC, *flags, "--json")

    assert (exit_code, json.loads(out)) == (0, _answer(recorded, **arguments))


def test_json_is_indented_and_keeps_non_ascii_text_as_written(
    recorded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, out, _ = _run(capsys, "--topic", RECORDED_TOPIC, "--json")

    expected = json.dumps(_answer(recorded), ensure_ascii=False, indent=2)
    assert out == f"{expected}\n"


@pytest.fixture
def lone_surrogate_recorded(recorded: Path) -> Path:
    """Generation 3 holds a lone surrogate (a JSON escape) in a question's text and its id."""
    corpus = commit_corpus(recorded, {"q1": ["alpha"]}, pages=["alpha"])
    odd = {**entry("q1", ["alpha"]), "id": "q\ud800", "question": "what is \ud800?"}
    record(recorded, 3, manifest(corpus, [odd]))
    return recorded


def test_json_parses_to_the_answer_with_text_utf8_cannot_carry_written_out_as_its_escape(
    lone_surrogate_recorded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code, out, err = _run(capsys, "--topic", RECORDED_TOPIC, "--generation", "3", "--json")

    parsed = json.loads(out)
    assert (exit_code, err) == (0, "")
    assert parsed == transport_safe(_answer(lone_surrogate_recorded, generation=3))
    assert parsed["generations"][0]["per_question"][0]["id"] == "q\\ud800"


def test_the_detail_table_writes_text_utf8_cannot_carry_out_as_its_escape_and_exits_0(
    lone_surrogate_recorded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code, out, err = _run(capsys, "--topic", RECORDED_TOPIC, "--generation", "3")

    assert (exit_code, err) == (0, "")
    assert "q\\ud800" in out


def test_the_window_table_is_printed_for_the_answer_and_a_skipped_generation_still_exits_0(
    recorded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = _run(capsys, "--topic", RECORDED_TOPIC)

    assert run == (0, f"{render_window_table(_answer(recorded))}\n", "")


def test_the_detail_table_is_printed_for_a_named_generation_at_the_terminals_width(
    recorded: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("COLUMNS", "120")

    run = _run(capsys, "--topic", RECORDED_TOPIC, "--generation", "1")

    expected = render_detail_table(_answer(recorded, generation=1), columns(False))
    assert (run, "question" in expected) == ((0, f"{expected}\n", ""), True)


class _Terminal(io.StringIO):
    """A stream that says it is a terminal, as a real one would to the colour policy."""

    def isatty(self) -> bool:
        return True


@pytest.mark.parametrize(
    "flags",
    [
        pytest.param((), id="window"),
        pytest.param(("--generation", "1"), id="detail"),
        pytest.param(("--json",), id="json"),
        pytest.param(("--limit", "0"), id="misuse"),
        pytest.param(("--generation", "7"), id="failure"),
    ],
)
def test_no_output_carries_an_escape_sequence_even_with_colour_allowed_on_a_terminal(
    flags: tuple[str, ...], recorded: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, err = _Terminal(), _Terminal()
    monkeypatch.setattr("sys.stdout", out)
    monkeypatch.setattr("sys.stderr", err)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")

    main([*DIAGNOSE, "--topic", RECORDED_TOPIC, *flags])

    assert "\x1b" not in out.getvalue() + err.getvalue()
