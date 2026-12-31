---
description: "[Improve] Begin a working session on a topic: its bearings and the one recommended work item, with an offer to claim it."
argument-hint: "[topic] [vault]"
arguments: [topic, vault]
allowed-tools:
  - AskUserQuestion
  - mcp__plugin_knotica_knotica__*
---
Begin a working session on a topic: read its bearings, show the one work item recommended, and
offer to claim it. Reading writes nothing; claiming is the person's choice.

If a vault was given (`$vault`), pass it as `vault` on every knotica call. Never hardcode a topic.
Leave every principal field empty, unless this conversation was told to declare who acts (as the
coordinator is: `agent`, `coordinator`); then put the same declaration on every call of the
session, so `/knotica:end` is filed by whoever this command judged for.

1. Take `topic` from `$topic`, or infer it from the conversation; only if neither works, call
   `wiki_status(view="scope")` and ask once, offering the vault's topics.
2. Call `improve action=session session_action=begin`. On a refusal, show its message and fix and
   stop.
3. Show the recommendation first: its kind, item, question and `why`. Then one line per bearing:
   the failing checks with whose act clears each, the work in flight, the pass rate, the open
   gaps, the hot layer whole, the newest entry's title. Do not paste the JSON.
4. Branch on the recommendation's kind:
   - `goal` or `gap`: call `improve action=session session_action=claim work_item=<item>
     mode=dry-run`, then ask with AskUserQuestion: Claim `<item>` / Pick another item / Not now.
   - `open_claim`: say who holds it as far as git shows, its commits and its last commit, then
     ask: Continue `<item>` / Pick another item / Not now. Continuing needs no claim: pass its
     `candidate` to `read_page` and `write_page`.
   - `check`: show its message and fix. If `cleared_by` is `human` and the caller is a person,
     say it is theirs to do. Offer no claim. Run no repair without a separate yes.
   - `nothing`: say so with `why`, and stop.
5. On "Pick another item", ask which one (a listed goal or gap id, or a free name), then dry-run
   its claim as in step 4 and ask again. A `CLAIM_HELD` refusal is shown with its fix.
6. Only after the person chooses Claim, call the claim again with `mode=apply` and the same
   arguments. Report the `candidate` and where the claim's `copy` lies, and say: pass
   `candidate=<candidate>` to `write_page` and `store_source` for this session's edits, and to
   `read_page` to read what the claim already holds; end with `/knotica:end`.

Mutations stay user-gated: never claim an item the person has not chosen in this conversation;
never end the session here.
