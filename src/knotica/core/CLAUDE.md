# `core/` — vault semantics and the single mutation path

The most load-bearing rule in the repo lives here: **every vault mutation flows through one code path.**

## The single writer

`core/transaction.py::VaultTransaction` is the only caller of `store.write_text_atomic` / `delete` **codebase-wide**, and `tests/test_architecture_boundaries.py` fails the build if that stops being true. A transaction is one atomic unit: flock → buffered secret-scrubbed writes → atomic apply → `log.md` append → exactly one git commit, path-scoped.

Consequences worth internalizing before you write code here:

- **Never call the store directly.** If you need to write, open a transaction or call an existing operation.
- **A no-op transaction makes zero commits**, not an empty one. That is the one sanctioned exception to one-commit-per-op.
- **`log.md` cannot be written as a normal target** — `_normalize_write_path` raises. A full log re-render declares itself via `VaultTransaction.rewrite_log()`, which composes with the entry the transaction appends. `index.md` is likewise maintained by the tools, from the `index_entry` a caller passes.
- `vcs.commit_paths` scopes both the `add` and the `commit` to declared paths, so an operation never sweeps up a user's unrelated dirt. Preserve that when adding an operation.

## `operations/`

One module per mutating operation. Ten open exactly one `VaultTransaction` each — `write_page`, `store_source`, `create_topic`, `curate_example`, `migrate`, `guillotine`, `capture_note`, `reanchor_note`, `reflow_sources`, `record_noise`. Three carry none of their own: `doctor_repair`; `promote_note`, which delegates to `curate_example` or `gapfill.report_gap`; and `adopt_band`, which reads and decides inside `vault_mutation_span` and writes through `loop_state.write_loop_state`, the one place the loop's state reaches a transaction. `candidate_scope.py` routes a write onto a candidate worktree instead of the live vault.

Adding an operation: put it here, give it exactly one transaction, and let the MCP and CLI adapters delegate to it. Adapters must not grow their own write logic.

## Two distinctions that are easy to conflate

- **Topic identity vs path classification.** `topics.py` answers "is this a topic? which topics exist?" against the store. `vault_layout.py` is its pure, store-free counterpart for classifying a *path*. Reach for the one that matches what you actually have.
- **Notes stay off scored surfaces by two independent mechanisms**: omission from `SCORED_FAMILIES`, *and* explicit filters at each point of use. They are not redundant and must not be collapsed into one — removing either silently contaminates eval.

## Capability classes and the access decision

`capabilities.py` declares every unit's class as immutable data; `access.py::decide` is the one pure decision over it. Both are standard library plus `principal` and `operation_classes`: no file, clock or vault. The decision is called **only at an entry point's edge** (`call_tool`, the command line's `main`, each scheduled tick), never inside an operation; two checks sit inside `core/`, and no more. The `VaultTransaction` backstop refuses an instrument operation to a principal that is not a person. The loop-state writer's (`loop_state.write_loop_state`) is the second, and it reads the stored state inside `vault_mutation_span`, so what it keeps is what is stored when the commit is made, never a copy read before the lock. It guards the baseline, the band and the measurements: a baseline (value, instrument, corpus, golden set, `baseline_runs` and `baseline_measurements`) changes only by a hand-set operation or with its reading (`Reading`, the scalar and harness version the baseline was taken from, which justifies one run and never a mean); a write with no reading keeps the stored baseline whole and writes the rest; no such write changes the baseline's policy (only `set_baseline_policy` does); and the band and its multiples change only by `band-adopt` (`operations/adopt_band.py`), which takes the band and the baseline from its caller and every other field from what is stored. Neither check stops code inside the process that fabricates an evaluation. A pass that measured a baseline cannot replace one a person set while it was evaluating (`td-086`): it re-reads the stored baseline inside the lock, decides against that, and writes no baseline of its own when it moved.

Two further guards keep the band and the records out of reach of a merge and a comparison. `vcs.merge_branch` refuses, before git merges anything, a branch whose own commits change a topic's `loop-state.json`, a measurement record under `.knotica/noise/` or the topic's frozen golden set (`golden.jsonl` or `MANIFEST.json` in `.knotica/datasets/`, written only by a person's freeze, `evals/golden/freeze.py`), or leave a link (a symbolic link or a gitlink) at the vault's top level, at a topic's `.knotica` or anywhere under it, or a file where `<topic>/.knotica`, `<topic>/.knotica/noise` or `<topic>/.knotica/datasets` belongs (`MachineRecordMergeError`, naming each path and what it is; the rule is `vault_layout.merge_refusal`). The store reads through a link, so a link standing in for one of those folders would carry a forged state or record kept under a name nothing protects; and a merged golden set would make the band in use stale, taking it out of use with no person's act. So the loop state, the records and the golden set reach the default branch only by their own writers; only the branch's net change since its fork counts, so what the default branch wrote after the fork never counts against the branch, and a link among a topic's pages, the review's staging files, the training set (`qa.jsonl`) and a compile's `compiled/MANIFEST.json` still merge. And `comparison.py` is the one decision: every comparison of a scalar with a baseline goes through `decide` at one of twelve members declared there (`Member`, `MEMBER_RULES`), and `tests/test_comparison_fitness.py` fails the build when any other module compares a scalar with a baseline or reaches the decision. A new member is a change to the specification, not a convenience.

## The loop cluster

`loop.py` plus its siblings (`loop_observe`, `loop_gap_redirect`, `loop_state`, `loop_heartbeat`, `loop_progress`, `loop_factory`, `loop_promote`, `loop_retry_backoff`, `loop_attempt`, `loop_cadence_config`, `arena`, `arena_resolve`, `candidate_gate`, `branch_namespaces`, `branch_scoreboard`, `branch_delete`, `best_effort`).

- **`loop_factory.build_loop_runner` is the one construction seam.** Both real call sites — the CLI watcher and the service daemon — go through it. When a knob has to reach every runner, resolve it *in the factory*, not at each call site: a caller that forgets is how documented config silently reaches nothing.
- **`branch_namespaces.py` declares every branch prefix once.** Never hardcode a `loop/...` string elsewhere.
- Loops always operate on a clone. A guard refuses to start if the clone destination resolves to the live vault root.

Mechanism narrative for humans: [`docs/self-improvement.md`](../../../docs/self-improvement.md).
