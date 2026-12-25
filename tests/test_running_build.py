"""A running server names the build it holds: in its handshake and in the vault status.

A server keeps the code it loaded when its process started, so what it reports is
taken once at that moment and never read again. Coroutines are driven from sync
bodies via ``anyio.run``, as in the other server tests.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import anyio
import pytest

from knotica.mcp_server import running_build
from knotica.mcp_server import server as server_mod
from knotica.mcp_server import tools_dispatch_vault as vd
from knotica.mcp_server.envelope import SERVER_BUILD_META_KEY
from knotica.mcp_server.running_build import RUNNING_BUILD, UNKNOWN_VERSION

_UTC_TO_THE_SECOND = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


async def _handshake(server: Any) -> Any:
    from mcp.shared.memory import create_connected_server_and_client_session

    async with create_connected_server_and_client_session(server) as session:
        return await session.initialize()


# ---------------------------------------------------------------------------
# What a process says about itself
# ---------------------------------------------------------------------------


def test_the_running_build_is_the_installed_version_and_a_utc_start() -> None:
    assert RUNNING_BUILD.version == version("knotica")
    assert _UTC_TO_THE_SECOND.match(RUNNING_BUILD.started_at)


def test_a_package_without_installed_metadata_reads_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(_distribution: str) -> str:
        raise PackageNotFoundError("knotica")

    monkeypatch.setattr(running_build, "version", missing)

    assert running_build._installed_version() == UNKNOWN_VERSION


# ---------------------------------------------------------------------------
# The handshake
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("build", [server_mod.build_server, server_mod.build_http_server])
def test_the_handshake_names_knoticas_version_not_the_sdks(build: Callable[[], Any]) -> None:
    answer = anyio.run(_handshake, build())

    assert answer.serverInfo.name == "knotica"
    assert answer.serverInfo.version == RUNNING_BUILD.version
    assert answer.serverInfo.version != version("mcp")


# ---------------------------------------------------------------------------
# The vault status
# ---------------------------------------------------------------------------


def test_status_names_the_running_build(vault_config: Path) -> None:
    payload = vd._status_payload()

    assert payload["server"] == {
        "version": RUNNING_BUILD.version,
        "started_at": RUNNING_BUILD.started_at,
    }


def test_status_names_the_running_build_on_an_unconfigured_host(unconfigured_env: Path) -> None:
    payload = vd._status_payload()

    assert payload["server"]["version"] == RUNNING_BUILD.version


def test_status_keeps_the_loaded_version_when_the_installation_changes(
    vault_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An upgrade in place changes what is installed, never what this process holds.
    monkeypatch.setattr(running_build, "version", lambda _distribution: "99.0.0")

    assert vd._status_payload()["server"]["version"] == RUNNING_BUILD.version


# ---------------------------------------------------------------------------
# Every tool result
# ---------------------------------------------------------------------------


async def _call(server: Any, name: str, arguments: dict[str, str]) -> Any:
    from mcp.shared.memory import create_connected_server_and_client_session

    async with create_connected_server_and_client_session(server) as session:
        await session.initialize()
        return await session.call_tool(name, arguments)


def test_a_tool_result_names_the_running_build_beside_its_payload(vault_config: Path) -> None:
    result = anyio.run(_call, server_mod.build_server(), "vault", {"action": "list"})

    assert result.isError is False
    assert result.meta == {SERVER_BUILD_META_KEY: RUNNING_BUILD.as_payload()}
    assert "server" not in result.structuredContent, "the build rides beside the payload"


def test_a_refused_call_names_the_running_build_too(vault_config: Path) -> None:
    result = anyio.run(_call, server_mod.build_server(), "vault", {"action": "no-such-action"})

    assert result.isError is True
    assert result.meta == {SERVER_BUILD_META_KEY: RUNNING_BUILD.as_payload()}
