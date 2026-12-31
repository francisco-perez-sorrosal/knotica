---
description: "[Improve] Run one self-improvement loop tick — observe new wiki content, gate candidates, heal regressions."
argument-hint: "<topic>"
arguments: [topic]
allowed-tools:
  - Bash(uvx --from "${CLAUDE_PLUGIN_ROOT}[evals]" knotica improve loop:*)
---
One loop tick (observe → gate → heal):
!`uvx --from "${CLAUDE_PLUGIN_ROOT}[evals]" knotica improve loop --topic "$topic" --once 2>&1 || true`

Explain what the tick did (observation scalar vs baseline, any candidate
gated, any arena heal). If it reported that no baseline was frozen or no
runner is watching, suggest starting the watcher in a terminal:
`uvx --from "${CLAUDE_PLUGIN_ROOT}[evals]" knotica improve loop --topic $topic`
(runs continuously; first observation freezes the baseline automatically).
