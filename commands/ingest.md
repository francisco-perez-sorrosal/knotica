---
description: "[Learn] Ingest a source into the knotica wiki (fetch, place by topic, write pages, log)."
argument-hint: "<source-url> [topic] [vault]"
allowed-tools:
  - mcp__plugin_knotica_knotica__*
  - Bash(knotica prompt:*)
---
!`knotica prompt ingest --source "$1" --topic "$2" --vault "$3"`

If a vault was given (`$3`), pass `vault=$3` on every knotica tool call that takes a `vault` (all but `read_protocol`, which serves the active vault's protocol only); the protocol above is that vault's. If none was given, pass none.
