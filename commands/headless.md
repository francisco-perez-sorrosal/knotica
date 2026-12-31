---
description: "[Setup] Enable, disable, or check headless (server-side LLM) mode for knotica in Claude Code."
argument-hint: "[on|off|status]"
arguments: [mode]
allowed-tools:
  - mcp__plugin_knotica_knotica__*
  - Read(~/.claude/settings.json)
  - Edit(~/.claude/settings.json)
  - Bash(claude mcp get knotica)
  - Bash(claude mcp remove --scope user knotica)
---
Manage headless mode. Asked for: `$mode` (on, off or status; empty means status). Headless is what powers the MCP
tool `query`, `improve action=compile`, and the loop's eval scoring — not Arena's healing race, which is a
deterministic mutator with a keyword scorer and makes no model call. It needs the `evals`
extra (`anthropic`, `dspy`) and LLM credentials. The plugin's `knotica` server is lean by default
(no `evals` extra), which is all that ingest / client-as-brain use needs.

The plugin's one server serves both modes: its launch line adds whatever `KNOTICA_EXTRAS` holds.
Never register a second server for this. Claude Code gives the plugin's server a name of its own, so a
registered `knotica` replaces nothing: both run, and these commands keep reaching the plugin's.

- **on**: in `~/.claude/settings.json`, set `"KNOTICA_EXTRAS": "[evals]"` inside the top-level `env`
  object. Create `env` if it is absent and change nothing else in the file. Then explain: credentials
  come from the environment the server inherits (`CLAUDE_CODE_OAUTH_TOKEN` preferred, else
  `ANTHROPIC_API_KEY` as a metered fallback). Never write a credential into that file.

- **off**: remove `KNOTICA_EXTRAS` from that `env` object and change nothing else.

- Both take effect in a **new session**: dependencies are chosen at process launch, so a running
  lean server can't gain `dspy` in place. The first headless start downloads the extra; if the
  server shows as failed then, reconnect it with `/mcp`.

- **Either way, clear the old override.** Versions up to 0.8.1 registered a second, user-scoped
  server instead. Run `claude mcp get knotica`; if it reports a user-scoped server, tell the user it
  is that leftover and, on their yes, run `claude mcp remove --scope user knotica`.

- **status** (or no argument): call the `vault` MCP tool with `action=status` and report the
  `headless` block — `deps_installed`, `credential_mode`, `ready` — plus its `detail` message.
  Then point to `/knotica:headless on` or `off` to change it.
