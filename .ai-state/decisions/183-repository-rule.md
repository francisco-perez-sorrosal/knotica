---
id: dec-183
draft_id: dec-draft-8423510a
title: "The catalog lists a vault's origin address by one rule that keeps no credential and fails closed"
status: accepted
category: behavioral
date: 2026-12-21
summary: "An http or https address loses its whole user part. An address of any other scheme loses its password and keeps the user's name, so it still clones. Every address with a scheme loses its query string and fragment. An address handed to a remote helper (helper::address) is read the same way after the helper's name, and a scheme may open with a digit. An address with a scheme whose host and port cannot be read (a port that is not a number, or a port with an at-sign further on in the address) is listed as no repository, and white space around an address is not part of it. The short form and a local path are listed as git holds them. The owner chose the wider rule on 2026-12-20 and the fail-closed case on 2026-12-21."
tags: [catalog, repository, credentials, privacy]
made_by: agent
agent_type: coordinator
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - src/knotica/core/catalog/address.py
  - src/knotica/core/vcs_content.py
affected_reqs: []
dissent: "Listing no address at all, only whether a vault has a remote, could leak nothing and needs no rule; it loses the catalog's answer to where a vault lives, which is what lets another machine clone it. And failing closed lists a vault with a malformed address as having no repository, which is not quite true: a third state (an address that cannot be read) would say it exactly, at the cost of a new word on every surface. Shown wrong if a credential is ever found in a catalog."
---

## Context

The catalog says where each vault lives, from the address of its remote named `origin`, and a catalog is a git repository a person may push. Git holds addresses with credentials in them. The first rule removed the user part of http and https addresses only. The owner widened it, and the rule's forced review then found two shapes git accepts that still carried a password (a remote helper's address and a digit-first scheme) and one malformed shape that listed a piece of a password. The verifier's probe then found two more of the malformed kind: a password of digits cut at a `#` or a `/` reads as a host and a port, with the real host after a later `@`; they fail closed too, in the sense of the owner's answer.

## Decision

`core/catalog/address.py::listed_address` is a pure function over the address as git holds it, parsed by hand so that every other byte is kept. It contacts nothing. Listing an address twice gives the same text.

## Considered Options

### One rule by scheme, failing closed (chosen)

Keeps a usable address and removes what a credential travels in.

### Remove the user part of http and https only

The first rule: a password in an ssh address, a token in a query string and a helper's address were listed.

### List no address

Nothing to leak, and no answer to where a vault lives.

## Consequences

Positive: a fuzz of 500,000 generated addresses found no surviving password, token, query or fragment, and no change on a second pass. Negative: a token carried as the user's name of a non-http address is kept, by the rule; a secret in the short form or in a local path is listed as held; a vault whose address is malformed reads as having no repository.

## Disconfirmation

- **Falsifier.** Refuted if any file of a catalog holds a credential that an origin address carried.
- **Steelmanned runner-up.** Keep only the host and the path of every address. It can leak nothing in the authority; it loses the user's name an ssh address needs to clone.
- **Reversal trigger.** A real address in use that the rule lists as no repository.
