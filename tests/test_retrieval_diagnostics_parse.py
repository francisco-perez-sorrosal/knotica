"""The retrieval diagnostic's closed sets and its two boundary parsers.

The module under test is pure: every case here hands it plain Python values or
text, and no vault, clock or mock is involved.
"""

import json
from typing import Any

import pytest

from knotica.core.retrieval_diagnostics import (
    CAUSE_FOR_FAULT_CLASS,
    CAUSES,
    OUTCOMES,
    SKIP_REASONS,
    ParsedEntry,
    ParsedManifest,
    generation_of_folder,
    parse_golden,
    parse_manifest,
)

COMMIT = "a" * 40
SHA256_COMMIT = "0123456789abcdef" * 4
DIGEST = "d" * 64
#: Far past what ``json`` parses before it raises ``RecursionError``, whatever the limit is set to.
BEYOND_RECURSION_LIMIT = 200_000


def _entry(**overrides: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": "q-1",
        "question": "What is recall?",
        "qa_accuracy": 1.0,
        "citation_validity": 0.5,
        "pages": ["topic/a.md", "topic/b.md"],
    }
    entry.update(overrides)
    return entry


def _manifest(**overrides: Any) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "manifest_schema_version": 2,
        "corpus_ref": f"git:{COMMIT}",
        "dataset_sha256": DIGEST,
        "per_example": [_entry(), _entry(id="q-2")],
    }
    manifest.update(overrides)
    return manifest


def _without(manifest: dict[str, Any], key: str) -> dict[str, Any]:
    return {name: value for name, value in manifest.items() if name != key}


def _golden_line(record_id: str, pages: list[str]) -> str:
    return json.dumps(
        {
            "id": record_id,
            "schema_version": 1,
            "topic": "t",
            "created": "2026-01-01T00:00:00Z",
            "query": "q",
            "pages_used": pages,
            "answer": "a",
            "citations": [],
            "verdict": "good",
            "corrected_answer": None,
            "source": "curate_example",
            "model": "m",
        }
    )


class TestClosedSets:
    def test_outcomes_are_listed_in_declaration_order_with_the_causes_last(self) -> None:
        assert OUTCOMES == (
            "full_marks",
            "missed_without_loss",
            "knowledge_absent",
            "not_retrieved",
            "synthesis_wrong",
            "unclassified",
        )
        assert OUTCOMES[-4:] == CAUSES

    def test_skip_reasons_are_listed_in_the_order_the_checks_run(self) -> None:
        assert SKIP_REASONS == (
            "manifest_unreadable",
            "no_trace",
            "commit_unavailable",
            "golden_set_unavailable",
        )

    def test_every_fault_class_maps_to_one_cause(self) -> None:
        assert dict(CAUSE_FOR_FAULT_CLASS) == {
            "genuine_gap": "knowledge_absent",
            "retrieval_fault": "not_retrieved",
            "dilution": "not_retrieved",
            "generation_fault": "synthesis_wrong",
            "unclassified": "unclassified",
        }

    def test_the_fault_class_mapping_cannot_be_changed_in_place(self) -> None:
        with pytest.raises(TypeError):
            CAUSE_FOR_FAULT_CLASS["genuine_gap"] = "not_retrieved"  # type: ignore[index]


class TestParseManifestAcceptsASoundManifest:
    def test_entries_keep_the_manifest_order_and_their_parsed_values(self) -> None:
        parsed = parse_manifest(_manifest())

        assert isinstance(parsed, ParsedManifest)
        assert [entry.id for entry in parsed.entries] == ["q-1", "q-2"]
        assert parsed.entries[0] == ParsedEntry(
            id="q-1",
            question="What is recall?",
            qa_accuracy=1.0,
            citation_validity=0.5,
            trace=("topic/a.md", "topic/b.md"),
        )

    def test_the_corpus_ref_is_kept_verbatim_beside_the_commit_it_names(self) -> None:
        parsed = parse_manifest(_manifest())

        assert isinstance(parsed, ParsedManifest)
        assert (parsed.corpus_ref, parsed.commit) == (f"git:{COMMIT}", COMMIT)

    def test_a_sixty_four_digit_commit_is_accepted(self) -> None:
        parsed = parse_manifest(_manifest(corpus_ref=f"git:{SHA256_COMMIT}"))

        assert isinstance(parsed, ParsedManifest)
        assert parsed.commit == SHA256_COMMIT

    def test_a_missing_question_reads_as_empty_text(self) -> None:
        entry = _without(_entry(), "question")

        parsed = parse_manifest(_manifest(per_example=[entry]))

        assert isinstance(parsed, ParsedManifest)
        assert parsed.entries[0].question == ""

    def test_a_question_that_is_not_text_reads_as_empty_text(self) -> None:
        parsed = parse_manifest(_manifest(per_example=[_entry(question=7)]))

        assert isinstance(parsed, ParsedManifest)
        assert parsed.entries[0].question == ""

    def test_a_missing_dataset_digest_parses_and_reads_as_a_digest_nothing_equals(self) -> None:
        parsed = parse_manifest(_without(_manifest(), "dataset_sha256"))

        assert isinstance(parsed, ParsedManifest)
        assert parsed.dataset_sha256 == ""

    def test_a_digest_that_is_not_text_reads_as_a_digest_nothing_equals(self) -> None:
        parsed = parse_manifest(_manifest(dataset_sha256=12))

        assert isinstance(parsed, ParsedManifest)
        assert parsed.dataset_sha256 == ""

    def test_the_grades_are_floats_and_the_limits_zero_and_one_are_grades(self) -> None:
        parsed = parse_manifest(_manifest(per_example=[_entry(qa_accuracy=0, citation_validity=1)]))

        assert isinstance(parsed, ParsedManifest)
        grades = (parsed.entries[0].qa_accuracy, parsed.entries[0].citation_validity)
        assert grades == (0.0, 1.0)
        assert all(isinstance(grade, float) for grade in grades)

    def test_an_empty_trace_is_a_trace(self) -> None:
        parsed = parse_manifest(_manifest(per_example=[_entry(pages=[])]))

        assert isinstance(parsed, ParsedManifest)
        assert parsed.entries[0].trace == ()

    def test_a_manifest_with_no_question_at_all_parses_to_no_entries(self) -> None:
        parsed = parse_manifest(_manifest(per_example=[]))

        assert isinstance(parsed, ParsedManifest)
        assert parsed.entries == ()


class TestParseManifestRefusesAnUnreadableManifest:
    @pytest.mark.parametrize("raw", [None, [], "text", 7, [_manifest()]])
    def test_a_value_that_is_not_an_object_is_unreadable(self, raw: object) -> None:
        assert parse_manifest(raw) == "manifest_unreadable"

    @pytest.mark.parametrize("version", ["2", 2.5, 2.0, None, True, False, [2]])
    def test_a_schema_version_that_is_not_a_whole_number_is_unreadable(
        self, version: object
    ) -> None:
        assert parse_manifest(_manifest(manifest_schema_version=version)) == "manifest_unreadable"

    @pytest.mark.parametrize("per_example", [{"q-1": {}}, "q-1", None, 3])
    def test_a_per_example_that_is_not_a_list_is_unreadable(self, per_example: object) -> None:
        assert parse_manifest(_manifest(per_example=per_example)) == "manifest_unreadable"

    def test_a_missing_per_example_is_unreadable(self) -> None:
        assert parse_manifest(_without(_manifest(), "per_example")) == "manifest_unreadable"

    def test_a_trace_nested_beyond_the_interpreter_limit_is_unreadable(self) -> None:
        nested: list[Any] = []
        for _ in range(BEYOND_RECURSION_LIMIT):
            nested = [nested]

        assert (
            parse_manifest(_manifest(per_example=[_entry(pages=nested)])) == "manifest_unreadable"
        )

    @pytest.mark.parametrize("entry", [None, "q-1", 3, ["q-1"]])
    def test_an_entry_that_is_not_an_object_is_unreadable(self, entry: object) -> None:
        assert parse_manifest(_manifest(per_example=[entry])) == "manifest_unreadable"

    @pytest.mark.parametrize("entry_id", [None, 7, ["q-1"], True])
    def test_an_entry_whose_id_is_not_text_is_unreadable(self, entry_id: object) -> None:
        assert parse_manifest(_manifest(per_example=[_entry(id=entry_id)])) == "manifest_unreadable"

    def test_an_entry_with_no_id_is_unreadable(self) -> None:
        entry = _without(_entry(), "id")

        assert parse_manifest(_manifest(per_example=[entry])) == "manifest_unreadable"

    def test_a_repeated_id_is_unreadable(self) -> None:
        raw = _manifest(per_example=[_entry(id="q-1"), _entry(id="q-2"), _entry(id="q-1")])

        assert parse_manifest(raw) == "manifest_unreadable"

    @pytest.mark.parametrize(
        "grade",
        [float("nan"), float("inf"), float("-inf"), True, False, 1.5, -0.25, "1", None, 10**400],
    )
    @pytest.mark.parametrize("field", ["qa_accuracy", "citation_validity"])
    def test_a_grade_that_is_not_a_finite_number_from_zero_to_one_is_unreadable(
        self, field: str, grade: object
    ) -> None:
        raw = _manifest(per_example=[_entry(**{field: grade})])

        assert parse_manifest(raw) == "manifest_unreadable"

    @pytest.mark.parametrize("field", ["qa_accuracy", "citation_validity"])
    def test_a_missing_grade_is_unreadable(self, field: str) -> None:
        raw = _manifest(per_example=[_without(_entry(), field)])

        assert parse_manifest(raw) == "manifest_unreadable"

    @pytest.mark.parametrize(
        "pages", [7, "a.md", {"a.md": 1}, None, [1], ["a.md", None], [["a.md"]]]
    )
    def test_pages_that_are_not_a_list_of_texts_are_unreadable(self, pages: object) -> None:
        assert parse_manifest(_manifest(per_example=[_entry(pages=pages)])) == "manifest_unreadable"


class TestParseManifestRefusesAManifestWithoutATrace:
    @pytest.mark.parametrize("version", [1, 0, -3])
    def test_a_schema_version_below_two_has_no_trace(self, version: int) -> None:
        assert parse_manifest(_manifest(manifest_schema_version=version)) == "no_trace"

    def test_an_absent_schema_version_has_no_trace(self) -> None:
        assert parse_manifest(_without(_manifest(), "manifest_schema_version")) == "no_trace"

    def test_an_entry_without_pages_has_no_trace_and_is_never_an_empty_one(self) -> None:
        entries = [_entry(), _without(_entry(id="q-2"), "pages")]

        assert parse_manifest(_manifest(per_example=entries)) == "no_trace"

    def test_a_later_schema_version_is_read_as_a_trace_bearing_one(self) -> None:
        assert isinstance(parse_manifest(_manifest(manifest_schema_version=3)), ParsedManifest)


class TestParseManifestRefusesAnUnnamedCommit:
    @pytest.mark.parametrize(
        "corpus_ref",
        [
            "--upload-pack=touch /tmp/x",
            "-n",
            f"git:{COMMIT.upper()}",
            f"GIT:{COMMIT}",
            f"git:{COMMIT[:39]}",
            f"git:{COMMIT}a",
            f"git:{'a' * 41}",
            f"git:{'a' * 63}",
            f"git:{'a' * 65}",
            f"git:{COMMIT}\n",
            f"git: {COMMIT}",
            f"git:{COMMIT[:-1]}g",
            f"git:{COMMIT}:path",
            "git:HEAD",
            "git:",
            "",
            COMMIT,
            None,
            7,
            [f"git:{COMMIT}"],
        ],
    )
    def test_a_corpus_ref_that_is_not_git_and_exactly_forty_or_sixty_four_lower_case_hex_digits(
        self, corpus_ref: object
    ) -> None:
        assert parse_manifest(_manifest(corpus_ref=corpus_ref)) == "commit_unavailable"

    def test_a_missing_corpus_ref_is_unavailable(self) -> None:
        assert parse_manifest(_without(_manifest(), "corpus_ref")) == "commit_unavailable"


class TestParseManifestChecksTheReasonsInTheirOrder:
    def test_unreadable_wins_over_no_trace(self) -> None:
        raw = _manifest(manifest_schema_version=1, per_example=[_entry(id=7)])

        assert parse_manifest(raw) == "manifest_unreadable"

    def test_an_unreadable_later_entry_wins_over_an_earlier_entry_without_pages(self) -> None:
        entries = [_without(_entry(), "pages"), _entry(id="q-2", qa_accuracy=1.5)]

        assert parse_manifest(_manifest(per_example=entries)) == "manifest_unreadable"

    def test_no_trace_wins_over_commit_unavailable(self) -> None:
        raw = _manifest(manifest_schema_version=1, corpus_ref="--bad")

        assert parse_manifest(raw) == "no_trace"

    def test_unreadable_wins_over_commit_unavailable(self) -> None:
        raw = _manifest(per_example={}, corpus_ref=None)

        assert parse_manifest(raw) == "manifest_unreadable"


class TestParseGolden:
    def test_each_id_maps_to_its_cited_pages_in_order(self) -> None:
        text = "\n".join([_golden_line("q-1", ["b.md", "a.md"]), _golden_line("q-2", ["c.md"])])

        assert parse_golden(text) == {"q-1": ("b.md", "a.md"), "q-2": ("c.md",)}

    def test_a_page_cited_twice_is_kept_once_at_its_first_appearance(self) -> None:
        text = _golden_line("q-1", ["a.md", "b.md", "a.md", "c.md", "b.md"])

        assert parse_golden(text) == {"q-1": ("a.md", "b.md", "c.md")}

    def test_a_record_citing_no_page_maps_to_an_empty_tuple(self) -> None:
        assert parse_golden(_golden_line("q-1", [])) == {"q-1": ()}

    def test_blank_lines_are_skipped(self) -> None:
        text = f"\n{_golden_line('q-1', ['a.md'])}\n\n{_golden_line('q-2', ['b.md'])}\n"

        assert list(parse_golden(text) or {}) == ["q-1", "q-2"]

    def test_an_empty_golden_set_maps_nothing(self) -> None:
        assert parse_golden("") == {}

    @pytest.mark.parametrize(
        ("first_pages", "second_pages"),
        [(["a.md"], ["b.md", "a.md"]), (["b.md", "a.md"], ["a.md"]), (["a.md"], ["a.md"])],
    )
    def test_an_id_recorded_twice_makes_the_whole_set_unreadable(
        self, first_pages: list[str], second_pages: list[str]
    ) -> None:
        text = "\n".join(
            [
                _golden_line("q-1", first_pages),
                _golden_line("q-2", ["c.md"]),
                _golden_line("q-1", second_pages),
            ]
        )

        assert parse_golden(text) is None

    @pytest.mark.parametrize(
        "bad_line",
        ["{not json", "[]", '"text"', "{}", json.dumps({"id": "q-1", "pages_used": ["a.md"]})],
    )
    def test_a_line_that_is_not_a_golden_record_makes_the_whole_set_unreadable(
        self, bad_line: str
    ) -> None:
        text = "\n".join([_golden_line("q-1", ["a.md"]), bad_line])

        assert parse_golden(text) is None

    def test_a_line_nested_beyond_the_interpreter_limit_makes_the_whole_set_unreadable(
        self,
    ) -> None:
        nested = "[" * BEYOND_RECURSION_LIMIT + "]" * BEYOND_RECURSION_LIMIT
        text = "\n".join([_golden_line("q-1", ["a.md"]), nested])

        assert parse_golden(text) is None

    def test_a_field_of_a_record_nested_beyond_the_limit_makes_the_whole_set_unreadable(
        self,
    ) -> None:
        nested = "[" * BEYOND_RECURSION_LIMIT + "]" * BEYOND_RECURSION_LIMIT
        text = _golden_line("q-1", ["a.md"]).replace('"citations": []', f'"citations": {nested}')

        assert parse_golden(text) is None


class TestGenerationOfFolder:
    @pytest.mark.parametrize(
        ("name", "generation"),
        [("gen-1", 1), ("gen-7", 7), ("gen-10", 10), ("gen-123456", 123456)],
    )
    def test_a_canonical_decimal_is_a_generation(self, name: str, generation: int) -> None:
        assert generation_of_folder(name) == generation

    @pytest.mark.parametrize(
        "name",
        [
            "gen-0",
            "gen-007",
            "gen-00",
            "gen-",
            "gen",
            "gen-1.5",
            "gen--1",
            "gen-+1",
            "gen-1a",
            "gen-1\n",
            "gen_1",
            "Gen-1",
            "xgen-1",
            "gen-1 ",
            " gen-1",
            "gen-１",
            "gen-٣",
            "",
        ],
    )
    def test_any_other_name_is_not_a_generation(self, name: str) -> None:
        assert generation_of_folder(name) is None
