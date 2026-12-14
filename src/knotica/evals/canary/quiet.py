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

The act's result leaves through the closed values of :mod:`knotica.evals.canary.output`;
this module imports nothing of knotica.
"""

import logging
import os
import sys
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TextIO

_STANDARD_STREAM_DESCRIPTORS = (1, 2)
# `logging.disable` silences a level and every one below it; a level above any record's
# is what silences a custom one too.
_ABOVE_EVERY_LEVEL = sys.maxsize


@contextmanager
def sealed_channels() -> Iterator[None]:
    """Close every channel a library could print or log through, for the whole act.

    The streams are outermost, so they are released last. Nothing here catches: a failure
    propagates and the act's adapter maps it with
    :func:`knotica.evals.canary.output.refusal_for_failure`.
    """
    with _streams_to_sink(), _logging_closed(), _handlers_kept(), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield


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
def _streams_to_sink() -> Iterator[None]:
    # Flushed first, so text written before the span stays before it.
    sys.stdout.flush()
    sys.stderr.flush()
    with open(os.devnull, "w", encoding="utf-8") as sink:
        with _descriptors_on(sink.fileno()), _python_streams_on(sink):
            yield


@contextmanager
def _descriptors_on(target: int) -> Iterator[None]:
    """Point the two standard descriptors, which a child process inherits, at ``target``."""
    saved = {descriptor: os.dup(descriptor) for descriptor in _STANDARD_STREAM_DESCRIPTORS}
    try:
        for descriptor in saved:
            os.dup2(target, descriptor)
        yield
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
