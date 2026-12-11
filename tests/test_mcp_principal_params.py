"""The MCP declaration parameters and the per-call resolver that parses them once."""

from __future__ import annotations

from typing import Annotated, Any, get_args, get_origin

import pytest

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.principal import Principal
from knotica.mcp_server import envelope, tool_params
from knotica.mcp_server.vault_ctx import resolve_principal

ALIASES = (
    tool_params.PrincipalKind,
    tool_params.PrincipalId,
    tool_params.PrincipalSurface,
)


def _description_of(alias: Any) -> str:
    assert get_origin(alias) is Annotated
    field = get_args(alias)[1]
    return str(field.description)


@pytest.mark.parametrize(
    ("kind", "principal_id", "surface", "expected"),
    [
        ("", "", "", Principal("human", "owner", "mcp")),
        ("", "", "mcp", Principal("human", "owner", "mcp")),
        ("", "", "dashboard", Principal("human", "owner", "dashboard")),
        ("human", "", "", Principal("human", "owner", "mcp")),
        ("human", "ana", "", Principal("human", "ana", "mcp")),
        ("agent", "worker-1", "", Principal("agent", "worker-1", "mcp")),
        ("gate", "candidate.gate", "", Principal("gate", "candidate.gate", "mcp")),
        ("policy", "loop", "dashboard", Principal("policy", "loop", "dashboard")),
    ],
)
def test_resolver_maps_every_valid_declaration_to_its_principal(
    kind: str, principal_id: str, surface: str, expected: Principal
) -> None:
    assert resolve_principal(kind, principal_id, surface) == expected


@pytest.mark.parametrize("surface", ["cli", "loop", "Dashboard", "web"])
def test_resolver_refuses_a_surface_outside_mcp_and_dashboard_naming_it(surface: str) -> None:
    with pytest.raises(KnoticaError) as raised:
        resolve_principal("", "", surface)

    assert raised.value.code is ErrorCode.INVALID_ARGUMENT
    assert repr(surface) in raised.value.message


@pytest.mark.parametrize(
    ("kind", "principal_id", "offender"),
    [
        ("robot", "x", "robot"),
        ("HUMAN", "", "HUMAN"),
        ("agent", "", "agent"),
        ("gate", "", "gate"),
        ("policy", "", "policy"),
        ("", "stray-id", "stray-id"),
        ("agent", "has space", "has space"),
        ("agent", "x" * 65, "x" * 65),
        ("agent", "line\nTrailer: forged", "line\\nTrailer: forged"),
    ],
)
def test_resolver_refuses_an_invalid_declaration_naming_the_offending_value(
    kind: str, principal_id: str, offender: str
) -> None:
    with pytest.raises(KnoticaError) as raised:
        resolve_principal(kind, principal_id, "")

    assert raised.value.code is ErrorCode.INVALID_ARGUMENT
    assert offender in raised.value.message


def test_a_refused_declaration_renders_as_the_house_error_envelope() -> None:
    with pytest.raises(KnoticaError) as raised:
        resolve_principal("robot", "x", "")

    result = envelope.error_envelope(raised.value)

    assert result.isError is True
    error = result.structuredContent["error"]  # type: ignore[index]
    assert set(error) == {"code", "message", "fix", "retryable"}
    assert error["code"] == "INVALID_ARGUMENT"
    assert "robot" in error["message"]
    assert error["retryable"] is False


def test_one_call_declaration_leaves_no_state_for_the_next_call() -> None:
    resolve_principal("agent", "worker-1", "")

    assert resolve_principal("", "", "") == Principal("human", "owner", "mcp")


@pytest.mark.parametrize("alias", ALIASES)
def test_every_declaration_alias_is_a_plain_str_so_the_house_validator_answers(
    alias: Any,
) -> None:
    assert get_args(alias)[0] is str


@pytest.mark.parametrize("alias", ALIASES)
def test_every_declaration_alias_tells_a_caller_to_leave_it_empty_to_record_the_owner(
    alias: Any,
) -> None:
    description = _description_of(alias)

    assert "empty" in description.lower()
    assert "owner" in description.lower()


def test_the_kind_and_id_aliases_share_one_description_so_neither_drifts_from_the_other() -> None:
    assert _description_of(tool_params.PrincipalKind) == _description_of(tool_params.PrincipalId)


def test_the_surface_description_names_the_dashboard_and_never_sends_a_caller_to_agent() -> None:
    description = _description_of(tool_params.PrincipalSurface)

    assert "`dashboard`" in description
    assert "agent" not in description.lower()
    assert description != _description_of(tool_params.PrincipalKind)


def test_the_description_tells_workers_and_scripts_to_set_agent_with_an_id() -> None:
    assert "`agent` with an id" in _description_of(tool_params.PrincipalKind)
