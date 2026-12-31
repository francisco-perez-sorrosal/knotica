---
description: "[Answer] Answer a question from the knotica wiki, grounded in curated topic pages."
argument-hint: "<question> [topic]"
allowed-tools:
  - mcp__plugin_knotica_knotica__*
---
Answer the user's wiki question. Their words: `$ARGUMENTS`. They are the question, perhaps with a
topic named after it.

1. Prefer the MCP tool `query` with `question` and `topic` (when given) — that is
   the single wiki-answer API. Present `answer`, `citations`, and `pages_used`.
2. If it answers with an error (by default the plugin's server has no model of its own), or the user
   wants to explore pages, answer it yourself: call `read_protocol(operation="query")`, with `topic` when given, and follow it.
3. After answering, offer to save a curated example via `curate_example`.
