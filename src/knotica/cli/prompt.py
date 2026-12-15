"""``knotica prompt <op>`` -- render a vault-resolved operation prompt body.

The output *is* the payload: the resolved prompt body (markdown) goes straight
to stdout. This subcommand and the MCP ``prompts/get`` handler share the one
resolver ``core.prompts.get_prompt`` (single source of truth), so the two
surfaces serve byte-identical bodies -- the vault ``prompts/`` files are
simultaneously the alias UX surface and the self-improvement substrate.

``--source``/``--question``/``--verdict`` mirror the per-operation MCP prompt
arguments; like that handler, they are surface parity for the client's own
substitution -- only ``--topic`` steers resolution (the body's topic-inference
policy resolves the rest). Config is resolved fresh per invocation, and ``--vault`` names
the configured vault whose prompt is rendered (default: the configured default vault), so a
handoff that names a vault follows that vault's protocol. Unconfigured prints the shared
message to stderr and exits 3, as does a vault that does not resolve (its own message names
it); a malformed vault surfaces the resolver's typed fault as an error.
"""

from __future__ import annotations

import argparse

from knotica.cli.common import (
    EXIT_ERROR,
    EXIT_SUCCESS,
    common_parent,
    console_from_args,
    vault_not_ready,
)
from knotica.core.config import diagnose
from knotica.core.errors import KnoticaError
from knotica.core.prompts import OPERATIONS, get_prompt

__all__ = ["configure", "run"]


def configure(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register the ``prompt`` subcommand and its flags."""
    parser = subparsers.add_parser(
        "prompt",
        parents=[common_parent()],
        help="render a vault-resolved operation prompt body",
        description="Render an operation prompt body to stdout (the alias source of truth).",
    )
    parser.add_argument("operation", choices=OPERATIONS, help="operation prompt to render")
    parser.add_argument("--topic", default="", help="topic whose override to prefer (else root)")
    parser.add_argument(
        "--vault",
        metavar="NAME",
        help="a configured vault's name (default: the configured default vault)",
    )
    parser.add_argument("--source", help="source hint (parity with the MCP ingest prompt)")
    parser.add_argument("--question", help="question hint (parity with the MCP query prompt)")
    parser.add_argument("--verdict", help="verdict hint (parity with the MCP curate prompt)")
    return parser


def run(args: argparse.Namespace) -> int:
    """Resolve config fresh, render the body to stdout, or fail per the contract."""
    console = console_from_args(args)
    # A slash command passes an unset argument as "", as it does for --topic: that names no vault.
    vault = args.vault or None
    try:
        resolved = get_prompt(args.operation, args.topic, vault=vault)
    except KnoticaError as error:
        console.error(error.message)
        console.error(f"To fix: {error.fix}")
        return EXIT_ERROR

    if not resolved.configured:
        return vault_not_ready(console, diagnose(vault=vault), named=vault is not None)

    console.data(resolved.body)
    return EXIT_SUCCESS
