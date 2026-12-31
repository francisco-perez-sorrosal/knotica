---
description: "[Learn] Ingest a source into the knotica wiki (fetch, place by topic, write pages, log)."
argument-hint: "<source-url> [topic] [vault]"
arguments: [source, topic, vault]
allowed-tools:
  - mcp__plugin_knotica_knotica__*
  - Bash(uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica prompt:*)
---
!`uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica prompt ingest --source "$source" --topic "$topic" --vault "$vault"`

If a vault was given (`$vault`), pass it as `vault` on every knotica tool call that takes a `vault` (all but `read_protocol`, which serves the active vault's protocol only); the protocol above is that vault's. If none was given, pass none.
