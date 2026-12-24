#!/usr/bin/env python3
"""Regenerate `.ai-state/decisions/DECISIONS_INDEX.md` with the generator the merge hook runs.

The index names this script as the way to rebuild it. The file itself is written by the Praxion
plugin's generator, which the finalize hook runs when it promotes a draft. This script once held a
generator of its own, and the two came to disagree: its copy rendered a record's tags another way
and wrote no note on a record a later one narrows, so running it rewrote rows nobody had changed.
It now finds the installed plugin's generator and runs that on this repository. There is one
generator, and the command the index names gives the hook's bytes.

Run it after a cross-reference is added by hand to a finalized record: the hook regenerates the
index only when it promotes a draft.

Arguments are passed on to the generator (`--check` reads the index and writes nothing). Exits
with the generator's status, or 1 with nothing written when no installed plugin provides one.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GENERATOR = Path("scripts") / "regenerate_adr_index.py"
# The names the plugin is registered under, the one before its rename included: the hook's
# shim reads both, and this script must find what the hook finds.
PLUGIN_KEYS = ("praxion@bit-agora", "i-am@bit-agora")
REGISTRY = Path("plugins") / "installed_plugins.json"
NOT_INSTALLED = (
    "error: no installed Praxion plugin provides {generator}, which writes the decisions index.\n"
    "  Looked for {keys} in: {registries}\n"
    "  Fix: claude plugin install praxion@bit-agora --scope user, then run this again.\n"
    "  Nothing was written."
)


def main(argv: Sequence[str]) -> int:
    generator = next(_installed_generators(_registries()), None)
    if generator is None:
        print(
            NOT_INSTALLED.format(
                generator=GENERATOR,
                keys=" or ".join(PLUGIN_KEYS),
                registries=", ".join(str(path) for path in _registries()),
            ),
            file=sys.stderr,
        )
        return 1
    command = [sys.executable, str(generator), "--repo-root", str(REPO_ROOT), *argv]
    return subprocess.run(command, check=False).returncode


def _registries() -> list[Path]:
    """Claude Code's plugin registries, in the order the hook's shim reads them."""
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    first = [Path(configured) / REGISTRY] if configured else []
    return [*first, Path.home() / ".claude" / REGISTRY]


def _installed_generators(registries: Sequence[Path]) -> Iterator[Path]:
    """The generator of each installed Praxion plugin that holds one, registries in order."""
    for registry in registries:
        for root in _install_folders(registry):
            generator = root / GENERATOR
            if generator.is_file():
                yield generator


def _install_folders(registry: Path) -> list[Path]:
    """Where the registry says the plugin is installed; none when it cannot be read."""
    try:
        plugins = json.loads(registry.read_text(encoding="utf-8"))["plugins"]
        entries = [entry for key in PLUGIN_KEYS for entry in plugins.get(key) or []]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []
    folders = (entry.get("installPath") for entry in entries if isinstance(entry, dict))
    return [Path(folder) for folder in folders if isinstance(folder, str)]


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
