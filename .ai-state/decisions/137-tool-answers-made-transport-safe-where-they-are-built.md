---
id: dec-137
draft_id: dec-draft-0151c844
title: Every tool answer is made safe for the transport at the two places a result is built
status: accepted
category: behavioral
date: 2026-12-13
summary: Text parsed from a vault's JSON records can hold a lone surrogate, which the mcp library cannot serialize; over stdio the call never answers and the session closes. Every tool result is now built from an envelope whose text has each character that cannot be encoded as UTF-8 written out as its escape, applied once in the envelope's two result builders, so no tool can return an answer the transport cannot carry. The diagnose command applies the same function before it prints, so the two surfaces show the same text.
tags: [mcp, transport, envelope, robustness, cli]
made_by: agent
agent_type: orchestrator
branch: wip/retrieval-diagnostics
pipeline_tier: full
affected_files:
  - src/knotica/core/errors.py
  - src/knotica/mcp_server/envelope.py
  - src/knotica/cli/diagnose.py
affected_reqs: [REQ-09, REQ-10]
supersedes: null
re_affirms: null
dissent: null
---

## Context

A JSON file can hold a lone UTF-16 surrogate as an escape (`"\udcff"`), and Python's parser returns it as text. Such text cannot be encoded as UTF-8. The third verification of the retrieval diagnostic (2026-12-13) drove the server over MCP's real stdio transport for the first time: a detail whose rows held such text never answered, the `mcp` library's writer raised while serializing the structured content, and the session closed, so every later call failed. The two earlier verifications had used the in-memory transport, which never serializes an answer. On the command line the same answer printed.

The defect is not the diagnostic's. Every tool result made from an envelope is built in two functions of `mcp_server/envelope.py` (`success_result` and `_error_result`), unchanged by this step, and any tool that returns text parsed from a vault's JSON records can return such text. A request cannot deliver it: the library refuses a lone surrogate's escape on the way in. So the only source is data already in a vault's files.

## Decision

- `core/errors.py`, which defines the answer envelope both surfaces share, gains `transport_safe(value)`. It returns the value with every text that cannot be encoded as UTF-8 replaced by itself encoded with `backslashreplace`: a lone surrogate becomes the six characters of its escape. It descends mappings (keys included), lists and tuples, and returns anything else as it is.
- `envelope.success_result` and `envelope._error_result` apply it to the envelope before they make the structured content and the text content, so the two forms of one answer agree and every tool is covered without a line in any tool.
- `knotica improve diagnose` applies it to the rendered answer before `--json` and before a table, so its JSON, once parsed, equals the answer MCP gives.
- A test drives the server as a child process over stdio with such text, because that is the only transport that shows the failure.

## Considered Options

### Option 1: escape once where every result is built (chosen)

One function, two call sites that already build every result, and the command. The constraint belongs to the transport, so it is met at the transport's edge, for every tool at once.

### Option 2: refuse the record in the diagnostic's parsers

A manifest or golden set holding such text would read as unreadable and its generation as skipped. It stays inside the step's own files. It leaves every other tool with the defect, and it skips a generation that the command line can show in full.

### Option 3: sanitize inside the server's `call_tool` override

The override is the one path every call takes, but it receives a result already built, whose text content was made from the unescaped envelope; fixing both forms there means rebuilding the result. The two builders are a simpler place and are just as exhaustive: no other code in the package constructs a tool result.

## Consequences

- No tool can close an MCP session by returning text from a vault's records.
- Text holding a lone surrogate is shown as its escape written out, so it cannot be told from text that held those six characters. Nothing knotica writes holds such text; it is data made by hand or by another program.
- Every answer is walked once before it is sent. The walk tries to encode each text and touches nothing that encodes.
- Two replies do not pass the builders: `open_dashboard` returns its own text, made of the request's text only, which cannot hold such a character (the MCP library refuses one in a request); and an error that no handler maps is rendered by the MCP library from the error's own message. A message holding text from a record would close a stdio session as the answers did; no such case was built, and the ledger records it.
- Other commands of the command line do not apply the function; one that prints such text to a UTF-8 standard output still fails. MCP resources and prompts are not tool results and are not covered. Both are recorded in the tech-debt ledger.

## Disconfirmation

- **Falsifier.** A tool call over stdio that fails to answer, or closes the session, because of text in its answer. Or a tool result constructed anywhere but the two builders (a search of the package for the result type finds two today).
- **Steelmanned runner-up.** Refusing such records at the parsers keeps invalid text out of the system entirely instead of carrying it in altered form, and an answer never has to say something the data did not. It would be the better rule if the parsers were shared; they are per record family, so it would be a rule to remember in each.
- **Reversal trigger.** The `mcp` library learning to serialize such text (then the escape is only a display choice), or a record parser shared by every family where refusing would be one line.
