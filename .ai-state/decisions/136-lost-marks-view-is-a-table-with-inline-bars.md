---
id: dec-136
draft_id: dec-draft-4498bf47
title: The view of lost marks by cause is a table with an inline bar scaled to all questions, not a canvas chart
status: accepted
category: implementation
date: 2026-12-09
summary: The dashboard view Lost marks by cause is a real HTML table in a fourth card of the Observe stage, one row per generation, oldest first. Each row carries recall, the costless misses as a muted count, lost marks out of questions, a bar whose track is all of the generation's questions, and each cause's share as text; the four cause headers are the legend. No canvas, no theme bridge, no hidden duplicate table.
tags: [dashboard, retrieval, diagnostics, improve, accessibility]
made_by: agent
agent_type: interface-designer
branch: wip/retrieval-diagnostics
pipeline_tier: full
affected_files:
  - dashboard/src/lanes/improve/LostMarksByCause.tsx
  - dashboard/src/lanes/improve/ObserveStage.tsx
  - dashboard/src/app.css
  - dashboard/src/lanes/improve/__tests__/LostMarksByCause.test.tsx
affected_reqs: [REQ-14]
supersedes: null
re_affirms: null
dissent: null
re_affirmed_by:
  - dec-135
---

## Context

The specification fixes what the view shows (one entry per generation of the default window, oldest first; lost marks out of questions; recall; each cause's share, named by label as well as colour, with a legend; "no lost marks"; a skipped entry's reason; a mark where the golden set changed; "no evaluation recorded") and leaves its form to the design. The stored data holds 1 to 21 generations per topic, 1 to 13 lost marks per generation out of 9 to 42 questions, and a noisy label: about 1 question in 5 changes score between two runs of an unchanged topic. The Observe stage already draws the scalar on a uPlot canvas, which jsdom cannot render (the tests mock `uplot`).

## Decision

- A fourth `SectionCard` after SCALAR TREND, titled and labelled `Lost marks by cause`, always open, no header action.
- A `<table>`: row header `gen` (with a `new golden set` chip where the digest differs from the nearest diagnosed row before it); `recall` to three decimals; `missed without loss` as a muted count, never in the bar or the shares; `lost` as `lost_marks/questions`; an `aria-hidden` bar whose track is all of the generation's questions, its segments in the specification's order of causes; then one column per cause holding its share as a whole percent. The four cause headers, each with a swatch and a `TermHint`, are the legend.
- A no-lost-marks row reads `no lost marks` across the cause columns; a skipped row reads `skipped: <reason> — <gloss>` across columns 2 to 9.
- A caption states the noise of the label and that recall comes from search alone.
- The table scrolls past 24 rows with a sticky header, and scrolls to the newest row when data arrives, never moving focus.

## Considered Options

### A. A stacked share per generation on the uPlot canvas

Best overview at 100 generations. But a 100% stack draws 1 of 25 and 13 of 21 as the same full bar; the canvas has no semantics, so an accessible table is needed anyway; colours need the canvas theme bridge and a redraw on a theme flip; jsdom tests would inspect options passed to a mock. About 450 lines with tests.

### B. Plain bars in markup, stacked to 100%

Cheap and testable by role and text, with the same denominator flaw as A.

### B′. A ledger table with an inline bar scaled to all questions (chosen)

Shows the shares the specification asks for and the magnitude they are shares of: a one-question move is one twenty-first of the track. Real table semantics; inherits CSS variables; tests query by role and text. About 200 lines of component, 70 of CSS, 250 of tests.

### C. A unit chart, one square per question

Honest about counts, but up to 4,200 nodes at the window's limit of 100 generations of 42 questions.

## Consequences

- One new component file and its test file; `ObserveStage.tsx` mounts it; no canvas and no change to `chartTheme.ts`.
- The Observe stage holds four cards, the most the stage-body grammar allows (`SectionCard.tsx`); a fifth card in this stage needs that rule revisited first.
- This is a second table inside a stage-body card (Home's attention table is the first). dec-105's falsifier names "a genuinely tabular comparison" needed by two or more stages; this record is a data point for that question and does not settle it.
- Overview past about 40 generations would need a later strip of vertical bars in CSS above the table.

## Disconfirmation

- **Falsifier.** A topic's window passes 40 generations and comparing its oldest and newest rows in the view needs more than one scroll; or the view's jsdom tests need to inspect anything but roles, text and `data-*` attributes.
- **Refuting measurement.** The generation count of each topic's default window on the owner's three measured vaults: a topic past 40 generations whose oldest row needs more than one full scroll of the table to reach from the newest refutes the table form.
- **Steelmanned runner-up.** A is the better overview of a long history, and the scalar trend already sits on a canvas in the same stage, so a person scans one kind of chart.
- **Reversal trigger.** Any topic passing about 40 evaluated generations: add a CSS strip above the table before considering a canvas.
