# SPEC — knotica capability classes, the access decision and the portability ratchet

| Field | Value |
|---|---|
| **Feature** | Every unit of work knotica offers (a tool, an action, a command, a mode, the scheduled loop pass) has one capability class; one access decision, called once at the edge of every entry point, refuses what the shipped policy does not grant; only a person can change the instrument; process and OS coupling is frozen by a source ratchet; the lean installation is checked on Python 3.12 and 3.13 |
| **Status** | Landed on the integration branch `docs/memory-core-roadmap`. First verification on 2026-12-07 was FAIL (one failure, three warnings); six rework steps followed; re-verified PASS WITH FINDINGS the same day (no FAIL; four warnings, each closed or recorded). Not yet merged to `main` |
| **Tier** | Full |
| **Sources** | The pipeline's `SYSTEMS_PLAN.md` (`## Behavioral Specification`, 25 requirements, and `## Acceptance Criteria`, adopted verbatim at spec digest `sha256:9ca34473b36e`), its `traceability.yml`, its `ACCEPTANCE_TESTS.md` (thirteen answered spec questions) and its `VERIFICATION_REPORT.md` |
| **Date** | 2026-12-07 |

Roadmap step: "Capabilities, access seam, portability ratchet" in `ROADMAP.md` § 10.

## Goal

Every unit of work knotica offers (each MCP tool and action, each command, and the loop pass on its schedule) has exactly one capability class, and one check, made at every entry point before anything happens, refuses a call whose principal's kind the policy does not grant that class; meanwhile process and operating-system coupling cannot spread beyond the modules that use it today, and the server stays importable without the `evals` extra on Python 3.12 and 3.13.

## Requirements

### Observable Surface

Names a requirement may cite. Each is already public, or is fixed by the owner or the roadmap, or is a value this spec fixes and flags for the owner.

- `read`, `write`, `operate`, `admin`, `instrument` -- the five capability classes, the closed set named by the roadmap. Their meaning is REQ-02.
- `human`, `agent`, `gate`, `policy` -- the principal kinds of step 1.1. `owner` -- the id a call that declares nothing records. `loop` -- the id and the surface of a pass on its schedule. `best` -- the baseline policy that keeps a high-water mark.
- `cli`, `mcp`, `dashboard` -- the surfaces of step 1.1.
- `principal_kind`, `principal_id`, `principal_surface` -- the MCP declaration parameters, published today by `curate_example`, `gap_report`, `note_capture`, `store_source`, `write_page`, `vault` and the lane tools `learn`, `answer`, `improve`, `fill` and `tend`. From this step every published tool except `home` publishes them (owner's decision): `ingest_progress`, `list_links`, `list_topics`, `open_dashboard`, `query`, `read_page`, `read_protocol`, `search` and `wiki_status` gain them.
- `--principal-kind`, `--principal-id` -- the command-line declaration flags. Every command accepts them today (verified at `69d8833`: they come with the shared flags every command's parser carries); fifteen leaf commands ignore them (`status`, `home`, `prompt`, `mcp`, `learn`, `answer`, `desktop install`, `desktop status`, `service install`, `service uninstall`, `service status`, `tend doctor`, `tend doctor repair`, `tend okf check`, `tend okf export`; the research counts the two groups as one command each, hence its twelve).
- `home`, `learn`, `answer`, `improve`, `fill`, `tend`, `vault`, `open_dashboard`, `search`, `read_page`, `list_topics`, `list_links`, `read_protocol`, `wiki_status`, `query`, `store_source`, `write_page`, `curate_example`, `note_capture`, `gap_report`, `ingest_progress` -- the 21 published MCP tools.
- `datasets`, `golden`, `loop`, `compile`, `branches`, `arena`, `notes`, `vault_health`, `create_topic`, `baseline_probe`, `metrics_read`, `prompt_diff`, `gaps_read`, `gapfill_discover`, `review_gap`, `suggestions_read`, `suggestions_review`, `source_ingest_open`, `source_ingest_submit`, `session_status`, `ingest_activity_read`, `lint_check` -- verbs reached through a lane tool, which takes the verb as `action` and the verb's own action as `<verb>_action`.
- `freeze`, `bootstrap`, `bootstrap_train`, `inventory`, `records` -- actions of `datasets`. `save`, `load` -- actions of `golden`. `run_once`, `run_eval`, `set_baseline`, `rebaseline`, `baseline_policy`, `cadence` -- actions of `loop`. `run`, `status`, `promote` -- actions of `compile`. `use`, `add`, `create`, `list` -- actions of `vault`.
- `mode`, with values `dry-run` and `apply` -- the preview-or-apply argument of mutating actions. `confirm` -- the argument that carries the second phase of a two-phase billed call. `target`, with value `trainset` -- the destination argument of `promote` of `notes`.
- `init`, `desktop install`, `desktop status`, `mcp`, `status`, `prompt`, `improve eval`, `improve loop`, `improve compile`, `improve promote`, `improve bootstrap-train`, `improve freeze`, `fill discover`, `tend doctor`, `tend doctor repair`, `tend okf check`, `tend okf export`, `tend okf repair`, `tend migrate`, `tend guillotine`, `service install`, `service uninstall`, `service status` -- commands of the command line (with the lane commands `home`, `learn`, `answer` above).
- `--once`, `--set-baseline`, `--rebaseline`, `--baseline-policy`, `--mark-observed` -- the mutually exclusive mode flags of `improve loop`; with none, it watches. `--fake-scalar` -- a flag of `improve loop`, hidden from its help, that replaces the evaluation of a pass with a reading the caller supplies. `--dry-run`, `--apply`, `--check`, `--bootstrap`, `--json` -- existing flags.
- `ACCESS_DENIED` -- the error code of a refusal over MCP (this spec's value; flagged for the owner). `INVALID_ARGUMENT`, `NOT_CONFIGURED` -- existing error codes.
- Exit status 6 -- a refusal on the command line (this spec's value; flagged for the owner). Existing statuses: 0 success, 1 failure, 2 misuse, 3 not configured, 4 and 5 command-specific.
- `denied` -- the dispatch telemetry outcome of a refusal (this spec's value; flagged for the owner). `error` -- the existing outcome every unlisted error code falls into.
- `subprocess`, `multiprocessing`, `fcntl`, `msvcrt`, `tempfile`, `asyncio` -- standard-library names the ratchet's rule cites. `HOME`, `TMPDIR` -- environment variables. `~/` -- a path written from the home directory. `/tmp/` -- the start of a path written inside the temp directory. `.knotica/locks/` -- the vault's runtime lock directory.
- `evals` -- the optional extra. `anthropic`, `dspy`, `litellm` -- its packages. `mcp`, `pydantic` -- the two declared runtime dependencies.
- `make verify` -- the verification chain. `config.toml` -- knotica's configuration file. `log.md` -- a vault's operation log. `docs/reference.md` -- the reference documentation. `ROADMAP.md` -- the plan of record.
- `knotica-memory` -- the evidence base; `build-journal`, `memory-core` -- its two topics. `coordinator` -- the id the pipeline's journal writes declare at landing (owner's intake decision).
- `69d8833` -- this step's base commit.

### Scope and limits

- In scope: a class for every unit at every entry point, the census, the check and its refusals at every entry point, the shipped policy, the portability ratchet, the lean path on Python 3.12 and 3.13, the falsifier's measurement, and the documentation and records of these.
- Limit: a local principal is self-declared, as in step 1.1. A caller that declares `human`, or declares nothing, is granted every class. The check stops an agent that declares itself honestly from touching the instrument; it does not stop a caller that lies. Authentication is a later step.
- Limit: the shipped policy is the only policy in force; no setting, flag or environment variable selects another. Two clauses of deny by default (a unit with no class, a kind the policy names nowhere) cannot occur under it from outside, and are verified by the design's own tests.
- Limit: the check decides by the unit and the principal's kind only, never by vault, topic, the principal's id or surface, or any argument beyond what makes a unit (REQ-01).
- Limit: the acts a pass performs inside itself (a gate's verdict, the arena's records, the pass's own baseline bookkeeping) are checked once, where the pass starts, and not again. The one exception is the rule of REQ-25, which holds wherever a change to the instrument is recorded; a pass records no such change of its own (its baseline bookkeeping is recorded as the loop's state, not as a baseline set by hand).
- Limit: reading an MCP resource or getting an MCP prompt is not a tool call and is not classified or checked in this step; each changes nothing.
- Limit: the rule of REQ-25 stops a path that skips the check or mislabels a change. It does not stop code running inside knotica's process that fabricates an evaluation and hands it over as a measurement; nothing inside the process can, and it is not claimed.
- Limit: the ratchet counts a module's own uses. Reaching a coupling through another knotica module (every vault operation reaches a child process through version control) is not a use, and a use built at run time from text (an import or attribute looked up by name) is not seen.
- Limit: leanness concerns third-party distributions. Which of knotica's own modules load, the evaluation package's included, is not part of it. In an installation that also holds the `evals` extra or development tools, third-party code may load optional packages it finds there; that is not a breach.
- Out of scope: authentication; changing who a commit is attributed to (the arena-promotion question is decided and lands later); making the single-call billed units two-phase; publishing classes as MCP tool annotations; any change to commit subjects, the four trailers, `log.md` entries or the number of commits per operation; grants per vault, per topic or per id; type checking and linting against Python 3.13; running the whole test suite on Python 3.13 in CI (the owner chose the lean import only; the suite passed there once, locally, as a measurement); showing classes in the control center; anything in the topic `memory-core`.

### REQ-01: Every unit has exactly one class

**When** knotica offers a unit of work, a unit being: a published MCP tool that takes no action argument (`home` included); each action of a tool or of a lane-routed verb that takes actions; each command of the command line; each form of one action or one command whose arguments select acts of different classes, other than a dry run previewing its apply or a first phase previewing its second (today the read and the change of `cadence` of `loop`, and each mode of `improve loop`); and a loop pass started on its schedule
**the system** gives that unit exactly one class out of `read`, `write`, `operate`, `admin` and `instrument`, and treats a call through a lane tool as the unit it routes to, the lane tool having no class of its own
**so that** every verb is born classified, and a call's class never depends on which surface or lane it came through

### REQ-02: What each class means

**When** a unit is classified
**the system** gives it the class of its strongest effect, in this order from strongest: `instrument`, a change to what knowledge is measured against (a topic's golden set, canary, rubric or judge, or its baseline: setting it, re-freezing it, choosing its policy); `admin`, a change to which vaults knotica knows or how it is set up on the machine (the vault registry and the active vault, a setting in `config.toml`, a new vault, the background service's registration, the Claude Desktop configuration); `operate`, spending money (a request to a model or a paid search) or running a loop pass; `write`, any other change (a commit, a branch, a vault's working tree, a candidate session, a runtime file of a vault, a file written where the caller asks); and `read`, no change and no spending, the reply being the unit's only output; the dispatch telemetry every call already records is not an effect
**so that** a reader can class a new unit from what it does, without asking

### REQ-03: The instrument, and what is not the instrument

**When** a unit touches the baseline, the golden set or the trainset
**the system** classes as `instrument` every baseline set by hand, in either direction, and saving or freezing the golden set, so that among the units that exist when this step lands the `instrument` ones are exactly `freeze` of `datasets`, `save` of `golden`, `set_baseline`, `rebaseline` and `baseline_policy` of `loop`, `improve freeze`, and `improve loop` with `--set-baseline`, `--rebaseline`, `--baseline-policy` or `--fake-scalar` (a pass whose reading its caller supplies sets a baseline the caller chose); and classes as not `instrument`: staging golden candidates no person has reviewed (`bootstrap` of `datasets`, `improve eval` with `--bootstrap`: `operate`, because they bill), writing the trainset (`curate_example`, `promote` of `notes` with `target` `trainset`: `write`; `bootstrap_train` of `datasets`, `improve bootstrap-train`: `operate`), and recording a probe (`baseline_probe`: `write`), though a later re-freeze reads its record
**so that** the exam the knowledge is measured against is changed only by an `instrument` act, and what the learner studies is not mistaken for the exam

### REQ-04: The forms of one unit

**When** one action or one command can be called in more than one form
**the system** classes a dry run with its apply (`mode` `dry-run`, `--dry-run`, `--check` of `tend migrate`), both phases of a two-phase billed call with the second (`operate`), `cadence` of `loop` as `read` when called with none of its change arguments and as `admin` when called with any, both its phases included, each mode of `improve loop` on its own (`--once`: `operate`; `--set-baseline`, `--rebaseline`, `--baseline-policy`: `instrument`; `--mark-observed`: `write`; no mode flag, the watch: `operate`; with `--fake-scalar`, whatever the mode: `instrument`), a pass started by a call (`run_once` and `run_eval` of `loop`, `improve loop` with `--once`) as `operate`, and a pass on its schedule as `operate`
**so that** a preview never needs a class its apply would not, and reading a setting never needs the class of changing it

### REQ-05: Commands with no MCP counterpart

**When** a command of the command line has no counterpart on the MCP surface
**the system** classes it like any other unit: `init`, `desktop install`, `service install` and `service uninstall` as `admin`; `desktop status`, `service status`, `learn`, `answer` and `mcp` as `read`, each call `mcp` then serves being a unit of its own; and `tend migrate`, `tend guillotine` and `tend okf export` as `write`
**so that** no command is left out of the check because the process model has no verb for it

### REQ-06: An unclassified unit fails the verification chain

**When** a unit is added (a tool published, an action added to a tool's actions, a command, a mode or a form added) without a class, or a class outside the five is declared, or a class is declared for a unit that no longer exists
**the system** fails `make verify`, and the checks CI runs on every push, with a message naming the unit (the tool and action, or the command and mode)
**so that** a verb cannot ship unclassified, and the classification never keeps a unit that is gone

### REQ-07: A census a person can read

**When** a person wants to know a unit's class
**the system** lists in `docs/reference.md` every tool, every action of every tool that takes actions, every command and every form of REQ-01 with its class, and fails `make verify` and the checks CI runs, naming the unit, when a unit is missing from the list or the documented class differs from the class in force
**so that** the owner and any agent can see what each verb is allowed to do without reading code, and the list cannot drift from the truth

### REQ-08: Every entry point checks before it acts

**When** a call reaches knotica through an entry point (an MCP tool call, over stdio or over HTTP, the dashboard's calls included; a command of the command line; or a loop pass starting on its schedule, in the background service or in the watch of `improve loop`)
**the system** decides, before the unit does anything, whether the policy in force grants the class of the unit to the kind of the call's principal, and proceeds only if it does; a pass started by a call is decided once, as that call; an unknown tool and an action a tool does not offer are answered as today, and a malformed declaration as REQ-10 says, before any decision
**so that** the instrument guardrail binds every way in, and is mechanical rather than a convention

### REQ-09: Access is denied by default

**When** the policy in force does not grant the class of the unit to the kind of the call's principal, including when the unit has no class and when the policy names the kind nowhere
**the system** refuses the call; a call proceeds only on a grant
**so that** a gap in the classification or in the policy can only refuse too much, never allow too much

### REQ-10: The principal each entry point checks

**When** a call reaches an entry point
**the system** checks it as the principal its declaration names (on every command, through `--principal-kind` and `--principal-id`; over MCP, through `principal_kind`, `principal_id` and `principal_surface`, which every published tool except `home` publishes, `home` taking no arguments, and a lane tool's declaration applying to whichever unit it routes to), and as its entry point's default when the call declares nothing (kind `human` with id `owner` on the command line, over MCP and from the dashboard; kind `policy` with id `loop` for a pass on its schedule); the nine tools that gain the declaration in this step (`ingest_progress`, `list_links`, `list_topics`, `open_dashboard`, `query`, `read_page`, `read_protocol`, `search` and `wiki_status`) describe it as the tools of step 1.1 do, telling a caller to leave it empty unless it was told to declare a principal; a malformed declaration is refused as one is refused today on the commands and tools that read it (`INVALID_ARGUMENT` over MCP, exit status 2 on the command line), now also on the commands and lane routes that ignore the declaration today and on the nine tools that gain it
**so that** the check sees the same principal a commit would record, every call but one on `home` can be attributed to whoever made it, and a declaration is never silently dropped

### REQ-11: A refusable unit can always be declared

**When** a unit is one the policy in force refuses to at least one principal kind
**the system** lets a call on that unit declare its principal at every entry point that offers the unit, and fails `make verify` and the checks CI runs, naming the unit and the entry point, when one does not
**so that** a caller that declares itself honestly is checked as itself wherever it calls the unit, as units are added

### REQ-12: The shipped policy

**When** a call is decided under the shipped policy
**the system** grants kind `human` all five classes, and kinds `agent`, `gate` and `policy` the classes `read`, `write`, `operate` and `admin`, never `instrument`, deciding by the principal's kind alone
**so that** the owner, and every call that declares nothing, keeps everything it can do today, and the one act the shipped policy refuses is an `instrument` act by a principal that is not a person

### REQ-13: No policy gives the instrument to a non-person

**When** any policy is in force, the shipped one or any other
**the system** refuses every `instrument` unit to a principal of kind `agent`, `gate` or `policy`, even where the policy lists such a grant
**so that** the instrument stays out of the improver's reach by construction, not by configuration

### REQ-14: The owner's calls are unchanged

**When** a call declares no principal, or a well-formed declaration of kind `human`, or, under the shipped policy, a well-formed declaration of any kind on a unit that is not `instrument`, at any entry point
**the system** behaves exactly as before this change: the same reply, output and exit status, the same commits (subject, trailers, `log.md` entry and count, a no-op still making none), the same files written and the same dispatch telemetry outcome; the one difference such a caller can see is that the nine tools of REQ-10 publish three more optional parameters
**so that** adding the check breaks no existing caller, script, hook or dashboard view

### REQ-15: A refusal over MCP

**When** the policy refuses an MCP tool call
**the system** returns an error result with code `ACCESS_DENIED`, marked not retryable, whose message names the unit (the tool, and the verb and action it routes to), the unit's class and the principal's kind, with a fix telling the caller the call needs a principal granted that class; and the dispatch telemetry records the call with the outcome `denied`, not `error`
**so that** a caller and an operator can tell a refusal from a failure, and see what was refused and why

### REQ-16: A refusal on the command line

**When** the policy refuses a command
**the system** writes one message to the error stream naming the command (with its mode, for `improve loop`), the class and the principal's kind, writes nothing to standard output, with `--json` too, and exits with status 6
**so that** a script can tell a refusal from a failure, a misuse or an unconfigured installation by its exit status alone

### REQ-17: A refused pass on its schedule

**When** the policy refuses a pass on its schedule, in the background service or in the watch of `improve loop`
**the system** skips that pass, starting no evaluation and making no commit, writes a line to the error stream naming the pass, its class and the principal's kind, and keeps its schedule, deciding the next pass afresh
**so that** a refused pass shows in the service's log and the service never stops and restarts in a loop

### REQ-18: A refused call does nothing

**When** the policy refuses an MCP tool call or a command
**the system** refuses it before the unit does anything: no commit, no branch, no worktree, no change to a working tree, no runtime file of a vault (a two-phase confirmation, the ingest journal, a progress file), no change to `config.toml` or any other configuration, and no request to a model or a paid search, the units that bill in a single call (`query`, `source_ingest_submit` with `mode` `apply`, `run` of `compile`, `bootstrap` and `bootstrap_train` of `datasets`) included; and it refuses the call the same way whether or not a vault is configured, the topic exists or the vault is locked
**so that** a refusal is free and safe, and can be seen without a vault

### REQ-19: A pass started by a call keeps its own bookkeeping

**When** a call starts a loop pass (`run_once` or `run_eval` of `loop`, or `improve loop` with `--once`) and the pass, as the loop does on its schedule, freezes a topic's first baseline, re-freezes it after the instrument changed, or raises it to a new high-water mark under the `best` policy
**the system** treats that baseline write as part of the pass, one `operate` act whoever started it, and neither refuses the call nor skips the write for a principal not granted `instrument`, provided the pass measured the value itself; a pass whose reading its caller supplies (`--fake-scalar`) is not such a pass and is `instrument`; a baseline set, re-frozen or given its policy by hand stays `instrument`
**so that** the baseline the loop writes is always the measured value, never a chosen one, and an agent can run the evaluation the loop itself would run

### REQ-20: What counts as a use of process and OS coupling

**When** the verification chain looks for uses of process and operating-system coupling in knotica's own source (every Python file of the package, package initializers included), docstrings excluded
**the system** counts as a use, in a module's own text: for child processes, a reference to a way to start a program, whether called or passed on (a starting function of `subprocess`, the `multiprocessing` library, the operating system's own system, popen, fork and posix spawn calls and its exec and spawn families, the process creation of `asyncio` in its function and its event-loop forms, a process pool of the standard library, and a pseudo-terminal spawn), naming only an exception type of `subprocess` or importing it only for type checking not being a use; for file locks, importing `fcntl` or `msvcrt`, or the operating system's lockf; for the home directory, resolving it in any way (asking for it, expanding a leading tilde, a path written as text starting with `~/`, reading `HOME`, text that names `HOME` for expansion, or looking the user up in the system's user database); for the temp directory, reaching the operating system's one (a `tempfile` call that names no directory of its own, asking for its location, a path written as text starting with `/tmp/`, or reading `TMPDIR`); for the runtime lock directory, text naming `.knotica/locks/`, with or without its closing slash
**so that** each frozen set names exactly the modules that would break on a platform that lacks that facility

### REQ-21: A new use fails the verification chain

**When** a module that is not in a coupling's frozen set gains a use of it, the frozen sets being the modules that use each coupling at `69d8833` (5 for child processes, 1 for file locks, 9 for the home directory, 3 for the temp directory and 5 for the runtime lock directory)
**the system** fails `make verify` and the checks CI runs with a message naming the module, the coupling and the line of the use
**so that** process and OS coupling cannot spread beyond the modules that have it today, and the control plane stays deployable where those facilities are missing

### REQ-22: A frozen set can only shrink by default

**When** a module in a frozen set no longer uses that coupling, or no longer exists
**the system** fails `make verify` and the checks CI runs, naming the stale entry, until it is removed from the set; a module enters a set only through an edit of the set itself, in the change that needs it, where review sees it
**so that** an exemption nobody uses never lingers, and a growth of the coupling is always a visible decision

### REQ-23: The server's import path stays lean

**When** knotica is installed with only its declared runtime dependencies (`mcp` and `pydantic`), without the `evals` extra or any development tool, on Python 3.12 or on Python 3.13
**the system** imports the MCP server, builds it with every published tool listed, answers a tool call on an unconfigured installation with `NOT_CONFIGURED`, and loads no third-party distribution outside what `mcp` and `pydantic` require, transitively and without extras; and CI checks all four on both versions on every push
**so that** the lean launch is tested rather than documented, and the server can run where only its two dependencies can be installed

### REQ-24: The everyday chain catches a heavy import

**When** `make verify` runs, in its own environment where the `evals` extra is installed
**the system** fails if importing the MCP server loads any module of `anthropic`, `dspy` or `litellm`, naming it
**so that** a heavy import on the server's path is caught before the push, not only by CI

### REQ-25: The instrument belongs to a person, whatever path a change takes

**When** any part of knotica, reached through an entry point or not (a script, a worker, an entry point added later, a loop pass), is about to record a change to the instrument (a baseline set, re-frozen or given its policy by hand, or the golden set saved or frozen) for a principal of kind `agent`, `gate` or `policy`
**the system** refuses it before writing anything, naming the change and the principal's kind; and, for every principal, a record of the loop's own state changes a topic's baseline only when it carries the reading of the evaluation the baseline was taken from and equals it: without a reading the baseline already stored is kept and the rest of the record is written, a reading that does not equal the baseline written is refused, and such a record never changes the baseline's policy, which only the hand-set act changes
**so that** the guardrail holds by construction even on a path that never passed the check, an entry point that forgets the check cannot open a way to the instrument, and a baseline changes only by a person's hand or together with the measurement that produced it

## Acceptance Criteria — final walk

A final walk, in the house format of step 1.1. Each criterion names the requirements it covers.

- [x] **AC-01.** Every unit that exists when this step lands has exactly one class from the closed set of five, and the classes follow the rule and the cases of the specification, the units whose class is `instrument` being exactly the ones REQ-03 names (REQ-01 to REQ-05).
- [x] **AC-02.** A unit added without a class, a class outside the five, or a class declared for a unit that no longer exists fails `make verify` and the checks CI runs, naming the unit; the failure was seen to happen on a unit added for the purpose before the check was relied on (REQ-06).
- [x] **AC-03.** `docs/reference.md` lists every tool, every action of every tool that takes actions, every command and every mode of `improve loop` with its class, and the verification chain fails, naming the unit, when the list and the classes in force disagree (REQ-07).
- [x] **AC-04.** Over MCP and on the command line, a call that declares kind `agent`, `gate` or `policy` on each `instrument` unit is refused before anything happens: `ACCESS_DENIED` with the unit, the class and the kind named, not retryable, telemetry outcome `denied`; or a message on the error stream and exit status 6 with nothing on standard output. No commit, no file, no configuration change and no model or search request follows, with or without a configured vault (REQ-08, REQ-09, REQ-12, REQ-13, REQ-15, REQ-16, REQ-18).
- [x] **AC-05.** A call that declares nothing, or declares `human`, and under the shipped policy any well-formed call on a unit that is not `instrument`, behaves exactly as before; the existing tests of tool payloads, commits, commit messages, `log.md` entries and exit statuses pass without edits, the only edited tests being those that pin a closed set this step grows on purpose (the error codes, the exit statuses, the telemetry outcomes) those that pin the published parameters of the nine tools that gain the declaration, and any existing test in which a declared `agent`, `gate` or `policy` acts on an `instrument` unit, which this step refuses on purpose and which is amended to declare on a unit the shipped policy grants, the one existing test that publishes a tool with no class and expected it to run, which is now refused by default and recorded as `denied`, and the existing tests that arranged a baseline or its policy through a record of the loop's own state, which now arrange it as a person's hand-set act, their assertions unchanged (REQ-14).
- [x] **AC-06.** Each entry point checks the principal REQ-10 says it does, every published tool except `home` publishes the declaration, the nine that gain it describing it as REQ-10 says, a malformed declaration is refused on every command and tool route that accepts one, and every unit the shipped policy refuses to some kind can be declared at every entry point that offers it, the verification chain failing, naming the unit and the entry point, on a probe unit that cannot (REQ-10, REQ-11).
- [x] **AC-07.** No policy, the shipped one or one a test builds, lets a principal of kind `agent`, `gate` or `policy` act on an `instrument` unit, and a scheduled pass that a policy refuses is skipped with a line on the error stream while its schedule continues. No shipped principal is refused a pass, so these two are verified by the design's own tests (REQ-13, REQ-17). A change to the instrument that any part of knotica, reached through an entry point or not, would record for a principal of kind `agent`, `gate` or `policy` is refused before anything is written; every entry point refuses such a call first, so this too is verified by the design's own tests (REQ-25).
- [x] **AC-08.** A pass started by a call whose principal holds `operate` and not `instrument` freezes a first baseline, re-freezes it after an instrument change and raises a high-water mark exactly as the scheduled pass does (REQ-19).
- [x] **AC-09.** The portability ratchet holds the five frozen sets at `69d8833` under the rule of REQ-20; a new use outside a set fails naming the module, the coupling and the line; a stale entry fails naming it; and the detection was seen to fail on sample source for every form of use REQ-20 lists, while every form it says is not a use passes (REQ-20, REQ-21, REQ-22).
- [x] **AC-10.** CI builds, on every push, an installation with only the declared runtime dependencies on Python 3.12 and on Python 3.13, and checks there the four properties of REQ-23; and `make verify` fails when importing the server loads a module of the packages of the `evals` extra. The whole suite stays on Python 3.12 in CI, by the owner's decision (REQ-23, REQ-24).
- [x] **AC-11.** The falsifier's evaluation is written down as a measurement in the project's measurements record, taken on the code as it lands and not copied from the research. It holds: the commits measured and the method; every residue examined (a dry run and its apply, the two phases of a billed call, arguments that select a target, a kind, a role or a mode, the presence or absence of an argument, effects that depend on the vault's state inside a pass, a unit that needs two classes at once, and the mode flags of a command); for each unit whose class differs between two calls of that unit because of its arguments (a dry run previewing its apply and a first phase previewing its second excepted) or because of the vault's state, the unit, what varies, the class each form needs, and whether the classification expresses it through the action, by classing at the stronger effect, or not at all; the verdict, "fired" when there is at least one such unit and "held" when there is none; and what the plan changed in answer.
- [x] **AC-12.** `docs/reference.md` states each unit's class, the shipped policy as a table of kinds and classes, how a caller declares its principal on each entry point and that a refusal names the unit, the class and the kind, the `ACCESS_DENIED` row of the error table with its fix, exit status 6 in the command line's exit statuses, and, plainly, that a local principal is self-declared: a caller that declares `human` is granted every class, so the check guards against an honest agent's mistakes and is not a security boundary until principals are authenticated.
- [x] **AC-13.** After the acceptance tests are committed and as the step lands, `ROADMAP.md` is brought in line: rule D3 no longer names a file and says "setting a baseline"; the step's block says "setting a baseline" for "lowering a baseline" and names the entry points the check binds, not a seam that does not carry every call; rule D6 states the checkable definition of REQ-23; § 4 records the owner's intake decisions (the check binds every entry point, any hand-set baseline is `instrument`, O-17 decided as the gate's commit, journal writes at landing declare `agent` with id `coordinator`) and every intent question answered; the tracker row moves.
- [x] **AC-14.** The step's retrospective is stored in `build-journal` of `knotica-memory`, every journal write made while landing declares kind `agent` with id `coordinator`, nothing is written to the topic `memory-core`, and no billed command runs.
- [x] **AC-15.** `make verify` is green on the final commit and CI is green on the pushed branch; no file the file-size gate covers (source, tests and the dashboard's source) exceeds 800 lines; every new test file is in the test topology and every new module in the design document's package inventory; no code or test cites a roadmap step id, a requirement id or a draft decision id; new code adds no local state, no process or OS coupling, nothing on the MCP surface that outlives a call, and reads time, randomness and identity only where injected.

Deferred when the spec was archived, and done by the pipeline's coordinator after it: AC-14 (the
journal in the knowledge base) and the CI half of AC-15 (the landing push).

## Key Decisions

Three decision drafts carry the reasoning. They are numbered when the branch merges to `main`; until
then they are the three files dated `20261206-2307` under `.ai-state/decisions/drafts/`.

| Draft (by title) | Why (one line) |
|---|---|
| Every unit is classified in core; access is decided once at each entry point's edge, and the vault writer refuses an instrument change by a non-person | The edge is the only place that sees reads, billing and configuration, and the only place a refusal can come before any effect; two rules in `core` hold for a path that skips it |
| The shipped policy grants a person every class and no other kind the instrument; a refusal is `ACCESS_DENIED`, exit 6, outcome `denied` | The instrument rule is code ahead of the policy, so no policy value can grant it; a refusal is told from a failure by code, exit status and outcome |
| Rules D2 and D6 become checks: an `ast` ratchet with committed frozen sets, and a lean-install CI job on Python 3.12 and 3.13 | A use is the act, not the import, so each frozen set names the modules that would break where the facility is missing; the lean install is tested, not only documented |

Decisions the owner made (recorded in `ROADMAP.md` § 4):

- The check binds every entry point: MCP, the command line and the scheduled loop pass.
- Any baseline set by hand is `instrument`, in either direction.
- Every published MCP tool but `home` takes the principal declaration.
- `agent`, `gate` and `policy` are granted every class but `instrument`; that "never" binds every policy and covers `gate`.
- A pass started by a call is one `operate` act and keeps its own baseline bookkeeping.
- The trainset is not part of the instrument. Only the shipped policy exists.
- For the ratchet a use is the act. CI checks only the lean import on Python 3.13.
- Where the check runs was decided by a criterion: more quality and flexibility, even at more refactoring.

Decisions taken during implementation, each recorded as an answered question in the pipeline:

- `suggestions_review` is keyed by its five actions, like every verb that takes actions.
- A tool name the server does not publish is answered as before, ahead of any decision.
- Six bare lane and group commands are classed `read`, so help is never refused.
- A refusal's fix never tells a caller to name itself as a different principal; it says whose act it is and to ask them.
- A loop pass whose reading its caller supplies (`improve loop` with `--fake-scalar`) is `instrument`. Found by the first verification, which changed a person's baseline as an agent through it.
- A record of the loop's own state changes a baseline only with the reading it was taken from, and never its policy. Without a reading the stored baseline is kept and the rest is written. A first version that refused every unmeasured change was dropped before it was committed.
- The MCP edge refuses a published unit that has no class, to a person too.
- The step's falsifier fired on eight units and is recorded as fired in `.ai-state/measurements/CAPABILITIES_FALSIFIER.md`.

Limits stated in the reference and the design: a local principal is self-declared, so the check is
not a security boundary until principals are authenticated; code inside knotica's process that
fabricates an evaluation is not stopped; a measured baseline write can still replace one set by hand
during the same pass (td-086).

## Traceability

Rendered from the pipeline's reconciled `traceability.yml`. Each row counts the acceptance test
functions and the unit tests recorded for the requirement and names the first few.

**Status vocabulary**: `COVERED` — implementation and tests both present; `CI ONLY` — checked by a CI
job, with no test in the suite; `UNTESTED` — no test recorded.

### Matrix

| Requirement | Test(s) | Implementation | Status |
|---|---|---|---|
| REQ-01 | 2 acceptance, 5 unit: `test_every_unit_in_the_census_is_listed_once`, `test_a_lane_tool_has_no_class_of_its_own`, `test_every_unit_has_one_of_the_five_classes` (+4 more) | `CLASSIFICATION`, `census_name`, `ACTION_VERBS` | COVERED |
| REQ-02 | 1 acceptance, 2 unit: `test_every_class_in_the_census_is_one_of_the_five`, `test_the_five_classes_run_from_the_weakest_effect_to_the_strongest`, `test_each_named_unit_has_the_class_its_effect_calls_for` | `CLASSES`, `CLASSIFICATION` | COVERED |
| REQ-03 | 4 acceptance, 2 unit: `test_the_instrument_units_are_exactly_the_hand_set_baselines_and_the_golden_freeze_and_save`, `test_the_census_gives_each_named_unit_the_class_its_effect_calls_for`, `test_an_agent_curating_an_example_for_the_trainset_is_not_refused_and_commits` (+3 more) | `CLASSIFICATION`, `INSTRUMENT_OPERATIONS`, src/knotica/core/capabilities.py (CommandUnit improve loop --fake-scalar, instrument) | COVERED |
| REQ-04 | 3 acceptance, 3 unit: `test_the_census_gives_each_named_unit_the_class_its_effect_calls_for`, `test_every_mode_of_improve_loop_is_in_the_census_on_its_own`, `test_an_agent_reading_the_loop_cadence_is_not_refused` (+3 more) | `CLASSIFICATION` | COVERED |
| REQ-05 | 1 acceptance, 1 unit: `test_the_census_gives_each_named_unit_the_class_its_effect_calls_for`, `test_each_named_unit_has_the_class_its_effect_calls_for` | `CLASSIFICATION` | COVERED |
| REQ-06 | 0 acceptance, 11 unit: `test_the_live_mcp_surface_and_the_classification_agree_both_ways`, `test_the_enum_a_verb_publishes_is_the_tuple_its_module_enforces`, `test_the_five_actions_of_suggestions_review_are_units_like_any_verbs` (+8 more) | `verb_actions`, `live_mcp_units`, `command_unit`, `walk_commands` (+2 more) | COVERED |
| REQ-07 | 4 acceptance, 0 unit: `test_every_published_tool_that_is_not_a_lane_is_in_the_census_itself_or_by_its_actions`, `test_every_verb_a_lane_routes_to_is_in_the_census_itself_or_by_its_actions`, `test_every_named_action_is_in_the_census` (+1 more) | docs/reference.md (Capability classes: Census, Shipped policy), tests/test_capability_classification.py (the drift test) | COVERED |
| REQ-08 | 3 acceptance, 5 unit: `test_an_instrument_act_over_mcp_by_a_principal_that_is_not_a_person_is_refused_naming_unit_class_and_kind`, `test_a_malformed_declaration_on_an_instrument_unit_is_an_invalid_argument_not_a_refusal`, `test_an_action_the_loop_does_not_offer_is_answered_as_today_whoever_declares_it` (+5 more) | `RecordingServer._edge_answer`, `RecordingServer.call_tool`, `_default_run_topic`, `_watch` (+1 more) | COVERED |
| REQ-09 | 0 acceptance, 8 unit: `test_a_published_tool_with_no_class_is_refused_to_every_kind_before_its_handler_runs`, `test_a_published_action_with_no_class_is_refused_to_every_kind_before_its_handler_runs`, `test_an_unclassed_action_reached_through_a_lane_is_refused_before_the_verb_runs` (+5 more) | `unit_of`, `published_actions`, `decide`, `Policy.holds` | COVERED |
| REQ-10 | 5 acceptance, 1 unit: `test_every_published_tool_but_home_publishes_the_three_declaration_parameters`, `test_home_still_takes_no_arguments`, `test_each_tool_gaining_the_declaration_tells_a_caller_to_leave_it_empty_to_record_the_owner` (+3 more) | `RecordingServer._edge_answer` | COVERED |
| REQ-11 | 1 acceptance, 4 unit: `test_every_instrument_command_offers_the_declaration_flags`, `test_every_unit_some_kind_is_refused_is_offered_by_tools_that_publish_the_declaration`, `test_a_unit_made_refusable_on_a_tool_without_the_declaration_is_reported_with_its_tool` (+2 more) | `undeclared_entry_points`, `undeclared_commands` | COVERED |
| REQ-12 | 2 acceptance, 4 unit: `test_the_documented_policy_grants_a_person_everything_and_no_other_kind_the_instrument`, `test_the_owner_still_sets_a_baseline_over_mcp_in_one_commit`, `test_the_shipped_policy_grants_a_person_all_five_classes` (+3 more) | `SHIPPED_POLICY` | COVERED |
| REQ-13 | 0 acceptance, 2 unit: `test_a_policy_that_lists_instrument_for_a_non_person_still_refuses_it`, `test_a_policy_that_grants_a_person_nothing_refuses_even_the_instrument_to_a_person` | `decide` | COVERED |
| REQ-14 | 5 acceptance, 2 unit: `test_the_owner_still_sets_a_baseline_over_mcp_in_one_commit`, `test_an_agent_curating_an_example_for_the_trainset_is_not_refused_and_commits`, `test_an_agent_recording_a_baseline_probe_is_not_refused` (+4 more) | `SHIPPED_POLICY`, src/knotica/core/principal.py (the owner default of step 1.1, unchanged) | COVERED |
| REQ-15 | 3 acceptance, 6 unit: `test_an_instrument_act_over_mcp_by_a_principal_that_is_not_a_person_is_refused_naming_unit_class_and_kind`, `test_a_refused_call_is_recorded_in_dispatch_telemetry_as_denied_and_never_as_an_error`, `test_the_error_table_has_an_access_denied_row_with_a_fix` (+6 more) | `Refusal.message`, `Refusal.fix`, `RecordingServer._edge_answer` | COVERED |
| REQ-16 | 3 acceptance, 0 unit: `test_an_instrument_command_by_a_principal_that_is_not_a_person_exits_6_with_one_message_naming_it`, `test_a_refused_command_writes_nothing_to_standard_output_even_with_json`, `test_the_exit_codes_list_status_6_for_a_refusal` | `main`, `EXIT_ACCESS_DENIED`, `Refusal.command_line` | COVERED |
| REQ-17 | 0 acceptance, 3 unit: `test_the_service_tick_a_policy_withholds_prints_one_line_and_builds_no_runner_then_decides_again`, `test_the_watcher_tick_a_policy_withholds_prints_one_line_and_skips_the_tick_while_the_schedule_goes_on`, `test_the_watcher_runs_every_tick_under_the_shipped_policy` | `_default_run_topic`, `_watch`, `_scheduled_pass_allowed` | COVERED |
| REQ-18 | 6 acceptance, 5 unit: `test_a_refused_instrument_act_over_mcp_leaves_history_files_and_configuration_untouched`, `test_a_refused_instrument_command_leaves_history_files_and_configuration_untouched`, `test_an_instrument_act_over_mcp_is_refused_the_same_way_without_a_configured_vault` (+8 more) | `RecordingServer._edge_answer` | COVERED |
| REQ-19 | 1 acceptance, 0 unit: `test_a_pass_started_by_an_agent_makes_exactly_the_commits_an_owner_started_pass_makes` | src/knotica/core/loop_observe.py (the pass's one baseline write, with its reading), src/knotica/core/capabilities.py (run_once, run_eval, --once and the watch classed operate; --fake-scalar classed instrument) | COVERED |
| REQ-20 | 3 acceptance, 3 unit: `test_each_form_of_use_is_found_in_its_module_with_its_coupling_and_line`, `test_a_form_the_rule_says_is_not_a_use_is_not_found`, `test_a_use_in_a_package_initializer_counts_for_the_package` (+3 more) | `find_uses` | COVERED |
| REQ-21 | 4 acceptance, 0 unit: `test_a_new_use_outside_the_frozen_set_fails_naming_the_module_coupling_and_line`, `test_a_use_inside_the_frozen_set_passes`, `test_knotica_holds_to_its_frozen_sets` (+1 more) | `ratchet_failures`, `FROZEN_SETS` | COVERED |
| REQ-22 | 1 acceptance, 0 unit: `test_a_stale_entry_in_a_frozen_set_fails_naming_it` | `ratchet_failures (the stale-entry failure)` | COVERED |
| REQ-23 | none in the suite, by design: the `lean` CI job on Python 3.12 and 3.13 runs `scripts/check_lean_import.py` | scripts/check_lean_import.py, .github/workflows/ci.yml (job lean, Python 3.12 and 3.13) | CI ONLY |
| REQ-24 | 1 acceptance, 0 unit: `test_importing_the_server_loads_no_package_of_the_evals_extra` | tests/acceptance/test_portability_ratchet.py (the suite's fresh-interpreter probe, run by make verify) | COVERED |
| REQ-25 | 0 acceptance, 9 unit: `test_an_instrument_commit_by_a_non_person_is_refused_before_anything_is_touched`, `test_an_instrument_commit_by_a_person_proceeds_whatever_their_id`, `test_an_instrument_unit_driven_as_the_owner_commits_an_instrument_operation` (+6 more) | `VaultTransaction.__init__`, `INSTRUMENT_OPERATIONS`, `write_loop_state`, `_refuse_unmeasured_baseline_change` (+2 more) | COVERED |
