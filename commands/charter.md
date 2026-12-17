---
description: "[Improve] Write a topic's charter with its owner: what it covers, what it leaves out, and the goals it is held to."
argument-hint: "[topic] [vault]"
allowed-tools:
  - AskUserQuestion
  - mcp__plugin_knotica_knotica__*
---
Draft a topic's charter and goal list with the owner, then apply it only on their approval. The
owner is the one acting: leave every principal field empty on every call.

If a vault was given (`$2`), pass `vault=$2` on every knotica call. Never hardcode a topic.

1. Take `topic` from `$1`, or infer it from the conversation; only if neither works, call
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
   `knotica improve goals check --topic <topic> --failing`.

Mutations stay user-gated: never apply a charter the owner has not approved in this conversation.
