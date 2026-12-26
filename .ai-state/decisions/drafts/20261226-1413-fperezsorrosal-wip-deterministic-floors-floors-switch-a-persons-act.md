---
id: dec-draft-b80f3a23
title: "Whether a failed floor refuses is a switch of its own for each topic, off by default and turned by a person"
status: proposed
category: behavioral
date: 2026-12-26
summary: "<topic>/.knotica/floors.json holds on or off in the shape of the loop's switch. It is read at the default branch's tip when a candidate is judged, and every reading but a sound on is off. Turning it is a unit of class instrument with a preview by default, one floors-switch commit of the person's, refused to every other principal at the edge and in the write path. It and the loop's switch never change each other."
tags: [floors, switch, instrument, gate]
made_by: agent
agent_type: systems-architect
branch: wip-deterministic-floors
pipeline_tier: full
affected_files:
  - src/knotica/core/floors/switch.py
  - src/knotica/core/operations/switch_floors.py
  - src/knotica/core/capabilities.py
  - src/knotica/core/vault_layout.py
affected_reqs: [REQ-13, REQ-14, REQ-15]
dissent: "A person who trusts the loop with a topic has already made the larger decision, so a second switch may be left off for ever and the floors would then never refuse anything; one switch with three states would show the choice where it is made. Refuted if, three months after a topic's replay and audits support it, no topic's switch is on and no one can say why."
---

## Context

A check that blocks is held to no wrong refusals, where one that advises may err one time in ten. The owner therefore chose that floors always run and record, and refuse only on a topic where a person has said so. The falsifier's rule adds that no switch is turned on while a stream reads fired.

The loop has a switch for each topic (`dec-158`, `dec-153`): whether unattended work may touch it. It answers another question.

## Decision

1. **A record of its own**, `floors.json`, beside the loop's, with the same two fields.
2. **Off unless it says on.** No record, an unreadable one and an unknown state read off, so a damaged record can only bring back today's behaviour.
3. **Read at the default branch's tip**, once, when a candidate is judged. The verdict records what was read.
4. **A person's act.** The unit is of class `instrument`. The write path refuses the operation to anyone else, as for the other instrument operations.
5. **A preview first.** It shows the state, the topic's recorded failures and the falsifier's condition. It states that condition and cannot check it: the audits are kept in the project's repository.
6. **Only a person's act moves it.** The merge guard refuses it in a candidate and the repair never restores it.

## Considered Options

### Option 1: a switch of its own (chosen)
Pros: each question has one answer; the loop's record and its readers do not change. Cons: two switches for a person to understand.

### Option 2: a third state of the loop's switch
Pros: one place. Cons: an older build reads an unknown state as off and would stop the topic's loop; a topic judged only in a person's runs could not have floors that refuse.

### Option 3: a setting in the configuration file
Pros: no record. Cons: it would differ between machines, and no commit would say who turned it.

## Consequences

- Positive: turning it off is the way out when a floor is wrong, and it takes effect at the next candidate.
- Negative: a build older than this step ignores it. Every install that writes the vault must be upgraded before a switch is turned on. The format level stays 1, because raising it would stop every older install from writing at the first write of a new one. The owner confirmed this at the design review of 2026-12-26 ("Keep the level; the preview warns"): the switch's preview states the condition, and the rule is held by the person, not by the code.

## Disconfirmation

- **Falsifier:** a candidate refused by a floor on a topic no person switched on; or a switch whose last commit is not a person's.
- **Steelmanned runner-up:** Option 2, if experience shows that nobody ever wants the two apart.
- **Reversal trigger:** the levels of autonomy of step 4.1, which may take in both switches.
