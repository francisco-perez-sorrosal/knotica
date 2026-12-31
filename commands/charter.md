---
description: "[Improve] Write a topic's or a vault's charter with its owner: what it covers and leaves out; for a topic, the goals it is held to."
argument-hint: "[topic] [vault] | --vault <vault>"
arguments: [topic, vault]
allowed-tools:
  - AskUserQuestion
  - mcp__plugin_knotica_knotica__*
---
For a topic:

Draft a topic's charter and goal list with the owner, then apply it only on their approval. The
owner is the one acting: leave every principal field empty on every call.

If a vault was given (`$vault`), pass it as `vault` on every knotica call. Never hardcode a topic.

1. Take `topic` from `$topic`, or infer it from the conversation; only if neither works, call
   `wiki_status(view="scope")` and ask once, offering the vault's topics.
2. Call `improve action=goals goals_action=read`. If a charter exists, show it and the goals with
   their states, and ask what should change. If not, ask the owner for a few sentences: what the
   topic is for, what it should be able to answer, and what is out of scope.
3. Call `improve action=goals goals_action=charter mode=dry-run` with nothing drafted yet. Read
   `rules`: they are the drafting rules; follow them exactly.
4. Draft from the owner's words: `summary`, `covers`, `leaves_out`; put the owner's sentences in
   `owner_words` verbatim. Draft 3 to 10 goals, most important first: each one question the wiki
   should answer; `must_cite`, 1 to 8 keys of stored sources of this topic, any of which an answer
   must cite (a document's key and its sections' keys, when the answer may cite a section); and a
   `sibling`, a second question on the same sources that stays sealed until the goal first closes.
   Find keys with `search` and `read_page` (a page's `sources` frontmatter); never invent one.
   Keep every existing goal by its id with its text unchanged, or list it in `retire`.
5. Call `mode=dry-run` with the draft. Fix every entry in `problems` and repeat until it is empty.
6. Show the owner the charter, the ordered goals with their siblings and `changes` (added, kept,
   retired), then ask with AskUserQuestion: Approve, Edit, or Cancel. On Edit, return to step 4.
7. Only after Approve, call `mode=apply` with the same draft. Report the commit and the pass rate
   (every new goal starts failing).
8. Offer the next step without taking it: a goal check is billed. Preview one with
   `improve action=goals goals_action=check goal_id=<id>` and confirm only if the owner agrees,
   or run the failing ones from a terminal with
   `uvx --from "${CLAUDE_PLUGIN_ROOT}[evals]" knotica improve goals check --topic <topic> --failing`.

Mutations stay user-gated: never apply a charter the owner has not approved in this conversation.

**For a vault** (`$ARGUMENTS` starts with `--vault <vault>`; no topic): a vault's charter says what
the whole vault covers and which kind it is. Pass `name=<vault>` on every `vault` call. Leave every
principal field empty: the owner is the one acting.

1. Call `vault action=charter_read name=<vault>`. If a charter is set, show it and ask what should
   change. If not, ask the owner for a few sentences: what the vault is for, what it should hold,
   and what it leaves out.
2. Call `vault action=charter mode=dry-run name=<vault>` with no charter. Read `rules`: they are the
   drafting rules; follow them exactly.
3. Draft from the owner's words: `kind`, `summary`, `covers` and `leaves_out`. Put the owner's
   sentences in `owner_words` verbatim, never your paraphrase.
4. Call `vault action=charter mode=dry-run` with the draft. Fix every entry of `problems` that is
   about the draft and repeat until none is left. A problem that is not about the draft (the
   vault's checkout is off its default branch) is the owner's to fix: say what it is and stop.
5. Show the owner the draft and its `changes`, then ask with AskUserQuestion: Approve, Edit, or
   Cancel. On Edit, return to step 3.
6. Only after Approve, call `vault action=charter mode=apply` with the same draft. Report the
   commit, or that nothing changed.
7. Offer the next step without taking it: building the catalog lists this vault with its charter
   (`vault action=catalog_build`, a dry run first). With no catalog on the machine, creating one is
   the owner's act: `uvx --from "${CLAUDE_PLUGIN_ROOT}" knotica vault catalog create --name NAME --path PATH`.

Never apply a charter the owner has not approved in this conversation.
