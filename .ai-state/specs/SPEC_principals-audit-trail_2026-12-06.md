# SPEC — knotica principals, audit trail and the human-touch metric

| Field | Value |
|---|---|
| **Feature** | Every commit knotica makes in a vault names who acted (kind, id, surface) and the exact operation, in four git trailers; status and the attention inbox report human touches per merged change, computed from the vault's own history |
| **Status** | Landed on the integration branch `docs/memory-core-roadmap`, verified PASS WITH FINDINGS on 2026-12-06 (no FAIL; the findings were closed in follow-up commits or recorded). Not yet merged to `main` |
| **Tier** | Standard |
| **Sources** | The pipeline's `SYSTEMS_PLAN.md` (`## Behavioral Specification`, 18 requirements, and `## Acceptance Criteria`, adopted verbatim at spec digest `sha256:d923394a3ca7`), its `traceability.yml`, and its `VERIFICATION_REPORT.md` |
| **Date** | 2026-12-06 |

Roadmap step: "Principals, audit trail, human-touch metric" in `ROADMAP.md` § 10.

## Goal

Every commit knotica makes in a vault records who acted (a principal: kind, id and surface) and the exact operation as git commit trailers, and knotica reports human touches per merged change, computed from the vault's own history, in `knotica status` and the attention inbox.

## Requirements

### Observable Surface

Names a requirement may cite. Each is already public, or was fixed by the owner on 2026-12-05, or is a value this spec fixes and flags for the owner.

- `Knotica-Principal-Kind`, `Knotica-Principal-Id`, `Knotica-Surface`, `Knotica-Operation` -- the four git commit trailer keys, written in this order. The first three were fixed by the owner on 2026-12-05; the fourth, naming the exact operation, was added by the owner on 2026-12-06.
- `human`, `agent`, `gate`, `policy` -- the only allowed values of the kind trailer, fixed by the owner. `human`: a person decided the action, directly or by instructing an agent in a conversation. `agent`: an agent or a script acting on its own, such as a worker. `gate`: knotica's gate carrying out its verdict on a candidate. `policy`: a standing rule acting with nobody deciding at the time, such as the loop running on its schedule.
- `cli`, `mcp`, `dashboard`, `loop` -- the only allowed values of the surface trailer: the command line, the MCP server, the dashboard, and a loop pass running on its own schedule (the background service or a watch run). `mcp` comes from the owner's approved example; the four entry points come from the owner's success definition.
- `store-source`, `write-page`, `create-topic`, `curate-example`, `golden-freeze`, `golden-review`, `rebaseline`, `baseline-policy`, `arena-promote`, `compile-promote`, `loop-promote`, `guillotine-verdict`, `note-capture`, `note-reanchor`, `note-detach`, `note-archive`, `gap-review`, `suggestion-review` -- the values of the operation trailer that are human decisions.
- `loop-state`, `quarantine-record`, `merge-attribute`, `arena-state`, `compile-state`, `eval-record`, `metrics-record`, `baseline-probe`, `gap-record`, `suggestion-propose`, `seed-train`, `gate-merge`, `gate-outcome`, `observe-merge`, `migrate`, `repair`, `vault-init` -- the values of the operation trailer that are not human decisions. The two lists together are the closed set of the operation trailer; a value, once used, is never renamed or removed.
- `owner` -- the id recorded when a person's id is not declared (this spec's value; flagged for the owner).
- `unknown` -- how a commit without valid principal trailers reads (fixed by the owner).
- `knotica status`, `--json`, `--nudge`, `knotica home` -- existing commands and flags.
- `wiki_status`, `summary`, `attention` -- the existing MCP status tool and two of its existing views.
- `home` -- the existing MCP lane router tool, which takes no arguments and reads no vault.
- `log.md` -- the vault's existing operation log.
- `make verify` -- the existing verification chain.
- `knotica-memory` -- the evidence base, the knotica project's own vault.

Example of a commit message after this change: an owner-steered page write over MCP with no declaration (the subject line is today's, unchanged). The owner's approved example, `agent` with id `claude-code` over `mcp`, is what the same commit records when the calling agent declares itself.

```
knotica(write_page): memory-core — Principals and the audit trail

Knotica-Principal-Kind: human
Knotica-Principal-Id: owner
Knotica-Surface: mcp
Knotica-Operation: write-page
```

### Scope and limits

- In scope: recording the principal on every commit knotica makes; how a request declares one; which operations are human decisions; the metric, its definition, and where it is shown.
- Limit: locally the principal is self-declared. Nothing checks that a caller is who it says it is until a later step authenticates principals. Nothing in this change grants or refuses an action by principal.
- Limit: the metric sees only decisions that end in a commit. A decision that commits nothing (a conversation message, confirming a billed run, the ingest preview) is not counted. Its unit, a committed decision, differs from the hand count of owner messages recorded as the baseline, so the two are not comparable.
- Out of scope: showing the metric in the dashboard; a breakdown by topic, by kind or by operation; changing the `home` MCP tool, which stays argument-free and reads no vault; rewriting or annotating any existing commit.

### REQ-01: Every commit knotica makes names its principal

**When** knotica makes any commit in a vault, in a clone of a vault or on a branch of one (the commit of a mutating operation, a merge knotica makes, or the commit that initializes a new vault)
**the system** ends the commit message with the trailers `Knotica-Principal-Kind`, `Knotica-Principal-Id`, `Knotica-Surface` and `Knotica-Operation`, each exactly once and in that order, as a trailer block that standard git trailer parsing reads back with the same four values
**so that** git history alone tells who acted, and what exactly they did, on every change knotica made, with no second record to keep in step

### REQ-02: Existing records keep their shape

**When** an operation commits with its principal recorded
**the system** writes the same commit subject line, the same `log.md` entry, the same git author and committer, and the same number of commits that the operation would have produced before this change, and a no-op operation still makes no commit
**so that** every reader of the commit subject grammar, of `log.md` and of its OKF round trip keeps working unchanged, and one mutating operation still makes one commit

### REQ-03: The surface names the entry point

**When** a mutating request enters through the command line, the MCP server, the dashboard, or a loop pass running on its own schedule
**the system** records `cli`, `mcp`, `dashboard` or `loop` respectively as the surface, and a loop pass started by a single call records the surface of that call
**so that** every commit says through which entry point the action came

### REQ-04: A declared principal is recorded for that call only

**When** a request to a mutating operation declares a principal kind, and an id where one is declared
**the system** records that kind and id on every commit the operation makes, and the next request that declares nothing records the default principal of its entry point, never a value declared by an earlier request
**so that** a worker, a script or an agent can say who it is, and no declaration outlives the call that made it

### REQ-05: An undeclared principal takes its entry point's default

**When** a mutating request declares no principal
**the system** records kind `human` with id `owner` when the request entered through the command line, the MCP server or the dashboard, and kind `policy` with id `loop` for a loop pass running on its own schedule; a request that declares kind `human` without an id records id `owner`, and an id given as an empty value counts as no id declared, on every entry point
**so that** a missing declaration can only raise the human-touch count, never hide a person's decision behind a worker's name

### REQ-06: A gate's verdict is recorded as the gate

**When** a gate's verdict makes a commit (a kept candidate merged into the vault's default branch, or the record of a rejected candidate)
**the system** records kind `gate` and an id naming that gate on that commit, whatever principal started the run that reached the gate
**so that** what the gate decided is never counted as the decision of whoever started the run

### REQ-07: An invalid declaration is refused

**When** a request declares a kind outside `human`, `agent`, `gate` and `policy`, or declares kind `agent`, `gate` or `policy` without an id (an empty id counting as none), or declares a non-empty id that is longer than 64 characters or holds anything other than letters, digits, dot, underscore, hyphen and at-sign
**the system** refuses the operation with that surface's invalid-argument error (an invalid-argument envelope over MCP, the misuse exit status on the command line) naming the offending value, and makes no commit
**so that** a declaration can never inject extra trailers or lines into a commit message, and every recorded id is one a reader can trust to be well-formed

### REQ-08: Every committing operation is classified

**When** an operation that makes a vault commit is added or changed without being declared, exactly once, as a human decision or not
**the system** fails `make verify` with a message naming the operation
**so that** no kind of commit is silently left out of the human-touch count or let into it

### REQ-09: Which operations are human decisions

**When** the system classifies a commit by the exact operation its trailer block records
**the system** treats as human decisions: storing a source, writing a page, creating a topic, curating an example, reviewing or freezing the golden set, re-baselining a topic, promoting a candidate into the vault (a compiled program, a loop result or an arena winner), approving or rejecting a source candidate, a guillotine verdict, capturing, re-anchoring or archiving a note, and reviewing a gap or a suggestion; and treats as not human decisions: a record of what a run produced or where it stands (an evaluation, a metrics record, the state of the loop, the arena or a compile, a gap record or a suggestion the system proposes, the record of a rejected candidate, a gate's merge, a merge that brings a run's result home) and vault upkeep (initialization, migration, repair, reflowing sources)
**so that** a touch counts a choice a person made, not the bookkeeping that follows from one

### REQ-10: What a merged change is

**When** the system computes the metric for a vault
**the system** counts as one merged change each commit on the vault's default branch, reached from its tip by following first parents only; a merge commit's change also holds every commit that merge brought in which was not already on that line
**so that** a change landed directly and a branch the gate merged each count once, and the metric is defined today, when almost no change passes a gate

### REQ-11: Human touches per merged change

**When** the system computes the metric for a vault
**the system** counts as attributed a change whose default-branch commit carries a complete, valid trailer block; counts as one human touch each commit in an attributed change whose kind is `human` and whose recorded exact operation is a human decision; and reports touches per merged change as the human touches divided by the attributed changes, or as empty when there is no attributed change
**so that** the headline number measures a person's committed decisions per change, and a vault with no attributed history shows no number rather than a misleading zero

### REQ-12: Older commits read as unknown

**When** a commit carries no Knotica trailers, an incomplete set of the four, or a value outside the allowed sets (an exact operation outside the closed set included) (every commit made before this change, a commit made by hand, or one made by another tool)
**the system** reads its principal as `unknown`, counts its change as unattributed, and neither rewrites nor annotates it
**so that** history made before this change neither inflates nor deflates the metric, and no existing vault needs a migration

### REQ-13: Status reports the metric

**When** a person runs `knotica status`, as a table or with `--json`, or an agent calls `wiki_status` in its `summary` view
**the system** reports, for the whole vault, the human touches, the attributed changes, the unattributed changes, and touches per merged change, alongside everything those surfaces report today
**so that** the owner and any agent can read the headline metric from the vault's own history on demand

### REQ-14: The attention inbox shows the metric

**When** a person runs `knotica home`, or `knotica status` with `--nudge`, or an agent calls `wiki_status` in its `attention` view
**the system** shows the same four numbers as REQ-13, and states plainly that no change is attributed yet when that is the case
**so that** the figure is in front of the owner at the start of every session

### REQ-15: An unreadable history never breaks status or the inbox

**When** the vault's history cannot be read while status or the inbox is gathered
**the system** reports the metric as unavailable and returns every other part of the status and the inbox as before, and `knotica home` still exits 0
**so that** the metric can never break the session-start hook or hide the rest of the vault's state

### REQ-16: The metric separates a person's ingest from a worker's

**When** one ingest is carried out in a session the owner steers, with its calls declaring nothing, and another ingest is carried out by a worker whose calls declare kind `agent`
**the system** raises the human-touch count by the number of commits the first ingest made (one for each source stored, each page written and each topic created), leaves it unchanged for the second, and raises the change count for both
**so that** the metric can tell a person's work from a worker's on real history, as the roadmap's falsifier demands

### REQ-17: The operation trailer names the exact operation

**When** knotica commits an operation whose subject line names a broader operation than the one performed, or makes a commit whose subject names no operation
**the system** records in `Knotica-Operation` the exact operation: `rebaseline` or `baseline-policy` for a person's change to a topic's baseline and `loop-state` for the loop's own bookkeeping, though all three share one subject operation; `arena-promote` for promoting an arena winner and `arena-state` for the arena's own records; `golden-freeze` for freezing the golden set and `curate-example` for curating one example; for a merge, `compile-promote` or `loop-promote` when a person promotes, `gate-merge` when a gate keeps a candidate and `observe-merge` when a run's result is brought home; and `vault-init` for the commit that initializes a new vault
**so that** which operation a commit performed is read from recorded data, never guessed from its title or from a branch name

### REQ-18: Callers are told to leave the declaration empty

**When** a caller reads the description of the principal declaration on any mutating MCP tool, or the help of the command-line declaration flags
**the system** tells it to leave the declaration empty unless it was told to declare a principal, and says that an empty declaration records the owner
**so that** a model does not fill in `agent` on its own initiative and record an owner-steered session as an agent's work

## Acceptance Criteria — final walk

Verdicts are the verifier's, against the tree at `844b34f` plus the follow-up commits.

- [x] **PASS.** Every commit knotica makes in a vault, a clone of one or a branch of one carries the four trailers, each once, in a fixed order, with values from the allowed sets, the fourth naming the exact operation (REQ-01, REQ-03, REQ-17).
- [x] **PASS.** The commit subject line, the `log.md` entry, the git author and committer, and the count of commits per operation are unchanged; the existing tests of the commit subject grammar, the log grammar and its OKF round trip pass without edits (REQ-02).
- [x] **PASS.** A declared principal is recorded on every commit its operation makes, applies to that one call only, and an invalid declaration is refused with no commit (REQ-04, REQ-07).
- [x] **PASS.** An undeclared request records the default principal of the entry point it came through, and a gate's verdict records kind `gate` (REQ-05, REQ-06).
- [x] **PASS.** Every operation that makes a vault commit is declared, once, as a human decision or not, and `make verify` fails on one that is not (REQ-08, REQ-09).
- [x] **PASS.** `knotica status` (table and `--json`), `wiki_status` in its `summary` view, `knotica home`, `knotica status` with `--nudge`, and `wiki_status` in its `attention` view report human touches, attributed changes, unattributed changes and touches per merged change for the whole vault (REQ-10, REQ-11, REQ-13, REQ-14).
- [x] **PASS.** Commits without a complete, valid trailer block read as `unknown`, count as unattributed, and are never rewritten; an existing vault needs no migration (REQ-12).
- [x] **PASS.** A vault whose history cannot be read still returns the rest of its status and inbox, and `knotica home` still exits 0 (REQ-15).
- [~] **WARN.** Falsifier, on real history: on `knotica-memory`, after this change lands, an ingest the owner steers and an ingest a worker carries out are both recorded; the human-touch count rises with the first by the number of commits it made, and does not move with the second, while the change count rises with both; the owner-steered session's calls are confirmed to have left every declaration empty. The before and after numbers are written down as a measurement in the project's measurements record (REQ-16).
- [x] **PASS.** The user-facing documentation of the trailers and of the metric states that a local principal is self-declared and not authenticated, and that the metric counts committed decisions, not conversation messages.
- [x] **PASS.** The description of the declaration on every mutating MCP tool, and the help of the command-line declaration flags, tell a caller to leave them empty unless it was told to declare a principal (REQ-18).
- [x] **PASS.** `make verify` is green; no code or test cites a roadmap step id or a requirement id.

**Result: 11 of 12 pass; one carries a warning.** The falsifier's counts behave as required on the
owner's real vault (`.ai-state/measurements/PRINCIPALS_FALSIFIER.md`). What stays open is whether a
model fills in the declaration unprompted, which needs a live session on the installed build.

## Key Decisions

Three decision drafts carry the reasoning. They are numbered when the branch merges to `main`; until
then they are the three files dated `20261206` under `.ai-state/decisions/drafts/`.

| Draft (by title) | Why (one line) |
|---|---|
| Every vault commit carries principal trailers, written by the commit writer from an explicitly passed Principal | Merges and a new vault's first commit do not pass through the transaction, so the commit writer is the one place that covers every commit; the principal is a required argument, never ambient |
| Callers declare a principal per call; undeclared calls default to the owner, a scheduled loop to the loop policy | A forgotten declaration can only over-count the owner; nothing is stored between calls |
| Human touches per merged change are computed from first-parent history, classifying each commit by its recorded operation | A fourth trailer names the exact operation from a closed set, so a decision is told from a record by data; one history read, no cache |

Decisions taken during implementation, each recorded as an answered question in the pipeline:

- An id given as an empty value counts as no id declared, on every entry point.
- The closed set of operation values grew from 33 to 35 (`baseline-probe`, `gate-outcome`): one value cannot keep two commit subjects, and no subject may change.

## Traceability

Rendered from the pipeline's reconciled `traceability.yml`. Each row counts the acceptance test
functions and the unit tests recorded for the requirement and names the first few.

**Status vocabulary**: `COVERED` — implementation and tests both present; `UNTESTED` — no test recorded.

### Matrix

| Requirement | Test(s) | Implementation | Status |
|---|---|---|---|
| REQ-01 | 3 acceptance, 39 unit: `test_a_rendered_block_reads_back_to_the_same_principal_and_operation`, `test_a_bound_function_supplies_the_test_principal`, `test_an_explicit_principal_wins_over_the_bound_one` (+39 more) | `VaultVcs.commit_paths`, `VaultTransaction`, `render_trailer_block` (+69 more) | COVERED |
| REQ-02 | 4 acceptance, 3 unit: `test_a_commit_with_a_principal_keeps_the_subject_and_the_identity`, `test_a_member_leaves_the_subject_the_log_entry_and_the_commit_count_as_its_name_does`, `test_a_no_op_transaction_still_makes_no_commit` (+4 more) | `VaultVcs.commit_paths`, `VaultTransaction`, `write_page` (+3 more) | COVERED |
| REQ-03 | 5 acceptance, 2 unit: `principal surface on the dashboard's calls`, `test_a_loop_command_that_is_one_call_runs_as_the_caller_on_the_cli_surface`, `test_a_page_written_over_mcp_without_a_declaration_names_the_owner_as_a_human_through_mcp` (+4 more) | `resolve_principal`, `write_page`, `store_source` (+49 more) | COVERED |
| REQ-04 | 2 acceptance, 24 unit: `test_an_id_holding_a_newline_or_a_trailer_is_refused_by_the_constructor`, `test_an_id_of_exactly_sixty_four_characters_is_accepted`, `test_one_call_declaration_leaves_no_state_for_the_next_call` (+23 more) | `Principal`, `resolve_principal`, `write_page` (+28 more) | COVERED |
| REQ-05 | 6 acceptance, 4 unit: `test_no_kind_and_no_id_default_to_the_owner_human_on_every_defaulted_surface`, `test_a_human_without_an_id_is_the_owner`, `test_resolver_maps_every_valid_declaration_to_its_principal` (+7 more) | `parse_declaration`, `resolve_principal`, `write_page` (+15 more) | COVERED |
| REQ-06 | 1 acceptance, 11 unit: `test_the_gate_principal_keeps_only_the_surface_of_the_run_that_reached_it`, `test_a_run_with_no_principal_gives_the_verdict_none_rather_than_half_a_block`, `test_a_kept_candidate_is_merged_by_the_gate_even_when_a_declared_agent_started_the_run` (+9 more) | `gate_principal`, `_merge_or_leave_clean`, `discard` (+7 more) | COVERED |
| REQ-07 | 5 acceptance, 6 unit: `test_an_unknown_kind_is_refused_naming_the_value`, `test_an_id_without_a_kind_is_refused_naming_the_id`, `test_resolver_refuses_an_invalid_declaration_naming_the_offending_value` (+8 more) | `Principal.__post_init__`, `resolve_principal`, `write_page` (+5 more) | COVERED |
| REQ-08 | 0 acceptance, 16 unit: `test_the_closed_set_equals_the_frozen_set_of_thirty_three_values`, `test_each_operation_is_classified_as_the_spec_says`, `test_a_writer_given_no_principal_is_refused_and_commits_nothing` (+13 more) | `OPERATION_BY_TRAILER`, `VaultVcs.commit_paths`, `VaultVcs.merge_branch` (+4 more) | COVERED |
| REQ-09 | 4 acceptance, 20 unit: `test_each_operation_is_classified_as_the_spec_says`, `test_the_merge_operations_are_exactly_the_four_named_ones`, `test_a_writer_given_a_principal_records_its_block_and_keeps_the_subject` (+21 more) | `TransactionOperation`, `MergeOperation`, `InitOperation` (+43 more) | COVERED |
| REQ-10 | 1 acceptance, 3 unit: `test_a_branch_merged_by_a_gate_counts_once_and_holds_its_commits`, `test_a_commit_already_on_the_line_is_not_counted_again_through_a_merge`, `test_a_real_branch_merged_without_fast_forward_is_one_change` (+1 more) | `compute_touch_metric`, `commit_rows` | COVERED |
| REQ-11 | 4 acceptance, 5 unit: `test_initialization_is_attributed_and_not_a_touch`, `test_a_worker_decision_is_attributed_and_not_a_touch`, `test_a_person_recording_a_run_is_attributed_and_not_a_touch` (+6 more) | `compute_touch_metric`, `commit_rows`, `Measured` (+2 more) | COVERED |
| REQ-12 | 1 acceptance, 6 unit: `test_a_block_missing_any_one_key_reads_as_none`, `test_a_block_repeating_any_key_reads_as_none`, `test_an_operation_outside_the_closed_set_reads_as_none` (+4 more) | `read_trailer_block`, `compute_touch_metric` | COVERED |
| REQ-13 | 1 acceptance, 2 unit: `test_a_vault_with_only_its_template_commit_reports_no_attributed_change`, `test_a_person_s_decision_is_one_touch_over_one_attributed_change`, `test_status_reports_the_four_numbers_for_the_whole_vault` | `_human_touch`, `touch_metric_payload`, `_render_human_touch` | COVERED |
| REQ-14 | 2 acceptance, 2 unit: `test_the_inbox_prints_the_metric_line_from_the_payload_block`, `test_the_inbox_renders_a_payload_with_no_block_without_a_metric_line`, `test_the_inbox_shows_the_four_numbers_for_the_whole_vault` (+1 more) | `_human_touch`, `touch_metric_from_payload`, `render_nudge` | COVERED |
| REQ-15 | 2 acceptance, 5 unit: `test_a_repository_with_no_commit_is_unavailable`, `test_a_directory_that_is_not_a_repository_is_unavailable`, `test_a_history_git_cannot_be_parsed_from_is_unavailable` (+4 more) | `read_touch_metric`, `Unavailable`, `touch_metric_payload` | COVERED |
| REQ-16 | 1 acceptance, 1 unit: `test_a_person_s_decision_is_one_touch_over_one_attributed_change`, `test_an_owner_steered_ingest_raises_the_touches_and_a_worker_ingest_does_not` | `_human_touch` | COVERED |
| REQ-17 | 7 acceptance, 40 unit: `test_every_overloaded_subject_name_splits_into_the_exact_members`, `test_the_subject_name_is_the_string_the_writer_passes_today`, `test_only_the_commit_writer_and_the_scaffold_build_a_commit_or_merge_argv` (+44 more) | `VaultVcs.merge_branch`, `scaffold_vault`, `VaultVcs.commit_paths` (+62 more) | COVERED |
| REQ-18 | 2 acceptance, 2 unit: `test_every_declaration_alias_tells_a_caller_to_leave_it_empty_to_record_the_owner`, `test_the_three_aliases_share_one_description_so_no_parameter_drifts_from_the_others`, `test_every_mutating_mcp_tool_describes_its_declaration_as_left_empty_to_record_the_owner` (+1 more) | `PrincipalKind`, `PrincipalId`, `PrincipalSurface` (+37 more) | COVERED |
