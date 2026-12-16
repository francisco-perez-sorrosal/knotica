---
id: dec-135
draft_id: dec-draft-bcef201a
title: The four causes take fill-only categorical colour tokens, held to 3:1 non-text contrast on both themes and never used as text
status: accepted
category: implementation
date: 2026-12-09
summary: Four new tokens in theme.css colour the bar segments and legend swatches of Lost marks by cause, violet for knowledge absent, teal for not retrieved, orange for synthesis wrong, and a hatched neutral for unclassified. They are fills only. A new case of themeContrast.test.ts holds each at 3:1 against every surface and the track on both themes, and a guard refuses any color declaration drawn from them, so every text in the view stays on the tones the existing 4.5:1 gate already covers.
tags: [dashboard, theme, accessibility, retrieval, diagnostics]
made_by: agent
agent_type: interface-designer
branch: wip/retrieval-diagnostics
pipeline_tier: full
affected_files:
  - dashboard/src/theme.css
  - dashboard/src/__tests__/themeContrast.test.ts
  - dashboard/src/app.css
affected_reqs: [REQ-14]
supersedes: null
re_affirms: dec-136
dissent: null
---

## Context

The view must tell the four causes apart by label as well as colour, and every text in it must meet the contrast the dashboard's existing test measures, on both themes. The house reserves its semantic hues (`--good`, `--warn`, `--bad`, `--running`, `--accent`, `--neutral`) for state, and every one of them is used as small text somewhere, so all must reach 4.5:1. A cause is not a state or a severity. Under a simulated deuteranopia or protanopia (Viénot 1999), violet stays blue, orange turns olive and teal moves toward grey.

## Decision

- New tokens beside the `--chart-*` block of `theme.css`:
  - `--cause-knowledge-absent: var(--violet)` (`#6c71c4` on both themes);
  - `--cause-not-retrieved: #1d7a72` on the light theme and `var(--cyan)` (`#2aa198`) on the dark one, declared in both dark blocks, which the existing identity test keeps equal;
  - `--cause-synthesis-wrong: var(--orange)` (`#cb4b16`);
  - `--cause-unclassified: var(--neutral)`, painted as a 135° hatch so it differs by texture as well as hue.
- They are fills only (bar segments and legend swatches). Every text in the view uses `--text`, `--heading` or `--muted`.
- `themeContrast.test.ts` gains two cases: each `--cause-*` token clears 3:1 (WCAG 1.4.11) against `bg`, `surface`, `surface-raised`, `surface-sunken` and `line` on both themes; and no rule of `app.css` sets `color:` from a `--cause-*` token.

## Considered Options

### New fill-only tokens (chosen)

Causes read as categories, not severities; contrast is measured, not eyeballed; the text gate is untouched because no cause colour is ever text.

### Reuse the state tones (`--bad`, `--warn`, `--accent`)

No new tokens, but a cause would read as a severity, against the design language's reservation of semantic hues for state.

### A single-hue ramp

Fewer hues to test, but a ramp implies an order among causes that does not exist.

## Consequences

- Four tokens, one dark redeclaration, about 35 lines of test.
- Raw cyan is not used on the light theme: it reads 2.51:1 on `--line`.
- Measured on 2026-12-09 from `theme.css`'s values, the lowest ratios are violet on light `--line` (3.47) and orange on dark `--line` (3.33).

## Disconfirmation

- **Falsifier.** After a palette change, the non-text case finds a cause token under 3:1 against `--line` on either theme; or a simulated deuteranopia render cannot tell `unclassified` from `not_retrieved` once the hatch is removed (which is why the hatch is part of this decision).
- **Refuting measurement.** The new non-text case of `themeContrast.test.ts`, run on both themes, finding any `--cause-*` token under 3:1 against `--line` refutes the palette; and a Viénot 1999 deuteranopia and protanopia rendering of the legend with the hatch removed that still tells `unclassified` from `not_retrieved` apart refutes the hatch as necessary.
- **Steelmanned runner-up.** Reusing state tones keeps the palette closed and every colour already tested at the stricter text floor.
- **Reversal trigger.** A second view that colours causes, or a cause token needed as text: then the tokens move to the 4.5:1 text gate with values chosen for it.
