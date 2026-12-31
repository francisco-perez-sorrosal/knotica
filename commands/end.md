---
description: "[Improve] End a working session on a topic: a dry run first, then one journal entry in one commit, and what becomes of the claim."
argument-hint: "[topic] [work-item] [vault]"
arguments: [topic, work_item, vault]
allowed-tools:
  - AskUserQuestion
  - mcp__plugin_knotica_knotica__*
---
End a working session on a topic: show a dry run, then write one journal entry in one commit and
settle the session's claim, each only on the person's yes.

If a vault was given (`$vault`), pass it as `vault` on every knotica call. Never hardcode a topic.
Leave every principal field empty, unless this conversation was told to declare who acts (as the
coordinator is: `agent`, `coordinator`); then put the same declaration on every call of the
session, the one `/knotica:begin` judged for.

1. Take `topic` from `$topic` or the conversation (the topic `begin` read), as `/knotica:begin` does.
   Take `work_item` from `$work_item`, else the item this conversation claimed or continued, else none (an
   end that names no item moves no branch).
2. If `work_item` has an open claim (this conversation claimed or continued it, or `begin` listed
   it under `open_claims`), ask with AskUserQuestion, with no option preselected: **Publish**
   (hand its commits to the gate as one change; a claim with no commit is removed) / **Keep open**
   (leave it as it is; the next `begin` recommends it first). If unsure, the dry run in step 5
   refuses with `INVALID_ARGUMENT` naming both outcomes when a claim is open: then ask. The
   outcome is passed as `claim_outcome=publish` or `claim_outcome=keep_open`, spelled so.
3. Draft the falsifier's line from what this conversation looked up, before it could choose or
   start its work item, that the bearings did not hold: one item each, naming what was needed and
   where it was found (the pages and sources the work itself edited do not count). Show it as
   `Needed beyond the bearings: <items>` or `Needed beyond the bearings: none`, and ask: Use this
   line / Edit it. Ask on every topic.
4. Draft the entry: `entry_title`, one line of at most 100 characters naming what the session did;
   `entry_body`, at most 2,048 bytes: what happened, what is left, and the falsifier's line as the
   last line, verbatim.
5. Call `improve action=session session_action=end` with `mode=dry-run`, the topic, `work_item`,
   `claim_outcome`, `entry_title` and `entry_body`. Show, in order: every `unclean` condition with
   its fix; the entry; what becomes of the claim; any note.
6. If `unclean` is not empty, do not apply. Show the fixes; offer to make those the caller may,
   each only on a separate yes and only through knotica's tools, never raw git against the vault;
   then return to step 5.
7. Ask with AskUserQuestion: End the session / Edit the entry / Cancel. On Edit, return to step 4.
8. Only after "End the session", call `improve action=session session_action=end` with
   `mode=apply` and the same arguments. Report the entry's id, the commit, and the claim's
   result: published (with its `published_branch`), removed, kept open, or none.

Mutations stay user-gated: never end a session, or choose an outcome, the person has not chosen in
this conversation.
