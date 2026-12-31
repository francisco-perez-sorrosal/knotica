---
description: "[Home] Show knotica wiki status — pages per topic, compile-ready count, lint, unpushed commits."
argument-hint: "[topic]"
arguments: [topic]
allowed-tools:
  - Bash(uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica status:*)
---
Wiki status:
!`uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica status --topic "$topic"`

Summarize the counts above and point to the next useful action (ingest more,
lint, or push unpushed commits).
