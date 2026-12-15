import type { App } from "@modelcontextprotocol/ext-apps";
import { describe, expect, it } from "vitest";

import { BridgeToolClient } from "../toolClient";

/**
 * Every call the dashboard makes declares the surface it came from.
 *
 * The server records who acted on every commit; a call that arrives with no
 * declaration is recorded as an MCP caller, which would make a button click in
 * this page indistinguishable from a model's tool call in the audit trail. The
 * declaration is attached once, where a call leaves the client, so no lane
 * method can forget it and a new one inherits it.
 *
 * It is attached to read-only calls too: the server ignores an argument it does
 * not use, so one rule covers the mutating verbs without a name list to keep
 * in step with the server's tool set.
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
  const app = {
    async callServerTool(request: {
      name: string;
      arguments?: Record<string, unknown>;
    }) {
      calls.push({ name: request.name, args: request.arguments ?? {} });
      return { structuredContent: {} };
    },
  } as unknown as App;
  return { client: new BridgeToolClient(app), calls };
}

describe("principal surface on the dashboard's calls", () => {
  it("declares the dashboard on a mutating call", async () => {
    const { client, calls } = recordingClient();

    await client.vaultUse("research");

    expect(calls).toHaveLength(1);
    expect(calls[0].name).toBe("vault");
    expect(calls[0].args).toMatchObject({
      action: "use",
      name: "research",
      principal_surface: "dashboard",
    });
  });

  it("declares the dashboard on a topic-creating dispatcher call", async () => {
    const { client, calls } = recordingClient();

    await client.createTopic("physics", "atlas", "mechanics");

    expect(calls[0].args).toMatchObject({
      action: "create_topic",
      topic: "physics",
      principal_surface: "dashboard",
    });
  });

  it("declares the dashboard on a read call as well", async () => {
    const { client, calls } = recordingClient();

    await client.wikiStatus("", "");

    expect(calls[0].args.principal_surface).toBe("dashboard");
  });

  it("leaves the caller's own arguments untouched", async () => {
    const { client, calls } = recordingClient();

    await client.vaultCreate("kb", "/tmp/kb", "");

    expect(calls[0].args).toMatchObject({
      action: "create",
      name: "kb",
      path: "/tmp/kb",
      make_default: false,
    });
  });
});
