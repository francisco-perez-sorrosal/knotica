# Capability classes — the step's falsifier, measured on the code as it landed

**Date:** 2026-12-07. **Cost:** zero billed calls, no vault touched. Every command below reads
the code, the parser tree or the classification, or runs three existing tests against a
temporary vault with a stand-in evaluator.
**Code measured:** this branch at `da09815` (31 commits above the base `69d8833`), working tree
clean for `src/` and `tests/`. Both entry-point edges, the scheduled-pass decision and the
backstop at the vault-history writer are in place; the documentation steps that follow are not.
**Method:** take every handler the server publishes and every command the parser holds, list
which of their arguments and flags can change what a call does, read what each one changes in
the code, and compare it with the unit the classification gives that call. Each count carries
the command that reproduces it, run from the repository root.

The roadmap's step carries this falsifier:

> *A verb that needs two classes depending on its arguments and cannot be expressed through the
> process model's existing discriminator.*

The research that preceded the step predicted it would fire, narrowly. It fires. The numbers
follow, and they differ from the prediction in one place (the second unit that fires by
arguments is a command, not a tool).

---

## Verdict: fired

| How the class varies | Units | What varies | Classes needed | How the classification answers |
|---|---|---|---|---|
| By arguments | `loop.cadence` (MCP) | whether any of four change arguments is passed | `read` with none, `admin` with any | Two keys: the unit carries a *form*, derived from the arguments |
| By arguments | `cli: improve loop` | which of six mode flags is given | `operate`, `write` or `instrument` | Six keys: the unit carries a *mode*, derived from the flags |
| By vault state | the five entries to a loop pass | whether the vault holds a baseline, whether the harness changed, the baseline policy | `operate`; inside it a baseline write | Not at all: the pass is one `operate` act (the owner's answer) |

Seven units. Two fire by arguments and the classification expresses both, by neither of the
three ways the step names (through the action; at the stronger effect; not at all): the key
gains a part beyond the action, which the edge derives from the arguments. Five fire by state
and the classification deliberately does not express it. Every other residue examined is
absorbed by the action or by classing at the stronger effect.

---

## The classification measured

```
uv run --frozen --extra evals python - <<'EOF'
from collections import Counter
from knotica.core.capabilities import CLASSES, CLASSIFICATION
print(len(CLASSIFICATION), dict(Counter(type(u).__name__ for u in CLASSIFICATION)))
print([(c, Counter(CLASSIFICATION.values())[c]) for c in CLASSES])
EOF
```

```
112 {'McpUnit': 74, 'CommandUnit': 37, 'ScheduledPass': 1}
[('read', 48), ('write', 32), ('operate', 15), ('admin', 8), ('instrument', 9)]
```

The research counted 68 units on the base; the 112 are what the keys became once actions are
keyed for the one verb that takes its own (`suggestions_review`, five), the cadence is split in
two, the commands are counted (37, six of them the bare lane and group commands that print
help) and the six modes of `improve loop` stand in for the one command.

Units that share one action or one command and hold more than one class:

```
uv run --frozen --extra evals python - <<'EOF'
from collections import defaultdict
from knotica.core.capabilities import CLASSIFICATION, CommandUnit, McpUnit
groups = defaultdict(set)
for unit, cls in CLASSIFICATION.items():
    key = (unit.verb, unit.action) if isinstance(unit, McpUnit) else (unit.command,) if isinstance(unit, CommandUnit) else ("pass",)
    groups[key].add((unit.form if isinstance(unit, McpUnit) else getattr(unit, "mode", None), cls))
print(len(groups))
for key, held in sorted(groups.items()):
    if len({cls for _, cls in held}) > 1:
        print(key, sorted(held, key=str))
EOF
```

```
106
('improve loop',) [('--baseline-policy', 'instrument'), ('--mark-observed', 'write'), ('--once', 'operate'), ('--rebaseline', 'instrument'), ('--set-baseline', 'instrument'), ('watch', 'operate')]
('loop', 'cadence') [('change', 'admin'), ('read', 'read')]
```

106 actions and commands, two of them holding more than one class. These are the two units that
fire by arguments. The edge derives the part beyond the action in one place each:
`mcp_server/recording_server.py:170` for the cadence (`change` when any of the four
`CADENCE_CHANGE_ARGUMENTS` of `mcp_server/tools_vault.py:57` is set) and
`cli/__init__.py:169` for the command line (the first of `LOOP_MODE_FLAGS` given, else the
watch).

---

## Every residue examined

The published arguments, read off the handlers the lanes route to:

```
uv run --frozen --extra evals python - <<'EOF'
import inspect
from collections import defaultdict
from knotica.mcp_server import tools_dispatch_lane_common as c
from knotica.mcp_server.tools_vault import CADENCE_CHANGE_ARGUMENTS
handlers = dict(c._flat_handlers()); handlers["vault"] = c._vault_handler()
seen = defaultdict(dict)
for verb, h in sorted(handlers.items()):
    for name, p in inspect.signature(h, eval_str=True).parameters.items():
        _, meta = c._split_annotation(p.annotation)
        enum = next((m.json_schema_extra["enum"] for m in meta if isinstance(getattr(m, "json_schema_extra", None), dict) and "enum" in m.json_schema_extra), None)
        seen[name][verb] = enum
print("handlers", len(handlers), "parameters", len(seen))
print("cadence change arguments", CADENCE_CHANGE_ARGUMENTS)
for name in ("mode", "kind", "role", "target", "confirm", "candidate", "force", "fix", "all_tracked", "delete_untracked", "make_default", "policy", "scalar"):
    print(name, dict(seen[name].items()))
EOF
```

```
handlers 35 parameters 73
cadence change arguments ('eval_min_interval_hours', 'eval_window', 'eval_num_threads', 'arena_scorer')
mode {'branches': ['dry-run', 'apply'], 'compile': ['dry-run', 'apply'], 'loop': ['latest', 'best'], 'notes': ['dry-run', 'apply'], 'prompt_diff': ['git', 'compiled'], 'source_ingest_submit': ['apply', 'dry-run'], 'suggestions_review': ['apply', 'dry-run'], 'vault_health': ['dry-run', 'apply']}
kind {'branches': ['compile', 'loop']}
role {'datasets': ['trainset', 'held_out', 'seal', 'candidates', 'reviewed']}
target {'datasets': None, 'notes': ['trainset', 'gap', 'golden']}
confirm {'gapfill_discover': None, 'loop': None}
candidate {'store_source': None, 'write_page': None}
force {'vault_health': None}
fix {'vault_health': None}
all_tracked {'vault_health': None}
delete_untracked {'vault_health': None}
make_default {'vault': None}
policy {'loop': ['latest', 'best']}
scalar {'loop': None}
```

Thirty-five handlers publish 73 distinct parameters. The ones that can change what a call does
are the thirteen above, the four cadence arguments and `action`. The rest name a topic, a page,
a limit or a filter and select no effect.

| Residue | Where | Finding | Class(es) | Expressed |
|---|---|---|---|---|
| A dry run and its apply | `mode` on `branches`, `compile`, `notes`, `suggestions_review`, `vault_health`, `source_ingest_submit` (six handlers); `--dry-run`, `--apply` or `--check` on seven commands (command below) | The preview returns before the write: `notes` at `tools_dispatch_notes_mutations.py:120,175,223,354`, `suggestions_review` at `tools_suggestions.py:276`, `source_ingest_submit` at `tools_source_ingest.py:226`, `compile` and `branches` at `core/compile_promote.py:109`, `core/loop_promote.py:121` and the shared `promote_fn(..., apply=...)` of `tools_scoreboard.py:35,63`. The `vault_health` and command-line previews were not re-read | The apply's: `write` for five commands and every non-read action of five verbs, `operate` for `source_ingest_submit`, `admin` for the two `service` commands | Excepted by definition; classed with the apply. A principal denied `write` is also denied the free preview |
| The two phases of a billed call | `confirm` on `loop` (`run_once`, `run_eval`, `cadence`) and `gapfill_discover` | A first call with no or a stale `confirm` writes one nonce file and quotes a cost; the second runs (`tools_vault.py:214-225`, `:599-621`, `:493-531`) | The second phase's: `operate`; `admin` for the cadence change | Excepted by definition; classed with the second phase |
| Arguments that select a target | `target` on `notes` and `datasets`; `kind` on `branches`; `role` on `datasets` | `notes promote` lands in the trainset or reports a gap, both `write`; `target=golden` is refused before anything runs (`core/operations/promote_note.py:151-152`). `datasets` `target` is a count, not a destination (the freeze takes no `target` or `split`). `branches` `kind=compile` and `kind=loop` merge two kinds of branch, both `write`, and `promote_loop` is its own action (`tools_dispatch_branches.py:140-152`). `datasets` `role` selects a file to read | One per unit | Through the action, or one class either way. If the trainset ever joined the instrument, `notes promote` would change class with `target` and this residue would fire |
| Arguments that select a kind or a role | `kind` on `branches`, `role` on `datasets`, `policy` and `mode` on `loop` | `loop` `mode` (`latest`\|`best`) and `policy` choose a value for one action (`rebaseline`, `baseline_policy`), each `instrument` either way | One per unit | Through the action |
| Where a write lands | `candidate` on `store_source` and `write_page` | A handle from `source_ingest_open` puts the write on the suggestion's candidate context instead of the default branch | `write` either way | One class either way |
| Refinements of one act | `force`, `all_tracked`, `delete_untracked` on `vault_health`; `fix` on `doctor`; `make_default` on `vault` | They widen or narrow what `repair`, `okf_repair`, `doctor` or `add`/`create` touches; `fix` only asks `doctor` for guidance | `write`, `read`, `admin` as the action says | Through the action |
| Presence or absence of an argument | the four cadence arguments on `loop cadence` | None passed reads the `[loop]` table; any passed writes it (`tools_vault.py:450-463`). `arena_scorer=eval` also asks for a second phase because it authorises later autonomous spend (`:493-531`) | `read`, `admin` | Fires. Through a form (see the table at the top). The class order puts `admin` above `operate`, so the spending clause is covered by `admin` |
| Effects that depend on the vault's state, inside a pass | `observe_default` (`core/loop_observe.py`) | The pass writes the baseline when the vault holds none (`:237-246`), when the harness fingerprint changed (`:247-260`) and, under the `best` policy, when the reading beat it (`:261-275`). It commits as `LOOP_STATE`, with the starter's principal (`:285-290`) | `operate`, and a baseline write that a person's `--set-baseline` or `--rebaseline` would be `instrument` | Fires. Not at all: the pass is one `operate` act (see below) |
| Effects that depend on state, weaker than the unit | `core/loop_observe.py` holds and cadence throttle; `core/candidate_gate.py` gate merge; `core/compile_run.py:244` (a compile that does not beat its baseline writes no result); `source_ingest_open` (a re-open creates nothing: `tools_source_ingest.py:319-325`); `source_ingest_submit` (a replayable verdict bills nothing: `:223-225`); `maybe_auto_baseline_probe` after a freeze or a review (`evals/golden/freeze.py:175`, `core/golden_review.py:137`) | Each runs a weaker effect, or none, in some states | Never above the unit's own class | A call that does less than its class is a no-op for the decision, the same way a no-op transaction makes zero commits. Not counted: the class a principal must hold is that of the strongest effect the unit can have |
| A unit that needs two classes at once | `loop cadence arena_scorer=eval`; the pass (`operate` plus a baseline write); `datasets bootstrap`, `bootstrap_train` and `improve eval --bootstrap` (`operate`, output is golden candidates) | The bootstrap stages candidates in an uncommitted scratch file and never freezes or commits (`evals/golden/synthesize.py:96-100`, `:132`); the freeze is its own action | One class, except the first two | The cadence by `admin` (the stronger); the pass as above; the bootstrap is single-class |
| The mode flags of a command | `improve loop`: `--once`, `--set-baseline`, `--baseline-policy`, `--rebaseline`, `--mark-observed`, and none (the watch) | Six acts under one command; the flags are a mutually exclusive group (`cli/loop.py:84`) | `operate`, `instrument`, `instrument`, `instrument`, `write`, `operate` | Fires. Through a mode (see the table at the top). The other flags of the same command (`--push`, `--no-arena`, `--fake-scalar`, `--interval`) refine the act and keep its class |

### Dry run, preview and apply on the command line

```
uv run --frozen --extra evals python - <<'EOF'
from knotica.cli import LOOP_MODE_FLAGS, build_parser, walk_commands
from knotica.core.capabilities import CLASSIFICATION, CommandUnit
root, _ = build_parser()
PREVIEW = {"--dry-run", "--apply", "--check", "--no-dry-run"}
for path, parser in walk_commands(root):
    flags = {option for action in parser._actions for option in action.option_strings}
    if flags & PREVIEW:
        print(path, CLASSIFICATION[CommandUnit(path)], sorted(flags & PREVIEW))
print(LOOP_MODE_FLAGS)
EOF
```

```
improve promote write ['--apply', '--dry-run']
tend doctor repair write ['--apply', '--dry-run']
tend okf repair write ['--apply', '--dry-run']
tend migrate write ['--check', '--dry-run']
tend guillotine write ['--apply', '--dry-run', '--no-dry-run']
service install admin ['--dry-run']
service uninstall admin ['--dry-run']
('--once', '--set-baseline', '--baseline-policy', '--rebaseline', '--mark-observed')
```

Seven commands carry a preview flag and each holds one class, its apply's. The five mode flags
of `improve loop` plus the absence of all five are the six modes.

### The state-dependent baseline write

Where the code writes a baseline, and who calls the pass:

```
grep -rnE '"baseline_scalar": (scalar|float\((scalar|chosen\.scalar)\)),?$' src/knotica
grep -rn "\.observe_default(" src/knotica
```

```
src/knotica/core/loop_observe.py:239:                    "baseline_scalar": scalar,
src/knotica/core/loop_observe.py:250:                    "baseline_scalar": scalar,
src/knotica/core/loop_observe.py:268:                    "baseline_scalar": scalar,
src/knotica/core/loop.py:217:                "baseline_scalar": float(scalar),
src/knotica/core/loop.py:413:                    "baseline_scalar": float(chosen.scalar),
src/knotica/core/loop.py:244:        return loop_observe.observe_default(self, auto_baseline=auto_baseline, force=force)
src/knotica/cli/loop.py:358:        observed = runner.observe_default()
src/knotica/service/manager.py:458:    observed = runner.observe_default()
src/knotica/mcp_server/tools_vault.py:287:    observed = runner.observe_default()
src/knotica/mcp_server/tools_vault.py:673:    result = runner.observe_default(force=True)
```

Five writes: two are hand-set (`loop.py:217` is `set_baseline`, `:413` is `rebaseline`, both
committed as the `instrument` operation `REBASELINE`), three are the pass's (`loop_observe.py`).
Four call sites reach `observe_default`, all with the default `auto_baseline=True`, and they
serve five units: `loop.run_once` (`tools_vault.py:287`), `loop.run_eval` (`:673`),
`cli: improve loop --once` and `cli: improve loop (watch)` (both through `_tick`,
`cli/loop.py:229` and `:298`, which reaches `:358`) and `loop pass on its schedule`
(`service/manager.py:458`). The research named two units here (`run_once`, `run_eval`); the command line's `--once` and watch and the daemon's tick reach the same function and are units of the classification.

The pass commits its baseline as `LOOP_STATE` with the principal that started it. `LOOP_STATE`
is not one of the four `INSTRUMENT_OPERATIONS` (`core/capabilities.py:72`, read by
`core/transaction.py:145`), so a principal granted `operate` and not `instrument` can cause a
baseline to be written, and the commit's trailers say who started the pass. The three states
are pinned by tests that exist:

```
uv run --frozen --extra evals pytest tests/test_loop_observe_characterization.py tests/test_loop_runner.py -q --tb=short -k "auto_frozen or re_freeze or high_water or best"
```

```
3 passed, 24 deselected
```

(`test_a_first_observation_reports_the_auto_frozen_baseline`,
`test_an_instrument_change_reports_the_re_freeze_with_both_readings`,
`test_best_policy_ratchets_baseline_upward`.)

---

## What the plan changed in answer

- **Cadence.** Two units, `loop.cadence (read)` and `loop.cadence (change)`, the second `admin`
  and carrying its second phase, instead of one unit at the stronger effect. The cheaper answer
  (class the whole action `admin`) would have made the dashboard's read of the cadence
  (`dashboard/src/lanes/improve/client.ts:406`, `loopCadenceRead`) need `admin`. The four change arguments are named once (`CADENCE_CHANGE_ARGUMENTS`) and the edge and
  the handler share them, so the form the edge derives cannot disagree with what the handler
  writes.
- **`improve loop`.** Six units keyed by mode instead of one command at `instrument` (which would
  have refused `--once` and the watch to every agent, and `--mark-observed`, a `write`). The
  key holds each mode's own class.
- **The pass.** One `operate` act whoever starts it, as the owner answered on 2026-12-06: its
  automatic baseline bookkeeping belongs to the pass, because the value written is the one
  measured and not one chosen. The classification does not say a pass may write a baseline; the
  backstop at the vault-history writer refuses the four hand-set operations only, so the pass's
  `LOOP_STATE` commit goes through for every kind. The cost is stated in the documentation: a
  worker granted `operate` can start an evaluation that sets a first baseline.
- **Closing classes at the stronger effect** is the rule everywhere else: a dry run shares its
  apply's class, a first phase its second's, and a unit that may do less than its class in some
  states keeps its class. `CLASSES` states the order the rule relies on (`read`, `write`,
  `operate`, `admin`, `instrument`); the research had found none defined.
- **The one assumption the measurement rests on, said plainly.** The step counts a unit when its
  *strongest possible effect* differs between calls. A call that does nothing in some state
  (a re-open, a replay, a held tick, a no-op write) is not a different class. Counting those
  would put most `write` units in the table and move no decision.

## What would make it fire again

- The trainset joins the instrument (the owner chose not): `notes promote` changes class with
  `target`, `curate_example` and `bootstrap_train` become `instrument`.
- A third mode-bearing command, or a flag that changes the class of a command, or a new argument
  on a tool that selects between a read and a write. The completeness test compares keys with
  the live surface both ways, so a new action or command fails until classed; it cannot see an
  argument that changes a unit's class without adding a key. Re-take the first command above.

## Check

```
uv run --frozen --extra evals pytest tests/test_capability_classification.py -q
```

122 passed on the run recorded with this measurement; the verdict above is
consistent with the keys this test pins (two units hold more than one class; the six modes and
two cadence forms are the only parts beyond an action).

---

## After verification

**Date:** 2026-12-07. **Cost:** zero billed calls, no vault touched. **Code measured:** this
branch at `a0f26ba` (41 commits above the base `69d8833`), working tree clean for `src/` and
`tests/`. The sections above stay as they were measured at `da09815`; this one records what the
verification of that code found, what changed in answer, and the counts taken again.

### What the verification found

The measurement above examined the flags of `improve loop` and listed `--push`, `--no-arena`,
`--fake-scalar` and `--interval` as flags that "refine the act and keep its class". For
`--fake-scalar` that was wrong, and the assumption under it was never tested: that every scalar a
pass writes into the baseline is a measured one. `--fake-scalar` is a hidden flag
(`argparse.SUPPRESS`) that replaces the pass's evaluation with a reading the caller supplies
(`cli/loop.py:392-393`). Passed with `--once`, which is `operate` and so granted to an agent, the
pass froze the caller's value as the first baseline, or took the "instrument changed" branch and
re-froze a baseline a person had set, committing both as `loop-state`. Neither the edge nor the
backstop at the vault-history writer saw it: `loop-state` is not one of the four hand-set
operations.

It is a third unit of the same kind as the two the verdict names: a command whose class depends
on which of its flags is given, found by reading what the flag does and not what the flag is
called. Counted on its own it makes eight units, three of them firing by arguments; its key sits
inside the command the second one already names, so the command's key count rises from six to
seven and no new command appears.

### How the classification answers it

`improve loop` gains a seventh key, `--fake-scalar`, class `instrument`. `command_unit` tests it
first (`cli/__init__.py`, `SUPPLIED_READING_FLAG`), so `--once --fake-scalar` and
`--set-baseline --fake-scalar` are both that unit, and the other flags of the command still refine
the act and keep its class. The reason is the one the research gave `--set-baseline`: the
baseline that pass freezes is a value the caller chose, not one measured. A principal that is not
a person is refused at the command line's edge, exit status `6`, before the command's module is
entered. The route is not closed: a person can still run it, and code inside knotica's process
can still hand the loop-state writer a reading it made up.

The second answer is on the writer's side (`core/loop_state.py`): a record of the loop's own state
changes a baseline only when it carries the reading the baseline was taken from, a record with
none keeps the stored baseline and writes the rest, and a reading that does not match is refused.
Neither answer stops a fabricated evaluation inside the process, and nothing inside it can. One
more window stays open, recorded as `td-086`: a pass that measured a new baseline can replace one
a person set by hand while it was evaluating.

The same verification found the MCP edge dispatching an offered tool or action that nobody had
classed, where the command line refused. It now refuses it.

### The counts again

```
uv run --frozen --extra evals python - <<'EOF'
from collections import Counter
from knotica.core.capabilities import CLASSES, CLASSIFICATION
print(len(CLASSIFICATION), dict(Counter(type(u).__name__ for u in CLASSIFICATION)))
print([(c, Counter(CLASSIFICATION.values())[c]) for c in CLASSES])
EOF
```

```
113 {'McpUnit': 74, 'CommandUnit': 38, 'ScheduledPass': 1}
[('read', 48), ('write', 32), ('operate', 15), ('admin', 8), ('instrument', 10)]
```

113 units, one more than the 112 above: the command units go from 37 to 38 and the `instrument`
class from nine to ten, both by the one new mode. The units that share one action or command and
hold more than one class, by the same command as above:

```
106
('improve loop',) [('--baseline-policy', 'instrument'), ('--fake-scalar', 'instrument'), ('--mark-observed', 'write'), ('--once', 'operate'), ('--rebaseline', 'instrument'), ('--set-baseline', 'instrument'), ('watch', 'operate')]
('loop', 'cadence') [('change', 'admin'), ('read', 'read')]
```

106 actions and commands, two of them holding more than one class: `improve loop` with seven keys
(five mode flags, `--fake-scalar` and the watch) and `loop cadence` with two. The published
arguments, by the same command as above, are unchanged: 35 handlers, 73 distinct parameters. The
baseline writes, by the same two `grep` commands, are the same five (`core/loop_observe.py:240`,
`:251`, `:269` for the pass; `core/loop.py:217`, `:413` for the hand-set ones) reached from the
same four call sites of `observe_default`; only their line numbers moved. The three pinned pass
states still pass (`3 passed, 24 deselected`), and so does the classification's own test:

```
uv run --frozen --extra evals pytest tests/test_capability_classification.py -q
```

```
130 passed
```

### The verdict stands

Fired, on eight units counted the way the first section counts them: three by arguments
(`loop.cadence`, `improve loop` and its `--fake-scalar` form) and five by state, which the
classification still deliberately does not express. What changed is the one place the first
measurement took "refines the act and keeps its class" without reading what the flag does.
