---
id: dec-133
draft_id: dec-draft-8cf31fd8
title: A generation's golden set and page existence are read at its commit through VaultVcs, as one text read and one listing of the topic's tree, in UTF-8 whatever the locale
status: accepted
category: implementation
date: 2026-12-09
summary: The diagnostic reads a generation's golden set with the existing read_file_at, and verifies it with body_sha256 of the text read, the definition the harness used to write dataset_sha256. It decides whether each cited page existed by membership in one listing of the topic's tree at the commit (git ls-tree -r -t, names quoted by git and unquoted on reading), through a new read-only method on VaultVcs's history mixin, so no cited name is a special case. That is at most three git processes per generation, none started outside core/vcs.py, and git's text is read and written as UTF-8 whatever the process's locale.
tags: [eval, retrieval, diagnostics, vcs, portability, performance]
made_by: agent
agent_type: systems-architect
branch: wip/retrieval-diagnostics
pipeline_tier: full
affected_files:
  - src/knotica/core/vcs_history.py
  - src/knotica/core/vcs.py
  - src/knotica/core/retrieval_diagnostics_read.py
affected_reqs: [REQ-04, REQ-05, REQ-08, REQ-12]
supersedes: null
re_affirms: dec-134
dissent: null
---

## Context

Absent knowledge is judged at the evaluated commit, and the golden set is the one that generation was scored on, verified by `dataset_sha256`. Both need git reads at a commit. Rule D2 allows no new module to start a process. `core/vcs.py`, which runs every git command (frozen child-process set), is one line under the 800-line ceiling. The 60-second bound is set for a window of 100 generations of 42 questions. The harness computed `dataset_sha256` as `body_sha256(store.read_text(golden))`, a digest of the text, which equals the sha256 of the bytes for a UTF-8 file with `\n` line ends.

This record was revised on 2026-12-13, before the step landed. Existence was first built as one `git cat-file --batch-check` per generation (Option 4 below). Three verifications each found a cited name that the batch could not carry or answered wrongly for (a NUL, a line break, a lone surrogate, a name in another Unicode form), and each fix added a check beside the batch. The third found that the list did not close and that git's text followed the process's locale. The owner chose to rebuild existence so that no name is a special case.

## Decision

- The golden set is read with the existing `VaultHistoryQueries.read_file_at(commit, golden_dataset_path(topic), exact_unicode=True)` and verified with `body_sha256` of the text read. It is asked of git under the topic's name exactly as given, with git's folding of an argument's Unicode form switched off.
- A failed read is told apart by one `commit_present(commit)` check: `commit_unavailable` or `golden_set_unavailable`.
- Page existence is membership in one listing. A new method, `entry_names_under(ref, folder) -> frozenset[str]`, runs `git -c core.precomposeunicode=false -c core.quotepath=true ls-tree -r -t <ref>:<folder>` and returns the names, relative to the folder, of the entries that are blobs (a file, or a symbolic link, the link itself) or trees (a folder). git quotes a name holding a control character, a quote, a backslash or a byte outside ASCII, and the method undoes that quoting and reads the bytes as UTF-8, so the listing is plain ASCII on the way and every name arrives exact. The NUL-delimited form (`-z`) was set aside: the git runner reads output as text, which turns a carriage return into a line feed, so a raw name holding one would come back altered. A submodule is a commit entry and is left out; nothing below a linked folder is listed. The reader asks once per generation and tests each cited name's page path against the set, as text compared exactly.
- A listing git cannot make raises, and the reader turns that into `commit_unavailable` for the one generation.
- git's text is read and written as UTF-8 whatever the locale: `VaultVcs._run` passes `encoding="utf-8"` in place of `text=True`, decoding strictly as before. This holds for every git call of the vault, not only the diagnostic's.
- The new methods sit on the `vcs_history` mixin and call the host's `_run`. Nothing here needs a newer git than knotica needed before: `ls-tree`'s `-r` and `-t` and git's quoting of names are as old as the command. A NUL-delimited `cat-file --batch-check -z` would have set a minimum of git 2.38, which the owner chose to avoid (2026-12-10).
- `corpus_ref` is parsed as `git:` plus 40 or 64 lower-case hex digits before any of this, so no manifest value reaches git's argument list as an option.

## Considered Options

### Option 1: existing text read plus one listing of the topic's tree (chosen)

At most three processes per generation (the golden set, the listing, and one more only when the golden read fails). The comparison is made in Python on names read strictly as UTF-8, one to a line, so a cited path holding a NUL or a lone surrogate equals no listed name, a name holding a line break is compared like any other, and letter case and Unicode form are compared as written. No check exists for a particular odd name, so none can be forgotten. A real topic's listing is small: about 100 entries on the owner's largest topic (measured 2026-12-13).

### Option 2: `file_exists_at` per cited page

No new method. Up to 42 processes per generation and 4,200 for the bound. Not exact on macOS, where git folds the Unicode form of an argument, and it counts a submodule present. Rejected.

### Option 3: a bytes-mode read added to `core/vcs.py`

A digest of raw bytes. It needs `core/vcs.py` split first (799 lines), and gains nothing on any file the freeze writes. Rejected.

### Option 4: one `git cat-file --batch-check` per generation (built first, replaced)

One process for every cited page, with `<ref>:<path>` lines on standard input and answers read by position. Line-delimited input cannot carry every name: a name holding a line break had to be asked about alone, one process each (165 seconds for a window of 100 generations citing such names, measured by the third verification); a name holding a NUL or a lone surrogate had to be filtered out before the question. Each was a check added after a verification found the case. Replaced by Option 1.

## Consequences

- A golden file is read as the evaluation that scored it read it: each carriage return followed by a line feed, and each lone carriage return, reads as one line feed, and the digest is taken of that text. So a golden file whose lines end in carriage returns is diagnosed when the manifest carries the harness's digest, and reads `golden_set_unavailable` when it carries any other, the digest of its raw bytes included. Bytes that cannot be decoded as UTF-8 read `golden_set_unavailable`. The skip is closed, never a wrong diagnosis. None of the 27 stored sets holds a carriage return.
- A tree for the topic that git cannot list in full as UTF-8 text (an object below it missing, an entry whose name is not UTF-8, which knotica never writes) makes its generation `commit_unavailable`: skipped whole, never diagnosed on a partial listing. With the batch, an odd name elsewhere in the tree was never read, so this is a generation skipped that the batch would have diagnosed.
- Undoing git's quoting is a small parser of its own (three octal digits or a letter after a backslash). It was checked against git's raw NUL-delimited answer on 600 generated names holding every control character, quotes, backslashes and non-ASCII letters, for three seeds, and was equal each time.
- The listing reads the whole topic's tree where the batch read only the cited paths. The cost grows with the topic, not with the questions.
- Under a locale that is not UTF-8, every git call of the vault now reads and writes UTF-8. Under a UTF-8 locale, which every development and CI machine has, nothing changes.
- The portability scan's frozen sets stay as they are, and `core/vcs.py` gains no line.

## Disconfirmation

- **Falsifier.** A stored generation whose golden set the harness verified (its `dataset_sha256` matches by the harness's definition) but which the diagnostic reports `golden_set_unavailable`. The measurement on the owner's vaults counts these and must find 0. Or more than three git processes for one generation, counted in a test with a counting `VaultVcs`. Or a cited name whose judgement differs from "the tree holds a blob or a tree at exactly this path".
- **Refuting measurement.** Count, on each of the owner's three vaults, the generations whose manifest's `dataset_sha256` matches the golden set read at its commit yet report `golden_set_unavailable`; any count above zero refutes the reads at the evaluated commit.
- **Steelmanned runner-up.** The batch check reads only what is cited, so it is indifferent to the size of the topic and to anything odd elsewhere in its tree, and for well-formed names it is one process and exact. Had cited names been validated when a golden set is frozen, it would have needed none of its side checks.
- **Reversal trigger.** A topic whose tree is large enough that one listing per generation shows in the 60-second bound (the bound is measured in a test at 100 generations), or a vault whose trees hold names that are not UTF-8 and whose owner needs those generations diagnosed.
