---
description: The guide to this folder for whoever edits it. Not a command.
user-invocable: false
disable-model-invocation: true
---

# `commands/` — plugin slash commands

One file per `/knotica:*` alias, 18 in total. These are **prompts, not code**: the model reads the body and acts. Precision matters more than brevity.

## Anatomy

Frontmatter carries `description` (one line, shown in the picker), `argument-hint` (e.g. `<question> [topic]`), and `allowed-tools`. MCP tools are namespaced `mcp__plugin_knotica_knotica__*`; shell delegation is scoped narrowly (`Bash(uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica prompt:*)`), never a bare `Bash`. `arguments` names the arguments the body uses.

Two body styles, both legitimate:

- **Shell delegation** — a single `` !`uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica ...` `` line that loads a vault-resolved prompt or runs a deterministic command, plus instructions for interpreting the result. Use when the CLI already does the work.
- **Tool-driving** — instructions that call MCP tools directly (`vault`, `note_capture`, `query`, `wiki_status`). Use when the command needs judgment or `AskUserQuestion`.

## Rules

- **Never hardcode a topic.** A command that bakes in a topic name works for exactly one vault. Take it as an argument or infer it from context, and fall back to `wiki_status(view="scope")`.
- **Describe what actually ships.** These files are user-facing documentation as much as instructions; a description that promises behavior the code does not implement is a defect, not a nicety.
- **The plugin is enough on its own.** A command runs the plugin's own build, by the launch line above: a plugin install puts no `knotica` on the user's path, and where one is installed it is another build. Add `[evals]` to the root where the subcommand needs a model. Never ship the launcher in a top-level `bin/`: the terminal's own `knotica` would still win, and claude.ai refuses a plugin that has one.
- **Name the arguments, never number them.** Claude Code counts from zero (`$1` is the second) and refuses a shell line whose number has no argument; an omitted named argument becomes empty. Free text (a question, a claim) is `$ARGUMENTS` in prose and never enters a shell line, where a quote mark in it would break the line.
- **A line whose failure is the answer ends in `2>&1 || true`.** Claude Code drops the whole command when its shell line exits with an error, so a failing health check would never be explained.
- **One server per client.** The plugin's server is declared in `.claude-plugin/plugin.json`, and no command registers another: Claude Code runs both, and `mcp__plugin_knotica_knotica__*` reaches only the plugin's.
- **Request Python dependencies by extra name.** Any launch line for a headless server must use `--from '<source>[evals]'` (the plugin's takes it from `KNOTICA_EXTRAS`) — hand-listing `anthropic` and `dspy` drops the `litellm<1.92` bound and breaks macOS installs, which is exactly what `pyproject.toml` warns about.
- **Never instruct raw `git` against the vault.** Use the deterministic tools (`improve action=branches branches_action=promote`, `knotica improve promote`, `knotica tend doctor repair`) so the operation stays flock-guarded and auditable. `git restore .` in particular is forbidden — it discards a user's uncommitted work.
- **Mutations stay user-gated.** Read, offer, then write. Never let a command silently commit to the vault.

## Related surfaces

`hooks/` registers one non-blocking `SessionStart` hook (config nudge, uvx check, background pre-warm, then schema/dirty-tree/attention nudges) — it must always exit 0 and never block a session. `skills/wiki-maintenance/` teaches *judgment* and deliberately never restates the four operation protocols, which live in the vault at `.knotica/prompts/` and are loaded via `read_protocol`.
