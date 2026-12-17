"""``knotica doctor`` -- deterministic mechanical health checks + scoped repair.

``doctor`` is the deterministic pre/post harness guard whose exit code gates the
hooks: it **never invokes an LLM**. Check logic lives in
:mod:`knotica.core.doctor`. Mutations go through
:func:`knotica.core.operations.doctor_repair.doctor_repair` only
(``doctor repair --apply``) — never unscoped ``git restore .``.

``--fix`` remains read-only guidance pointing at ``doctor repair``.

``doctor unattended`` prints the plan that repairs unattended commits and a lost band, baseline
or policy; with ``--apply PLAN_ID`` a person makes that plan through
:func:`knotica.core.operations.unattended_repair.apply`.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from knotica.cli.common import (
    EXIT_ACCESS_DENIED,
    EXIT_ERROR,
    EXIT_SUCCESS,
    Console,
    Status,
    common_parent,
    console_from_args,
    principal_from_args,
    unconfigured,
    vault_not_ready,
)
from knotica.core.config import ConfigState, diagnose
from knotica.core.doctor import (
    DOCTOR_JSON_SCHEMA_VERSION,
    CheckRow,
    build_doctor_payload,
    build_fix_guidance,
    run_doctor_checks,
)
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operations.doctor_repair import doctor_repair
from knotica.store import LocalFSStore

__all__ = ["DOCTOR_JSON_SCHEMA_VERSION", "configure", "run"]


def configure(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register the ``doctor`` command, flags, and ``repair`` subcommand."""
    parser = subparsers.add_parser(
        "doctor",
        parents=[common_parent()],
        help="run deterministic mechanical health checks",
        description="Run deterministic health checks; the exit code gates the hooks.",
    )
    parser.add_argument("--quick", action="store_true", help="run the SessionStart subset only")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument(
        "--fix",
        action="store_true",
        help="show scoped repair guidance (read-only; use `doctor repair` to apply)",
    )

    doctor_sub = parser.add_subparsers(dest="doctor_command", metavar="<subcommand>")
    repair = doctor_sub.add_parser(
        "repair",
        parents=[common_parent(nested=True)],
        help="path-scoped restore of dirty worktree paths to HEAD",
        description=(
            "Restore explicitly selected dirty paths to HEAD. Never runs "
            "`git restore .`. Dry-run lists candidates; apply requires --paths "
            "or --all-tracked."
        ),
    )
    repair_mode = repair.add_mutually_exclusive_group(required=True)
    repair_mode.add_argument(
        "--dry-run",
        action="store_true",
        help="list dirty paths without restoring",
    )
    repair_mode.add_argument(
        "--apply",
        action="store_true",
        help="restore selected paths to HEAD under the vault lock",
    )
    repair.add_argument(
        "--paths",
        nargs="+",
        default=[],
        metavar="PATH",
        help="vault-relative paths to restore (required with --apply unless --all-tracked)",
    )
    repair.add_argument(
        "--all-tracked",
        action="store_true",
        help="with --apply: restore every tracked dirty path",
    )
    repair.add_argument(
        "--delete-untracked",
        action="store_true",
        help="allow selected untracked paths to be deleted (destructive for those paths only)",
    )
    repair.add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON",
    )
    _configure_unattended(doctor_sub)
    return parser


def _configure_unattended(
    doctor_sub: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    unattended = doctor_sub.add_parser(
        "unattended",
        parents=[common_parent(nested=True)],
        help="plan the repair of unattended commits and a lost band, and apply it",
        description=(
            "Print the plan that repairs what unattended writes left in a vault: the commits "
            "no person made, and a band, baseline or policy they lost. Reads and writes "
            "nothing. With --apply and the plan's id, a person makes that plan; the vault "
            "must still give the same plan."
        ),
    )
    unattended.add_argument(
        "--vault",
        metavar="NAME",
        help="a configured vault's name (default: the configured default vault)",
    )
    unattended.add_argument(
        "--json",
        action="store_true",
        help="print the answer as one JSON object on standard output (default: off, a table)",
    )
    unattended.add_argument(
        "--apply",
        metavar="PLAN_ID",
        default=None,
        help="make the plan whose plan_id is given (default: off, print the plan); a person's act",
    )


def run(args: argparse.Namespace) -> int:
    """Resolve config and dispatch checks or repair."""
    console = console_from_args(args)
    if getattr(args, "doctor_command", None) == "repair":
        return _run_repair(console, args)
    if getattr(args, "doctor_command", None) == "unattended":
        return _run_unattended(console, args)

    diagnosis = diagnose()
    if diagnosis.state == ConfigState.UNCONFIGURED:
        return _report_unconfigured(console, args)
    if diagnosis.vault is None:
        rows = [
            CheckRow(
                Status.FAIL,
                "config",
                f"{diagnosis.state.value}: {diagnosis.detail}",
                diagnosis.remediation or None,
            )
        ]
        return _render(console, args, vault_path=None, rows=rows)

    vault = diagnosis.vault
    store = LocalFSStore(vault.path)
    rows = run_doctor_checks(
        store,
        vault.path,
        config_detail=diagnosis.detail,
        quick=args.quick,
    )
    return _render(console, args, vault_path=vault.path, rows=rows)


def _run_repair(console: Console, args: argparse.Namespace) -> int:
    diagnosis = diagnose()
    if diagnosis.state == ConfigState.UNCONFIGURED or diagnosis.vault is None:
        return unconfigured(console)
    store = LocalFSStore(diagnosis.vault.path)
    payload = doctor_repair(
        store,
        diagnosis.vault.path,
        apply=bool(args.apply),
        paths=tuple(args.paths or ()),
        all_tracked=bool(args.all_tracked),
        delete_untracked=bool(args.delete_untracked),
    )
    if args.json:
        console.data(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _render_repair_human(console, payload)
    return EXIT_ERROR if "error" in payload else EXIT_SUCCESS


def _run_unattended(console: Console, args: argparse.Namespace) -> int:
    """Print the plan, or make it when ``--apply`` names it; a refusal is one line on stderr."""
    # Only this subcommand reaches a module that imports a model client: the checks never do.
    from knotica.core.operations.unattended_repair import apply as apply_unattended
    from knotica.core.operations.unattended_repair import preview as preview_unattended

    diagnosis = diagnose(vault=args.vault)
    if diagnosis.vault is None:
        return vault_not_ready(console, diagnosis, named=args.vault is not None)
    root = diagnosis.vault.path
    store = LocalFSStore(root)
    try:
        if args.apply is None:
            payload = preview_unattended(store, root)
        else:
            payload = apply_unattended(
                store, root, plan_id=args.apply, principal=principal_from_args(args)
            )
    except KnoticaError as refusal:
        console.error(f"knotica doctor unattended: {refusal.code}: {refusal.message}")
        if refusal.fix:
            console.error(f"To fix: {refusal.fix}")
        return EXIT_ACCESS_DENIED if refusal.code is ErrorCode.ACCESS_DENIED else EXIT_ERROR
    stopped = "error" in payload
    if args.json:
        console.data(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _render_unattended_human(console, payload)
    return EXIT_ERROR if stopped else EXIT_SUCCESS


def _render_unattended_human(console: Console, payload: dict[str, Any]) -> None:
    """The plan, or the apply's answer, as lines: what is chosen, then each part under its name."""
    console.data(f"scenario: {payload['scenario']}")
    console.data(f"plan_id:  {payload['plan_id']}")
    for commit in payload.get("commits", []):
        flag = "flagged" if commit["flagged"] else "kept"
        console.data(
            f"  commit {commit['sha'][:10]}  {commit['author']['kind']:<12}  {flag:<7}  "
            f"{', '.join(commit['topics'])}"
        )
    for title, key in (("actions", "actions"), ("done", "done")):
        for action in payload.get(key, []):
            details = " ".join(f"{k}={v}" for k, v in action.items() if k != "kind")
            console.data(f"  {title}: {action['kind']} {details}".rstrip())
    for row in payload.get("left", []):
        console.data(f"  left: {row['topic'] or '-'} {row['kind']}: {row['fix']}")
    if payload.get("bundle"):
        console.data(f"  bundle: {payload['bundle']}")
    if "error" in payload:
        console.error(f"stopped: {payload['error']['code']}: {payload['error']['message']}")


def _render_repair_human(console: Console, payload: dict[str, Any]) -> None:
    if "error" in payload:
        error = payload["error"]
        console.data(f"FAIL  doctor repair: {error.get('message', 'failed')}")
        if error.get("fix"):
            console.data(f"      -> {error['fix']}")
        return
    mode = payload.get("mode", "?")
    console.data(f"knotica doctor repair ({mode})")
    console.data("")
    if mode == "dry-run":
        entries = payload.get("entries") or []
        if not entries:
            console.data("  work tree is clean — nothing to restore")
        else:
            console.data(f"  {len(entries)} dirty path(s):")
            for entry in entries:
                kind = "untracked" if entry.get("untracked") else "tracked"
                console.data(f"    {entry.get('code', '??')}  {entry['path']}  ({kind})")
            console.data("")
            console.data("  To restore tracked paths:")
            console.data("    knotica doctor repair --apply --paths <path>...")
            console.data("    knotica doctor repair --apply --all-tracked")
    else:
        restored = payload.get("restored") or []
        console.data(f"  restored {len(restored)} path(s) to HEAD")
        for path in restored:
            console.data(f"    {path}")
    if payload.get("message"):
        console.data("")
        console.data(f"  {payload['message']}")


def _report_unconfigured(console: Console, args: argparse.Namespace) -> int:
    """Emit the unconfigured result -- JSON envelope or the shared stderr message."""
    if args.json:
        console.data(
            json.dumps(
                {
                    "schema_version": DOCTOR_JSON_SCHEMA_VERSION,
                    "vault": None,
                    "quick": bool(getattr(args, "quick", False)),
                    "ok": False,
                    "exit_code": 3,
                    "state": ConfigState.UNCONFIGURED.value,
                    "checks": [],
                    "summary": {"pass": 0, "warn": 0, "fail": 0},
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    return unconfigured(console)


def _render(
    console: Console, args: argparse.Namespace, *, vault_path: Path | None, rows: list[CheckRow]
) -> int:
    """Render the rows (JSON or human checklist) and return the exit code."""
    exit_code = EXIT_ERROR if any(r.status == Status.FAIL for r in rows) else EXIT_SUCCESS
    if args.json:
        console.data(
            json.dumps(
                build_doctor_payload(
                    vault_path, rows, quick=args.quick, include_fix=bool(args.fix)
                ),
                ensure_ascii=False,
                indent=2,
            )
        )
        return exit_code
    _render_human(console, vault_path, rows, exit_code)
    if args.fix:
        _render_fix_guidance(console, vault_path, rows)
    return exit_code


def _render_human(
    console: Console, vault_path: Path | None, rows: list[CheckRow], exit_code: int
) -> None:
    """Print the aligned PASS/WARN/FAIL checklist to stdout with a summary footer."""
    header = "knotica doctor"
    if vault_path is not None:
        header = f"{header}    vault: {vault_path}"
    console.data(header)
    console.data("")
    width = max((len(r.name) for r in rows), default=0)
    for row in rows:
        glyph = console.status_glyph(row.status)
        console.data(f"  {glyph}  {row.name.ljust(width)}  {row.message}")
        if row.remediation is not None and row.status != Status.PASS:
            # A remediation may carry literal text to paste back (a config table,
            # a command block), so its own line breaks are preserved and every
            # continuation line is indented to the column the arrow opened.
            indent = f"        {' ' * width}  "
            head, *rest = row.remediation.split("\n")
            console.data(f"{indent}-> {head}")
            for line in rest:
                console.data(f"{indent}   {line}")
    console.data("")
    counts = {
        "pass": sum(r.status == Status.PASS for r in rows),
        "warn": sum(r.status == Status.WARN for r in rows),
        "fail": sum(r.status == Status.FAIL for r in rows),
    }
    trailer = " — see remediations above." if exit_code != EXIT_SUCCESS or counts["warn"] else "."
    console.data(f"{counts['pass']} pass, {counts['warn']} warn, {counts['fail']} fail{trailer}")


def _render_fix_guidance(console: Console, vault_path: Path | None, rows: list[CheckRow]) -> None:
    """Surface scoped repair guidance for a dirty tree (read-only)."""
    guidance = build_fix_guidance(vault_path, rows)
    if guidance is None:
        return
    console.data("")
    console.data("--fix: review dirty paths, then restore them scoped:")
    for command in guidance["commands"]:
        console.data(f"  {command}")
