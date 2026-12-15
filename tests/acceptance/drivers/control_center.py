"""Reach the cross-vault overview on its surfaces, and read what a call left behind.

Bound to the names the specification fixes: ``vault`` with ``action`` ``overview`` over
MCP (in process, and over the real stdio transport with the server started as a client
starts it, as a child process), and ``knotica overview`` (with ``--json``) on the command
line, run as a child with the test's own home and configuration. The answer's one
top-level field is ``vaults``. Until the action and the command exist, every reader here
fails on the refusal or the exit status the base gives, which names what is missing.

The table is read as the specification lays it out: a topic's line, and under the line of a
topic that has signals an indented line beginning with the word ``needs``, continued at the
same indent. Any other command (``knotica prompt``, ``knotica diagnose``) runs the same way.

A configuration is written here from a list of vaults, each a name and a path (or no
path at all), with a default that may name any of them or none.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from drivers.diagnostics import (
    STDIO_CALL_SECONDS,
    STDIO_SESSION_SECONDS,
    StdioReply,
    _stdio_reply,
    child_environment,
    knotica_command,
)
from drivers.entry_points import Declaration, McpClient, McpResult, _data
from drivers.evaluations import CliRun
from support.vault import run_git

OVERVIEW = {"action": "overview"}

# ---------------------------------------------------------------------------
# The configuration
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Configured:
    """One table of ``config.toml``: a vault's name and its path, or ``None`` for no path."""

    name: str
    path: Path | str | None


def write_config(config: Path, vaults: Sequence[Configured], default: str) -> None:
    """Replace the test's configuration with ``vaults``, in that order, and ``default``."""
    lines = ["schema_version = 1", f'default_vault = "{default}"', ""]
    for vault in vaults:
        lines.append(f"[vaults.{vault.name}]")
        if vault.path is not None:
            lines.append(f'path = "{vault.path}"')
        lines.append("")
    config.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# Over MCP, in process
# ---------------------------------------------------------------------------


def overview_over_mcp(declaration: Declaration | None = None) -> McpResult:
    return McpClient().call("vault", dict(OVERVIEW), declaration)


def overview() -> dict[str, Any]:
    """The answer of a call that must succeed."""
    result = overview_over_mcp()
    assert not result.is_error, result.payload
    return dict(_data(result.payload))


def entries() -> dict[str, dict[str, Any]]:
    """Each vault's entry, keyed by its name."""
    return {entry["name"]: entry for entry in overview()["vaults"]}


def entry(name: str) -> dict[str, Any]:
    found = entries()
    assert name in found, sorted(found)
    return found[name]


def topic_rows(vault_name: str) -> dict[str, dict[str, Any]]:
    """The rows of one read vault's ``topics``, keyed by topic name."""
    read = entry(vault_name)
    assert read.get("status") == "read", read
    return {row["name"]: row for row in read["topics"]}


def topic_row(vault_name: str, topic: str) -> dict[str, Any]:
    rows = topic_rows(vault_name)
    assert topic in rows, sorted(rows)
    return rows[topic]


def error_code(result: McpResult) -> str | None:
    if not result.is_error or not isinstance(result.payload, dict):
        return None
    error = result.payload.get("error", {})
    return error.get("code") if isinstance(error, dict) else None


def any_call(tool: str, arguments: dict[str, Any]) -> McpResult:
    """A call whose failure may be bare text, as an uncaught error of the operating system is."""
    from support.dispatch import build_full_server, call_tool, safe_payload

    result = call_tool(build_full_server(), tool, arguments)
    return McpResult(bool(getattr(result, "isError", False)), safe_payload(result))


def vault_call(action: str, **arguments: Any) -> McpResult:
    """Any other action of ``vault`` (``list``, ``status``, ``use``)."""
    return any_call("vault", {"action": action, **arguments})


def wiki_status(view: str, vault: str = "", **arguments: Any) -> McpResult:
    request: dict[str, Any] = {"view": view, **arguments}
    if vault:
        request["vault"] = vault
    return any_call("wiki_status", request)


def metrics_band(vault: str, topic: str) -> dict[str, Any]:
    """The ``band`` object ``metrics_read`` answers for the topic of that vault."""
    result = McpClient().call("improve", {"action": "metrics_read", "topic": topic, "vault": vault})
    assert not result.is_error, result.payload
    return dict(_data(result.payload)["band"])


# ---------------------------------------------------------------------------
# Over MCP's stdio transport: the server as a child, one session
# ---------------------------------------------------------------------------


def over_stdio(
    requests: Sequence[tuple[str, dict[str, Any]]],
    workdir: Path,
    environment: Mapping[str, str] | None = None,
) -> list[StdioReply]:
    """Start ``knotica mcp`` as a child speaking stdio and make ``requests`` in one session.

    The child runs in ``workdir`` with ``environment`` (by default the test's own home and
    configuration); what it writes to standard error lands beside ``workdir``.
    """
    import anyio

    env = dict(environment) if environment is not None else child_environment(workdir)
    replies: list[StdioReply] = []
    try:
        anyio.run(_session, requests, workdir, env, replies)
    except Exception as error:  # the session closed under the client, or ran out of time
        reason = f"the session ended: {error!r}"
        replies += [StdioReply(None, None, True, reason)] * (len(requests) - len(replies))
    return replies


async def _session(
    requests: Sequence[tuple[str, dict[str, Any]]],
    workdir: Path,
    env: dict[str, str],
    replies: list[StdioReply],
) -> None:
    from datetime import timedelta

    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    command, *arguments = knotica_command()
    server = StdioServerParameters(
        command=command, args=[*arguments, "mcp"], env=env, cwd=str(workdir)
    )
    timeout = timedelta(seconds=STDIO_CALL_SECONDS)
    log_path = workdir.parent / f"{workdir.name}-server-stderr.log"
    with log_path.open("w", encoding="utf-8") as log:
        with anyio.fail_after(STDIO_SESSION_SECONDS):
            async with stdio_client(server, errlog=log) as (read, write):
                async with ClientSession(read, write, read_timeout_seconds=timeout) as session:
                    await session.initialize()
                    for tool, args in requests:
                        replies.append(await _stdio_reply(session, tool, args))


def overview_request() -> tuple[str, dict[str, Any]]:
    return "vault", dict(OVERVIEW)


def stdio_answer(reply: StdioReply) -> dict[str, Any]:
    assert reply.failure is None and not reply.is_error, reply
    return dict(_data(reply.structured))


def stdio_error(reply: StdioReply) -> dict[str, Any]:
    """The error a refused call answered, or an empty mapping when it was not refused."""
    if reply.failure is not None or not reply.is_error:
        return {}
    payload = reply.structured
    if payload is None and reply.text is not None:
        try:
            payload = json.loads(reply.text)
        except json.JSONDecodeError:
            return {}
    error = payload.get("error", {}) if isinstance(payload, dict) else {}
    return error if isinstance(error, dict) else {}


def stdio_error_code(reply: StdioReply) -> str | None:
    return stdio_error(reply).get("code")


# ---------------------------------------------------------------------------
# The command line, as a child process
# ---------------------------------------------------------------------------


def overview_from_cli(
    *flags: str,
    declaration: Declaration | None = None,
    environment: Mapping[str, str] | None = None,
) -> CliRun:
    """``knotica overview <flags>`` in a child with the test's home (or ``environment``)."""
    declared: list[str] = []
    if declaration is not None and declaration.kind is not None:
        declared += ["--principal-kind", declaration.kind]
    if declaration is not None and declaration.principal_id is not None:
        declared += ["--principal-id", declaration.principal_id]
    completed = subprocess.run(
        [*knotica_command(), "overview", *flags, *declared],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="backslashreplace",
        env=dict(environment) if environment is not None else child_environment(),
        timeout=180,
    )
    return CliRun(completed.returncode, completed.stdout, completed.stderr)


def eighty_columns() -> dict[str, str]:
    """The test's environment for a child, on a terminal of 80 columns."""
    return {**child_environment(), "COLUMNS": "80"}


def topic_line_at(lines: Sequence[str], topic: str) -> int:
    """The index of the first line of a table naming ``topic`` as a word of its own."""
    named = re.compile(rf"(?<![\w-]){re.escape(topic)}(?![\w-])")
    found = next((i for i, line in enumerate(lines) if named.search(line)), None)
    assert found is not None, f"no line of the table names {topic}:\n" + "\n".join(lines)
    return found


def needs_lines(table: str, topic: str) -> list[str]:
    """The lines under ``topic``'s line that name its signals: the first, indented deeper
    than the topic's line, begins with the word ``needs``; each further one sits at that
    same indent. Empty when the line under the topic's is no such line."""
    lines = table.splitlines()
    at = topic_line_at(lines, topic)
    under = lines[at + 1 :]
    if not under or not _starts_with_needs(under[0]) or _indent(under[0]) <= _indent(lines[at]):
        return []
    block = [under[0]]
    for line in under[1:]:
        if not line.strip() or _indent(line) != _indent(block[0]) or _starts_with_needs(line):
            break
        block.append(line)
    return block


def kinds_named(block: Sequence[str]) -> list[str]:
    """The words a ``needs`` block names after ``needs``, separators and wrapping dropped."""
    words = [w for w in re.split(r"[\s,;:]+", " ".join(block)) if w]
    assert words[:1] == ["needs"], block
    return words[1:]


def _starts_with_needs(line: str) -> bool:
    return re.match(r"needs\b", line.strip()) is not None


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def knotica_from_cli(*args: str) -> CliRun:
    """``knotica <args>`` in a child with the test's own home and configuration."""
    completed = subprocess.run(
        [*knotica_command(), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="backslashreplace",
        env=child_environment(),
        timeout=180,
    )
    return CliRun(completed.returncode, completed.stdout, completed.stderr)


@dataclass(frozen=True)
class HelpEntry:
    flag: str
    text: str


def overview_help() -> tuple[int, list[HelpEntry]]:
    """The command's help: its exit status and one entry per option, wrapped lines joined."""
    run = overview_from_cli("--help")
    found: list[HelpEntry] = []
    for line in run.stdout.splitlines():
        stripped = line.strip()
        if line.startswith("  -"):
            invocation, _, inline = stripped.partition("  ")
            found.append(HelpEntry(invocation.split(",")[-1].split()[0], inline.strip()))
        elif found and line.startswith("    ") and stripped:
            last = found[-1]
            found[-1] = HelpEntry(last.flag, f"{last.text} {stripped}".strip())
    return run.exit_code, found


def isolated_child_environment(config: Path, home: Path, temp: Path) -> dict[str, str]:
    """A child's environment whose home and temporary folder are ``home`` and ``temp``.

    The configuration is reached through ``KNOTICA_CONFIG`` alone, so a home the test
    leaves empty can show whether a call wrote anything under it.
    """
    env = {**os.environ, "NO_COLOR": "1"}
    env.update(
        {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "KNOTICA_CONFIG": str(config),
            "TMPDIR": str(temp),
            "TEMP": str(temp),
            "TMP": str(temp),
        }
    )
    return env


# ---------------------------------------------------------------------------
# What a call left behind
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Footprint:
    """Everything a read could change in one vault: its files, its refs, head and index."""

    files: dict[str, str]
    refs: str
    head: str
    index: str
    worktrees: str


def footprint(vault: Path) -> Footprint:
    index = vault / ".git" / "index"
    return Footprint(
        files=_digests(vault, skip_git=True),
        refs=run_git(vault, "for-each-ref", "--format=%(refname) %(objectname)"),
        head=run_git(vault, "rev-parse", "HEAD").strip(),
        index=hashlib.sha256(index.read_bytes()).hexdigest() if index.exists() else "",
        worktrees=run_git(vault, "worktree", "list", "--porcelain"),
    )


def everything_under(folder: Path) -> list[str]:
    """Every entry under ``folder``, files and folders alike, as paths relative to it."""
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*"))


def _digests(root: Path, *, skip_git: bool) -> dict[str, str]:
    digests: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if skip_git and relative.parts[0] == ".git":
            continue
        if path.is_file() and not path.is_symlink():
            digests[str(relative)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return digests


# ---------------------------------------------------------------------------
# Walking an answer
# ---------------------------------------------------------------------------


def keys_by_place(answer: Any, place: str = "") -> set[tuple[str, str]]:
    """Every (place, key) pair of an answer, a place naming the field it sits under.

    A list's items share the list's place, so the places read ``vaults``,
    ``vaults.topics``, ``vaults.topics.signals`` and so on. The ``band`` object is not
    walked: it is held field for field to what ``metrics_read`` answers.
    """
    found: set[tuple[str, str]] = set()
    if isinstance(answer, dict):
        for key, value in answer.items():
            found.add((place, key))
            if key != "band":
                found |= keys_by_place(value, f"{place}.{key}".lstrip("."))
    elif isinstance(answer, list):
        for item in answer:
            found |= keys_by_place(item, place)
    return found


def answer_text(answer: Any) -> str:
    return json.dumps(answer, ensure_ascii=False)
