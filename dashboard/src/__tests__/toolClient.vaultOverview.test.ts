import type { App } from "@modelcontextprotocol/ext-apps";
import { describe, expect, it } from "vitest";

import { BridgeToolClient } from "../toolClient";
import type { VaultOverview } from "../types";

/**
 * The overview is one read of the `vault` dispatcher, and making a vault the
 * default is one write of it. Both live in the overview's own client group,
 * so what is pinned here is the wire shape each sends and that the answer is
 * handed back as the server rendered it.
 */

interface RecordedCall {
  name: string;
  args: Record<string, unknown>;
}

function clientAnswering(answer: unknown): {
  client: BridgeToolClient;
  calls: RecordedCall[];
} {
  const calls: RecordedCall[] = [];
  const app = {
    async callServerTool(request: {
      name: string;
      arguments?: Record<string, unknown>;
    }) {
      calls.push({ name: request.name, args: request.arguments ?? {} });
      return { structuredContent: answer };
    },
  } as unknown as App;
  return { client: new BridgeToolClient(app), calls };
}

const ANSWER: VaultOverview = {
  vaults: [
    {
      name: "research",
      default: true,
      managed: "standalone",
      status: "read",
      last_activity: {
        status: "read",
        human: "2026-12-14T09:00:00Z",
        agent: null,
        gate: null,
        policy: null,
        unattributed: null,
      },
      attention: { blocked: 0, waiting: 1, running: 0 },
      topics: [
        {
          name: "physics",
          status: "read",
          score: {
            scalar: 0.8125,
            generation: 4,
            timestamp: "2026-12-13T10:00:00Z",
            harness_version: "h1",
          },
          band: { state: "none" },
          trend: { direction: "unknown", reason: "one_record" },
          last_activity: { status: "unavailable" },
          signals: [
            {
              kind: "pending_suggestions",
              urgency: "waiting",
              lane: "fill",
              count: 2,
            },
          ],
        },
        { name: "chemistry", status: "unavailable", reason: "unreadable" },
      ],
    },
    {
      name: "old",
      default: false,
      managed: "standalone",
      status: "unavailable",
      reason: "missing",
    },
  ],
};

describe("the overview's client group", () => {
  it("vaultOverview asks the vault dispatcher for the overview and takes no other argument", async () => {
    const { client, calls } = clientAnswering(ANSWER);

    await client.vaultOverview();

    expect(calls).toEqual([
      {
        name: "vault",
        args: { action: "overview", principal_surface: "dashboard" },
      },
    ]);
  });

  it("vaultOverview returns the answer as the server rendered it", async () => {
    const { client } = clientAnswering(ANSWER);

    expect(await client.vaultOverview()).toEqual(ANSWER);
  });

  it("vaultUse still sends the vault dispatcher's use action", async () => {
    const { client, calls } = clientAnswering({ ready: true });

    await client.vaultUse("research");

    expect(calls).toEqual([
      {
        name: "vault",
        args: {
          action: "use",
          name: "research",
          principal_surface: "dashboard",
        },
      },
    ]);
  });
});
