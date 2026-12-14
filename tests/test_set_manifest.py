"""The ``MANIFEST.json`` reader: what the golden loader says, and a second split.

Two halves. The first pins, message by message, what the golden loader reports
for every defect a manifest can carry and the order the fields are rendered in,
so that the reader both sets share can be introduced without changing a word of
it. The second half pins the split-neutral reader itself: the same bytes read
under the split they declare give the five fields (and the rest of the object,
for a set that carries more), and read under any other split never give a
manifest.
"""

import hashlib
import json
from pathlib import Path

import pytest

from knotica.core.records import QARecord
from knotica.evals.golden import GoldenSetIntegrityError, golden_dataset_path, load
from knotica.evals.golden.manifest import (
    CANARY_SPLIT,
    GOLDEN_SPLIT,
    GoldenManifest,
    ManifestDefect,
    MissingField,
    NotJson,
    NotObject,
    SetManifest,
    WrongFieldType,
    WrongSplit,
    _parse_manifest,
    _render_manifest,
    _verify_manifest,
    parse_json_object,
    read_set_manifest,
    verify_seal,
)
from knotica.store import LocalFSStore

TOPIC = "memory-core"
BODY = (
    QARecord(
        id="g-1",
        topic=TOPIC,
        created="2026-07-16",
        query="What distinguishes an agentic workflow memory?",
        pages_used=("agentic-workflow-memory",),
        answer="It persists reusable task strategies across episodes.",
        citations=("wang2024awm",),
        verdict="good",
        corrected_answer=None,
        source="curate_example",
        model="test-worker-snapshot-00000000",
    ).to_json_line()
    + "\n"
)
PREFIX = "its MANIFEST.json"
#: Text the JSON parser starts on and cannot finish: a number too long to convert, a nesting too deep.
HOSTILE_MANIFESTS = ['{"size": ' + "9" * 5000 + "}", "[" * 200_000]


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _manifest(**overrides: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "sha256": _sha256(BODY),
        "version": "2026-07-16",
        "source": "synthetic",
        "split": GOLDEN_SPLIT,
        "size": 1,
    }
    fields.update(overrides)
    return fields


def _without(key: str) -> dict[str, object]:
    fields = _manifest()
    del fields[key]
    return fields


def _plant(vault_root: Path, manifest_text: str) -> None:
    golden = vault_root / golden_dataset_path(TOPIC)
    golden.parent.mkdir(parents=True, exist_ok=True)
    golden.write_text(BODY, encoding="utf-8")
    (golden.parent / "MANIFEST.json").write_text(manifest_text, encoding="utf-8")


def _load_reason(vault_root: Path, manifest_text: str) -> str:
    _plant(vault_root, manifest_text)
    with pytest.raises(GoldenSetIntegrityError) as raised:
        load(LocalFSStore(vault_root), TOPIC)
    return raised.value.reason


def _parse_reason(manifest_text: str) -> str:
    with pytest.raises(GoldenSetIntegrityError) as raised:
        _parse_manifest(manifest_text, topic=TOPIC)
    return raised.value.reason


# --------------------------------------------------------------------------- #
# What golden says, defect by defect
# --------------------------------------------------------------------------- #


def test_golden_parse_reports_text_that_is_not_json() -> None:
    assert _parse_reason("{not json") == f"{PREFIX} is not valid JSON"


def test_golden_parse_keeps_the_parsers_error_as_the_cause_of_text_that_is_not_json() -> None:
    with pytest.raises(GoldenSetIntegrityError) as raised:
        _parse_manifest("{not json", topic=TOPIC)

    assert isinstance(raised.value.__cause__, json.JSONDecodeError)


@pytest.mark.parametrize("text", HOSTILE_MANIFESTS, ids=["number-too-long", "nested-too-deep"])
def test_golden_parse_reports_text_the_json_parser_cannot_finish_as_not_valid_json(
    text: str,
) -> None:
    assert _parse_reason(text) == f"{PREFIX} is not valid JSON"


@pytest.mark.parametrize("text", HOSTILE_MANIFESTS, ids=["number-too-long", "nested-too-deep"])
def test_golden_parse_keeps_the_error_the_parser_could_not_finish_with_as_the_cause(
    text: str,
) -> None:
    with pytest.raises(GoldenSetIntegrityError) as raised:
        _parse_manifest(text, topic=TOPIC)

    assert isinstance(raised.value.__cause__, (ValueError, RecursionError))


@pytest.mark.parametrize("text", ["[1, 2]", '"a string"', "7", "null"])
def test_golden_parse_reports_json_that_is_not_an_object(text: str) -> None:
    assert _parse_reason(text) == f"{PREFIX} is not a JSON object"


@pytest.mark.parametrize("key", ["sha256", "version", "source", "split", "size"])
def test_golden_parse_reports_the_first_missing_field_by_name(key: str) -> None:
    assert _parse_reason(json.dumps(_without(key))) == f"{PREFIX} is missing the {key!r} field"


def test_golden_parse_reports_fields_in_the_order_the_manifest_renders_them() -> None:
    assert _parse_reason("{}") == f"{PREFIX} is missing the 'sha256' field"
    only_sha = {"sha256": _sha256(BODY)}
    assert _parse_reason(json.dumps(only_sha)) == f"{PREFIX} is missing the 'version' field"


@pytest.mark.parametrize("key", ["sha256", "version", "source", "split"])
@pytest.mark.parametrize("wrong", [7, None, ["x"], True])
def test_golden_parse_reports_a_string_field_of_the_wrong_type(key: str, wrong: object) -> None:
    reason = _parse_reason(json.dumps(_manifest(**{key: wrong})))
    assert reason == f"{PREFIX} field {key!r} must be a string"


@pytest.mark.parametrize("wrong", ["3", 2.5, None, True, [1]])
def test_golden_parse_reports_an_integer_field_of_the_wrong_type(wrong: object) -> None:
    reason = _parse_reason(json.dumps(_manifest(size=wrong)))
    assert reason == f"{PREFIX} field 'size' must be an integer"


def test_golden_parse_returns_the_five_fields_of_a_conforming_manifest() -> None:
    parsed = _parse_manifest(json.dumps(_manifest()), topic=TOPIC)

    assert parsed == GoldenManifest(
        sha256=_sha256(BODY), version="2026-07-16", source="synthetic", split="held_out", size=1
    )


def test_golden_parse_ignores_a_key_it_does_not_know() -> None:
    parsed = _parse_manifest(json.dumps(_manifest(extra="x")), topic=TOPIC)

    assert parsed.size == 1


def test_golden_load_reports_a_declared_split_other_than_held_out(tmp_path: Path) -> None:
    reason = _load_reason(tmp_path, json.dumps(_manifest(split="public")))

    assert reason == f"{PREFIX} declares split 'public', not 'held_out'"


def test_golden_load_reports_a_field_defect_before_the_split(tmp_path: Path) -> None:
    reason = _load_reason(tmp_path, json.dumps({**_without("size"), "split": "public"}))

    assert reason == f"{PREFIX} is missing the 'size' field"


def test_golden_load_reports_the_split_before_the_sha256(tmp_path: Path) -> None:
    reason = _load_reason(tmp_path, json.dumps(_manifest(split="public", sha256="0" * 64)))

    assert reason == f"{PREFIX} declares split 'public', not 'held_out'"


def test_golden_load_reports_a_sha256_that_does_not_match(tmp_path: Path) -> None:
    reason = _load_reason(tmp_path, json.dumps(_manifest(sha256="0" * 64)))

    assert reason == (
        "its golden.jsonl does not match the sha256 recorded in MANIFEST.json "
        "(the frozen set was modified after freezing)"
    )


def test_golden_load_reads_a_manifest_that_conforms(tmp_path: Path) -> None:
    _plant(tmp_path, json.dumps(_manifest()))

    assert [record.id for record in load(LocalFSStore(tmp_path), TOPIC)] == ["g-1"]


def test_golden_verify_passes_a_matching_sha256_and_names_a_mismatch() -> None:
    matching = GoldenManifest(
        sha256=_sha256(BODY), version="v", source="s", split=GOLDEN_SPLIT, size=1
    )
    _verify_manifest(matching, BODY, topic=TOPIC)

    with pytest.raises(GoldenSetIntegrityError) as raised:
        _verify_manifest(matching, BODY + "x", topic=TOPIC)
    assert raised.value.reason.startswith("its golden.jsonl does not match the sha256")


def test_golden_render_keeps_its_field_order_and_trailing_newline() -> None:
    manifest = GoldenManifest(sha256="abc", version="v1", source="src", split="held_out", size=3)

    rendered = _render_manifest(manifest)

    assert list(json.loads(rendered)) == ["sha256", "version", "source", "split", "size"]
    assert rendered.endswith("}\n")
    assert rendered == (
        '{\n  "sha256": "abc",\n  "version": "v1",\n  "source": "src",\n'
        '  "split": "held_out",\n  "size": 3\n}\n'
    )


# --------------------------------------------------------------------------- #
# The reader both sets share
# --------------------------------------------------------------------------- #

CANARY_DIGESTS = ["a" * 64, "b" * 64]
CANARY_GENERATED = {"counts": {"accepted": 2}}


def _canary_text() -> str:
    return json.dumps(
        _manifest(
            split=CANARY_SPLIT,
            size=2,
            question_digests=CANARY_DIGESTS,
            generated=CANARY_GENERATED,
        )
    )


def _defect(text: str, *, split: str) -> ManifestDefect:
    read = read_set_manifest(text, split=split)
    assert not isinstance(read, SetManifest), "a manifest was read where a defect is expected"
    return read


def _read(text: str, *, split: str) -> SetManifest:
    read = read_set_manifest(text, split=split)
    assert isinstance(read, SetManifest), f"a defect was read where a manifest is expected: {read}"
    return read


def test_the_two_splits_are_named_once_each() -> None:
    assert (GOLDEN_SPLIT, CANARY_SPLIT) == ("held_out", "canary")


def test_the_same_bytes_read_under_the_canary_split_give_the_five_fields() -> None:
    manifest = _read(_canary_text(), split=CANARY_SPLIT)

    assert (manifest.sha256, manifest.version, manifest.source, manifest.split, manifest.size) == (
        _sha256(BODY),
        "2026-07-16",
        "synthetic",
        "canary",
        2,
    )


def test_the_rest_of_the_object_is_kept_for_a_set_that_carries_more() -> None:
    manifest = _read(_canary_text(), split=CANARY_SPLIT)

    assert dict(manifest.extra) == {
        "question_digests": CANARY_DIGESTS,
        "generated": CANARY_GENERATED,
    }


def test_a_manifest_that_carries_only_the_five_fields_has_nothing_more() -> None:
    assert dict(_read(json.dumps(_manifest()), split=GOLDEN_SPLIT).extra) == {}


def test_canary_bytes_read_under_the_golden_split_are_a_defect_naming_the_canary() -> None:
    assert _defect(_canary_text(), split=GOLDEN_SPLIT) == WrongSplit(
        declared="canary", expected="held_out"
    )


def test_golden_bytes_read_under_the_canary_split_are_a_defect_naming_held_out() -> None:
    assert _defect(json.dumps(_manifest()), split=CANARY_SPLIT) == WrongSplit(
        declared="held_out", expected="canary"
    )


@pytest.mark.parametrize("expected", ["public", "", "Canary", "held-out"])
def test_a_wrong_expected_split_never_yields_a_manifest(expected: str) -> None:
    assert isinstance(_defect(_canary_text(), split=expected), WrongSplit)
    assert isinstance(_defect(json.dumps(_manifest()), split=expected), WrongSplit)


def test_the_golden_loader_refuses_a_canary_manifest_as_the_existing_split_refusal(
    tmp_path: Path,
) -> None:
    reason = _load_reason(tmp_path, _canary_text())

    assert reason == f"{PREFIX} declares split 'canary', not 'held_out'"


def test_each_defect_is_a_typed_value_the_reader_returns() -> None:
    assert isinstance(_defect("{nope", split=CANARY_SPLIT), NotJson)
    assert _defect("[]", split=CANARY_SPLIT) == NotObject()
    assert _defect(json.dumps(_without("size")), split=CANARY_SPLIT) == MissingField(field="size")
    assert _defect(json.dumps(_manifest(size="1")), split=CANARY_SPLIT) == WrongFieldType(
        field="size", expected="integer"
    )
    assert _defect(json.dumps(_manifest(version=1)), split=CANARY_SPLIT) == WrongFieldType(
        field="version", expected="string"
    )


@pytest.mark.parametrize("text", HOSTILE_MANIFESTS, ids=["number-too-long", "nested-too-deep"])
def test_text_the_json_parser_cannot_finish_is_a_defect_the_reader_returns(text: str) -> None:
    assert isinstance(_defect(text, split=CANARY_SPLIT), NotJson)


def test_a_field_defect_outranks_a_wrong_split_as_it_does_for_golden() -> None:
    text = json.dumps({**_without("size"), "split": "canary"})

    assert _defect(text, split=GOLDEN_SPLIT) == MissingField(field="size")


def test_the_seal_holds_for_the_bytes_the_manifest_records_and_for_no_others() -> None:
    manifest = _read(json.dumps(_manifest()), split=GOLDEN_SPLIT)

    assert verify_seal(manifest, BODY)
    assert not verify_seal(manifest, BODY + "\n")


def test_the_seal_check_serves_a_golden_manifest_too() -> None:
    golden = _parse_manifest(json.dumps(_manifest()), topic=TOPIC)

    assert verify_seal(golden, BODY)


# --------------------------------------------------------------------------- #
# A key repeated in an object: read as ever by default, refused when the caller asks
# --------------------------------------------------------------------------- #


def _repeating(key: str, value: object) -> str:
    """A golden manifest's text whose last member repeats ``key`` with ``value``."""
    return json.dumps(_manifest())[:-1] + f", {json.dumps(key)}: {json.dumps(value)}}}"


def test_golden_reads_a_manifest_that_repeats_a_key_as_it_always_has_the_last_value_wins() -> None:
    text = _repeating("size", 7)

    assert _parse_manifest(text, topic=TOPIC).size == 7
    assert _read(text, split=GOLDEN_SPLIT).size == 7


def test_golden_loads_a_set_whose_manifest_repeats_a_key(tmp_path: Path) -> None:
    _plant(tmp_path, _repeating("version", "2026-07-16"))

    assert [record.id for record in load(LocalFSStore(tmp_path), TOPIC)] == ["g-1"]


def test_a_repeated_key_is_read_by_default_and_refused_with_the_switch_on() -> None:
    text = _repeating("size", 7)

    assert parse_json_object(text)["size"] == 7  # type: ignore[index]
    assert isinstance(parse_json_object(text, refuse_repeated_keys=True), NotJson)


def test_a_manifest_that_repeats_a_key_is_not_json_when_the_caller_refuses_repeats() -> None:
    read = read_set_manifest(_repeating("size", 7), split=GOLDEN_SPLIT, refuse_repeated_keys=True)

    assert isinstance(read, NotJson)


def test_a_repeat_inside_a_nested_object_is_refused_too() -> None:
    text = '{"outer": {"inner": 1, "inner": 2}}'

    assert parse_json_object(text) == {"outer": {"inner": 2}}
    assert isinstance(parse_json_object(text, refuse_repeated_keys=True), NotJson)


def test_the_refusal_of_a_repeated_key_holds_nothing_of_the_text() -> None:
    refused = parse_json_object('{"secretkey": 1, "secretkey": 2}', refuse_repeated_keys=True)

    assert isinstance(refused, NotJson)
    assert "secretkey" not in str(refused.cause)


def test_an_object_without_a_repeat_reads_the_same_with_the_switch_on_or_off() -> None:
    text = json.dumps(_manifest())

    assert parse_json_object(text, refuse_repeated_keys=True) == parse_json_object(text)
    assert read_set_manifest(text, split=GOLDEN_SPLIT, refuse_repeated_keys=True) == _read(
        text, split=GOLDEN_SPLIT
    )
