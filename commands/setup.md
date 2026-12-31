---
description: "[Setup] Interactive first-run wizard — scaffold a knotica vault, wire the MCP server, pre-warm."
allowed-tools:
  - AskUserQuestion
  - Bash(uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica init:*)
  - Bash(uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica --version)
  - Bash(gh:*)
---
Guide the user through knotica setup. Plugins have no install-time interactivity,
so gather the choices here, then drive the deterministic `knotica init` CLI, run from the plugin
itself: a plugin install puts no `knotica` command on the user's path.

1. Use AskUserQuestion to collect:
   - **Vault path** — filesystem location for the new Obsidian vault (default `~/dev/data/knotica`).
   - **Initial topic** — an optional first topic to seed (default: none).
   - **Remote** — `none` (local only) or `gh-private` (create a private GitHub repo via `gh`).
   - **Desktop** — whether to also patch the Claude Desktop config.

2. Run the scaffold with the collected answers, mapping each to its flag:
   `uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica init --vault <path> [--topic <name>] --remote <none|gh-private> [--desktop] --yes`
   (`--yes` because every value was already gathered above). If the user chose
   `gh-private`, `init` invokes `gh` itself to create the private remote. With the plugin enabled it
   registers no server with Claude Code: the plugin already runs one. If it warns of two knotica
   servers, show the user its `claude mcp remove` line and run it only on their yes.

3. Foreground pre-warm the environment so the first real call is fast:
   !`uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica --version`

4. Report the summary `init` printed and the next steps:
   - Open the vault folder in Obsidian.
   - If Desktop was patched: fully quit and reopen Claude Desktop, confirm the
     `knotica` MCP server is connected, then ask Claude to call `open_dashboard`
     (topic `agentic-systems`) or `query` with the AWM prove question — see
     `docs/CLAUDE_DESKTOP.md` in the repo.
   - **Optional (headless `query` / compile):** Desktop does not inherit shell env.
     To use MCP `query`, `improve action=compile compile_action=run`, or
     `improve action=datasets datasets_action=bootstrap` from
     Chat, add `CLAUDE_CODE_OAUTH_TOKEN` (preferred; run `claude setup-token` from
     Claude Code) or `ANTHROPIC_API_KEY` to `mcpServers.knotica.env` in Desktop
     config — see `docs/CLAUDE_DESKTOP.md` § Headless LLM credentials. Ingest and
     curate need none, and neither does the arena — it makes no model call.
   - In Claude Code: try `/knotica:ingest <source-url>` or `/knotica:query`.
