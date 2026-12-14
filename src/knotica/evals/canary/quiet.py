"""The seal of a canary act's process channels: one span for the whole act.

A canary act reads source records and asks a model about them, so its libraries log, warn
and print text that must never reach a terminal, a log or a file. :func:`sealed_channels`
holds that by construction, not by a list of loggers: logging disabled above every level,
warnings ignored, the standard output and error (the Python streams and the two
descriptors a child process inherits) sent to a sink, each restored exactly on every
exit, a return, an exception or an interrupt. The log handlers the loggers had at the start
are the ones they have at the end: a library that configures logging inside the span (the
model vendor's client does, under its debug variable) leaves no handler bound to the sink.

What the span cannot close, as the specification states it: the routes the caller's
environment controls (the model endpoint's address, proxy settings, a key log file, the
temporary folder), a log handler installed by the interpreter's start-up files, a debugger
or tracer attached to the process, a later library version and the terminal's own record of
what was printed. The span touches no environment variable.

The span restores the streams when the act ends in order. An act that was interrupted, or that
ends with a worker thread still running, must not: the threads outlive the span and write to
whatever the streams are then, so the span hands the act's caller a :class:`Seal`, the two
descriptors the process had before the span, and the caller shows its result there and ends the
process inside the span, which stays closed over every thread until the process is gone.

The act's result leaves through the closed values of :mod:`knotica.evals.canary.output`;
this module imports nothing of knotica.
"""

import logging
import os
import sys
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TextIO

_STDOUT, _STDERR = 1, 2
_STANDARD_STREAM_DESCRIPTORS = (_STDOUT, _STDERR)
# `logging.disable` silences a level and every one below it; a level above any record's
# is what silences a custom one too.
_ABOVE_EVERY_LEVEL = sys.maxsize


@dataclass(frozen=True)
class Seal:
    """The process's real standard output and error while the span is closed, written to their own descriptors.

    Text written here goes where the process's streams went before the span, though every Python
    stream and both standard descriptors are on the sink; it is the one way out of a closed span.
    """

    stdout: TextIO
    stderr: TextIO

    def flush(self) -> None:
        self.stdout.flush()
        self.stderr.flush()


@contextmanager
def sealed_channels() -> Iterator[Seal]:
    """Close every channel a library could print or log through, for the whole act.

    The streams are outermost, so they are released last. Nothing here catches: a failure
    propagates and the act's adapter maps it with
    :func:`knotica.evals.canary.output.refusal_for_failure`.
    """
    with _streams_to_sink() as seal, _logging_closed(), _handlers_kept():
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            yield seal


@contextmanager
def _logging_closed() -> Iterator[None]:
    previous = logging.root.manager.disable
    logging.disable(_ABOVE_EVERY_LEVEL)
    try:
        yield
    finally:
        logging.disable(previous)


@contextmanager
def _handlers_kept() -> Iterator[None]:
    """Give every logger the handlers it had on entry; a logger made inside the span has none."""
    saved = {logger: logger.handlers[:] for logger in _all_loggers()}
    try:
        yield
    finally:
        for logger in _all_loggers():
            logger.handlers[:] = saved.get(logger, [])


def _all_loggers() -> list[logging.Logger]:
    named = logging.root.manager.loggerDict.values()
    return [logging.root, *(logger for logger in named if isinstance(logger, logging.Logger))]


@contextmanager
def _streams_to_sink() -> Iterator[Seal]:
    # Flushed first, so text written before the span stays before it.
    sys.stdout.flush()
    sys.stderr.flush()
    encodings = getattr(sys.stdout, "encoding", None), getattr(sys.stderr, "encoding", None)
    with open(os.devnull, "w", encoding="utf-8") as sink:
        with _descriptors_on(sink.fileno()) as saved, _python_streams_on(sink):
            out, err = (
                _text_on(saved[_STDOUT], encodings[0]),
                _text_on(saved[_STDERR], encodings[1]),
            )
            try:
                yield Seal(out, err)
            finally:
                out.close()
                err.close()


def _text_on(descriptor: int, encoding: str | None) -> TextIO:
    """A text stream over ``descriptor``, which stays open when the stream is closed."""
    return os.fdopen(descriptor, "w", encoding=encoding, errors="replace", closefd=False)


@contextmanager
def _descriptors_on(target: int) -> Iterator[dict[int, int]]:
    """Point the two standard descriptors, which a child process inherits, at ``target``.

    Yields the copy made of each, by descriptor: the way back to what each one was.
    """
    saved = {descriptor: os.dup(descriptor) for descriptor in _STANDARD_STREAM_DESCRIPTORS}
    try:
        for descriptor in saved:
            os.dup2(target, descriptor)
        yield saved
    finally:
        for descriptor, copy in saved.items():
            os.dup2(copy, descriptor)
            os.close(copy)


@contextmanager
def _python_streams_on(sink: TextIO) -> Iterator[None]:
    saved = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = sink
    try:
        yield
    finally:
        sys.stdout, sys.stderr = saved
