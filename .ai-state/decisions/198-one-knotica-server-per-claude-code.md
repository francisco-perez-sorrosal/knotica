---
id: dec-198
draft_id: dec-draft-1bab4f7d
title: One knotica server in Claude Code, declared in the plugin's manifest; headless is a variable on that server and never a second one
status: accepted
category: architectural
date: 2026-12-31
summary: "The plugin's MCP server moves from a root .mcp.json into .claude-plugin/plugin.json, so opening this repository as a project declares no server. Headless is KNOTICA_EXTRAS=[evals] in the launch line of that one server. knotica init registers a server with Claude Code only when the plugin is not enabled, at user scope, and the published source is the repository's address, never the bare name knotica."
tags: [plugin, mcp, install, claude-code, headless, scopes, supply-chain]
made_by: agent
agent_type: orchestrator
branch: docs-memory-core-roadmap
pipeline_tier: lightweight
affected_files:
  - .claude-plugin/plugin.json
  - hooks/session_start.sh
  - src/knotica/cli/init.py
  - commands/headless.md
  - commands/setup.md
  - docs/install.md
dissent: "A plugin option (userConfig) is Claude Code's own switch for this: it is validated, shown in /plugin, and set by one command, where a variable in a settings file is edited by hand or by a prompt and a typo in it only shows as a server that does not start."
---

# One knotica server in Claude Code

## Context

`/mcp` in a clone of this repository warned of "Conflicting scopes" and advised
`claude mcp remove knotica -s project`. That command deletes the plugin's own server definition: this
repository is a plugin and also a project people open, and Claude Code reads a root `.mcp.json` in both roles.

Measured on Claude Code 2.1.358 in a throwaway profile:

- A plugin's server is named `plugin:knotica:knotica`. A registered `knotica` with another command does not
  replace it; both run. Only a registration with the very same command hides the plugin's, and then the
  plugin's commands, which name `mcp__plugin_knotica_knotica__*`, reach nothing.
- So `/knotica:headless on`, which registered a second server at user scope, never overrode the lean one.
- `/knotica:setup` ran `knotica init`, which registered a second server for the current folder. Run from the
  plugin, its source was the bare name `knotica`. The project publishes no package under that name, so the
  server could not start, and anyone who registered the name would have had their code run.

## Decision

- **The plugin's server is declared in `.claude-plugin/plugin.json`.** The repository holds no root
  `.mcp.json`; a test refuses its return.
- **Headless is a property of that server.** The launch line is
  `uvx --from ${CLAUDE_PLUGIN_ROOT}${KNOTICA_EXTRAS:-} knotica mcp`; the session hook warms the same source.
- **`knotica init` registers a server only where the plugin is not enabled**, at user scope. Beside the plugin
  it names a leftover registration and the command that removes it, and removes nothing itself.
- **The published source is the repository's address.** A bare name never reaches a resolver.

## Considered Options

### A variable in the launch line (chosen)
Works in every version of Claude Code that runs the plugin, and in Cursor, whose bundled loader reads the same
manifest and expands `${NAME:-default}` (read in its code, not run).

### A plugin option (`userConfig`)
Works in Claude Code from 2.1.83. Cursor's loader leaves `${user_config.…}` as written, so the plugin's server
would stop starting there for everyone, headless or not. It would also set a new minimum version.

### Keep the root `.mcp.json` and reject it per project (`disabledMcpjsonServers`)
Tried on the owner's checkout before this record: the warning stays, and every clone needs the setting.

## Consequences

- **Positive:** one server per client and one place that declares it; the plugin's commands reach a headless
  server when headless is on; no name is left for a stranger to claim.
- **Negative:** whoever has the old user-scoped override must remove it once; `/knotica:headless` and
  `knotica init` both say so. Contributors lose the checkout's server on opening the repository, which never
  started, and use `claude --plugin-dir` instead.

## Disconfirmation

- **Falsifier:** a client that loads the plugin and starts no server because it reads only a root `.mcp.json`.
- **Reversal trigger:** Cursor expands plugin options, or stops being a client: then a plugin option is the
  better switch.
