import { cleanup, fireEvent, render, within } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ToolClient } from "../../../toolClient";
import type { GateOutcome, SuggestionRecord } from "../../../types";
import { IngestGateStage } from "../IngestGateStage";
import { SuggestionRow } from "../SuggestionRow";

/**
 * A refusal by floors: the gate card and the queue's row name the floors that
 * failed where they would otherwise show the two numbers.
 */

afterEach(cleanup);

const TITLE = "Slow writes";
const REASON =
  "traceability and quotations failed; no evaluation was asked, so nothing was compared";

const FLOORS_REFUSAL: GateOutcome = {
  verdict: "refused",
  scalar: null,
  baseline_scalar: null,
  ref: "loop/x/memory-core/source-9f21ab3c",
  reason: REASON,
  regressed_questions: [],
  refusal_reason: "floors_failed",
  floors_verdict: {
    id: "memory-core.3f2a9c1b7d04.5be01c9a",
    outcome: "failed",
    failures: [
      { floor: "traceability", total_count: 7, findings: [] },
      { floor: "source_preservation", total_count: 1, findings: [] },
    ],
  },
};

/** The wiki moved during the evaluation, so the refusal keeps both readings. */
const LATE_REFUSAL: GateOutcome = {
  ...FLOORS_REFUSAL,
  scalar: 0.61,
  baseline_scalar: 0.58,
  reason:
    "structure failed against the wiki as it stands now; the evaluation had read 0.61 against 0.58",
};

function suggestion(gate_outcome: GateOutcome): SuggestionRecord {
  return {
    schema_version: 1,
    suggestion_id: "s_1a2b3c4d",
    topic: "memory-core",
    gap_id: "g_7c21",
    qa_id: "qa_1",
    fault_class: "genuine_gap",
    question: "no coverage",
    reference_pages: [],
    rank: 1,
    query_text: "slow writes",
    candidate: {
      url: "https://example.org/slow-writes",
      title: TITLE,
      snippet: "",
      source_provider: "you.com",
      authors: null,
      venue: null,
      published_date: null,
      doi: null,
      citation_count: null,
      is_open_access: null,
      fwci: null,
      provider_score: null,
      reputability: null,
      schema_version: 1,
    },
    status: "approved",
    proposed_at: "2026-08-20T00:00:00Z",
    decided_at: "2026-08-21T00:00:00Z",
    decided_reason: null,
    ingested_at: null,
    detected_generation: 3,
    gap_origin: "measured",
    gate_outcome,
  };
}

async function openGateCard(outcome: GateOutcome): Promise<HTMLElement> {
  const record = suggestion(outcome);
  const client = {
    suggestionsRead: vi.fn(async () => ({ suggestions: [record] })),
    sessionStatus: vi.fn(() => new Promise<never>(() => {})),
    hostCapabilities: {},
    mount: "bridge",
  } as unknown as ToolClient;
  const { container } = render(
    <IngestGateStage client={client} topic="memory-core" vault="kb" />,
  );
  const [ingest, gate] = Array.from(
    container.querySelectorAll<HTMLElement>(".lane-stage"),
  );
  await vi.waitFor(() =>
    fireEvent.click(within(ingest!).getByRole("button", { name: TITLE })),
  );
  await vi.waitFor(() =>
    expect(within(gate!).getByText(outcome.reason!)).toBeTruthy(),
  );
  return gate!;
}

function openRow(outcome: GateOutcome): HTMLElement {
  const noop = () => {};
  const { container } = render(
    <SuggestionRow
      suggestion={suggestion(outcome)}
      busyAction={null}
      anyBusy={false}
      rejectOpen={false}
      reasonDraft=""
      onApprove={noop}
      onDefer={noop}
      onOpenReject={noop}
      onCancelReject={noop}
      onReasonChange={noop}
      onSubmitReject={noop}
    />,
  );
  fireEvent.click(
    within(container as HTMLElement).getByRole("button", {
      name: /^details for/i,
    }),
  );
  return container.querySelector<HTMLElement>(".sources-gate-refused")!;
}

describe("a refusal by floors, on the gate card", () => {
  it.each([
    ["before the evaluation", FLOORS_REFUSAL],
    ["after it", LATE_REFUSAL],
  ])("names the failed floors in place of the numbers, %s", async (_, one) => {
    const gate = await openGateCard(one);
    expect(within(gate).getByText("traceability")).toBeTruthy();
    expect(within(gate).getByText("7 failed")).toBeTruthy();
    expect(within(gate).getByText("source preservation")).toBeTruthy();
    expect(within(gate).queryByText("SCALAR")).toBeNull();
    expect(within(gate).queryByText("BASELINE")).toBeNull();
  });

  it("shows the reason alone when the floors were not sent", async () => {
    const gate = await openGateCard({
      ...LATE_REFUSAL,
      floors_verdict: null,
    });
    expect(within(gate).queryByText("SCALAR")).toBeNull();
  });

  it("keeps the numbers of a refusal for another reason", async () => {
    const gate = await openGateCard({
      ...LATE_REFUSAL,
      refusal_reason: "worse",
      floors_verdict: FLOORS_REFUSAL.floors_verdict,
    });
    expect(within(gate).getByText("SCALAR")).toBeTruthy();
    expect(within(gate).queryByText("7 failed")).toBeNull();
  });
});

describe("a refusal by floors, on the suggestion row", () => {
  it.each([
    ["before the evaluation", FLOORS_REFUSAL],
    ["after it", LATE_REFUSAL],
  ])("names the failed floors in place of a difference, %s", (_, one) => {
    const row = openRow(one);
    expect(row.textContent).toContain(
      `traceability (7), source preservation (1) — ${one.reason}`,
    );
    expect(row.textContent).not.toContain("0.0300");
    expect(row.textContent).not.toContain("0.0000");
  });

  it("shows the reason alone when the floors were not sent", () => {
    const row = openRow({ ...LATE_REFUSAL, floors_verdict: null });
    expect(row.textContent).toContain(`refused ${LATE_REFUSAL.reason}`);
  });
});
