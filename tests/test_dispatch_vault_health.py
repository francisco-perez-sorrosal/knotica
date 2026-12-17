"""Validation-path suite for the `vault_health` dispatcher.

The dispatcher lives in `mcp_server/tools_dispatch_vault_health.py`
(`register_dispatch_vault_health_tools`) and wraps `doctor_run`,
`doctor_repair`, `okf_check`, `okf_repair`, `vault_lint`, and
`vault_metadata_tree` from `mcp_server/tools_vault.py`, and carries the plan
and the apply of the unattended repair.

Equivalence-vs-deprecated-alias coverage was removed once the deprecated flat
tools were deleted from the server -- there is no longer a second surface to
compare against. Only the dispatcher's own validation behavior is covered
here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from support.dispatch import (
    build_dispatch_server,
    call_tool,
    list_tools,
    payload_of,
    rendered_error_text,
)
from support.vault import run_git

VALID_ACTIONS = {
    "doctor",
    "repair",
    "okf_check",
    "okf_repair",
    "lint",
    "metadata_tree",
    "unattended",
}
PLAN_KEYS = {"scenario", "plan_id", "commits", "actions", "left"}


def _dispatch_server() -> object:
    from knotica.mcp_server.tools_dispatch_vault_health import (
        register_dispatch_vault_health_tools,
    )

    return build_dispatch_server(register_dispatch_vault_health_tools)


def test_vault_health_dispatcher_registers_a_single_tool_documenting_every_action() -> None:
    server = _dispatch_server()
    tools = {tool.name: tool for tool in list_tools(server)}
    assert "vault_health" in tools
    rendered = f"{tools['vault_health'].description or ''} {tools['vault_health'].inputSchema}"
    missing = sorted(a for a in VALID_ACTIONS if a not in rendered)
    assert not missing, f"actions absent from tool docs/schema: {missing}"


def test_unknown_action_is_rejected_naming_every_valid_action(vault_config: Path) -> None:
    result = call_tool(_dispatch_server(), "vault_health", {"action": "explode"})
    assert result.isError
    text = rendered_error_text(result)
    assert "INVALID_ARGUMENT" in text
    missing = sorted(a for a in VALID_ACTIONS if a not in text)
    assert not missing, f"error text does not name actions: {missing}"


def test_the_unattended_action_without_a_plan_id_answers_the_plan_and_writes_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = run_git(template_vault, "rev-parse", "HEAD")

    result = call_tool(_dispatch_server(), "vault_health", {"action": "unattended"})

    assert not result.isError, payload_of(result)
    assert PLAN_KEYS <= set(payload_of(result))
    assert run_git(template_vault, "rev-parse", "HEAD") == before


def test_a_blank_plan_id_is_no_plan_id(vault_config: Path) -> None:
    result = call_tool(
        _dispatch_server(), "vault_health", {"action": "unattended", "plan_id": "  "}
    )

    assert not result.isError, payload_of(result)
    assert PLAN_KEYS <= set(payload_of(result))


def test_an_apply_whose_plan_id_is_not_the_plan_is_refused_and_changes_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = run_git(template_vault, "rev-parse", "HEAD")

    result = call_tool(
        _dispatch_server(), "vault_health", {"action": "unattended", "plan_id": "not-the-plan"}
    )

    assert result.isError
    assert "INVALID_ARGUMENT" in rendered_error_text(result)
    assert run_git(template_vault, "rev-parse", "HEAD") == before


def test_an_apply_declaring_an_agent_is_refused_below_the_edge_too(vault_config: Path) -> None:
    arguments = {
        "action": "unattended",
        "plan_id": "not-the-plan",
        "principal_kind": "agent",
        "principal_id": "worker-1",
    }

    result = call_tool(_dispatch_server(), "vault_health", arguments)

    assert result.isError
    assert "ACCESS_DENIED" in rendered_error_text(result)


def test_an_apply_that_stopped_answers_is_error_true_with_its_error_and_what_it_did(
    vault_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from knotica.core.errors import ErrorCode, KnoticaError
    from knotica.mcp_server import tools_dispatch_vault_health

    stopped = {
        **KnoticaError(ErrorCode.GIT_ERROR, "stopped at move_branch").envelope(),
        "scenario": "undo",
        "plan_id": "p1",
        "done": [{"kind": "bundle"}],
        "bundle": "knotica/bundles/a.bundle",
    }

    def apply(*_: Any, **__: Any) -> dict[str, Any]:
        return stopped

    monkeypatch.setattr(tools_dispatch_vault_health, "apply_unattended", apply)

    result = call_tool(
        _dispatch_server(),
        "vault_health",
        {
            "action": "unattended",
            "plan_id": "p1",
            "principal_kind": "human",
            "principal_id": "owner",
        },
    )

    assert result.isError
    assert payload_of(result) == stopped
