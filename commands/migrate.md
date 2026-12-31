---
description: "[Tend] Migrate the knotica vault to the current schema version (preview first, then apply)."
argument-hint: "[topic]"
arguments: [topic]
allowed-tools:
  - Bash(uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica tend migrate:*)
---
Migration plan (preview only):
!`uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica tend migrate --dry-run --topic "$topic"`

Present the diff above. If there is nothing to migrate, say so and stop.
Otherwise, confirm with the user, then apply with
`uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica tend migrate --yes --topic "$topic"`.
Never apply without showing this preview first — migration never clobbers evolved files.
