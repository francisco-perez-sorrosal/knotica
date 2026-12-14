"""The seal of a canary act's channels (``evals.canary.quiet``): what it closes and what it restores.

The seal is tested as hard on its restore as on its closure: after the span, whatever
happened inside it, logging, the warnings filters and both streams are what they were.
"""

import logging
import os
import subprocess
import sys
import warnings
from collections.abc import Iterator

import pytest

from knotica.evals.canary.quiet import sealed_channels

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


# --- The handlers the span found are the handlers after it -----------------------------


def test_a_library_that_configures_logging_inside_the_span_leaves_no_handler_behind() -> None:
    before = list(logging.root.handlers)

    with sealed_channels():
        logging.basicConfig(level=logging.DEBUG, force=True)
        assert logging.root.handlers != before

    assert list(logging.root.handlers) == before


def test_no_logging_error_follows_a_span_in_which_a_library_configured_logging() -> None:
    """A fresh interpreter, as the command line runs: the library's own records come after the span."""
    child = (
        "import logging\n"
        "from knotica.evals.canary.quiet import sealed_channels\n"
        "with sealed_channels():\n"
        "    logging.basicConfig(level=logging.DEBUG)\n"
        "logging.getLogger('library.after.the.span').error('after the span')\n"
    )

    run = subprocess.run([sys.executable, "-c", child], capture_output=True, text=True, check=False)

    assert run.returncode == 0
    assert "Logging error" not in run.stderr and "closed file" not in run.stderr


def test_a_handler_the_caller_had_before_the_span_is_the_one_it_has_after_it(
    handler: _Handler,
) -> None:
    named = logging.getLogger("canary.output.probe")
    before = list(named.handlers), list(logging.root.handlers)

    with sealed_channels():
        named.addHandler(logging.NullHandler())
        logging.root.addHandler(logging.NullHandler())
        logging.getLogger("a.logger.first.made.inside.the.span").addHandler(logging.NullHandler())

    assert (list(named.handlers), list(logging.root.handlers)) == before
    assert logging.getLogger("a.logger.first.made.inside.the.span").handlers == []
