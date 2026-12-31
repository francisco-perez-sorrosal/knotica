---
description: "[Tend] Lint knotica wiki pages against the schema (links, structure, confidence, supersession)."
argument-hint: "[topic]"
arguments: [topic]
allowed-tools:
  - mcp__plugin_knotica_knotica__*
  - Bash(uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica prompt:*)
---
!`uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica prompt lint --topic "$topic"`
