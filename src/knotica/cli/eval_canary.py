"""``knotica improve eval --canary`` -- the command-line flow of the acts on a topic's canary.

``--canary`` is the one flag that hands an evaluation to this module: ``improve eval`` calls
:func:`run` first, before it resolves a vault or looks at any other flag, so a canary run
can never fall through into the golden bootstrap or the repeat measurement. The flag is
registered here by :func:`add_canary_flags`; the canary has no flag of its own beyond it yet.

Only generation (``--canary --bootstrap``) is an act of this command so far, and it is not
built: :func:`run` says so and exits 1 through the stub path of ``main``. A ``--canary``
without ``--bootstrap`` is refused as misuse (exit 2) until the canary has a second act.
"""

from __future__ import annotations

import argparse

from knotica.cli.common import EXIT_MISUSE, Console

__all__ = ["add_canary_flags", "interim_refusal", "run"]


def add_canary_flags(parser: argparse.ArgumentParser) -> None:
    """Add ``--canary`` to the evaluation's parser; with it unset, the command is unchanged."""
    parser.add_argument(
        "--canary",
        action="store_true",
        help=(
            "act on the topic's canary instead of its golden set (default: off); "
            "see the reference for what each combination does"
        ),
    )


def interim_refusal(args: argparse.Namespace) -> str | None:
    """Why a ``--canary`` run is refused as misuse, or ``None`` when it asks for a known act."""
    if not args.bootstrap:
        return (
            "--canary needs --bootstrap: generating a canary is the only act on it "
            "this command offers so far."
        )
    return None


def run(console: Console, args: argparse.Namespace) -> int:
    """Refuse a misused ``--canary``, or stop at the act that is not built; the exit status."""
    if (problem := interim_refusal(args)) is not None:
        console.error(problem)
        return EXIT_MISUSE
    raise NotImplementedError(
        "generating a canary (improve eval --canary --bootstrap) is not built yet"
    )
