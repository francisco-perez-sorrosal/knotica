import type { App } from "@modelcontextprotocol/ext-apps";
import { describe, expect, expectTypeOf, it } from "vitest";

import { CAUSES, type Cause } from "../lanes/improve/types";
import { BridgeToolClient } from "../toolClient";

/**
 * What `diagnosticsRead` puts on the wire, and the one tuple the view iterates.
 *
 * The client is driven through `BridgeToolClient` over a recording fake host,
 * so every assertion is about the request the server would actually receive.
 */

interface RecordedCall {
  name: string;
  args: Record<string, unknown>;
}

function recordingClient(): {
  client: BridgeToolClient;
  calls: RecordedCall[];
} {
  const calls: RecordedCall[] = [];
  const fakeApp = {
    async callServerTool(request: {
      name: string;
      arguments?: Record<string, unknown>;
    }) {
      calls.push({ name: request.name, args: request.arguments ?? {} });
      return { structuredContent: { topic: "t", generations: [] } };
    },
  };
  return { client: new BridgeToolClient(fakeApp as unknown as App), calls };
}

/** The argument object as the server sees it: JSON drops `undefined` keys. */
function wireArgs(call: RecordedCall): Record<string, unknown> {
  return JSON.parse(JSON.stringify(call.args)) as Record<string, unknown>;
}

describe("reading the retrieval diagnostic", () => {
  it("calls the improve tool with the diagnostics_read action", async () => {
    const { client, calls } = recordingClient();

    await client.diagnosticsRead("decision-making", "work");

    expect(calls).toHaveLength(1);
    expect(calls[0].name).toBe("improve");
    expect(wireArgs(calls[0]).action).toBe("diagnostics_read");
  });

  it("sends the topic and the vault, the vault defaulting to the empty text", async () => {
    const { client, calls } = recordingClient();

    await client.diagnosticsRead("decision-making", "work");
    await client.diagnosticsRead("decision-making");

    expect(wireArgs(calls[0])).toMatchObject({
      topic: "decision-making",
      vault: "work",
    });
    expect(wireArgs(calls[1])).toMatchObject({
      topic: "decision-making",
      vault: "",
    });
  });

  it("sends no limit, so the server's window is the view's", async () => {
    const { client, calls } = recordingClient();

    await client.diagnosticsRead("decision-making");

    expect(Object.keys(wireArgs(calls[0]))).not.toContain("limit");
  });
});

describe("the tuple of causes the view iterates", () => {
  it("lists the four causes in the specification's order", () => {
    expect([...CAUSES]).toEqual([
      "knowledge_absent",
      "not_retrieved",
      "synthesis_wrong",
      "unclassified",
    ]);
  });

  it("names every cause, so a fifth one fails the type check", () => {
    expectTypeOf<Exclude<Cause, (typeof CAUSES)[number]>>().toBeNever();
  });
});
