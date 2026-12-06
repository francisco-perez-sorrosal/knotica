"""The shared command-line principal declaration: the two flags and the one resolver.

``common_parent`` carries ``--principal-kind``/``--principal-id`` for every command,
and ``principal_from_args`` turns them into a ``Principal`` once, at the edge. The
parse rules themselves are pinned in ``test_principal.py``; here only the wiring is.
"""

from __future__ import annotations

import argparse

import pytest

from knotica.cli.common import EXIT_MISUSE, common_parent, principal_from_args
from knotica.core.principal import Principal


def _parser() -> argparse.ArgumentParser:
    """A top-level command ``cmd`` with a nested ``sub``, wired as the real CLI wires them."""
    root = argparse.ArgumentParser(prog="knotica")
    commands = root.add_subparsers(dest="command")
    cmd = commands.add_parser("cmd", parents=[common_parent()])
    nested = cmd.add_subparsers(dest="nested_command")
    nested.add_parser("sub", parents=[common_parent(nested=True)])
    return root


def test_a_top_level_command_declares_nobody_by_default() -> None:
    args = _parser().parse_args(["cmd"])

    assert (args.principal_kind, args.principal_id) == ("", "")


def test_a_nested_command_accepts_the_flags_after_its_name() -> None:
    args = _parser().parse_args(
        ["cmd", "sub", "--principal-kind", "agent", "--principal-id", "worker-1"]
    )

    assert (args.principal_kind, args.principal_id) == ("agent", "worker-1")


def test_a_flag_given_before_the_nested_name_is_not_overwritten_by_the_default() -> None:
    args = _parser().parse_args(
        ["cmd", "--principal-kind", "agent", "--principal-id", "worker-1", "sub"]
    )

    assert (args.principal_kind, args.principal_id) == ("agent", "worker-1")


def test_a_nested_command_with_no_flag_inherits_the_empty_declaration() -> None:
    args = _parser().parse_args(["cmd", "sub"])

    assert (args.principal_kind, args.principal_id) == ("", "")


@pytest.mark.parametrize(
    ("kind", "principal_id", "expected"),
    [
        pytest.param(
            "", "", Principal("human", "owner", "cli"), id="nothing-declared-is-the-owner"
        ),
        pytest.param(
            "human", "", Principal("human", "owner", "cli"), id="a-bare-human-is-the-owner"
        ),
        pytest.param(
            "human", "ada", Principal("human", "ada", "cli"), id="a-named-human-is-recorded"
        ),
        pytest.param(
            "agent", "worker-1", Principal("agent", "worker-1", "cli"), id="an-agent-is-recorded"
        ),
        pytest.param("gate", "ci", Principal("gate", "ci", "cli"), id="a-gate-is-recorded"),
        pytest.param("policy", "nightly", Principal("policy", "nightly", "cli"), id="a-policy"),
    ],
)
def test_the_resolver_turns_the_flags_into_a_principal(
    kind: str, principal_id: str, expected: Principal
) -> None:
    args = argparse.Namespace(principal_kind=kind, principal_id=principal_id)

    assert principal_from_args(args) == expected


def test_the_resolver_treats_a_namespace_without_the_flags_as_no_declaration() -> None:
    assert principal_from_args(argparse.Namespace()) == Principal("human", "owner", "cli")


def test_the_resolver_records_the_surface_it_is_given() -> None:
    args = argparse.Namespace(principal_kind="", principal_id="")

    assert principal_from_args(args, surface="dashboard").surface == "dashboard"


@pytest.mark.parametrize(
    ("kind", "principal_id", "offending"),
    [
        pytest.param("robot", "worker-1", "robot", id="kind-outside-the-allowed-set"),
        pytest.param("agent", "two words", "two words", id="id-with-a-space"),
        pytest.param("agent", "", "agent", id="agent-without-an-id"),
        pytest.param("", "worker-1", "worker-1", id="id-without-a-kind"),
    ],
)
def test_an_invalid_declaration_exits_with_misuse_naming_the_value(
    kind: str, principal_id: str, offending: str, capsys: pytest.CaptureFixture[str]
) -> None:
    args = argparse.Namespace(principal_kind=kind, principal_id=principal_id)

    with pytest.raises(SystemExit) as raised:
        principal_from_args(args)

    captured = capsys.readouterr()
    assert raised.value.code == EXIT_MISUSE
    assert offending in captured.err
    assert captured.out == ""


def test_the_help_says_to_leave_the_flags_empty_and_that_empty_records_the_owner(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        _parser().parse_args(["cmd", "--help"])

    help_text = " ".join(capsys.readouterr().out.split())
    for flag in ("--principal-kind", "--principal-id"):
        assert flag in help_text
    assert "empty" in help_text
    assert "owner" in help_text


def test_a_declaration_typed_before_a_lane_member_name_survives_the_lane_re_parenting() -> None:
    from knotica.cli import _register_commands

    root = argparse.ArgumentParser(prog="knotica")
    _register_commands(root.add_subparsers(dest="command"))

    args = root.parse_args(
        ["improve", "--principal-kind", "agent", "--principal-id", "w", "loop", "--topic", "t"]
    )

    assert (args.principal_kind, args.principal_id) == ("agent", "w")
