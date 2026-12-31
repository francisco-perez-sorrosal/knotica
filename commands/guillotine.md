---
description: "[Tend] Put a wiki claim on trial — find mentions, audit evidence, and generate a proposed-removal diff for human review."
argument-hint: "<claim> [topic]"
allowed-tools:
  - Bash(uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica tend guillotine:*)
  - mcp__plugin_knotica_knotica__*
---
Run Memory Guillotine on the claim. It never rewrites wiki pages — the diff it produces is
evidence for you to review, not an applied edit; re-grounding after a retraction flows through
the gap-fill pipeline, not this command.

The user's words: `$ARGUMENTS`. They are the claim, perhaps with a topic named after it.

Resolve the topic first: use the one given, if any. Otherwise take it from the conversation — the
topic you last queried or discussed. Only if no topic is inferable, call
`wiki_status(view="scope")` and ask once, offering the vault's topics.

```
uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica tend guillotine "<claim>" --topic <resolved-topic> --dry-run
```
