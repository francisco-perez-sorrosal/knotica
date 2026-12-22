"""CLI adapter -- the ``knotica`` console entry point and dispatch registry.

Thin by design: parses arguments, applies output conventions (stdout = data,
stderr = messages -- see :mod:`knotica.cli.common`), and delegates. Reads go
through ``knotica.core`` read functions (including the read-only ``VaultVcs``
state accessors that ``doctor``/``status`` use); mutations go ONLY through
``knotica.core.operations.*`` -- this package never performs vault mutations and
never imports ``core.lock``, and the sole writer of the vault is
``core.transaction`` (enforced by the import-boundary fitness test).

**Self-registration dispatch.** ``main`` builds the argparse parser, then for
each command name imports its module and calls ``module.configure(subparsers)``
(which adds that subcommand's parser + flags) and dispatches to
``module.run(args) -> int``. Each command lives in exactly one module, so a
later step fills one command without editing this file -- no shared-writer
race. Every command module exports the same two callables:

* ``configure(subparsers) -> ArgumentParser`` -- add the subcommand's parser.
* ``run(args) -> int`` -- execute and return the process exit code.

**Two levels, six lanes.** The top-level set is the six process lanes plus the
eight commands that belong to no lane. A lane module owns no behavior: it
re-parents its member command modules one level deeper via the same
``configure(subparsers)`` contract, which is depth-agnostic. Lane names come
from ``core.process_model``, so the CLI is a projection of the one declaration
the MCP dispatchers and the dashboard rails also project from.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterator, Sequence
from importlib import import_module
from importlib.metadata import version
from typing import NamedTuple, cast

from knotica.cli.common import (
    EXIT_ACCESS_DENIED,
    EXIT_ERROR,
    EXIT_MISUSE,
    CommandModule,
    principal_from_args,
)
from knotica.core import process_model
from knotica.core.access import SHIPPED_POLICY, AccessRequest, Policy, decide
from knotica.core.capabilities import (
    CANARY_EVALUATION_MODE,
    CANARY_FREEZE_MODE,
    CANARY_GENERATION_MODE,
    CANARY_MEASUREMENT_MODE,
    UNATTENDED_APPLY_MODE,
    WATCH_MODE,
    CommandUnit,
)

#: Registered top-level command names, in help-listing order. Each maps to a
#: ``knotica.cli.<name>`` module exporting ``configure`` and ``run``. The six
#: lane names are read from the process model rather than restated, so a lane
#: renamed there is renamed here.
COMMAND_NAMES: tuple[str, ...] = (
    "init",
    "desktop",
    "mcp",
    "status",
    "overview",
    "prompt",
    *process_model.LANES,
    "service",
    "vault",
)

#: Old top-level invocations, mapped to where they now live. Purely a
#: deprecation shim: ``main`` rewrites a matching argv prefix, warns on stderr,
#: and then parses the *new* invocation, so an old name behaves exactly like
#: the command it forwards to. Keys may be compound (``"compile promote"``)
#: because three moves flatten a group level away, which no same-level
#: ``aliases=`` and no shim *parser* can express; the longest matching prefix
#: wins. Nothing here is registered as a parser, so the help surface is clean
#: from day one and the whole table is deletable in one commit.
DEPRECATED_TOP_LEVEL: dict[str, tuple[str, ...]] = {
    "compile promote": ("improve", "promote"),
    "datasets bootstrap-train": ("improve", "bootstrap-train"),
    "datasets freeze": ("improve", "freeze"),
    "gapfill discover": ("fill", "discover"),
    "eval": ("improve", "eval"),
    "loop": ("improve", "loop"),
    "compile": ("improve", "compile"),
    "datasets": ("improve",),
    "gapfill": ("fill",),
    "doctor": ("tend", "doctor"),
    "okf": ("tend", "okf"),
    "migrate": ("tend", "migrate"),
    "guillotine": ("tend", "guillotine"),
}

_LONGEST_DEPRECATED_KEY = max(len(key.split()) for key in DEPRECATED_TOP_LEVEL)

#: The namespace attribute that carries the invoked command's path, stamped on every
#: parser of the tree (``"improve loop"``); the deepest parser the user reached wins.
COMMAND_PATH_DEST = "command_path"

#: The command whose mode flags each select a different act, and the flags in
#: ``--set-baseline``-style spelling. The mode is the one flag given, or the watch.
LOOP_COMMAND = "improve loop"
LOOP_MODE_FLAGS: tuple[str, ...] = (
    "--once",
    "--set-baseline",
    "--baseline-policy",
    "--rebaseline",
    "--mark-observed",
    "--adopt-band",
    "--autonomy",
)
#: The command whose ``--repeats`` flag makes it a different act: a measurement that bills
#: several evaluations, which is a unit of its own (``--confirm-usd`` alone is a misuse).
EVAL_COMMAND = "improve eval"
REPEATS_MODE_FLAG = "--repeats"
#: The flags that make ``improve eval`` the canary's generation, evaluation or measurement, and
#: ``improve freeze`` the canary's freeze: each is a unit of its own whatever else the invocation carries.
FREEZE_COMMAND = "improve freeze"
CANARY_FLAG = "--canary"
BOOTSTRAP_FLAG = "--bootstrap"
#: The hidden flag that replaces a pass's evaluation with a reading the caller supplies. It
#: names the unit whatever mode flag it travels with: it is checked before them.
SUPPLIED_READING_FLAG = "--fake-scalar"
#: The command that prints the unattended repair's plan, and applies it with ``--apply``.
UNATTENDED_COMMAND = "tend doctor unattended"
APPLY_FLAG = "--apply"


class ModeRow(NamedTuple):
    """One way a moded command becomes a unit: the flags that must all be given, and the mode."""

    command: str
    flags: tuple[str, ...]
    mode: str


#: How a moded command's mode is chosen: the first row whose command is the invoked one and
#: whose flags are all given wins, so a row that needs more flags, or names a more specific act,
#: goes ahead of the row it would otherwise hide. The order is the contract.
MODE_SELECTION: tuple[ModeRow, ...] = (
    ModeRow(EVAL_COMMAND, (CANARY_FLAG, REPEATS_MODE_FLAG), CANARY_MEASUREMENT_MODE),
    ModeRow(EVAL_COMMAND, (CANARY_FLAG, BOOTSTRAP_FLAG), CANARY_GENERATION_MODE),
    ModeRow(EVAL_COMMAND, (CANARY_FLAG,), CANARY_EVALUATION_MODE),
    ModeRow(EVAL_COMMAND, (REPEATS_MODE_FLAG,), REPEATS_MODE_FLAG),
    ModeRow(FREEZE_COMMAND, (CANARY_FLAG,), CANARY_FREEZE_MODE),
    ModeRow(LOOP_COMMAND, (SUPPLIED_READING_FLAG,), SUPPLIED_READING_FLAG),
    *(ModeRow(LOOP_COMMAND, (flag,), flag) for flag in LOOP_MODE_FLAGS),
    ModeRow(UNATTENDED_COMMAND, (APPLY_FLAG,), UNATTENDED_APPLY_MODE),
)


def main(argv: list[str] | None = None, *, policy: Policy = SHIPPED_POLICY) -> int:
    """Parse arguments, decide access, and dispatch to the selected command's ``run``.

    Returns the command's exit code. With no subcommand, prints help to stderr
    and returns ``EXIT_MISUSE``; a stub command raising ``NotImplementedError``
    is reported cleanly on stderr as ``EXIT_ERROR``. A command the declared
    principal may not run is refused here, before its module is entered, with
    one line on stderr and ``EXIT_ACCESS_DENIED``. ``policy`` exists so a test
    can put another in force; the console script never passes one.
    """
    parser, modules = build_parser()
    args = parser.parse_args(_resolve_deprecated(sys.argv[1:] if argv is None else list(argv)))

    if args.command is None:
        parser.print_help(sys.stderr)
        return EXIT_MISUSE

    refusal = decide(_access_request(args), policy)
    if refusal is not None:
        print(refusal.command_line(), file=sys.stderr)
        return EXIT_ACCESS_DENIED

    try:
        return modules[args.command].run(args)
    except NotImplementedError as not_ready:
        print(f"knotica: {not_ready}", file=sys.stderr)
        return EXIT_ERROR


def build_parser() -> tuple[argparse.ArgumentParser, dict[str, CommandModule]]:
    """Build the whole parser tree, every parser stamped with its command path.

    Returns the root parser and the module that runs each top-level command.
    """
    parser = argparse.ArgumentParser(
        prog="knotica",
        description="AI-maintained, compounding knowledge wiki -- deterministic CLI surface.",
    )
    parser.add_argument("--version", action="version", version=f"knotica {version('knotica')}")
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")

    modules = _register_commands(subparsers)
    parser.format_help = lambda: _format_top_level_help(subparsers)  # type: ignore[method-assign]
    for path, command_parser in walk_commands(parser):
        command_parser.set_defaults(**{COMMAND_PATH_DEST: path})
    return parser, modules


def walk_commands(
    parser: argparse.ArgumentParser, prefix: str = ""
) -> Iterator[tuple[str, argparse.ArgumentParser]]:
    """Every command parser beneath ``parser``, each with its path (``"tend okf check"``).

    Groups are yielded before their members: a bare group is a command of its own.
    """
    for action in parser._actions:  # noqa: SLF001 -- argparse exposes no public accessor for sub-parsers
        if not isinstance(action, argparse._SubParsersAction):  # noqa: SLF001
            continue
        for name, command_parser in action.choices.items():
            path = f"{prefix} {name}".strip()
            yield path, command_parser
            yield from walk_commands(command_parser, path)


def command_unit(args: argparse.Namespace) -> CommandUnit:
    """The unit a parsed invocation asks for: its command, plus its mode for a moded command."""
    command: str = getattr(args, COMMAND_PATH_DEST)
    for row in MODE_SELECTION:
        if row.command == command and all(_mode_flag_given(args, flag) for flag in row.flags):
            return CommandUnit(command, row.mode)
    return CommandUnit(command, WATCH_MODE) if command == LOOP_COMMAND else CommandUnit(command)


def _access_request(args: argparse.Namespace) -> AccessRequest:
    """The call to decide: the unit, the declared principal (exit 2 if malformed), and where."""
    return AccessRequest(
        command_unit(args),
        principal_from_args(args),
        str(getattr(args, "vault", None) or ""),
        getattr(args, "topic", None) or "",
    )


def _mode_flag_given(args: argparse.Namespace, flag: str) -> bool:
    """Whether a mode flag was given; a value of ``0.0`` is a value, so it is not a truthiness test."""
    value = getattr(args, flag.removeprefix("--").replace("-", "_"))
    return value is not None and value is not False


def _resolve_deprecated(argv: list[str]) -> list[str]:
    """Rewrite a deprecated invocation to its new location, warning on stderr.

    The warning goes to stderr and *only* stderr: a ``--json`` consumer piping
    the command, and the SessionStart hook that captures a command's output
    with ``2>&1``, must both keep seeing exactly what the target command
    prints. Returns ``argv`` unchanged when nothing matches.
    """
    if not argv or argv[0].startswith("-"):
        return argv
    for length in range(min(len(argv), _LONGEST_DEPRECATED_KEY), 0, -1):
        old = " ".join(argv[:length])
        target = DEPRECATED_TOP_LEVEL.get(old)
        if target is None:
            continue
        new = " ".join(target)
        print(
            f"knotica: '{old}' has moved. Run: knotica {new}. "
            "The old name still works and will be removed in a future release.",
            file=sys.stderr,
        )
        if length == 1:
            _hint_compound_form(old, argv[length:])
        return [*target, *argv[length:]]
    return argv


def _hint_compound_form(matched: str, rest: list[str]) -> None:
    """Point at the compound rewrite when a flag hid it from prefix matching.

    ``knotica compile --quiet promote ...`` matches only the single-token key
    ``compile`` (the flag breaks the two-word prefix), rewrites to a form with
    no ``promote`` beneath it, and argparse then rejects the leftover token.
    The matcher cannot skip flags safely -- a token after ``--topic`` is a
    value, not a subcommand -- so instead of guessing, name the command the
    user probably meant. stderr only, like every other message here.
    """
    for key, target in DEPRECATED_TOP_LEVEL.items():
        first, _, second = key.partition(" ")
        if first == matched and second and second in rest:
            print(
                f"knotica: if you meant '{key}', its new home is: knotica {' '.join(target)}",
                file=sys.stderr,
            )


#: A handful of real, current-form invocations shown before the two groups
#: (clig.dev: users read examples before prose). Each must resolve through the
#: live registry -- there is no hand-invented syntax here. Deliberately picked
#: to avoid every ``DEPRECATED_TOP_LEVEL`` first token (``doctor``, ``loop``,
#: ``compile``, ...): those verbs kept their name when they moved under a
#: lane, so a `--help`-scan for a leaked shim cannot tell a legitimate nested
#: example (``knotica tend doctor``) apart from the deprecated bare form
#: (``knotica doctor``) by substring alone.
_HELP_EXAMPLES: tuple[tuple[str, str], ...] = (
    ("knotica home", "what needs you, across every topic"),
    ("knotica fill discover --topic <t>", "turn a diagnosed gap into fetched sources"),
    ("knotica status --nudge", "the session-start inbox, on demand"),
)


def _format_top_level_help(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> str:
    """Render ``knotica --help``: an EXAMPLES block, then two labelled groups.

    Hick's Law asks for chunking, not a flat 14-item list. The two groups --
    the six process lanes and the eight setup/primitive commands -- are derived
    from ``process_model.LANES`` and ``COMMAND_NAMES``, never hand-listed, so a
    lane renamed at the declaration is renamed here with no edit. Per-command
    one-liners are pulled from each subparser's own ``help=`` text (the same
    string argparse would otherwise print), not duplicated by hand.
    """
    summaries = {action.dest: action.help or "" for action in subparsers._choices_actions}  # noqa: SLF001 -- argparse exposes no public per-choice accessor
    setup_names = [name for name in COMMAND_NAMES if name not in process_model.LANES]

    lines = [
        "knotica -- a compounding, AI-maintained knowledge wiki",
        "",
        "EXAMPLES",
    ]
    example_width = max(len(invocation) for invocation, _ in _HELP_EXAMPLES)
    for invocation, description in _HELP_EXAMPLES:
        lines.append(f"  {invocation.ljust(example_width)}   {description}")

    lines += ["", "LANES"]
    lines += _format_help_group(process_model.LANES, summaries)

    lines += ["", "SETUP / PRIMITIVES"]
    lines += _format_help_group(setup_names, summaries)

    lines += ["", "Run `knotica <command> --help` for details."]
    return "\n".join(lines) + "\n"


def _format_help_group(names: Sequence[str], summaries: dict[str, str]) -> list[str]:
    """Render one indented ``name  summary`` block, names aligned to the widest."""
    name_width = max(len(name) for name in names)
    return [f"  {name.ljust(name_width)}   {summaries.get(name, '')}" for name in names]


def _register_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> dict[str, CommandModule]:
    """Import each command module and let it register its own subparser.

    ``import_module`` returns an untyped ``ModuleType``; the ``cast`` here is
    the single, justified site asserting every ``knotica.cli.<name>`` module
    satisfies the ``configure``/``run`` contract (the docstring-documented
    self-registration convention) -- callers downstream then get a properly
    typed ``run(args) -> int`` instead of ``Any``.
    """
    modules: dict[str, CommandModule] = {}
    for name in COMMAND_NAMES:
        module = cast(CommandModule, import_module(f"knotica.cli.{name}"))
        module.configure(subparsers)
        modules[name] = module
    return modules
