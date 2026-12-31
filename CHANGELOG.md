## v0.8.3 (2026-12-31)

### Fix

- **plugin**: Answer a question with no server model
- **plugin**: Run every command from the plugin alone

## v0.8.2 (2026-12-31)

### Fix

- **plugin**: Run one knotica server in Claude Code

## v0.8.1 (2026-12-31)

### Fix

- **loop**: Read a git that fails as no answer
- **loop**: Bill no evaluation on a git failure

## v0.8.0 (2026-12-30)

### Feat

- **session**: Show the floors at begin
- **gate**: Replay a source a floor refused
- **gate**: Refuse what fails a floor
- **gate**: Judge again before the merge
- **gate**: Judge floors with no baseline
- **gate**: Record the floors before evaluating
- **dashboard**: Add the gate stage's FLOORS card
- **dashboard**: Show floors in table and Fill
- **floors**: Show them on status and overview
- **floors**: Read the recorded verdicts
- **floors**: Turn the switch on two surfaces
- **floors**: Store the floors' switch
- **floors**: Keep and read verdict records
- **floors**: Guard the record of a verdict
- **gate**: Reopen a conflicted source on the wiki
- **gate**: Try a candidate's merge in a clone
- **floors**: Judge a run of commits as one
- **floors**: Judge quotations by their words
- **floors**: Keep cited and stored sources
- **floors**: Trace each new claim to a source
- **floors**: Fail a change on new lint findings
- **store**: Read a tree through the store contract
- **cli**: Add improve floors replay
- **floors**: Replay a history and draw a list
- **floors**: Judge a change over four floors
- **floors**: Measure page and topic sizes
- **floors**: Read a commit as a change
- **vcs**: Read trees and objects by id
- **floors**: Add the folding and passage parser
- **floors**: Define a change and its verdict

### Fix

- **gate**: Judge a partly merged source again
- **gate**: Find a refusal by its whole name
- **gate**: Judge pruned refusals afresh
- **session**: Show the refusal given last
- **gate**: Finish a refusal left on record
- **gate**: Tell a kept verdict's merge apart
- **gate**: Try the merge again for a kept verdict
- **gate**: Put back a record a dead writer staged
- **gate**: Leave no candidate stuck in the queue
- **dashboard**: Give nine table columns their room
- **gate**: Leave work another pass has ended
- **gate**: Merge work only on the default branch
- **loop**: Leave a person's merge in progress
- **floors**: Leave a person's merge in progress
- **floors**: Decide a kept verdict from the tip
- **gate**: Find a session's copy by its folder
- **gate**: Keep owed pages and a person's work
- **mcp**: Submit past a source another pass ended
- **gate**: End only the source a pass took up
- **dashboard**: Show a refusal with no reading
- **gate**: Leave a source another pass has ended
- **gate**: Keep a refusal's record readable
- **mcp**: Answer a submission from its own pass
- **gate**: End a failed or unapproved source
- **loop**: Merge the page catalog by union
- **gate**: End a source that cannot be merged
- **gate**: Keep every commit of a refused source
- **lint**: Report a link that leaves the vault
- **lint**: Take no driver's name for a citation
- **evals**: Count the judge's samples in the instrument
- **floors**: Join no commit read against a lost one
- **floors**: Fail words cited to no stored source
- **floors**: Fold the marks that open a block
- **floors**: Cut no half from a range of percents
- **floors**: Let a slash end a folder's name
- **floors**: Read a word after a bracket as cut
- **floors**: Join a word broken after its hyphen
- **floors**: Cut hidden text out of a trial
- **floors**: Cut a trial's window by its lines
- **floors**: Tell a damaged source by its bytes
- **floors**: Keep a trial's page passages alone
- **floors**: Judge a cut word behind HTML marks
- **floors**: Read spaced thousands as one figure
- **floors**: Keep set-apart signs with figures
- **floors**: Fail a quotation of a dead link
- **floors**: Leave a source's own brackets out
- **floors**: Let a long dash part two words
- **floors**: Read a soft hyphen that shows
- **floors**: Read links and comments as displayed
- **floors**: Keep every claim of a section judged
- **floors**: Judge a cut word as the page shows it
- **floors**: Leave a page's own list out of trials
- **floors**: Doubt pages behind a base's link
- **floors**: Finish the default branch's ref
- **floors**: Keep messages off standard output
- **vcs**: Read the default branch, not a tag
- **floors**: Replay past an unreadable commit
- **floors**: Print one replay on every machine
- **floors**: Ask who applied, not who wrote
- **floors**: Doubt a verdict with no sizes
- **vcs**: Name no one for a squashed commit
- **vcs**: Read past a damaged object

### Refactor

- **gate**: Judge sources by the content order
- **gate**: Judge work by one content order
- **loop**: Ask the loop state for its log
- **gapfill**: Drop a check nothing calls
- **gate**: Move refused-source keeping
- **floors**: Ask the parser for comments
- **floors**: Name what may be read once

### Perf

- **floors**: Read a topic once for all quotations
- **floors**: Read a trial only for its loss
- **floors**: Judge cuts only where pieces fit

## v0.7.0 (2026-12-25)

### Feat

- **dashboard**: Show the answering server's version
- **mcp**: Say which build a running server holds

## v0.6.1 (2026-12-25)

### Fix

- **goals**: Set aside each check before it starts
- **scripts**: Run the hook's generator for the index

## v0.6.0 (2026-12-24)

### BREAKING CHANGE

- since 32f0a991 the coverage check's answer holds
thresholds.cover_share in place of thresholds.cover, each entry holds
share, and next.act gives search_first where it gave offer_gap and
offer_new_topic.

### Fix

- **scripts**: Read a narrowed record's row in the index
- **catalog**: Give an unread vault's entry its reason
- **catalog**: Wrap the check's long printed lines
- **catalog**: Cover by the share of content words

## v0.5.0 (2026-12-23)

### Feat

- **plugin**: Write a vault's charter with its owner
- **server**: Route a question to the catalog
- **vault**: Publish the charter and the catalog
- **cli**: Ask which vault covers a question
- **cli**: Create the catalog, a person's act
- **cli**: Build the catalog, or offer to make it
- **catalog**: Answer the check as the interface fixes
- **catalog**: Answer the build and the creation
- **catalog**: Set cover from the first reading
- **catalog**: Create and register the catalog as a person's act
- **catalog**: Build the catalog in one commit
- **catalog**: Look first, then plan the build
- **scaffold**: Make the catalog in one commit
- **catalog**: Refuse every write to a catalog but its build's
- **scripts**: Measure the catalog's routing
- **catalog**: Check a question against the catalog
- **catalog**: Give a verdict and a ready report
- **catalog**: Say how well each entry covers a question
- **catalog**: Rank entries with the search
- **catalog**: Gather the knowledge vaults' listing
- **catalog**: Map every unreadable vault to a reason
- **catalog**: Read a vault at its default tip
- **catalog**: Read the topics' sections of an index
- **catalog**: List a remote with no credential
- **dashboard**: Rebuild the artifact
- **dashboard**: Show the catalog on its own card
- **dashboard**: Show a vault's state, reason, act
- **dashboard**: Word each vault's catalog state
- **cli**: Show each vault's state in overview
- **overview**: Read each vault's connection
- **overview**: Word each vault's connection
- **catalog**: Offer to create a catalog
- **cli**: Add the vault charter commands
- **charter**: Answer the charter's act and read
- **charter**: Approve a vault charter in one commit
- **charter**: Plan a vault charter's approval
- **catalog**: Derive the catalog's own state
- **catalog**: Say how each vault stands with the catalog
- **catalog**: Render the listing as pages and a stamp
- **catalog**: Record what each build listed, with no time
- **catalog**: Type what the catalog lists
- **config**: Never make the catalog the default
- **config**: Register the catalog in one write
- **service**: Walk the knowledge vaults only
- **resolution**: Open the catalog to three reads
- **config**: Decline the catalog at resolution
- **operations**: Name the approval and the build
- **charter**: Parse, render and read a charter
- **guard**: Protect a vault's charter
- **vcs**: Read a text, a link and the tip at a commit
- **plugin**: Add /knotica:begin and /knotica:end
- **cli**: Wire improve session on the command line
- **session**: Wire the session verb on the improve lane
- **cli**: Claim and end a session from the shell
- **mcp**: Claim and end a session at the tool edge
- **session**: End a session in one commit
- **session**: Decide what an end must refuse
- **session**: Make a claim with its own copy
- **session**: Decide whether a work item can be claimed
- **session**: Read a claim's page by its handle
- **session**: Resolve a claim's handle to its copy
- **gate**: Route the work kind through the loop
- **gate**: Keep work the gate refuses
- **gate**: Judge published work as one merge
- **cli**: Begin a session from the command line
- **session**: Answer begin at the tool edge
- **session**: Add claim_outcome, widen shared texts
- **session**: Assemble the bearings in one answer
- **session**: Type and read the bearings' parts
- **session**: Choose the one recommendation
- **session**: Check the six attention signals as health
- **session**: Check the vault's own state for health
- **dashboard**: Add an in flight column to topics
- **cli**: Print a topic's work in flight
- **overview**: Show a topic's work in flight
- **session**: Read every topic's flight at once
- **session**: Find refused work awaiting rework
- **session**: Read a topic's work in flight
- **session**: Read the topic's three checkout facts
- **vcs**: Read a topic's log and a branch's work
- **session**: Name a work item's branches
- **session**: Add the closed sets and claim holder
- **session**: Parse a work item's name
- **errors**: Add CLAIM_HELD and UNCLEAN_EXIT codes
- **session**: Scaffold the core/session package
- **cli**: Read stdin and print JSON for session cmds
- **dashboard**: Add the read-only GOALS card
- **dashboard**: Show the goals pass rate
- **plugin**: Add /knotica:charter
- **cli**: Publish improve goals and its check
- **goals**: Publish the goal check, two-phase
- **cli**: Print hot layers in the session nudge
- **cli**: Publish hot layer and progress commands
- **mcp**: Publish the owner's charter approval
- **mcp**: Publish goals read as a lane tool
- **mcp**: Publish hot layer and progress verbs
- **goals**: Show the goal pass rate on status
- **core**: Guard goals and charter in a merge
- **core**: Add the hot layer and journal writers
- **goals**: Cap the bulk run of goal checks
- **goals**: Quote and ask one goal's check
- **core**: Add the goals and charter writer
- **core**: Register the goals operations and code
- **core**: Add the progress journal's grammar
- **core**: Add the hot layer and its print
- **goals**: Offer a revealed sibling to golden review
- **goals**: Read goals through one guarded reader
- **goals**: Add the charter step's drafting rules
- **goals**: Project a goal to every answer shape
- **goals**: Add stored-name listing and pre-canary rows
- **goals**: Add the verdict rule and check moves
- **goals**: Add the goals record's types and parser
- **core**: Publish the repair plan and apply
- **core**: Add the repair's undo and its revert
- **core**: Add the repair's preview and its restore
- **dashboard**: Show each topic's autonomy in words
- **dashboard**: Tell the two unattended kinds on Home
- **core**: Bundle a run and move a branch by a person
- **core**: Plan the repair as a table of scenarios
- **cli**: Nudge the two unattended kinds
- **core**: Show a topic's autonomy, one history read
- **core**: Raise the two unattended kinds
- **core**: Read vault history into facts, fixed cost
- **core**: Judge unattended facts without git
- **core**: Raise the floor in a newer build's write
- **core**: Refuse an unattended write where made
- **core**: Keep a canary state's unknown fields
- **core**: Keep arena and compile state fields
- **cli**: Switch autonomy, hold the watcher to it
- **service**: Work on topics switched on, end on new code
- **core**: Switch a topic's autonomy, person-only
- **core**: Add autonomy and revert, person-only
- **core**: Fingerprint the code, end on a settled change
- **core**: Admit every write against the floor
- **core**: Add the format level and writer floor
- **core**: Guard a topic's autonomy and the format record
- **core**: Keep a loop state's unknown fields
- **gapfill**: Refuse a gaps file that won't parse
- **core**: Read a topic's autonomy, off unless on
- **core**: Read vault history once with paths
- **core**: Keep unknown fields on rewrite
- **records**: Keep a gap evidence's unknown fields
- The architecture documents describe the new level and agree with the code
- `docs/dashboard.md` and the dashboard's guide describe the new level
- `docs/reference.md` describes the overview
- Three presentation choices, as the owner decided them
- The overview tells a broken configuration in the server's words
- The overview's refusal names its cause
- `open_dashboard` opens the overview when given nothing
- The human-touch metric in the vault's lanes
- The handoff line names the vault shown
- Topics and knowledge bases are created in the vault shown
- The Home lane shows the server's signals
- The Home lane's narration of a signal
- The dashboard opens on the overview, and every lane returns to it
- Selecting a vault is view only, and the dashboard stops following the default
- The make-default control
- The overview view and its reads
- The vault card
- The topic table
- The overview's words
- The overview's read schedule
- The level above the lanes in the routing module
- The overview's wire types and its client group
- The client keeps a refusal's code
- The handoff commands name a vault, and `knotica prompt` takes `--vault`
- The nudge counts the server's signals
- `knotica overview`, the command
- `vault` with `action` `overview` over MCP
- The reader of the vaults and the call: `read_overview`
- The reader of one topic and the guard's set: `core/overview_read.py`
- A runner heartbeat whose time carries no offset is read as no live runner
- The attention view answers each topic's `signals`
- The answer's value and its one renderer: `core/overview.py`
- A topic listing that names a folder it cannot list: `topics.topic_listing`
- The shared listing and a typed catalog of vaults in `core/config.py`
- Last activity by kind of author: `core/last_activity.py`
- The history read for last activity: `VaultVcs.activity_rows`
- The trend as the comparison's fifteenth member: `core/topic_trend.py`
- The attention rule as data: `core/attention_signals.py`
- Let improve eval and improve freeze name the vault they act on
- List every look in the canary's numbers script
- Show the canary in the evaluation's table and JSON and give a look its alarm now
- Run a canary measurement: K cold looks, stop at the amount, one record
- Run a canary evaluation: score, pair, decide, commit, then show
- Carry the report object in the status summary, the attention view and metrics_read
- Put the canary's band into use from the command line, saying where the alarm stands
- Take the two look modes on the command line: flags, misuse, previews, refusals and exit statuses
- Render a look's and a measurement's previews, runs and refusals as the interface design sketches them
- Adapt the dashboard to the built report shape, rebuild its committed artifact and document the panel
- Add the false-alarm rates by simulation and by resampling, with their seeds, to the script's report
- Compute the record's numbers from a vault's canary records, as a script that prints aggregates only
- Put the canary's band and baseline into use in one band-adopt commit, from the canary's own repeats
- Build the one report object every surface carries, and check it against the dashboard's fixtures
- Decide the topic's alarm on read, from the stored decisions, keeping a firing
- Take the freeze's flags on the command line, preview it and confirm it
- Commit a look: one writer, numbered inside the lock, refused to a principal that is not a person
- Answer and grade the canary's questions once, in this process only
- Decide a look: the reasons in order, the two sides, the standard errors and the loss figures
- Assemble the alarm's two comparisons: the canary's, and the main side's on answer quality
- Declare the two units and the two operations, choose their modes, and document the census
- Freeze the canary in one commit, sealed by the digest signed, then remove the local files
- Run a confirmed generation to its end and print its summary
- Walk the selection order, screen each candidate and stop at the right place
- Plan a look or a measurement: where, against what, at what cost, and every refusal before a request
- Declare the records of a look and of a measurement, and the one reader of the looks taken
- Give the statistics a weight and the canary its band, baseline and state
- Draw the canary's second panel in the trend card and state the alarm and the scalar in text
- Give the dashboard the report's shapes, the canary's colour and the Home row, against fixtures of the designed shapes
- Add the canary clause to the session nudge
- Write every sentence a report says of the canary's alarm, as one pure module
- Compute the canary band's upper bound from the bootstrap's draws, seeded by the measurement ids, never below the spread
- Take generation's flags, its misuse list, its preview and its refusals on the command line
- Add the canary-freeze operation as a hand-set instrument commit
- Give the canary units their own refusal sentence and pin every other unit's
- Lay out the local review sheet as the interface design sketches it
- Compute the summary the person signs, and the digest of what would be stored
- Plan a generation: sources at a commit, the order, the estimate and every refusal before a request
- Refuse a golden freeze that holds a canary question
- Refuse or skip a canary question in the trainset's two writers
- Declare the two canary units: their flag, mode, class and census rows, with the acts stubbed
- Ignore the two local files in a vault made before this part, by a rule in the vault's own exclude file
- Write the staging file and remove it, the only raw writes of the canary
- Render the freeze's preview, its run, its rerun and its refusals as the interface design sketches them
- Render generation's preview, its run and its refusals as the interface design sketches them
- Seal the process's channels and declare the act's closed output values
- Write the packaged instructions, the request builders and the reply parsers
- Read the first-parent line and who stored each record, at a commit
- Flag candidates by the five deterministic checks and compare normalised text
- Select the source records in a reproducible order
- Check whether a canary is in force by hashing, and load it for the canary's own acts
- Add the canary package with its closed sets, its types and the normalised digest
- Add the named_paths seam with its unit tests, and register the module and the new test file
- Add the read-only location query to the store protocol and LocalFSStore, and let the one store spy follow it
- Add the dot-location predicate, the canary folder's name and the pure canary-location test to vault_layout
- The card `Lost marks by cause` and the two moments it reads
- The table of lost marks by cause, as a component that renders what it is given
- Four fill-only cause colours, tested at 3:1 on both themes
- The dashboard's client and types for `diagnostics_read`, with its census edits
- `knotica improve diagnose`: the command, its exit statuses, its class and its rows
- The command's two tables, as pure functions over the answer
- `improve action=diagnostics_read`: the verb, its lane entry, its class and its rows, in one commit
- A `limit` that can be left out, with the one grounding every `improve` action already shows
- The reader: a topic's generations read at their own commits
- Read many objects at a commit in one git process, on the read-only history mixin
- Measures, the outcome of each question, a generation's summary, and the answer with its one renderer
- The diagnostic's closed sets and its two boundary parsers
- Document the design: `DESIGN.md`, `architecture.md`, the ledger and the roadmap
- Document the scalar with its band, the one decision and the loop-state guards
- The analysis script that produces every number of the report
- `improve eval` prints the scalar with its band, or says there is none
- `metrics_read` reports the band in use at its top level
- The summary of `wiki_status` reports the band, the verdict, the run count and the recorded measurements
- The fitness test: a scalar is compared with a baseline only through the decision
- Document the adoption, the five hand-set operations, and that td-086 is closed
- `loop action=adopt_band` over MCP, and its class
- `improve loop --adopt-band` on the command line, and its class
- The act: put measurements into use, or take the band out of use
- The `band-adopt` operation, the fifth hand-set instrument operation, and the writer's widening
- Refuse a merge that carries a topic's loop state or a measurement record
- The loop state gains the band, the baseline's run count and its measurements, and the writer guards them
- The band, its multiples and its three states, and the one assembly of a member's inputs
- The one decision and the closed set of twelve members, as pure data
- Document the measurement mode, and fix the two rules before the first billed repeat
- Wire `--repeats` and `--confirm-usd` into `improve eval`, and classify the mode
- The command-line flow of a repeat run: validation, preview, table, JSON, exit statuses
- Run the K cold repeats, stop on the ceilings, and commit one record
- The plan of a repeat run: estimate, refusals and the rule for starting the next repeat
- A run's result carries its answers in memory, and the clone it made can be discarded
- The `noise-record` operation and the one commit that writes a record
- The noise record family and its section of the vault schema
- Pure statistics of a measurement, in the standard library
- A record of the loop's own state never changes the baseline's policy
- The loop-state writer changes a baseline only with its measurement
- The MCP edge refuses a published unit that has no class
- A pass whose reading the caller supplies is an instrument act
- No refusal tells a caller to declare a different principal
- The scheduled pass is decided at each tick
- The command-line edge
- The MCP edge
- Derive the unit of an MCP call
- The nine tools gain the declaration
- The command-line half of the completeness check
- The MCP half of the completeness check
- The census document and its drift test
- The backstop at the one writer of vault history
- The access decision
- Grow the three closed sets on purpose
- The classification, as immutable data
- Carry the metric to and from a status payload
- Report the metric in the status table, `--json`, `wiki_status` and the attention inbox
- Compute the human-touch metric from one history read
- Declare the dashboard surface on every mutating call and rebuild the artifact
- Record the gate's verdict as the gate, and name the observe and promote merges
- Bind the principal to a caller's evaluate
- Resolve the principal where a loop is started: CLI, MCP, the service and the scheduled constant
- Hold the principal on the loop runner and name the loop's exact operations
- Record the principal on the arena's state, history and winner promotion
- Record the principal on compile runs, compile state and the compile promote merge
- Record the principal on golden freeze and review, the trainset seed, metrics and eval records
- Record the principal on guillotine, repair, migration, source reflow and vault initialization
- Record the principal on curated examples, promoted notes and the note operations
- Record the principal on gap and suggestion records and reviews
- Record the principal on page writes, source storage and topic creation over MCP
- Add the command-line declaration flags and the resolver
- Add the MCP declaration aliases and the per-call principal resolver
- Append the block to merge commits and to the initial commit, and fence the commit argv (expand)
- Write the trailer block from `commit_paths` and `VaultTransaction` (expand)
- Add the closed operation types, the trailer block renderer and the total reader
- Add the `Principal` value, its boundary parser and the shared test constant

### Fix

- **catalog**: List an index entry by its link
- **plugin**: Leave a checkout problem to the owner
- **catalog**: List no repository after a doubtful port
- **scaffold**: Keep a committer for the catalog
- **catalog**: Read a hand change from what differs
- **catalog**: List no repository for an unread host
- **catalog**: Refuse a folder another vault names
- **catalog**: Keep the lock, refuse a lost stamp
- **catalog**: Guard spans and judge the repo top
- **catalog**: Send no question to an unread vault
- **catalog**: Read an address past a helper's name
- **transaction**: Abort no merge when asked to refuse
- **catalog**: Take two paths from their owners
- **transaction**: Refuse a merge in progress under the lock
- **config**: Decline the catalog's folder by any name
- **charter**: Refuse a merge found under the lock
- **config**: Know the catalog by its folder too
- **loop**: Say why --once and a submit decline
- **loop**: Say why an unattended tick declines
- **loop**: Act on default checkout, own topic only
- **gates**: Scan a repository that sits under a tmp folder
- **session**: Look a handle up before judging its topic
- **session**: Say how to end a claim whose copy is gone
- **vcs**: Read unmerged paths without touching the index
- **session**: Refuse an unnamed outcome without a read
- **session**: Refuse another topic's write on a claim
- **session**: End past a copy deleted by hand
- **session**: Keep a failed claim from holding its item
- **gate**: Judge only one's own topic's work
- **gate**: Keep conflicted work, guard the checkout
- **session**: Read only the rework count for health
- **canary**: Count no folder as a source record
- **cli**: Print a CRLF layer with plain line breaks
- **session**: Apply the removal the print names
- **session**: Keep stored line endings on a rewrite
- **goals**: Count no folder as a stored source
- **session**: Name the removal an unreadable layer needs
- **cli**: Build the check's model client on demand
- **mcp**: Classify hot and progress as advancing
- **core**: Decide a verdict inside the writer
- **core**: Word each blocked and kept cause exactly
- **mcp**: Flag a stopped repair apply as an error
- **dashboard**: Say what the default now chooses
- **core**: Make the repair safe where it acts
- **core**: Undo only what no other machine pushed
- **core**: Keep a person's work in the repair
- **core**: Read the upstream through the history mixin
- **core**: Refuse a gate merge for a topic off
- **core**: Admit the branch deletes and ingest refs
- **core**: Admit the compile's branch return
- The overview sits in the page's column, as every lane does
- A returned refusal's unknown cause reads as none
- The not-configured state shows the refusal's own words
- The vault card tells its last activity newest first
- No configuration file gets the shared message from overview
- Show the configured path of a vault that cannot be read
- Carry --vault into every command a canary output prints
- Ask for an amount with room when the estimate is a past run's cost
- Give the criteria review room for the model's thinking
- Make the generation's estimate one figure for every seed
- Keep the alarm's module free of readers by ordering looks in the record's module
- Say that an amount stops a look from inside, not that it was found at the end
- Finish what the interface rework could not reach, order looks by their number, and close the private reaches
- Keep the legend's row for the generation under the pointer
- Give the charts their plot back and finish the card's wording (after the second look in a browser)
- Tell a person where the alarm stands and what to do, and say what each amount bounds (the interface rework, the looks and the alarm)
- Tell a person the truth about what they can do next when they generate and freeze (the interface rework, write side)
- Release the clone the arena only reads a number from (rework after verification)
- Read the main side's whole history, and carry the report in the status command's JSON (rework after verification)
- Count no fire in a resampled world that has no band, and name the interpreter (rework after verification)
- Commit a look only to the default branch, count it from what is committed, and price it from the repeats that were kept (rework after verification)
- End an interrupted look cleanly: no text after the seal, no request after the signal, no spend past the amount (rework after verification)
- Make the trend card read right in a browser: generations on the axis, one count of looks, a card that follows its window (rework after the visual check)
- Give the two acts one accounting, one mapping and one check of the set, and close the private reaches
- Record all of what a generation spent and every reply it paid for (rework after verification)
- Compare a question with the canary as the vault will store it (rework after verification)
- Make the freeze's preview count what generation counted, and close the package's private reaches
- Refuse a canary operation as a write of loop state
- Keep what a generation paid for when a request fails or the person stops it, and count every reply
- Take every id and digest of the set from the text as it is stored
- Import the refusal reasons from the module they moved to
- Refuse a merge that changes a canary folder or the golden review's reviewed file, and resolve the debt
- Keep a mark only where it combines with a letter, and close four gaps of the selection and the reply parsers
- Enforce a question's invariants where it is built, seal what is parsed, and survive a hostile manifest
- Export only attachments whose location is not a dot location, and warn of the ones it leaves
- Resolve a golden review's page names and list the canary folder in the metadata tree through the seam
- Answer a link that leaves the vault as absent, pin the reconciliation's head read, and split the seam's tests from the readers' probes
- Read a claimed page and a reanchor's target through the seam
- Read an anchor's page through the seam in the notes store, the drift reconciliation and the drift review's live quote
- Read a file at a commit as a blob, never through a revision expression, and refuse a path that is written in a dot location before resolving it
- Decide a page's existence from one tree listing
- Answer a link that loops the same on 3.12 and 3.13
- Read and write git's text as UTF-8 in any locale
- Make every tool answer safe for the transport
- The golden set is read under the topic's exact name, and no odd name fails a call
- The store reads a regular file only
- Existence at the commit is exact, and nothing is read through a link
- The batched git read takes any page name, line breaks included
- A manifest or golden set nested too deep is a skipped generation, not a crash
- store_source refuses a topic that is not a topic name
- The guard's message says truly who writes git's control files
- The merge guard refuses a change to one of git's control files
- The store refuses a write or a delete of a path spelled with a parent segment
- The merge guard refuses a link under the vault's own machine folder
- The store never writes or deletes through a symbolic link
- The merge guard judges what the merge would commit
- The merge guard protects a topic's frozen golden set
- A policy change keeps the baseline whole, and the pass's decision is split
- The merge guard refuses a link that stands in for a protected folder
- A stopped repeat run notes dropped spend only when a repeat was dropped
- Record a source gate's refusal as the gate
- Keep the subject of a gate's stamp on a suggestion
- **core**: compile resolves its post-eval scorer before spending, and a typed failure lands a terminal marker

### Refactor

- **transaction**: Rewrap two comments
- **vcs**: Publish the batched regular-file read
- **goals**: Share the words of an off-branch checkout
- **config**: Name the configured list for what it is
- **gate**: Make the checkout guard public to its user
- **session**: Read open claims and kept work in one place
- **session**: Reuse the journal's and the append's own rules
- **gate**: Answer a guard refusal as a result
- **session**: Export the two names both modules read
- **session**: Split the bearings' parts from assembly
- **core**: Move the per-run ceilings to core
- **session**: Move the two read answers to core
- **vcs**: Move branch operations to a mixin
- **session**: Declare each time format once
- **evals**: Share the dollar spellings of billed acts
- **query**: Name the runner without a client
- **service**: Drop the unused topic resolver
- **core**: Move the baseline-policy write out of the runner
- **core**: Put the promotes under the mutation span
- Move the vault level out of `App.tsx` into `VaultLevel.tsx`
- Move the attention view's reading out of `core/status.py` into `core/status_attention.py`
- Hold the compile-ready floor beside the counts
- Let one module own the evaluation's scratch directories, so no portability set grows
- Take the scoring core out of run_eval so a look can score without persisting
- Make adopt_band's multiples rule, refusal grammar and off-form checks importable, changing nothing it says
- Choose the unit of a moded command from one ordered table
- Give the seal and the summary's types modules of their own
- Let the golden manifest reader learn a second split without changing what golden says
- Move the command-line width helpers into `cli/common.py`, changing nothing
- Tidy what the step's reviews noted, with no change in behaviour
- Members M11 and M12, the scoreboard's compile row, decide through the one decision, never under a band
- Member M10, the scoreboard's `beats_baseline` and `promotable`, decide through the one decision
- Member M9, the arena's clearance, decides through the one decision: the one changed outcome with no band
- Member M8, the compile's acceptance, decides through the one decision, never under a band
- Member M7, the prompt candidate's gate, decides through the one decision
- Member M6, the source candidate's gate, decides through the one decision
- Member M4, the finding `baseline_unreachable`, decides through the one decision
- Member M1, the loop's observation verdict, decides through the one decision
- Member M2, the high-water raise under the policy `best`, decides through the one decision
- Member M3, the status gate, decides through the one decision
- Move member M4's today's form out of `status.py` into `status_noise.py`, changing nothing
- Member M5, the refusal to freeze an unreachable baseline, decides through the one decision
- td-086, the source candidate's gate, the same pattern
- td-086, the prompt candidate's gate re-reads and decides inside a span
- td-086, a pass re-reads the baseline inside its span and decides there
- td-086, first window: the loop-state writer reads the stored state inside the lock
- The price table holds today's list prices, and a test fails when a pinned model has none
- Name what the loop-state writer limits
- Extract the lane router's `route` and name the cadence change arguments once
- Make the principal and the operation member required at every commit seam (contract, seams last)
- Make `principal` required on every writer, the runner and the factory (contract, writers first)
- Move the read-only history queries out of `vcs.py` into a mixin in `vcs_history.py`

## v0.4.0 (2026-09-01)

### Feat

- **mcp**: every parameter grounded from one declaration, and success says what's next

### Fix

- **state**: dec-120 cites only tracked paths — .git/hooks/ never exists in a clone, so the ADR gate failed only in CI
- **gates**: the citation discipline becomes real — both dead layers re-armed, every pointer resolved

### Refactor

- **evals**: the instrument's fear becomes a checked property, then harness and golden become packages
- **core**: the loop's fourth pass — observe and gap-redirect get their own modules
- **core**: the record families get their own modules, and GapRecord keeps what it does not understand

## v0.3.0 (2026-08-31)

### Feat

- **ux**: Home parity across surfaces, a gap-dismiss affordance, process docs caught up
- **home**: surface the two conditions the attention inbox could not see
- **dashboard**: make every follow-up a destination the user can reach
- **chrome**: engrave the lifecycle on the chrome trio and the CLI migrate
- **improve**: engrave the lifecycle on the seven remaining Improve processes
- **handoff**: engrave the lifecycle on the two ingest handoffs
- **fill**: engrave the lifecycle on discovery and the four triage verbs
- **answer**: engrave the lifecycle on Answer's four verbs and the probe
- **tend**: engrave the lifecycle on the five mutating tend processes
- **dashboard**: render the lifecycle brief and outcome on the eval pair
- **dashboard**: declare the process lifecycle contract as a registry
- **dashboard**: give Ingest's you-controls a real, informative flow
- **dashboard**: let CopyBlock carry a payload and a visible label
- **dashboard**: finish the busy-affordance census across every lane
- **dashboard**: put the busy affordance on the shared action primitives
- **dashboard**: add the house busy affordance
- **dashboard**: the scorer switch shows its outcome as changed state
- **dashboard**: the scorer switch confirms when it takes effect
- **dashboard**: Heal's arena variants describe what each one tries
- **dashboard**: rank and rationale the Home attention queue
- **core**: each arena variant records what it changed
- **core**: group dataset roles by producer, not consumer
- **dashboard**: the Instrument file roles show what they are and how they compose
- **dashboard**: triage the Fill approve queue by priority, densely
- **core**: a reported gap cannot create a topic
- **dashboard**: switch the arena scorer where the abort is reported
- **loop**: the cadence action reads and writes arena_scorer
- **dashboard**: the heal view explains each variant, the abort, and the next step
- **dashboard**: rebuild the Instrument interior on the stage-body grammar
- **dashboard**: rebuild the Observe interior on the stage-body grammar
- **dashboard**: append the stage-body grammar CSS, delete dead arena-lane rules
- **dashboard**: add the stage-body grammar's four presentation primitives
- **core**: derive improve stage states from vault evidence
- **dashboard**: render the unknown stage state honestly
- **dashboard**: give the improve rail a focus axis, and stop calling healthy states failures
- **dashboard**: loop strip above every railed lane, rail restyled
- **dashboard**: Home lane-card grid + attention table + drift popover
- **dashboard**: restructure chrome into context row, pill nav, creation drawer
- **dashboard**: add the overlay and shared presentation primitives
- **dashboard**: add the 26-glyph inline icon set
- **dashboard**: adopt neutral-ramp token spec and mono voice

### Fix

- **gates,ci**: the surface gate reads fences and frontmatter, and dashboard.yml joins the hardened five
- **core,hooks**: honest rails, honest records, and the gate's one flake made deterministic
- **dashboard**: uniform spend grammar, contrast as a gate, dead shell deleted, safe reads
- **gates**: the partition and the ADR body become checked properties, and a dead clause leaves
- **dashboard,cli**: outcomes render where their controls live, and every send confirms
- **mcp**: every fix text names a call the client can make, and the schema says what the prose knew
- **fill**: the queue's contracts become true — reopen re-sources, drains don't clobber, the gate outranks both writers
- **loop**: the instrument guard reaches all four baseline consumers, and spend gets its gate
- **loop,fill,improve**: honest instruments, a guarded gate, a self-healing queue
- **fill**: discovery stops re-proposing what the vault already holds
- **fill**: un-strand approved suggestions — dismiss cascades, refusals name the exit
- **dashboard**: stop erasing a button's accessible name while it is busy
- **fill**: branch the fill command on session state, not next.actor
- **dashboard**: a decided suggestion transforms in place, never vanishes
- **cli**: the watcher reads the arena scorer from config, every tick
- **dashboard**: sweep round-2's orphaned stage-interior CSS
- **dashboard**: neutral-tone text uses --muted to clear the AA floor
- **dashboard**: stop the TermHint body inheriting uppercase from its host label
- **dashboard**: let the HTTP mount recover when the server comes back
- **dashboard**: clear the AA contrast floor for light-theme semantic tones
- **dashboard**: default the HTTP mount's MCP endpoint to same-origin
- **dashboard**: size the runner-liveness readout as a chip, not a numeric display
- **template**: the seeded prompts name the lane-dispatcher forms
- **dashboard**: re-point every client call at its lane dispatcher

### Refactor

- **core**: lift the per-topic record counts out of the status views
- **dashboard**: give the single crossing point its own module
- **dashboard**: split the process registry by id namespace
- **dashboard**: extract HandoffDispatchPanel and widen renderYouControl
- **dashboard**: rebuild Answer's react body and Fill's ingest/gate on the grammar
- **dashboard**: rebuild the Promote and Prove stages on the grammar
- **dashboard**: rebuild the Heal stage on the stage-body grammar
- **dashboard**: rebuild the Gate stage on the stage-body grammar
- **dashboard**: extract useOverlayDismiss, refactor InfoPopover onto it
- **dashboard**: extract the creation drawer from App.tsx

## v0.2.0 (2026-08-28)

### BREAKING CHANGE

- the dashboard's default landing changes — a bare URL
and a fresh MCP-App mount open on Home; every explicit deep link still
wins; unrecognized values degrade to Home.
- the dashboard tab set changes again — Ingest/Ask/Sources
tabs are replaced by the Learn, Answer and Fill lanes; legacy ?pane=
values redirect.
- the operator-tier flat MCP tools are removed; their
behaviour is reachable as lane-dispatcher actions, in the shape
`<lane> action=<verb>` (a verb owning its own `action` parameter takes it
as `<verb>_action`). There is no alias layer — an old flat name returns an
unknown-tool error. Full mapping:
[docs/reference.md — Operator verbs](docs/reference.md#operator-verbs-lane-actions-only).

### Feat

- M5 — Home. The process-swimlanes redesign is complete
- **dashboard**: Home — the cross-topic attention inbox is the front door
- M4 — Learn, Answer and Fill are drawn; the handoff stage makes client-as-brain visible
- **dashboard**: the last tool-shaped panes dissolve — the process lanes are the surface
- **dashboard**: Learn, Answer and Fill drawn; the handoff stage makes client-as-brain visible
- M3 — Improve and Tend are drawn; the tool-shaped dashboard dissolves
- **dashboard**: the tool-shaped panes dissolve — Improve and Tend are the surface
- **dashboard**: lanes wired into the app; drift joins Tend; the removal net is armed
- **dashboard**: ImproveLane assembles the six stages; the armed-confirm affordance becomes one component
- **dashboard**: the Tend checklist lane and all six Improve stage components
- **dashboard**: the generic lane rail — pure state module and render component
- **dashboard**: M3 entry gates — DOM test environment, characterization net, type-orphan gate
- M2 — the read-side lane projections
- **cli,docs**: the CLI rail and the M2 documentation pass
- **status**: M2's read-side lane projections — attention view, lanes block, Fill session watch, lane deep-links
- the process-swimlanes surface — six lanes declared once, projected onto every entry point
- **cli,docs**: lane-grouped --help with examples first, and the docs speak the nested forms
- **surface**: deprecation affordances, Fill's human gap transition, lane-grouped slash and CLI surfaces, and the collapsed description corpus
- **mcp**: remove the operator flat tools — the surface is 21 registrations
- **mcp**: the additive half of the lane surface — predicates, TS mirror, served declaration, six lane dispatchers
- **core**: declare the process model once — six lanes, stages, LANE_MEMBERSHIP
- **telemetry**: a tested summarizer and fixed thresholds for the baseline window
- **verify**: resolve every published tool name against the registry
- **verify**: gate the published surface against the code that publishes it
- **telemetry**: every registered tool is measured, and the outcome is the real one
- **swimlanes**: M0 steps 1-10 — test scaffolding, the two-phase primitive, gap lifecycle, telemetry sink
- **loop**: make an unreachable baseline visible and escapable
- **evals**: narrate a running eval to the terminal and the pane
- **make**: targets for the whole runtime, and a from-scratch KB guide
- **dashboard**: raise the deadline for LLM calls, add topic creation
- run gap-fill discovery from Claude and the dashboard
- show open gaps in the dashboard, not just suggestions
- let clients read the gap queue, not just write to it

### Fix

- **telemetry**: two defects found reviewing the batch F interceptor
- **adr**: give the tiered-lane draft the reciprocal its re-affirmation needs
- **state**: give the four ADR drafts the timestamp the finalizer requires
- **loop**: a conflicted gate merge aborts instead of stranding the vault
- **evals**: a truncated judge sample no longer discards the eval run
- **loop**: reopen the path back through the gate after a refusal
- **evals**: a probe-set baseline no longer breaks the topic's next eval
- **evals**: log the actionable fix, and correct the thread-count docstrings
- **loop**: discard the eval clone when a loop cycle ends
- cap mcp below 2.0, which removed mcp.server.fastmcp
- make a forced eval possible, visible, and traceable
- let the human freeze a golden set below the floor

### Refactor

- **dashboard**: the hub files split by lane — td-057 resolved, the ratchet exemption list is empty

## v0.1.0 (2026-08-06)

### Feat

- cut releases with commitizen, bumped only in CI
- widen the ADR gate to the defects that walked past it
- render the architecture diagrams and keep them in step
- gate the architecture docs, which were the only ungated pair
- add knotica desktop install/status for maintaining the Desktop entry
- surface the supersession cause in the drift UI and document notes
- make the ADR finalize hooks install themselves
- distinguish a superseded page from a reworded one in the drift queue
- stamp note-derived trainset promotions on the note
- expose families on the search tool
- search notes behind a families selector
- recover an anchor whose quote is not a whole sentence
- add the dashboard drift queue and promote dialog
- type the dashboard client for the five new notes actions
- wire the notes promote and archive actions
- wire the notes reanchor and detach actions
- wire the notes drift review queue
- add the read-only notes reconciliation pass
- surface capture's ambiguous matches as structured alternatives
- add the note promote bridge to trainset and gaps
- add reanchor, detach and archive for notes
- give note anchors an append-only history
- bucket fuzzy anchors as drift across every consumer
- run the notes resolution ladder to rung 9
- add notes fuzzy-matching foundations
- personal notes overlay — Phase 1 (capture and page-level anchoring)
- add the dashboard Notes pane
- report note counts in wiki status and the session nudge
- expose notes over MCP and prove they cannot move a score
- capture a personal note against the page that provoked it
- list and read personal notes with live anchor projections
- resolve a note anchor onto the current page text
- add the personal-note document format
- add vault folder families
- add /knotica:create + prompt-for-params guidance on vault create
- dashboard KB controls — switch, create, credential status
- add vault action=create to scaffold + register a new KB
- mark the default vault in the dashboard switcher
- add /knotica:headless opt-in + document the levers
- add /knotica:use command for KB switching
- surface the active KB in nudge + server instructions
- thread optional vault= through core read/write tools
- add vault dispatcher for KB inspect and switch
- live per-question eval error visibility in dashboard
- configurable eval cadence, per-task model config, billed-trigger gate
- knotica service CLI — install/uninstall/status
- uniform decision envelopes; dashboard refusedCount single-sourced
- loop-watcher service lifecycle module
- SessionStart topic-seed and attention nudge
- read/offer precondition guards on mutating tool descriptions
- symptom-based routing skill + slimmed server instructions
- register operator dispatchers with additive-alias migration
- datasets/arena/golden/vault_health dispatchers (unregistered)
- loop/branches/compile operator dispatchers (unregistered)
- wiki_status view=scope — cheap routing scope-check
- complete INVALID_ARGUMENT sweep across remaining sites
- INVALID_ARGUMENT error code for argument validation
- discover_on_regression defaults from discovery-key presence
- source-candidate gate — kind-by-branch-name, quarantine, no-arena, post-merge grower
- dashboard gate-outcome surfacing — refused badge + per-suggestion refusal note
- refused_awaiting_rework count in wiki_status.suggestions
- MCP source_ingest_open/source_ingest_submit — the client-facing ingest session
- additive candidate arg — worktree-scoped store_source/write_page
- source_ingest session lifecycle — open/resume/publish/abandon on vault worktrees
- worktree-aware VaultTransaction + page-subset grower filters
- P4 foundations — VaultVcs worktree primitives, SuggestionRecord.gate_outcome, SUGGESTION_NOT_APPROVED
- retracted-gap channel, reported_reason, gap counts, origin badge
- added-id gap classification + NL-reported gaps with origin provenance
- dashboard Sources pane + P3 documentation
- suggestion-queue surfaces — MCP tools, wiki_status block, CLI, loop batch
- suggestion queue substrate — SuggestionRecord + core/gapfill leaf
- .env fallback for discovery API keys; close remaining verifier WARNs
- wire gap classifier into the loop's regression path
- you.com adapter, OpenAlex enricher, DiscoveryService facade
- discovery provider protocol, http wrapper, reputability scorer, config
- gap classifier core — GapRecord + ordered four-way fault cascade
- discovery package skeleton — frozen SourceCandidate schema + SEARCH_API_ERROR
- emit manifest schema v2 with per-question ids, traces, held_out_delta
- forward retrieval trace through BaselineProgram.forward
- capture per-question ids and retrieval traces in eval producers
- **dashboard**: loop control plane — panes, policy controls, live progress
- **mcp**: full tool surface for the loop control plane
- **datasets**: page-grounded trainset cold-start
- **evals**: parallel per-question scoring with progress seams
- **loop**: autonomous watcher — observe, gate, heal, policy, debounce
- **core**: Phase 3a engine — compile pipeline, query engine, arena, scoreboard
- expand dashboard MCP app with Vault, Ingest, Golden, and doctor repair
- serve dashboard over stateless MCP HTTP
- add single-file loop dashboard workspace
- add loop runner spine for watch-eval-gate-merge
- persist loop-state and derive wiki_status gate from baseline
- add wiki_status and metrics_read MCP tools for the loop dashboard
- **evals**: cache runner completions in the per-run response cache
- **scripts**: char-precise quote jumps via Advanced URI offset
- **evals**: capture verbatim support quotes with line spans in bootstrap
- **scripts**: citation deep links + provenance quote display in review UI
- **scripts**: verify pages_used via Obsidian deep links in review UI
- **scripts**: local web UI for golden-set staging review
- **evals**: typed envelope for live LLM transport failures
- **evals**: prefer subscription OAuth token, noisy API-key fallback
- **cli**: add knotica eval subcommand
- **evals**: add golden-set bootstrap and freeze
- **evals**: export run_eval package seam
- **evals**: add eval harness orchestrator
- **evals**: add harness config + spend ceilings
- **evals**: export curated package seam
- **evals**: add DSPy program adapter
- **evals**: add golden-set devset builder
- **evals**: add triple-consumer scoring seam
- **evals**: add baseline query runner
- **evals**: add response cache + LLM judge
- **evals**: add citation + scalar scoring core
- **evals**: add LLMClient DI seam
- **evals**: add anthropic+dspy dependency group
- **vcs**: add clone_to for frozen-corpus eval
- add native OKF compatibility, guillotine vault integration, and PDF reflow
- **guillotine**: add Memory Guillotine claim audit, scoring, and reversible patches
- **prompts**: spine section map uses clickable wikilinks to section chunks
- **prompts**: ingest authoring quality — markdown-clean chunks, no hard-wrap pages, clickable source-wikilink citations
- **lint**: source-citation integrity check — pages may cite only stored sources (new doctor 'citations' row)
- **prompts**: section-chunked storage for long papers — store every cited section, never outrun the evidence
- **prompts**: large-paper ingest strategy — plan-first, leaves-before-linkers, resumable per-op checkpoints, concise pages
- **prompts**: ingest step 3 requires full-text extraction + completeness self-check (server instructions echo it)
- **mcp**: read_protocol tool + server instructions so NL requests complete multi-step ops
- **plugin**: SessionStart pre-warm + nudge hooks
- **plugin**: eight /knotica:* command aliases
- **plugin**: wiki-maintenance skill
- **plugin**: manifest + marketplace + .mcp.json
- **cli**: init setup wizard (Step 40)
- **cli**: doctor + status deterministic checks (Step 38)
- **cli**: migrate three-way schema migration (Step 42)
- **cli**: dispatch protocol + mcp + prompt commands (Step 36)
- **mcp**: resources + prompts with lazy bodies (Step 34)
- **mcp**: mutating tools (Step 32)
- **mcp**: MCP server skeleton + read tools (Step 30)
- **operations**: create_topic + curate_example wave-2 operations
- **operations**: write_page + store_source wave-1 operations
- **core**: add VaultTransaction one-writer seam

### Fix

- stop config.toml writes that make the file unparseable
- describe what the guillotine command actually does
- request the evals extra by name instead of hand-listing packages
- resolve discovery credentials through the same chain as the probe
- accept the shared CLI flags in either position
- round-trip nested sub-tables when writing config.toml
- reach every loop knob from the shared factory
- give the write path the error mapper the read path already had
- let a heading end the block before it, not only the one after
- put the calibration log back inside its own schema
- stop charging the vault a commit for an attempt that records nothing
- enforce the single-writer rule instead of approximating it
- gate mixed-stage ADR pointers and backfill resolution provenance
- gate ADR frontmatter validity and cross-reference reciprocity
- close the fail-open in the topology check and cover the runner
- reject an unfinished model response at the LLM boundary
- pace a blocked eval by the error's own retryable contract
- make AC-10 falsifiable and stop reanchor rewriting hand-authored bytes
- unbreak the td-017 ledger row's column count
- bind the family selection into the search cursor
- reject a promotion with no question or answer
- show the promote dialog instead of appending it below the fold
- report no overlap when nothing was comparable
- stop candidate windows extending back to document start
- stop page-less anchors sharing a supersession group
- okf repair stops inventing a topic and committing on every run
- okf repair no longer rewrites or commits uncommitted work
- stop notes leaking into scored and knowledge-base surfaces
- clear the remaining verification warnings
- close the verification findings for the notes layer
- tell an unanchored note apart from an orphaned one
- never let an unreadable page claim break a note capture
- route okf repair through the vault transaction
- lock mypy and make the type gate green in both environments
- reconcile the dashboard topic when the active vault changes
- scaffold bare vaults everywhere — never seed the demo topic
- add mcpServers wrapper to plugin .mcp.json
- replace raw-count search scoring with BM25 ranking
- init --desktop resolves the wrong MCP source when tool-installed
- heal crash remnants on every vault-lock acquire; daemon logging
- daemon bootstraps environment from config-dir .env
- resolve verification findings
- widen vault lock to the full git-mutation span
- retry transient git races beyond index.lock
- list_branch_tips glob must cross path segments
- correct you.com adapter to the live-verified /v1/search wire shape
- raise eval LLM in-process retry budget; close verifier findings
- preserve streamable-HTTP lifespan for dashboard MCP mount
- polish dashboard chart baseline and stage-card CSS
- **evals**: treat filesystem-impossible citations as unresolved
- **evals**: raise default token ceiling to fit a real topic run
- **evals**: schema-enforce baseline runner JSON via structured outputs
- **scripts**: resolve pages_used topic-relative in review UI
- **evals**: restore complete method orphaned from AnthropicClient
- **evals**: surface the eval clone root and wire failure_score
- **tests**: guard eval-group imports so plain pytest collects
- accept vault-relative source paths in read_page
- **search**: exclude hidden paths via explicit rg glob (ripgrep 15+ --no-ignore no longer skips them)
- **plugin**: non-blocking cold-start hook (config nudge via stdlib, pre-warm always backgrounds)
- **mcp**: error envelopes set isError=True (Step 30 review)

### Refactor

- drop the guillotine's unreachable role and dead risk check
- give source identity one declaration instead of three
- finish the topic-identity consolidation
- give topic identity and JSONL reading one declaration each
- model the four undocumented packages in DESIGN.md §3
- declare the eval dependencies once, as the evals extra
- split notes actions on the read/mutate seam
- split the notes dispatcher into router and actions
- reach zero mypy errors under strict
- type-check cli/ under mypy strict
- type-check core/ and most of evals/ under mypy strict
- extract config.toml writer to core.config_write
- extract loop.py's arena-race, factory, and candidate-gate clusters
- dashboard toolClient calls dispatchers directly
- build_loop_runner factory unifies runner construction
- unify arena race-and-resolve choreography
- shared best_effort failure-isolation primitive
- extract branch_namespaces as single source of truth
- guillotine to verdict+report+gap-filing; fair gap prioritization
- **core**: integration checkpoint 2 — template locator + config-atomicity + §6 sweep

### Perf

- cut drift-queue read cost by removing three git redundancies
- read one note without paying for every note in the topic
