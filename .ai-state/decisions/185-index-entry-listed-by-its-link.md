---
id: dec-185
draft_id: dec-draft-71409de7
title: "The catalog lists an index entry for the topic its link names"
status: accepted
category: behavioral
date: 2026-12-22
summary: "A page's entry in a vault's index is listed for the topic its link names when it stands in that topic's section, in another topic's section or above the first section. The description line stays the paragraph of the topic's own section, and a section that names no topic is still not listed."
tags: [catalog, index, listing, routing]
made_by: agent
agent_type: coordinator
branch: wip-catalog-entries-by-link
pipeline_tier: standard
affected_files:
  - src/knotica/core/catalog/index_sections.py
  - src/knotica/core/catalog/gather.py
affected_reqs: [REQ-10]
dissent: "Regrouping the index is the repair that also serves a person who reads it, and it keeps one rule: a section holds its topic's entries. Reading by link hides a wrongly grouped index from its owner, puts a second rule beside the heading and makes the listing depend on how a link is written. It was not chosen because it repairs one machine's vaults by hand, outside the one writer, and leaves every other vault made by an older build misread."
---

## Context

The catalog's build read a topic's page entries as the bullets under the topic's `### <topic>` heading in the vault's `index.md`. The index writer appends a bullet at the end of the file when its topic has no heading, and only `create_topic` writes a heading. A vault whose topic was made by an older build therefore carries entries outside their topic's section.

A rehearsal on copies of the owner's three vaults, on 2026-12-22, measured the effect. `decision-making`'s index has no topic heading, so its topic was listed with no entry. `knotica-memory`'s index has `### build-journal` only, with the 48 entries of `memory-core` under it, so they were listed as `build-journal`'s. Of twelve questions the coverage check sent four to the right vault and topic; with both indexes regrouped by hand it sent eleven.

## Decision

A bullet that opens with a link is listed for the topic its link names, when the link's first path segment is the name of a topic of the vault and the bullet stands in that topic's section, in the section of another topic of the vault, or above the first section. A bullet whose link names no topic of the vault is listed for the topic whose section holds it. A bullet in a section that names no topic of the vault is not listed. A link is a wikilink, and an entry says something after it, as before. A topic's entries keep the index's order, entries standing in a later section of the same name included. Its description line is the paragraph of its own section, the first of that name, so a topic with no section has none.

The owner chose the fix in code on 2026-12-22 and approved this rule and its design before any test or code was written.

## Considered Options

### By the link, among the topics' sections (chosen)

Every index an older build wrote is read right, on any machine, and no vault is edited. A section that names no topic, such as the reports', still keeps its bullets out of the listing.

### Regroup the indexes

Right for a person reading the index as well. It needs a hand commit on each vault, or a new unit that regroups, and it repairs only the vaults it is run on.

### By the link everywhere

Simpler to state. It would list the bullets of the reports' section as their topic's pages, which the landed rule leaves out on purpose.

## Consequences

The listing no longer shows that an index is grouped wrongly: the index writer's behaviour and a unit that regroups an index are filed as debt. A bullet above the first section is now listed where it was dropped before, which changes the listing of a vault that kept such bullets out on purpose; none is known. Of two sections of one name the build listed the first's entries only; it now lists both, and an index whose every entry stands in its own topic's one section is listed exactly as before.
