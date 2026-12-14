"""What a canary act lets out of its process (``evals.canary.output``): the seal and the closed values.

The seal is tested as hard on its restore as on its closure: after the span, whatever
happened inside it, logging, the warnings filters and both streams are what they were.
The closed values are held by a census over their annotated fields, which is itself shown
to name a bare string where one is put.
"""

import ast
import dataclasses
import logging
import os
import subprocess
import sys
import typing
import warnings
from collections.abc import Iterator
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Any, Literal, NewType

import pytest

from knotica.evals.canary import output
from knotica.evals.canary.output import (
    IDENTIFIERS,
    GenerationDone,
    GenerationSummary,
    PrincipalRef,
    Refused,
    RefusalReason,
    refusal_for_failure,
    sealed_channels,
)
from knotica.evals.canary.seal import (
    CommitSha,
    Digest,
    DropReason,
    Flag,
    Seed,
    StoppedBy,
)

LEVELS = (
    logging.DEBUG,
    logging.INFO,
    logging.WARNING,
    logging.ERROR,
    logging.CRITICAL,
    logging.CRITICAL + 10,
)
CHILD_WRITES_BOTH = "import sys; print('child-out'); print('child-err', file=sys.stderr)"
SECRET = "a question the failure's message quotes"


class _Handler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.NOTSET)
        self.seen: list[int] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.seen.append(record.levelno)


@pytest.fixture
def handler() -> Iterator[_Handler]:
    """A handler installed before any span, on the root and on a named logger."""
    catcher = _Handler()
    named = logging.getLogger("canary.output.probe")
    previous_level = named.level
    named.setLevel(logging.DEBUG)
    named.addHandler(catcher)
    yield catcher
    named.removeHandler(catcher)
    named.setLevel(previous_level)


# --- The seal: what it closes -----------------------------------------------------


def test_print_inside_the_span_reaches_no_stream_and_print_after_it_does(
    capfd: pytest.CaptureFixture[str],
) -> None:
    with sealed_channels():
        print("inside-out")
        print("inside-err", file=sys.stderr)
    print("after-out")
    print("after-err", file=sys.stderr)

    captured = capfd.readouterr()
    assert captured.out == "after-out\n"
    assert captured.err == "after-err\n"


def test_a_write_to_the_file_descriptors_reaches_the_sink_too(
    capfd: pytest.CaptureFixture[str],
) -> None:
    with sealed_channels():
        os.write(1, b"raw-out\n")
        os.write(2, b"raw-err\n")

    captured = capfd.readouterr()
    assert (captured.out, captured.err) == ("", "")


@pytest.mark.parametrize("level", LEVELS)
def test_logging_at_every_level_reaches_a_handler_installed_before_the_span(
    handler: _Handler, level: int
) -> None:
    with sealed_channels():
        logging.getLogger("canary.output.probe").log(level, SECRET)
        logging.getLogger().log(level, SECRET)

    assert handler.seen == []


def test_a_logger_with_no_handler_prints_nothing_through_the_last_resort(
    capfd: pytest.CaptureFixture[str],
) -> None:
    lonely = logging.getLogger("canary.output.lonely")
    lonely.propagate = False
    try:
        with sealed_channels():
            lonely.warning(SECRET)
            lonely.error(SECRET)
    finally:
        lonely.propagate = True

    captured = capfd.readouterr()
    assert (captured.out, captured.err) == ("", "")


def test_a_warning_inside_the_span_is_neither_recorded_nor_printed(
    capfd: pytest.CaptureFixture[str],
) -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with sealed_channels():
            warnings.warn(SECRET, UserWarning, stacklevel=1)
            warnings.warn(SECRET, DeprecationWarning, stacklevel=1)

    assert caught == []
    captured = capfd.readouterr()
    assert (captured.out, captured.err) == ("", "")


def test_a_warning_the_caller_turned_into_an_error_is_ignored_inside_the_span() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with sealed_channels():
            warnings.warn(SECRET, UserWarning, stacklevel=1)


def test_a_child_process_inheriting_the_streams_writes_to_the_sink(
    capfd: pytest.CaptureFixture[str],
) -> None:
    with sealed_channels():
        subprocess.run([sys.executable, "-c", CHILD_WRITES_BOTH], check=True)

    captured = capfd.readouterr()
    assert (captured.out, captured.err) == ("", "")


def test_a_child_process_after_the_span_reaches_the_real_streams_again(
    capfd: pytest.CaptureFixture[str],
) -> None:
    with sealed_channels():
        pass
    subprocess.run([sys.executable, "-c", CHILD_WRITES_BOTH], check=True)

    captured = capfd.readouterr()
    assert captured.out == "child-out\n"
    assert captured.err == "child-err\n"


def test_the_span_touches_no_environment_variable() -> None:
    before = dict(os.environ)
    with sealed_channels():
        inside = dict(os.environ)
    assert inside == before
    assert dict(os.environ) == before


# --- The seal: what it restores ---------------------------------------------------


class _State:
    """Everything the span changes, read in one place so the tests compare it whole."""

    def __init__(self) -> None:
        self.disable = logging.root.manager.disable
        self.root_level = logging.getLogger().level
        self.root_handlers = list(logging.getLogger().handlers)
        self.filters = list(warnings.filters)
        self.stdout = sys.stdout
        self.stderr = sys.stderr
        self.fd_targets = tuple(os.fstat(fd).st_ino for fd in (1, 2))

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _State) and vars(self) == vars(other)


def test_everything_is_restored_after_a_return() -> None:
    before = _State()

    with sealed_channels():
        print("inside")

    assert _State() == before


def test_everything_is_restored_after_an_exception() -> None:
    before = _State()

    with pytest.raises(ValueError):
        with sealed_channels():
            raise ValueError(SECRET)

    assert _State() == before


def test_everything_is_restored_after_an_interrupt() -> None:
    before = _State()

    with pytest.raises(KeyboardInterrupt):
        with sealed_channels():
            raise KeyboardInterrupt

    assert _State() == before


def test_a_disabled_level_the_caller_set_before_the_span_is_the_level_after_it() -> None:
    logging.disable(logging.INFO)
    try:
        with sealed_channels():
            pass
        assert logging.root.manager.disable == logging.INFO
    finally:
        logging.disable(logging.NOTSET)


def test_logging_and_streams_work_after_the_span_whatever_happened_inside(
    handler: _Handler, capfd: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(RuntimeError):
        with sealed_channels():
            logging.getLogger("canary.output.probe").error(SECRET)
            raise RuntimeError(SECRET)

    logging.getLogger("canary.output.probe").warning("after")
    print("after")
    assert handler.seen == [logging.WARNING]
    assert capfd.readouterr().out == "after\n"


def test_an_inner_span_leaves_the_outer_one_sealed(
    handler: _Handler, capfd: pytest.CaptureFixture[str]
) -> None:
    with sealed_channels():
        with sealed_channels():
            pass
        logging.getLogger("canary.output.probe").error(SECRET)
        print("still sealed")

    assert handler.seen == []
    assert capfd.readouterr().out == ""


# --- The closed values: the census ------------------------------------------------

_SCALARS: tuple[type, ...] = (int, float, bool, date, type(None))


def _output_values() -> tuple[type, ...]:
    return tuple(
        member
        for member in vars(output).values()
        if dataclasses.is_dataclass(member)
        and isinstance(member, type)
        and member.__module__ == output.__name__
    )


def _problems(annotation: object) -> list[str]:
    """What in an annotation could carry free text: a bare ``str`` or any type not declared closed."""
    origin = typing.get_origin(annotation)
    if origin is Literal:
        return []
    if origin is not None:
        arguments = [arg for arg in typing.get_args(annotation) if arg is not Ellipsis]
        return [problem for arg in arguments for problem in _problems(arg)]
    if annotation in IDENTIFIERS or annotation in _SCALARS or annotation in _output_values():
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


# --- The closed values: their invariants ------------------------------------------


def _summary(**changes: Any) -> GenerationSummary:
    fields: dict[str, Any] = {
        "principal": PrincipalRef(kind="human", id=output.PrincipalId("owner")),
        "corpus_ref": CommitSha("a" * 40),
        "seed": Seed("b" * 32),
        "seed_drawn": True,
        "size": 42,
        "candidates": 0,
        "accepted": 0,
        "dropped": 0,
        "by_reason": {reason: 0 for reason in DropReason},
        "coverage": {},
        "excluded_documents": (),
        "excluded_in_force": None,
        "flags": {flag: () for flag in Flag},
        "models": output.ModelPair(generator=output.ModelName("g"), reviewer=output.ModelName("r")),
        "stopped_by": StoppedBy.TARGET,
        "spent_usd": 0.0,
        "scrubbed": 0,
        "digest": Digest("c" * 64),
    }
    return GenerationSummary(**{**fields, **changes})


def test_a_summary_holds_every_reason_and_every_flag_even_at_zero() -> None:
    summary = _summary()
    assert set(summary.by_reason) == set(DropReason)
    assert set(summary.flags) == set(Flag)

    with pytest.raises(ValueError, match="every drop reason"):
        _summary(by_reason={DropReason.TRIVIAL: 1})
    with pytest.raises(ValueError, match="every flag"):
        _summary(flags={Flag.NEAR_DUPLICATE: ()})


def test_a_summary_cannot_be_changed_after_it_is_built() -> None:
    summary = _summary()

    with pytest.raises(dataclasses.FrozenInstanceError):
        summary.accepted = 5  # type: ignore[misc]
    with pytest.raises(TypeError):
        summary.by_reason[DropReason.TRIVIAL] = 5  # type: ignore[index]
    with pytest.raises(TypeError):
        summary.flags[Flag.NEAR_DUPLICATE] = ()  # type: ignore[index]


def test_a_principal_is_unknown_exactly_when_it_has_no_id() -> None:
    PrincipalRef(kind="unknown", id=None)
    PrincipalRef(kind="agent", id=output.PrincipalId("scribe"))

    with pytest.raises(ValueError, match="unknown"):
        PrincipalRef(kind="unknown", id=output.PrincipalId("x"))
    with pytest.raises(ValueError, match="needs an id"):
        PrincipalRef(kind="human", id=None)


def test_a_generation_done_carries_a_summary_and_a_path_and_nothing_else() -> None:
    assert [f.name for f in dataclasses.fields(GenerationDone)] == ["topic", "summary", "sheet"]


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
        "unknown-drop-id",
        "staging-unparseable",
        "failed",
        "interrupted",
    }


@pytest.mark.parametrize("text", [SECRET, "below-estimate", ""])
def test_a_refusal_cannot_be_built_from_text(text: str) -> None:
    with pytest.raises(TypeError, match="closed reason"):
        Refused(reason=text)  # type: ignore[arg-type]


def test_a_refusal_built_from_a_closed_reason_holds_numbers_and_identifiers() -> None:
    refusal = Refused(
        reason=RefusalReason.DIGEST_DIFFERS,
        ids=(Digest("a" * 64), Digest("b" * 64)),
        counts=(3,),
        usd=(0.5,),
        paths=(output.LocalPath("/vault/x/.knotica/canary/canary.review.md"),),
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


# --- The module ---------------------------------------------------------------------

_HEAVY_LIBRARIES = {"anthropic", "dspy", "litellm", "httpx", "httpcore", "openai"}


def _imported_modules(path: str) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(Path(path).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_the_module_imports_no_heavy_library() -> None:
    roots = {name.split(".")[0] for name in _imported_modules(output.__file__)}

    assert not roots & _HEAVY_LIBRARIES


def test_the_module_imports_nothing_of_knotica_but_the_seal() -> None:
    imported = _imported_modules(output.__file__)

    assert {name for name in imported if name.startswith("knotica")} == {
        "knotica.evals.canary.seal"
    }
