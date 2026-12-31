---
description: "[Improve] Curate a knotica example into compile-ready training signal with a verdict."
argument-hint: "[topic] [verdict]"
arguments: [topic, verdict]
allowed-tools:
  - mcp__plugin_knotica_knotica__*
  - Bash(uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica prompt:*)
---
!`uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica prompt curate --topic "$topic" --verdict "$verdict"`
