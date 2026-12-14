"""What a canary act lets out of its process (``evals.canary.output``): the closed values.

The closed values, those of ``output`` and the summary's types, are held by a census over
their annotated fields, which is itself shown to name a bare string where one is put. The
seal is ``test_canary_quiet.py``; the summary types' invariants, ``test_canary_summary.py``.
"""

import ast
import dataclasses
import typing
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Literal, NewType

import pytest

from knotica.core.records.canary import Decided, Unarmed
from knotica.evals.canary import look_output, look_tables, output, quiet, summary
from knotica.evals.canary.output import (
    IDENTIFIERS,
    GenerationDone,
    LocalPath,
    Refused,
    RefusalReason,
    refusal_for_failure,
)
from knotica.evals.canary.seal import Digest

SECRET = "a question the failure's message quotes"


# --- The closed values: the census ------------------------------------------------

_SCALARS: tuple[type, ...] = (int, float, bool, date, datetime, type(None))
#: A look's recorded decision: its one string, a commit reference, is closed by its record's own check.
_CLOSED_BY_THEIR_RECORD: tuple[type, ...] = (Unarmed, Decided)


def _output_values() -> tuple[type, ...]:
    """Every dataclass the modules define: the output values, a look's, and the summary's types."""
    return tuple(
        member
        for module in (output, look_output, summary)
        for member in vars(module).values()
        if dataclasses.is_dataclass(member)
        and isinstance(member, type)
        and member.__module__ == module.__name__
    )


def _problems(annotation: object) -> list[str]:
    """What in an annotation could carry free text: a bare ``str`` or any type not declared closed."""
    origin = typing.get_origin(annotation)
    if origin is Literal:
        return []
    if origin is not None:
        arguments = [arg for arg in typing.get_args(annotation) if arg is not Ellipsis]
        return [problem for arg in arguments for problem in _problems(arg)]
    closed = (*_SCALARS, *_CLOSED_BY_THEIR_RECORD, *_output_values())
    if annotation in IDENTIFIERS or annotation in closed:
        return []
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return []
    return [getattr(annotation, "__name__", repr(annotation))]


def bare_fields(classes: tuple[type, ...]) -> list[str]:
    """``Class.field`` for each field of each class whose annotation is not closed."""
    named: list[str] = []
    for cls in classes:
        hints = typing.get_type_hints(cls)
        for field in dataclasses.fields(cls):
            if _problems(hints[field.name]):
                named.append(f"{cls.__name__}.{field.name}")
    return named


def test_every_output_value_is_found_and_the_census_finds_it_closed() -> None:
    found = {cls.__name__ for cls in _output_values()}
    assert {
        "GenerationPreview",
        "GenerationDone",
        "FreezePreview",
        "Frozen",
        "FreezeFinished",
        "Refused",
        "GenerationSummary",
        "LookPreview",
        "LookRecorded",
        "MeasurementPreview",
        "MeasurementRecorded",
    } <= found
    assert bare_fields(_output_values()) == []


def test_the_census_names_a_bare_string_field_put_on_a_copy_of_an_output_value() -> None:
    probe = dataclasses.make_dataclass(
        "Refused",
        [("message", str), ("where", tuple[str, ...]), ("by_name", dict[str, int])],
        bases=(Refused,),
        frozen=True,
        kw_only=True,
    )

    assert bare_fields((probe,)) == ["Refused.message", "Refused.where", "Refused.by_name"]


def test_the_census_names_a_string_newtype_nobody_declared_closed() -> None:
    free = NewType("free", str)
    probe = dataclasses.make_dataclass(
        "Probe", [("note", free), ("note_or_none", free | None)], frozen=True
    )

    assert bare_fields((probe,)) == ["Probe.note", "Probe.note_or_none"]


def test_the_census_reaches_a_nested_value_and_a_string_inside_a_mapping_of_one() -> None:
    inner = dataclasses.make_dataclass("Inner", [("text", str)], frozen=True)
    outer = dataclasses.make_dataclass("Outer", [("rows", tuple[inner, ...])], frozen=True)  # type: ignore[valid-type]

    assert bare_fields((outer,)) == ["Outer.rows"]


def test_a_generation_done_carries_a_summary_a_path_and_the_vault_and_nothing_else() -> None:
    assert [f.name for f in dataclasses.fields(GenerationDone)] == [
        "topic",
        "summary",
        "sheet",
        "confirmed_usd",
        "unreadable_canary",
        "vault",
    ]


# --- The closed values: refusals and exceptions -----------------------------------


def test_the_refusal_reasons_are_the_closed_set_the_acts_name() -> None:
    assert {reason.value for reason in RefusalReason} == {
        "below-estimate",
        "unpriced-model",
        "unknown-document",
        "commit-off-line",
        "branch-not-default",
        "no-staging-file",
        "digest-differs",
        "fewer-accepted-than-size",
        "disjointness",
        "canary-unloadable",
        "unknown-drop-id",
        "staging-unparseable",
        "unknown-ref",
        "no-credential",
        "ignore-rule",
        "unstorable-set",
        "no-canary",
        "records-missing",
        "commit-failed",
        "failed",
        "failed-nothing-billed",
        "interrupted",
        "malformed-drop-id",
        "canary-changed",
    }


@pytest.mark.parametrize("text", [SECRET, "below-estimate", ""])
def test_a_refusal_cannot_be_built_from_text(text: str) -> None:
    with pytest.raises(TypeError, match="closed reason"):
        Refused(reason=text)  # type: ignore[arg-type]


def test_a_refusal_built_from_a_closed_reason_holds_numbers_and_identifiers() -> None:
    refusal = Refused(
        reason=RefusalReason.DIGEST_DIFFERS,
        ids=(Digest("a" * 64), Digest("b" * 64)),
        paths=(LocalPath("/vault/x/.knotica/canary/canary.review.md"),),
    )
    assert refusal.reason is RefusalReason.DIGEST_DIFFERS


class _HostileMessage(Exception):
    """An exception whose text is a question and whose ``str`` must never be called."""

    def __str__(self) -> str:
        raise AssertionError("an exception's text was read")


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (ValueError(SECRET), RefusalReason.FAILED),
        (_HostileMessage(SECRET), RefusalReason.FAILED),
        (KeyError(SECRET), RefusalReason.FAILED),
        (KeyboardInterrupt(), RefusalReason.INTERRUPTED),
    ],
)
def test_an_exception_is_mapped_to_a_closed_reason_without_its_text(
    failure: BaseException, reason: RefusalReason
) -> None:
    refusal = refusal_for_failure(failure)

    assert refusal == Refused(reason=reason)
    assert SECRET not in repr(refusal)
    assert SECRET not in repr(dataclasses.asdict(refusal))


# --- The modules ---------------------------------------------------------------------

_HEAVY_LIBRARIES = {"anthropic", "dspy", "litellm", "httpx", "httpcore", "openai"}
_SEAL = "knotica.evals.canary.seal"
_SUMMARY = "knotica.evals.canary.summary"
_TABLES = "knotica.evals.canary.tables"
_REFUSALS = "knotica.evals.canary.refusals"
_LOOK_OUTPUT = "knotica.evals.canary.look_output"
_LOOK_TABLES = "knotica.evals.canary.look_tables"
_ALARM_TABLES = "knotica.evals.canary.alarm_tables"
_TABLES_OF_A_LOOK = {
    "knotica.core.comparison",
    "knotica.core.records.canary",
    _ALARM_TABLES,
    _LOOK_OUTPUT,
    _TABLES,
}
#: What each module of the act's output may import of knotica, and nothing more.
_KNOTICA_IMPORTS = [
    (output, {_SEAL, _SUMMARY, _TABLES, _REFUSALS, _LOOK_OUTPUT, _LOOK_TABLES, _ALARM_TABLES}),
    (
        look_output,
        {
            _ALARM_TABLES,
            "knotica.core.band",
            "knotica.core.records.canary",
            "knotica.core.records.canary_measurement",
            _REFUSALS,
            _SEAL,
            _SUMMARY,
        },
    ),
    (look_tables, _TABLES_OF_A_LOOK),
    (summary, {_SEAL}),
    (quiet, set()),
]


def _imported_modules(path: str) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(Path(path).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


@pytest.mark.parametrize(
    "module", [output, look_output, look_tables, summary, quiet], ids=lambda m: m.__name__
)
def test_the_module_imports_no_heavy_library(module: object) -> None:
    roots = {name.split(".")[0] for name in _imported_modules(module.__file__)}  # type: ignore[attr-defined]

    assert not roots & _HEAVY_LIBRARIES


@pytest.mark.parametrize(
    ("module", "allowed"), _KNOTICA_IMPORTS, ids=lambda p: getattr(p, "__name__", "")
)
def test_a_module_imports_of_knotica_only_what_it_is_built_on(
    module: object, allowed: set[str]
) -> None:
    imported = _imported_modules(module.__file__)  # type: ignore[attr-defined]

    assert {name for name in imported if name.startswith("knotica")} == allowed
