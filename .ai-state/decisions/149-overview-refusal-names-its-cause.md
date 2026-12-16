---
id: dec-149
draft_id: dec-draft-bab56c3d
title: "The overview's NOT_CONFIGURED refusal names its cause from a closed set"
status: accepted
category: behavioral
date: 2026-12-15
summary: "The error envelope gains one optional field, cause, carried only by the NOT_CONFIGURED refusal of the vault overview: no_file, unreadable_file, invalid_file or no_vault. The configuration's problem is typed where the file is read, and the command line and the dashboard choose their words from the cause, never from the message's wording. Every other envelope stays the four fields exactly."
tags: [errors, envelope, config, overview, dashboard, cli, control-center]
made_by: user
agent_type: coordinator
branch: wip/control-center
pipeline_tier: full
affected_files:
  - src/knotica/core/errors.py
  - src/knotica/core/config.py
  - src/knotica/mcp_server/envelope.py
  - src/knotica/mcp_server/tools_dispatch_vault.py
  - src/knotica/cli/overview.py
  - dashboard/src/toolClientCore.ts
  - dashboard/src/overview/OverviewView.tsx
affected_reqs: [REQ-10]
supersedes: null
re_affirms: null
dissent: "The coordinator recommended keeping one code and showing the server's own message beside the setup text for every cause, with a typed cause filed as debt. The owner chose the typed cause now."
---

## Context

The vault overview refuses `NOT_CONFIGURED` for four different states of the machine: there is no configuration file, the file cannot be read, it is not valid TOML, or it parses and names no vault. The interface design gives two forms for the dashboard's not-configured state: the setup command when nothing is configured yet, and the server's own message with its fix, without the setup text, when the file is broken. With one code and no other field, only the message's wording told the states apart. The first build therefore showed the setup text for every cause and added the server's message beneath it, a deviation from the design that the owner was asked about before verification (2026-12-15) and answered with "Add a typed cause now".

## Decision

- `core/errors.py` declares `NotConfiguredCause`, a closed set of four values: `no_file`, `unreadable_file`, `invalid_file`, `no_vault`.
- `KnoticaError` takes an optional `cause`, and the envelope carries `"cause"` only when one is given. An envelope built without one is `code`, `message`, `fix` and `retryable` exactly, as before. A cause given to any code but `NOT_CONFIGURED` is refused at construction.
- The error stores the value as `not_configured_cause`. A subclass (`DefaultBranchNotCheckedOut`) already names its own in-process cause `cause`, and the canary's refusal reader takes that attribute from any error, so the base class must not set it.
- `core/config.py`'s `ConfigProblem` gains `kind`, one of the three causes that are problems of the file, set where the file is read. `no_vault` is no problem of the file and is refused there by construction; the overview's adapter gives it when the catalog holds no entry. `diagnose` and `resolve` give the sentences they gave.
- A reader that meets a cause it does not know treats the refusal as one that names none. That holds for the dashboard and for the place where a returned envelope is raised again (`envelope.raise_if_error`), which also reads a cause on any other code as none: the refusal stays the server's and is never turned into the caller's invalid argument.
- Only the overview's refusal carries a cause in this step: `vault` with `action` `overview`, and the words of `knotica overview`.
- The command line gives the shared unconfigured message for `no_file` and the problem with its fix for the other three. The dashboard gives the setup state for `no_file` and `no_vault`, and the server's message with its fix beneath for `unreadable_file` and `invalid_file`. A refusal with no cause, or with one the build does not know, takes that second form in the dashboard: what the server said is true whatever happened.

## Considered Options

### One code, every cause shown with the setup text and the server's message

The first build. No change to the envelope. Rejected by the owner: the dashboard tells a broken file as a machine with nothing configured, and the true cause is a second line under a state that says something else.

### Match on the message's wording

The dashboard would recognise the broken file from the words "is not valid TOML" or "could not be read". Exact to the design today. Rejected: a sentence is not a contract, and a reworded message would silently change which state is shown.

### A new error code for each cause

Four codes in place of one. Rejected: every consumer that handles `NOT_CONFIGURED` today (the command line's exit status 3, the plugin's setup guidance, the other tools' refusals) would have to learn the new codes, for a distinction only the presentation needs.

### An optional cause on the one refusal (chosen)

One optional field, a closed set, on one refusal. Consumers that read the four fields are untouched.

## Consequences

- Positive: a surface chooses its words from a value the server commits to. The command no longer asks the file system a second time to learn whether the file exists, so a configuration path that is a folder is told as a file that cannot be read where it was told as no configuration.
- Positive: other refusals of `NOT_CONFIGURED` can name a cause later through the same field, such as a vault's name the configuration does not hold, which today reads as the shared unconfigured message.
- Negative: the error envelope is no longer four fields for every error. Readers must ignore a field they do not know, and `docs/reference.md` now says so.
- Negative: two meanings of "cause" live in the code, the wire field of this refusal and the in-process attribute of the branch refusal. Naming them apart keeps both correct; one name for both is a later tidy-up.

## Disconfirmation

This decision is wrong if a second refusal needs a cause from a different closed set under the same code, since one enum per code would then not hold; or if a consumer is found that rejects an error envelope carrying a fifth field.
