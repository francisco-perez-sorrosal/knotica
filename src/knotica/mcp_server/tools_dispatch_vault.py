"""Operator dispatcher ``vault`` -- which vaults this machine has, and which covers a question.

``list``, ``overview`` and ``status`` read the configuration and the vaults; ``use`` and ``add``
change only the configuration; ``create`` scaffolds a new vault and registers it. The charter's
read and act, the catalog's build and creation, and the coverage check are routed to
:mod:`knotica.mcp_server.tools_dispatch_vault_catalog`, which holds their answers. Because the
configuration is resolved *fresh on every tool call*, ``action=use`` takes effect immediately for
every subsequent call -- no server restart.

The honest "which KB am I on, and is anything wrong?" surface lives in
``action=status``: it reports the *live* resolved active vault, all configured
vaults, headless-LLM readiness (deps + credential mode), and a misconfig list --
so the model answers from ground truth rather than assuming.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult

from knotica.core import config_write, vault_scaffold
from knotica.core.config import (
    ConfigProblem,
    ConfigState,
    ResolvedVault,
    VaultProblem,
    config_file_path,
    configured_vaults,
    diagnose,
    list_vaults,
    listing_of,
)
from knotica.core.errors import ErrorCode, KnoticaError, NotConfiguredCause
from knotica.core.overview import render_overview
from knotica.core.overview_read import read_overview
from knotica.core.principal import Principal
from knotica.evals.llm import API_KEY_ENV_VAR, OAUTH_TOKEN_ENV_VAR
from knotica.mcp_server import envelope, tool_params
from knotica.mcp_server import tools_dispatch_vault_catalog as catalog_acts
from knotica.mcp_server.dispatch_telemetry import record_rejected_action
from knotica.mcp_server.running_build import RUNNING_BUILD
from knotica.mcp_server.vault_ctx import resolve_principal

__all__ = ["register_dispatch_vault_tools"]

ToolResult = CallToolResult

_DISPATCHER = "vault"
_ACTIONS = (
    "list",
    "overview",
    "status",
    "coverage",
    "charter_read",
    "charter",
    "catalog_build",
    "catalog_create",
    "use",
    "add",
    "create",
)

_VaultAction = Annotated[
    str,
    tool_params.grounded(
        "Which vault operation to run; see this tool's description for each.",
        _ACTIONS,
    ),
]

_VaultName = Annotated[
    str,
    tool_params.grounded(
        "Configured vault name to act on. Required by use, add, create, charter and "
        "charter_read; for catalog_create, the name to register the new catalog under. "
        "Optional for status; ignored by 'list' and 'overview', and by catalog_build and coverage.",
    ),
]

_VaultPath = Annotated[
    str,
    tool_params.grounded(
        "Filesystem path of a vault's folder. Required by add (an existing vault), create "
        "(a new vault) and catalog_create (a folder that does not exist yet, or an empty one).",
    ),
]

_VaultMode = Annotated[
    str,
    tool_params.grounded(
        "For charter, catalog_create and catalog_build: 'dry-run' (the default) answers what "
        "the act would do and writes nothing; 'apply' does it once, or is refused while any "
        "problem stands.",
        ("dry-run", "apply"),
    ),
]

_MakeDefault = Annotated[
    bool,
    tool_params.grounded(
        "Also make this vault the configured default_vault; false is the default, "
        "which registers it without switching.",
    ),
]

_VAULT_DISPATCH_DESCRIPTION = (
    "Which knowledge bases (vaults) this machine has, what each covers, and which one a "
    "question belongs to. action=coverage answers, for a question, the vaults and topics whose "
    "catalog descriptions cover it or are close, how well and the next act: open the covering "
    "topic, or search the home or nearest vault it names first and answer only from its pages; "
    "when no topic covers it, it holds a gap report ready to offer if no vault is near or that "
    "search does not answer. Call it before opening any vault. It is a read: no model, nothing "
    "billed, nothing written, and with no catalog built it says so. action=status reports the "
    "LIVE active vault, every configured vault, headless-LLM readiness and a misconfig list: "
    "never assume the active vault, it is resolved per call. action=list returns the configured "
    "vaults, which is default and which is the catalog. action=overview answers every "
    "configured vault in one read: name, default, managed (connected, stale or standalone with "
    "a managed_reason; the catalog itself is managed=catalog), status read or unavailable (with "
    "a reason), last_activity, attention and topics, each topic with its score, band, trend "
    "and signals; never compare, rank or total two scores. action=charter_read reads one vault's "
    "charter (name required). action=charter drafts a vault's charter (kind, summary, covers, "
    "leaves_out, owner_words) and with mode=apply commits it: a person's act, dry run first. "
    "action=catalog_build regenerates the catalog from every vault's charter and index, one "
    "commit, none when nothing changed (dry run first). action=catalog_create creates and "
    "registers the catalog: a person's act, once per machine. action=use switches the active "
    "vault (name required). action=add registers an EXISTING vault (name and path). "
    "action=create scaffolds a NEW, BARE vault and registers it: ASK the user for its path, "
    "name and optional first topic first. Writes only through charter, catalog_build, "
    "catalog_create and create; use and add change only config.toml. To act inside a vault, "
    "pass vault=<name> to the lane tools."
)


def register_dispatch_vault_tools(mcp: FastMCP) -> None:
    """Register the ``vault`` operator dispatcher on ``mcp``."""

    @mcp.tool(name="vault", description=_VAULT_DISPATCH_DESCRIPTION)
    def vault(
        action: _VaultAction,
        name: _VaultName = "",
        path: _VaultPath = "",
        make_default: _MakeDefault = False,
        topic: tool_params.Topic = "",
        mode: _VaultMode = "dry-run",
        charter: catalog_acts.VaultCharterDraft = None,  # type: ignore[assignment]
        question: tool_params.Question = "",
        principal_kind: tool_params.PrincipalKind = "",
        principal_id: tool_params.PrincipalId = "",
        principal_surface: tool_params.PrincipalSurface = "",
    ) -> ToolResult:
        try:
            payload = _dispatch(
                action,
                name=name,
                path=path,
                make_default=make_default,
                topic=topic,
                mode=mode,
                charter=charter,
                question=question,
                declaration=(principal_kind, principal_id, principal_surface),
            )
        except KnoticaError as error:
            return envelope.error_envelope(error)
        return envelope.success_result(payload)


def _dispatch(  # noqa: PLR0911, PLR0913 -- one route per action; the tool's whole argument set
    action: str,
    *,
    name: str,
    path: str,
    make_default: bool,
    topic: str,
    declaration: tuple[str, str, str],
    mode: str = "dry-run",
    charter: dict[str, Any] | None = None,
    question: str = "",
) -> dict[str, Any]:
    cleaned_action = _validate_action(action)
    if cleaned_action == "list":
        return _list_payload()
    if cleaned_action == "overview":
        return _overview_payload()
    if cleaned_action == "status":
        return _status_payload()
    if cleaned_action == "coverage":
        return catalog_acts.coverage_payload(question)
    if cleaned_action == "charter_read":
        return catalog_acts.charter_read_payload(name)
    if cleaned_action == "charter":
        return catalog_acts.charter_payload(name, mode, charter, resolve_principal(*declaration))
    if cleaned_action == "catalog_build":
        return catalog_acts.catalog_build_payload(name, path, mode, resolve_principal(*declaration))
    if cleaned_action == "catalog_create":
        return catalog_acts.catalog_create_payload(
            name, path, mode, resolve_principal(*declaration)
        )
    if cleaned_action == "use":
        return _use_payload(name)
    if cleaned_action == "create":
        return _create_payload(name, path, topic, make_default, resolve_principal(*declaration))
    return _add_payload(name, path, make_default)


def _list_payload() -> dict[str, Any]:
    listing = list_vaults()
    return envelope.read_ok(
        {
            "default_vault": listing["default_vault"],
            "catalog_vault": listing["catalog_vault"],
            "vaults": listing["vaults"],
        }
    )


def _overview_payload() -> dict[str, Any]:
    overview = read_overview()
    if isinstance(overview, ConfigProblem):
        raise _no_vault_configured(overview.detail, overview.kind)
    if not overview.vaults:
        raise _no_vault_configured(
            f"Config file {config_file_path()} names no vault.", NotConfiguredCause.NO_VAULT
        )
    return envelope.read_ok(render_overview(overview))


def _no_vault_configured(detail: str, cause: NotConfiguredCause) -> KnoticaError:
    return KnoticaError(code=ErrorCode.NOT_CONFIGURED, message=detail, cause=cause)


def _status_payload() -> dict[str, Any]:
    # The status reports the default as it stands, the catalog too; misconfig says what is wrong.
    diagnosis = diagnose(reads_catalog=True)
    vaults = configured_vaults()
    listing = listing_of(vaults)
    aliases = frozenset() if isinstance(vaults, ConfigProblem) else vaults.catalog_aliases
    if diagnosis.vault is not None:
        active = {"name": diagnosis.vault.name, "path": str(diagnosis.vault.path), "ready": True}
    else:
        active = {"name": listing["default_vault"], "path": "", "ready": False}
    headless = _headless_status()
    return envelope.read_ok(
        {
            "active_vault": active,
            "config_path": str(config_file_path()),
            "config_state": diagnosis.state.value,
            "config_detail": diagnosis.detail,
            "default_vault": listing["default_vault"],
            "vaults": listing["vaults"],
            "headless": headless,
            "misconfig": _collect_misconfig(diagnosis, listing, headless, aliases=aliases),
            "server": RUNNING_BUILD.as_payload(),
        }
    )


def _use_payload(name: str) -> dict[str, Any]:
    cleaned = name.strip()
    if not cleaned:
        raise KnoticaError(
            code=ErrorCode.INVALID_ARGUMENT,
            message="vault action=use requires a name.",
            fix="Pass name=<configured vault>; call action=list to see them.",
        )
    config_write.set_default_vault(config_file_path(), cleaned)
    ready, detail = _readiness_after_use(cleaned)
    return envelope.read_ok(
        {
            "active_vault": cleaned,
            "path": str(ready.path) if ready else "",
            "ready": ready is not None,
            "detail": detail,
            "message": f"active vault switched to '{cleaned}'",
        }
    )


def _readiness_after_use(name: str) -> tuple[ResolvedVault | None, str]:
    """The vault just made default if it resolves, and the sentence that says how it stands.

    ``diagnose`` raises for a root the process may not search; the switch has been written by
    then, so the vault is the default and is answered as not ready, never as a failed call.
    """
    try:
        diagnosis = diagnose(vault=name)
    except OSError:
        return None, VaultProblem.UNREADABLE.detail
    return diagnosis.vault, diagnosis.detail


def _vault_name(action: str, name: str) -> str:
    """Clean and validate a caller-supplied vault name, or raise.

    The authoritative guard lives at the shared write seam
    (:func:`knotica.core.config_write.dump_config_toml`), which makes an
    unwritable name unreachable no matter which caller forgets. This is the
    user-facing layer on top of it: it names the constraint in the caller's own
    vocabulary and, for ``create``, fires *before* anything is scaffolded on disk.
    """
    cleaned = name.strip()
    if not cleaned:
        raise KnoticaError(
            code=ErrorCode.INVALID_ARGUMENT,
            message=f"vault action={action} requires a name.",
            fix="Pass name=<vault name> and path=<filesystem path>.",
        )
    if not config_write.is_bare_key(cleaned):
        raise KnoticaError(
            code=ErrorCode.INVALID_ARGUMENT,
            message=(
                f"vault name {cleaned!r} is not usable: a vault name is written "
                "verbatim as a TOML table header in config.toml and is typed back "
                "as a CLI flag and tool argument, so it accepts only "
                f"{config_write.BARE_KEY_DESCRIPTION}."
            ),
            fix=(
                "Replace anything else with '-' — e.g. pass name='my-vault' rather "
                "than 'my vault' or 'my.vault'."
            ),
        )
    return cleaned


def _add_payload(name: str, path: str, make_default: bool) -> dict[str, Any]:
    cleaned = _vault_name("add", name)
    cleaned_path = path.strip()
    if not cleaned_path:
        raise KnoticaError(
            code=ErrorCode.INVALID_ARGUMENT,
            message="vault action=add requires a path.",
            fix="Pass path=<filesystem path> of an existing knotica vault.",
        )
    expanded = Path(os.path.expandvars(cleaned_path)).expanduser()
    config_write.upsert_vault(config_file_path(), cleaned, expanded, make_default=make_default)
    diagnosis = diagnose(vault=cleaned)
    return envelope.read_ok(
        {
            "name": cleaned,
            "path": str(expanded),
            "made_default": make_default,
            "ready": diagnosis.vault is not None,
            "detail": diagnosis.detail,
            "message": (f"vault '{cleaned}' added" + (" and set active" if make_default else "")),
        }
    )


def _create_payload(
    name: str,
    path: str,
    topic: str,
    make_default: bool,
    principal: Principal,
) -> dict[str, Any]:
    cleaned = _vault_name("create", name)
    cleaned_path = path.strip()
    if not cleaned_path:
        raise KnoticaError(
            code=ErrorCode.INVALID_ARGUMENT,
            message="vault action=create requires a path.",
            fix="Pass path=<filesystem path> for the new vault.",
        )
    expanded = Path(os.path.expandvars(cleaned_path)).expanduser()
    config_write.refuse_an_entry_on_the_catalog(
        config_file_path(), cleaned, expanded, make_default=make_default
    )
    result = vault_scaffold.scaffold_vault(
        expanded, topic=topic.strip() or None, principal=principal
    )
    config_write.upsert_vault(config_file_path(), cleaned, expanded, make_default=make_default)
    diagnosis = diagnose(vault=cleaned)
    return envelope.read_ok(
        {
            "name": cleaned,
            "path": str(expanded),
            "created": result.created,
            "made_default": make_default,
            "ready": diagnosis.vault is not None,
            "detail": diagnosis.detail,
            "message": (
                f"vault '{cleaned}' "
                + ("scaffolded" if result.created else "already existed — registered")
                + (" and set active" if make_default else "")
            ),
        }
    )


def _headless_status() -> dict[str, Any]:
    """Report headless-LLM readiness: deps importable + which credential mode.

    Deps are probed with ``find_spec`` (no heavy import) so this is safe on a
    lean install; the credential env var *names* are the single source of truth
    from :mod:`knotica.evals.llm`. The credential value is never returned — only
    the mode marker (``oauth`` / ``api_key`` / ``none``).
    """
    deps_installed = (
        importlib.util.find_spec("anthropic") is not None
        and importlib.util.find_spec("dspy") is not None
    )
    if os.environ.get(OAUTH_TOKEN_ENV_VAR):
        credential_mode = "oauth"
    elif os.environ.get(API_KEY_ENV_VAR):
        credential_mode = "api_key"
    else:
        credential_mode = "none"
    ready = deps_installed and credential_mode != "none"
    if ready:
        detail = f"headless ready ({credential_mode}; anthropic+dspy installed)"
    elif not deps_installed and credential_mode == "none":
        detail = "lean mode — no headless deps or credential (ingest / client-as-brain only)"
    elif not deps_installed:
        detail = "credential set but anthropic/dspy not installed — enable the evals extra"
    else:
        detail = "anthropic/dspy installed but no credential (set CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY)"
    return {
        "deps_installed": deps_installed,
        "credential_mode": credential_mode,
        "ready": ready,
        "detail": detail,
    }


def _collect_misconfig(
    diagnosis: Any,
    listing: dict[str, Any],
    headless: dict[str, Any],
    *,
    aliases: frozenset[str] = frozenset(),
) -> list[str]:
    """Human-readable problems worth surfacing; empty list == all good.

    Pure lean mode (no headless deps/credential) is NOT a misconfig — only an
    *inconsistent* headless setup (credential present but deps missing) is. A
    default set by hand to the catalog, or to another entry on its folder
    (``aliases``), is reported here and never rewritten.
    """
    issues: list[str] = []
    if diagnosis.state is ConfigState.UNCONFIGURED:
        issues.append(f"{diagnosis.detail} {diagnosis.remediation}".strip())
    default, catalog = listing["default_vault"], listing["catalog_vault"]
    if catalog and default == catalog:
        what = "is the catalog"
    elif default in aliases:
        what = f"is the catalog's folder under another name ({catalog})"
    else:
        what = ""
    if what:
        issues.append(
            f"default_vault '{default}' {what}, which holds nothing to work in:"
            " choose a knowledge vault (vault action=list names them)"
        )
    for entry in listing["vaults"]:
        if not entry.get("ready"):
            where = entry.get("path") or "(no path)"
            why = entry.get("detail") or "not ready"
            issues.append(f"vault '{entry['name']}' at {where} is not usable: {why}")
    if headless["credential_mode"] != "none" and not headless["deps_installed"]:
        issues.append(
            # Both halves of the previous text were wrong: KNOTICA_EXTRAS is read
            # nowhere in the tree, and hand-listing the packages drops the
            # `litellm<1.92` bound that pyproject.toml exists to hold, which is a
            # macOS build failure. Always name the extra.
            "headless credential is set but anthropic/dspy are not installed — reinstall "
            "requesting the evals extra, e.g. uvx --from '<source>[evals]' knotica mcp, "
            "then reconnect the MCP client"
        )
    return issues


def _validate_action(action: str) -> str:
    cleaned = action.strip().lower()
    if cleaned not in _ACTIONS:
        record_rejected_action(_DISPATCHER, action, _ACTIONS)
        raise KnoticaError(
            code=ErrorCode.INVALID_ARGUMENT,
            message=f"vault action must be one of {'|'.join(_ACTIONS)}, got {action!r}",
            fix=f"Pass action as one of: {', '.join(_ACTIONS)}.",
        )
    return cleaned
