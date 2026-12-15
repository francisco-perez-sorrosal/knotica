import { act, cleanup, render } from "@testing-library/preact";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The Improve lane pulls in `uplot`, which calls `window.matchMedia` at import
// time -- unimplemented by jsdom. Mocked as the other lane-rendering suites do.
vi.mock("uplot", () => ({ default: class {} }));

import type { ToolClient } from "../toolClient";
import type { PaneId, WikiStatus } from "../types";
import { VaultLevel } from "../VaultLevel";

/**
 * The vault level reads the vault's status by itself: once when it mounts, then
 * every two seconds, and it stops when it unmounts. The overview that will sit
 * above it relies on that last property -- a vault level that is no longer on
 * screen must not keep reading.
 */

const POLL_MS = 2_000;

/** The vault-wide read: the one `wikiStatus` call that carries no view. */
function isVaultWideRead(args: unknown[]): boolean {
  return args[0] === "" && args[2] === undefined;
}

/**
 * A client that answers the vault-wide read and counts it. Every other method
 * (the lanes' own reads) returns a promise that never settles, so the test
 * sees the level's poll and nothing else.
 */
function stubClient() {
  const reads: unknown[][] = [];
  const answer = {
    vault_name: "stub",
    topics: [],
    available_vaults: [],
  } as unknown as WikiStatus;
  const client = new Proxy(
    {},
    {
      get: (_target, method) =>
        method === "wikiStatus"
          ? (...args: unknown[]) => {
              if (!isVaultWideRead(args)) return new Promise(() => {});
              reads.push(args);
              return Promise.resolve(answer);
            }
          : () => new Promise(() => {}),
    },
  ) as unknown as ToolClient;
  return { client, reads };
}

function mountLevel(client: ToolClient) {
  return render(
    <VaultLevel
      client={client}
      mount="http"
      vault="stub"
      topic="t"
      pane={"tend" satisfies PaneId}
      initialArrival={null}
      onVaultChange={() => {}}
      onTopicChange={() => {}}
      onPaneChange={() => {}}
    />,
  );
}

async function elapse(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("VaultLevel poll", () => {
  it("reads the status on mount", async () => {
    const { client, reads } = stubClient();
    mountLevel(client);
    await elapse(0);

    expect(reads.length).toBeGreaterThanOrEqual(1);
  });

  it("reads again every two seconds", async () => {
    const { client, reads } = stubClient();
    mountLevel(client);
    await elapse(0);
    const afterMount = reads.length;

    await elapse(POLL_MS);
    expect(reads.length).toBe(afterMount + 1);

    await elapse(POLL_MS);
    expect(reads.length).toBe(afterMount + 2);
  });

  it("stops reading when it unmounts", async () => {
    const { client, reads } = stubClient();
    const view = mountLevel(client);
    await elapse(POLL_MS);
    view.unmount();
    const afterUnmount = reads.length;

    await elapse(POLL_MS * 5);

    expect(reads.length).toBe(afterUnmount);
  });
});
