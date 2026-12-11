---
id: dec-draft-8cf31fd8
title: A generation's golden set and page existence are read at its commit through VaultVcs, batched, with the harness's own digest
status: proposed
category: implementation
date: 2026-12-09
summary: The diagnostic reads a generation's golden set with the existing read_file_at, and verifies it with body_sha256 of the text read, the definition the harness used to write dataset_sha256. It tests every cited page of a generation in one git cat-file --batch-check through a new read-only method on VaultVcs's history mixin. That is at most two git processes per generation, and none started outside core/vcs.py; core/vcs.py itself is not edited.
tags: [eval, retrieval, diagnostics, vcs, portability, performance]
made_by: agent
agent_type: systems-architect
branch: wip/retrieval-diagnostics
pipeline_tier: full
affected_files:
  - src/knotica/core/vcs_history.py
  - src/knotica/core/retrieval_diagnostics_read.py
affected_reqs: [REQ-04, REQ-05, REQ-08, REQ-12]
supersedes: null
re_affirms: dec-draft-fbef957c
dissent: null
---

## Context

Absent knowledge is judged at the evaluated commit, and the golden set is the one that generation was scored on, verified by `dataset_sha256`. Both need git reads at a commit. Rule D2 allows no new module to start a process. `core/vcs.py`, which runs every git command (frozen child-process set), is one line under the 800-line ceiling. The 60-second bound is set for a window of 100 generations of 42 questions. The harness computed `dataset_sha256` as `body_sha256(store.read_text(golden))`, a digest of the text, which equals the sha256 of the bytes for a UTF-8 file with `\n` line ends.

## Decision

- The golden set is read with the existing `VaultHistoryQueries.read_file_at(commit, golden_dataset_path(topic))` and verified with `body_sha256` of the text read.
- A failed read is told apart by one `commit_present(commit)` check: `commit_unavailable` or `golden_set_unavailable`.
- Page existence is one new method, `objects_present_at(ref, paths) -> frozenset[str]`. It is one line-delimited `git cat-file --batch-check` with `<ref>:<path>` lines on standard input and `optional_locks=False`, its answers read by position: a file, a symbolic link (the link itself, never followed) or a folder at exactly the path is present, and anything else is absent, a submodule included.
- A name that cannot travel on a line (it holds a line break or ends in a carriage return) is asked about alone, by the kind `git -c core.precomposeunicode=false cat-file -t` reports for it. The setting keeps the answer exact where git on macOS would otherwise fold the Unicode form of an argument. Nothing here needs a newer git than knotica needed before: a NUL-delimited batch would have set a minimum of git 2.38, which the owner chose to avoid (2026-12-10).
- Both new methods sit on the `vcs_history` mixin and call the host's `_run`.
- `corpus_ref` is parsed as `git:` plus 40 or 64 lower-case hex digits before any of this, so no manifest value reaches git's argument list as an option.

## Considered Options

### Option 1: existing text read plus one batched existence check (chosen)

At most two processes per generation (200 for the bound, 42 for the owner's largest topic). No edit to `core/vcs.py`. The digest is the harness's own definition.

### Option 2: `file_exists_at` per cited page

No new method. Up to 42 processes per generation and 4,200 for the bound. Rejected for cost.

### Option 3: a bytes-mode read added to `core/vcs.py`

A digest of raw bytes. It needs `core/vcs.py` split first (799 lines), and gains nothing on any file the freeze writes. Rejected.

## Consequences

- A golden file is read as the evaluation that scored it read it: each carriage return followed by a line feed, and each lone carriage return, reads as one line feed, and the digest is taken of that text. So a golden file whose lines end in carriage returns is diagnosed when the manifest carries the harness's digest, and reads `golden_set_unavailable` when it carries any other, the digest of its raw bytes included. Bytes that cannot be decoded read `golden_set_unavailable`. The skip is closed, never a wrong diagnosis. None of the 27 stored sets holds a carriage return.
- The portability scan's frozen sets stay as they are.

## Disconfirmation

- **Falsifier.** A stored generation whose golden set the harness verified (its `dataset_sha256` matches by the harness's definition) but which the diagnostic reports `golden_set_unavailable`. The measurement on the owner's vaults counts these and must find 0. Or more than three git processes for one generation, counted in a test with a counting `VaultVcs`.
- **Refuting measurement.** Count, on each of the owner's three vaults, the generations whose manifest's `dataset_sha256` matches the golden set read at its commit yet report `golden_set_unavailable`; any count above zero refutes the reads at the evaluated commit.
- **Steelmanned runner-up.** `file_exists_at` per page reuses a tested method unchanged. At the owner's real sizes (21 generations, about 25 cited pages) it is a few hundred processes, likely a few seconds. It is not exact on macOS, where git folds the Unicode form of an argument, and it counts a submodule present.
- **Reversal trigger.** If the batch's answers prove fragile against git's output (an `ambiguous` line), ask about the affected names alone, as is already done for a name that cannot travel on a line.
