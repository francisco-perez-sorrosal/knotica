# Consultation Disposition Ledger

Append-only. One row per dispositioned discipline-consultant challenge. **Single writer: the convener** — the party that spawned the consultant (the systems-architect in pipeline mode, the orchestrator under `/consult`). The consultant never writes this file; it authors only its own `CONSULT_<discipline>.md` fragment.

**Append new rows as the last row of the data table below — never after the `## Column Definitions` section.** No row is ever edited or deleted. A disposition revisited later is appended as a new row; both remain part of the record.

| timestamp | task-slug | discipline | stage | challenge-id | claim | decision-at-stake | disposition | rationale-ref | model | difficulty |
|---|---|---|---|---|---|---|---|---|---|---|

## Column Definitions

- **timestamp** — ISO 8601 UTC of the disposition, `YYYY-MM-DDTHH:MM:SSZ`.
- **task-slug** / **discipline** / **stage** — the consult's identity triple, and the join key to the two sibling ledgers. `(task-slug, discipline)` alone is not unique: one discipline may attach at two stages within a single task, and those are two independent consults.
- **challenge-id** — the `### CH-NN` id from the consultant's `CONSULT_<discipline>.md` fragment.
- **claim** — the challenge's one-line falsifiable claim. Escape any literal `|` as `\|`.
- **decision-at-stake** — the decision that claim would change, copied from the challenge's own field.
- **disposition** — exactly one of `switch-now` | `defer-with-rationale` | `dismiss-with-rationale`.
- **rationale-ref** — where the disposition's reasoning lives. **The target must be durable**: an ADR id, a tech-debt row, or a section of a committed document — **never** a path under `.ai-work/`, which is deleted at pipeline cleanup and would leave the reasoning unrecoverable while the row still *looks* recorded. Each disposition has a durable home: `switch-now` → the ADR or committed section it changed; `defer-with-rationale` → a tech-debt row when residual risk remains, else the plan section stating the deferral and its trigger; `dismiss-with-rationale` → a `wontfix` tech-debt row when the reasoning is worth keeping. The dismissal case is the one most often skipped and the one that costs most — why an objection does not apply *here* is exactly the constraint a later agent would otherwise re-derive from scratch.
- **model** — the model tier that ran the consult.
- **difficulty** — the difficulty hint used: `routine` | `standard` | `high-stakes`.
| 2026-12-08T04:27:03Z | noise-floor-scalar | statistician | architecture | CH-01 | Under policy `best` the high-water raise is a recurring comparison given the one-time multiple, and its raise installs a selected one-run reading | The multiple of the raise in the closed set of comparisons | switch-now | .ai-work/noise-floor-scalar/CONSULT_statistician.md | opus | standard |
| 2026-12-08T04:27:03Z | noise-floor-scalar | statistician | architecture | CH-02 | A band pooled across sessions cannot see a shift shared by a session, and a single-session band is accepted | The pooling rule at adoption, or the least a measurement must be | defer-with-rationale | .ai-work/noise-floor-scalar/CONSULT_statistician.md | opus | standard |
| 2026-12-08T04:27:03Z | noise-floor-scalar | statistician | architecture | CH-03 | The falsifier's verdict text claims the fixed margins were fine at a spread where a 0.01 margin refuses 7.9% of unchanged readings | The falsifier's text, fixed before the first billed run | switch-now | .ai-work/noise-floor-scalar/CONSULT_statistician.md | opus | standard |
| 2026-12-08T04:27:03Z | noise-floor-scalar | statistician | architecture | CH-04 | The replay's count uses an estimator the design rejects, on pairs that overlap the readings it classifies | How the replay is stated to the owner and in the spec | switch-now | .ai-work/noise-floor-scalar/CONSULT_statistician.md | opus | standard |
