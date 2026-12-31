---
description: "[Tend] Run knotica's deterministic health checks and surface any warnings or failures."
allowed-tools:
  - Bash(uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica tend doctor:*)
  - Bash(claude mcp get knotica)
---
Health check:
!`uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica tend doctor 2>&1 || true`

Report the PASS/WARN/FAIL results above. For each WARN or FAIL, state the exact
remediation command shown.

The plugin installs no `knotica` command in the terminal. Wherever a remedy, above or below,
starts with `knotica`, run and show it as `uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica`.

When the git row is dirty, `knotica tend doctor --fix` only prints guidance — it does
not restore. Offer the real repair path:

1. Preview: `knotica tend doctor repair --dry-run`
2. Apply selected paths: `knotica tend doctor repair --apply --paths <path>...`
3. Or all tracked dirty paths: `knotica tend doctor repair --apply --all-tracked`

Never run `git restore .`. Untracked paths need `--delete-untracked` (destructive
for those paths only). Ask before applying.

Last, check that Claude Code runs one knotica server: `claude mcp get knotica`. No such server is
the healthy answer, since the plugin's has another name. If one is registered, say that every knotica
tool is then offered twice, and offer `claude mcp remove knotica`.
