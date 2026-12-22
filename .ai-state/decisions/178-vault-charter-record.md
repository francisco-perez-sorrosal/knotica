---
id: dec-178
draft_id: dec-draft-01767e1d
title: "A vault's charter is a machine record at the vault root, with one person-only writer"
status: accepted
category: architectural
date: 2026-12-19
summary: "A vault describes itself in .knotica/charter.json: the topic charter's four fields and limits plus a kind (subject, project or personal), approved_at and approved_by. Read as set, absent or unreadable; a link is never followed; unknown fields are carried; a newer schema is read and never written over. One writer, an instrument act through VaultTransaction with a new operation; the merge guard gains its kind; the format shape is kept at level 1."
tags: [vault-charter, record, merge-guard, format-level, instrument]
made_by: agent
agent_type: systems-architect
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - src/knotica/core/vault_layout.py
  - src/knotica/core/format_level.py
  - src/knotica/core/operation_classes.py
  - src/knotica/core/capabilities.py
  - tests/test_format_level.py
  - tests/test_vault_layout.py
affected_reqs: []
dissent: "A visible root file would let the owner edit the charter in Obsidian and see it in every reader, and a write class open to agents would let an agent draft and store the owner's words after a conversational approval. Refuted for the first if the owner asks to edit a charter by hand; for the second if approvals routinely wait on the owner's presence."
---

## Context

Step 2.3 needs each vault to say what it covers in its owner's words (ROADMAP block 2.3). The owner fixed the place (.knotica/charter.json), the person-only approval and the merge guard at intake (2026-12-19). A topic's charter (step 2.1) is the pattern; its module is near the 800-line ceiling.

## Decision

A new module core/vault_charter.py holds the record: kind (closed StrEnum), summary, covers, leaves_out, owner_words, approved_at, approved_by and carried extras, with the topic charter's limits. The reader answers set (with newer when schema_version is above 1), absent or unreadable (malformed or read_failed); a link at the path is unreadable. A new operation core/operations/vault_charter_approve.py is the one writer: a dry run takes no lock; an apply looks for a merge in progress and refuses, then commits through VaultTransaction with VAULT_CHARTER_APPROVE (trailer vault-charter-approve, class decision), which is in INSTRUMENT_OPERATIONS. vault_layout gains the MachineRecord kind for the depth-2 path, so a merge that adds, changes or deletes it is refused. format_level states the shape Kept at level 1.

Fitted to the trials of 2026-12-19 (trial T4). The record, its kind and the guard land in one commit with: the record type the digest reads; the kind's _RECORD_NAMES text and its match arm after the format arm; format_level's RECORD_SHAPES row and Kept line; tests/test_format_level.py's RECORDS and GUARDED_KINDS entries; and the removed charter-at-the-root parameter of tests/test_vault_layout.py, with a test that the path is the new kind. unattended_repair_read._NEVER_RESTORED and unattended_facts._SET_OF_RECORD list neither the topic charter nor this kind. A charter committed while the checkout is off the default branch can never be merged to it. The owner decided on 2026-12-20 that the apply refuses there, as a topic charter's approval already does: the dry run lists it as a problem of its own kind, the one problem about the vault and not the draft, and the apply reads the checkout again under the lock, with the topic charter's message and fix.

## Considered Options

### A machine record at .knotica/charter.json (chosen)

Mirrors the topic charter; skipped by search, lint and Obsidian; every guard exists.

### A visible root CHARTER.md

Readable in Obsidian, but scored as a page of no topic, hand-editable, and with no structured home for the stamp.

### A field of the root SCHEMA.md

Mixes the vault's evolvable constitution with its self-description; touched by migrate.

## Consequences

Positive: the charter cannot be forged by a merge or by an agent through knotica's routes; it never reaches the answer path. Negative: an older build does not know the record (no format raise), so its merges do not protect it until stage 2 merges; the owner cannot edit the charter by hand in Obsidian.

## Disconfirmation

- **Falsifier.** Refuted if, after landing, a vault's charter on the owner's vaults changes by any commit whose principal is not a person, or a merge brings one in: read by scanning the charter path's history for Knotica-Operation and principal trailers at stage 2's merge.
- **Steelmanned runner-up.** A charter open to every principal (class write) with the approval recorded as a field: cheaper conversations, and an agent could keep the charter current as the vault grows. It loses because the owner's answer 2 says no agent can write it.
- **Reversal trigger.** The owner asks for agents to revise a vault's charter, or the merge guard is found to refuse a legitimate flow (a sync of step 3.7).
