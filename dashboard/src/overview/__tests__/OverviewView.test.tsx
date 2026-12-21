import { act, cleanup, fireEvent, render } from "@testing-library/preact";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ToolClient } from "../../toolClient";
import { ToolRefusal } from "../../toolClientCore";
import { OverviewView } from "../OverviewView";
import type {
  OverviewTopicRead,
  OverviewVault,
  OverviewVaultRead,
  VaultOverview,
} from "../types";

/**
 * The overview level reads every vault once when shown, then again 10 s after
 * each read settles, never while one is in flight and never while the page is
 * hidden. It makes no call but that one, keeps the last answer when a read
 * fails, and says in words how old what is on screen is.
 */

const BASE = "http://localhost:8765/?mcp=http";
const INTERVAL_MS = 10_000;
// Local components, so the clock reads the same in every time zone.
const START = new Date(2026, 11, 15, 19, 32, 10);

const readVault = (name: string, isDefault = false): OverviewVault => ({
  name,
  default: isDefault,
  managed: "standalone",
  status: "read",
  last_activity: {
    status: "read",
    human: null,
    agent: null,
    gate: null,
    policy: null,
    unattributed: null,
  },
  attention: { blocked: 0, waiting: 0, running: 0 },
  topics: [],
});

const THREE: VaultOverview = {
  vaults: [
    readVault("agentic-systems"),
    readVault("decision-making", true),
    readVault("knotica-memory"),
  ],
};

type Respond = () => Promise<VaultOverview>;

/** A client that records the name of every call and answers `vaultOverview` through `respond`. */
function stubClient(respond: Respond = () => Promise.resolve(THREE)) {
  const calls: string[] = [];
  let answer = respond;
  const client = new Proxy(
    {},
    {
      get: (_target, method) => () => {
        calls.push(String(method));
        return method === "vaultOverview"
          ? answer()
          : Promise.reject(new Error(`unexpected call: ${String(method)}`));
      },
    },
  ) as unknown as ToolClient;
  const respondWith = (next: Respond) => {
    answer = next;
  };
  return { client, calls, respondWith };
}

/** A read the test settles by hand. */
function held() {
  let settle: (answer: VaultOverview) => void = () => {};
  let fail: (cause: Error) => void = () => {};
  const read: Respond = () =>
    new Promise((resolve, reject) => {
      settle = resolve;
      fail = reject;
    });
  return {
    read,
    settle: (a: VaultOverview) => settle(a),
    fail: (e: Error) => fail(e),
  };
}

function mount(client: ToolClient, onRead?: (readNow: () => void) => void) {
  return render(
    <OverviewView client={client} mount="http" base={BASE} onRead={onRead} />,
  );
}

async function elapse(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

let hidden = false;
function setHidden(next: boolean) {
  hidden = next;
  document.dispatchEvent(new Event("visibilitychange"));
}

beforeEach(() => {
  hidden = false;
  Object.defineProperty(document, "hidden", {
    configurable: true,
    get: () => hidden,
  });
  vi.useFakeTimers();
  vi.setSystemTime(START);
});

afterEach(() => {
  for (const trigger of document.querySelectorAll(
    '.info-trigger[aria-expanded="true"]',
  ))
    fireEvent.click(trigger);
  cleanup();
  vi.useRealTimers();
  Reflect.deleteProperty(document, "hidden");
});

const reads = (calls: string[]) => calls.length;
const text = (container: Element, selector: string) =>
  container.querySelector(selector)?.textContent;

describe("OverviewView reads", () => {
  it("reads once when it is shown", async () => {
    const { client, calls } = stubClient();
    mount(client);
    await elapse(0);

    expect(calls).toEqual(["vaultOverview"]);
  });

  it("reads again 10 seconds after the read settled, and not before", async () => {
    const { client, calls } = stubClient();
    mount(client);
    await elapse(INTERVAL_MS - 1);
    expect(reads(calls)).toBe(1);

    await elapse(1);
    expect(reads(calls)).toBe(2);

    await elapse(INTERVAL_MS);
    expect(reads(calls)).toBe(3);
  });

  it("counts the 10 seconds from when a slow read settled, not from when it began", async () => {
    const stub = stubClient(
      () => new Promise((resolve) => setTimeout(() => resolve(THREE), 3_000)),
    );
    mount(stub.client);
    await elapse(3_000 + INTERVAL_MS - 1);
    expect(reads(stub.calls)).toBe(1);

    await elapse(1);
    expect(reads(stub.calls)).toBe(2);
  });

  it("never reads while one is in flight", async () => {
    const stub = stubClient(() => new Promise(() => {}));
    mount(stub.client);
    await elapse(INTERVAL_MS * 6);

    expect(reads(stub.calls)).toBe(1);
  });

  it("makes no call but vaultOverview, whatever happens", async () => {
    const { client, calls } = stubClient();
    mount(client);
    await elapse(INTERVAL_MS * 3);

    expect(calls.length).toBeGreaterThan(1);
    expect(new Set(calls)).toEqual(new Set(["vaultOverview"]));
  });

  it("starts no read while the page is hidden", async () => {
    hidden = true;
    const { client, calls } = stubClient();
    mount(client);
    await elapse(INTERVAL_MS * 3);

    expect(reads(calls)).toBe(0);
  });

  it("reads no more once the page hides, and at once on return after 10 seconds", async () => {
    const { client, calls } = stubClient();
    mount(client);
    await elapse(0);
    setHidden(true);
    await elapse(INTERVAL_MS * 3);
    expect(reads(calls)).toBe(1);

    setHidden(false);
    await elapse(0);
    expect(reads(calls)).toBe(2);
  });

  it("waits out what is left of the 10 seconds when the page returns early", async () => {
    const { client, calls } = stubClient();
    mount(client);
    await elapse(0);
    setHidden(true);
    await elapse(3_000);
    setHidden(false);
    await elapse(INTERVAL_MS - 3_000 - 1);
    expect(reads(calls)).toBe(1);

    await elapse(1);
    expect(reads(calls)).toBe(2);
  });

  it("stops reading when it is no longer shown", async () => {
    const { client, calls } = stubClient();
    const view = mount(client);
    await elapse(0);
    view.unmount();
    await elapse(INTERVAL_MS * 5);

    expect(reads(calls)).toBe(1);
  });
});

describe("OverviewView answer", () => {
  it("shows one card per vault, in the answer's order, under the section line", async () => {
    const { client } = stubClient();
    const view = mount(client);
    await elapse(0);

    expect(text(view.container, ".overview-section > span:nth-child(2)")).toBe(
      "3 vaults configured on this machine",
    );
    const names = [...view.container.querySelectorAll(".vault-card h2")].map(
      (heading) => heading.textContent,
    );
    expect(names).toEqual([
      "agentic-systems",
      "decision-making",
      "knotica-memory",
    ]);
  });

  it("counts a single vault in the singular", async () => {
    const { client } = stubClient(() =>
      Promise.resolve({ vaults: [readVault("only")] }),
    );
    const view = mount(client);
    await elapse(0);

    expect(text(view.container, ".overview-section > span:nth-child(2)")).toBe(
      "1 vault configured on this machine",
    );
  });

  it("says it is reading until the first answer", async () => {
    const stub = stubClient(() => new Promise(() => {}));
    const view = mount(stub.client);
    await elapse(0);

    const status = view.getByRole("status");
    expect(status.textContent).toBe("Reading every configured vault…");
    expect(view.container.querySelector(".vault-card")).toBeNull();
  });

  it("carries the overview's information on the section line", async () => {
    const { client } = stubClient();
    const view = mount(client);
    await elapse(0);

    const trigger = view.getByRole("button", { name: "About the overview" });
    fireEvent.click(trigger);
    const body = view.getByRole("note").textContent ?? "";

    expect(body).toContain(
      "Every vault this machine's configuration names, read through vault action=overview. Each topic's score is on its own golden set, so two scores are never compared.",
    );
    expect(body).toContain(
      "unknown: no direction can be told, and the reason says why.",
    );
    expect(body).toContain(
      "unavailable: the vault or topic could not be read; the others are real.",
    );
  });
});

describe("OverviewView when a read fails", () => {
  it("keeps the last answer and shows one alert that says what it is showing", async () => {
    const stub = stubClient();
    const view = mount(stub.client);
    await elapse(0);
    stub.respondWith(() => Promise.reject(new Error("fetch failed")));
    await elapse(INTERVAL_MS + 4_000);

    const alerts = view.getAllByRole("alert");
    expect(alerts).toHaveLength(1);
    expect(alerts[0].textContent).toBe(
      "The last read failed: fetch failed. " +
        "Showing the read of 19:32:10, 14 s ago. The next read is in 10 s.",
    );
    expect(view.container.querySelectorAll(".vault-card")).toHaveLength(3);
  });

  it("does not double the full stop of a message that ends with one", async () => {
    const stub = stubClient();
    const view = mount(stub.client);
    await elapse(0);
    stub.respondWith(() => Promise.reject(new Error("Gone. To fix: wait.")));
    await elapse(INTERVAL_MS);

    expect(view.getByRole("alert").textContent).toContain(
      "The last read failed: Gone. To fix: wait. Showing",
    );
  });

  it("drops the alert when a later read succeeds", async () => {
    const stub = stubClient();
    const view = mount(stub.client);
    await elapse(0);
    stub.respondWith(() => Promise.reject(new Error("down")));
    await elapse(INTERVAL_MS);
    expect(view.queryByRole("alert")).not.toBeNull();

    stub.respondWith(() => Promise.resolve(THREE));
    await elapse(INTERVAL_MS);

    expect(view.queryByRole("alert")).toBeNull();
  });

  it("gives a failed first read its own title, the message and the server hint", async () => {
    const { client } = stubClient(() =>
      Promise.reject(new Error("fetch failed")),
    );
    const view = mount(client);
    await elapse(0);

    expect(text(view.container, ".empty-state-title")).toBe(
      "The overview could not be read",
    );
    expect(text(view.container, ".empty-state-sentence")).toBe("fetch failed");
    const extra = text(view.container, ".empty-state-extra");
    expect(extra).toContain(
      "Is the knotica server running? Start it with: knotica mcp --http --port 8765",
    );
    expect(extra).toContain("The next read is in 10 s.");
    expect(view.queryByRole("alert")).toBeNull();
  });

  it("does not blame the server for a refusal, and keeps its fix", async () => {
    const { client } = stubClient(() =>
      Promise.reject(
        new ToolRefusal("Not granted. To fix: ask.", "ACCESS_DENIED"),
      ),
    );
    const view = mount(client);
    await elapse(0);

    expect(text(view.container, ".empty-state-sentence")).toBe(
      "Not granted. To fix: ask.",
    );
    const extra = text(view.container, ".empty-state-extra");
    expect(extra).not.toContain("Is the knotica server running?");
    expect(extra).toContain("The next read is in 10 s.");
  });

  it("reads again after a failed first read and then shows the cards", async () => {
    const stub = stubClient(() => Promise.reject(new Error("fetch failed")));
    const view = mount(stub.client);
    await elapse(0);
    stub.respondWith(() => Promise.resolve(THREE));
    await elapse(INTERVAL_MS);

    expect(view.container.querySelectorAll(".vault-card")).toHaveLength(3);
    expect(view.container.querySelector(".empty-state")).toBeNull();
  });

  it.each(["no_file", "no_vault"])(
    "shows the not-configured state, with the setup command, for NOT_CONFIGURED with cause %s",
    async (cause) => {
      const { client } = stubClient(() => Promise.reject(notConfigured(cause)));
      const view = mount(client);
      await elapse(0);

      expect(text(view.container, ".empty-state-title")).toBe(
        "No knowledge base is configured",
      );
      expect(text(view.container, ".empty-state-sentence")).toBe(
        "knotica lists the vaults its configuration names, and it names none yet.",
      );
      expect(text(view.container, ".copy-block-code")).toBe("/knotica:setup");
      expect(
        view.getByRole("button", { name: "Copy the setup command for Claude" }),
      ).not.toBeNull();
      expect(text(view.container, ".empty-state-extra")).toContain(
        "or run knotica init in a terminal.",
      );
      expect(view.container.querySelector(".overview-refusal")).toBeNull();
      expect(text(view.container, ".empty-state-extra")).not.toContain(
        "To fix:",
      );
    },
  );

  it.each([
    ["unreadable_file", "unreadable_file"],
    ["no cause", undefined],
    ["a cause this build does not know", "no_such_cause"],
  ])(
    "gives the refusal's own message and its fix, with no setup text, for %s",
    async (_label, cause) => {
      const { client } = stubClient(() => Promise.reject(notConfigured(cause)));
      const view = mount(client);
      await elapse(0);

      expect(text(view.container, ".empty-state-title")).toBe(
        "No knowledge base is configured",
      );
      expect(text(view.container, ".empty-state-sentence")).toBe(SAID_MESSAGE);
      expect(text(view.container, ".empty-state-extra")).toBe(
        `To fix: ${SAID_FIX}`,
      );
      expect(view.container.querySelector(".copy-block")).toBeNull();
      expect(view.container.textContent).not.toContain("in a terminal");
    },
  );

  it("gives an invalid file its own message and fix in place of the setup text", async () => {
    const message =
      "Config file /home/a/config.toml is not valid TOML (Invalid value).";
    const { client } = stubClient(() =>
      Promise.reject(
        new ToolRefusal(`${message} To fix: ${SAID_FIX}`, "NOT_CONFIGURED", {
          message,
          fix: SAID_FIX,
          cause: "invalid_file",
        }),
      ),
    );
    const view = mount(client);
    await elapse(0);

    expect(text(view.container, ".empty-state-sentence")).toBe(message);
    expect(text(view.container, ".empty-state-extra")).toBe(
      `To fix: ${SAID_FIX}`,
    );
    expect(view.container.querySelector(".copy-block")).toBeNull();
  });

  it("adds no fix line when the refusal carries no fix", async () => {
    const { client } = stubClient(() =>
      Promise.reject(
        new ToolRefusal(SAID_MESSAGE, "NOT_CONFIGURED", {
          message: SAID_MESSAGE,
          cause: "unreadable_file",
        }),
      ),
    );
    const view = mount(client);
    await elapse(0);

    expect(text(view.container, ".empty-state-sentence")).toBe(SAID_MESSAGE);
    expect(view.container.querySelector(".empty-state-extra")).toBeNull();
  });
});

const SAID_MESSAGE =
  "Config file /home/a/config.toml could not be read (Permission denied).";
const SAID_FIX = "Run `/knotica:setup` (Claude Code) or `knotica init` (CLI).";

const notConfigured = (cause: string | undefined): ToolRefusal =>
  new ToolRefusal(`${SAID_MESSAGE} To fix: ${SAID_FIX}`, "NOT_CONFIGURED", {
    message: SAID_MESSAGE,
    fix: SAID_FIX,
    ...(cause === undefined ? {} : { cause }),
  });

describe("OverviewView meta text", () => {
  it("tells when the read was and how long ago", async () => {
    const { client } = stubClient();
    const view = mount(client);
    await elapse(4_000);

    expect(text(view.container, ".overview-meta")).toBe(
      "http · read 19:32:10 · 4 s ago",
    );
  });

  it("says it is reading, with the last read, while one is in flight", async () => {
    const stub = stubClient();
    const view = mount(stub.client);
    await elapse(0);
    const slow = held();
    stub.respondWith(slow.read);
    await elapse(INTERVAL_MS);

    expect(text(view.container, ".overview-meta")).toBe(
      "http · reading… (last 19:32:10)",
    );
    await act(async () => slow.settle(THREE));
    expect(text(view.container, ".overview-meta")).toBe(
      "http · read 19:32:20 · 0 s ago",
    );
  });

  it("says only that it is reading before the first read has landed", async () => {
    const stub = stubClient(() => new Promise(() => {}));
    const view = mount(stub.client);
    await elapse(0);

    expect(text(view.container, ".overview-meta")).toBe("http · reading…");
  });
});

describe("OverviewView onRead", () => {
  it("hands its parent a function that reads at once, and counts 10 seconds from that read", async () => {
    let readNow = () => {};
    const { client, calls } = stubClient();
    mount(client, (ask) => {
      readNow = ask;
    });
    await elapse(3_000);
    expect(reads(calls)).toBe(1);

    await act(async () => readNow());
    await elapse(0);
    expect(reads(calls)).toBe(2);

    await elapse(INTERVAL_MS - 1);
    expect(reads(calls)).toBe(2);
    await elapse(1);
    expect(reads(calls)).toBe(3);
  });

  it("reads right after the one in flight settles, never beside it", async () => {
    let readNow = () => {};
    const slow = held();
    const stub = stubClient(slow.read);
    mount(stub.client, (ask) => {
      readNow = ask;
    });
    await elapse(0);

    await act(async () => readNow());
    await elapse(5_000);
    expect(reads(stub.calls)).toBe(1);

    await act(async () => slow.settle(THREE));
    await elapse(0);
    expect(reads(stub.calls)).toBe(2);
  });

  it("is not asked for another read while hidden", async () => {
    let readNow = () => {};
    const { client, calls } = stubClient();
    mount(client, (ask) => {
      readNow = ask;
    });
    await elapse(0);
    setHidden(true);
    await act(async () => readNow());
    await elapse(INTERVAL_MS);

    expect(reads(calls)).toBe(1);
  });
});

describe("OverviewView tells the two unattended kinds and each topic's autonomy", () => {
  const withTopics: VaultOverview = {
    vaults: [
      {
        ...(readVault("decision-making", true) as OverviewVaultRead),
        topics: [
          topicRow("tuned", "on", [
            {
              kind: "instrument_changed",
              urgency: "blocked",
              lane: "improve",
              count: 1,
            },
          ]),
          topicRow("fresh", "off", [
            {
              kind: "unattended_commits",
              urgency: "waiting",
              lane: "tend",
              count: 16,
            },
          ]),
        ],
      },
    ],
  };

  it("says each topic's autonomy and both rows in words", async () => {
    const { client } = stubClient(() => Promise.resolve(withTopics));
    const { container } = mount(client);
    await elapse(0);

    const rows = Array.from(container.querySelectorAll("tbody tr")).map(
      (row) => row.textContent ?? "",
    );
    expect(rows[0]).toContain("on");
    expect(rows[0]).toContain("1 instrument part changed without a person");
    expect(rows[1]).toContain("off");
    expect(rows[1]).toContain("16 unpushed commits made while switched off");
  });
});

describe("OverviewView shows the catalog apart from the vaults", () => {
  const catalogRow: OverviewVault = {
    name: "memory-catalog",
    default: false,
    managed: "catalog",
    status: "catalog",
    catalog_state: "stale",
    built_at: "2026-12-15T19:00:00",
    built_commit: "a1b2c3d4e5f6",
    vaults_listed: 2,
  };
  const catalogHole: OverviewVault = {
    name: "memory-catalog",
    default: false,
    managed: "catalog",
    status: "unavailable",
    reason: "no_stamp",
  };
  const answering = (entries: OverviewVault[]) =>
    stubClient(() => Promise.resolve({ vaults: entries })).client;

  it("puts the catalog's card first, wherever the catalog sorts", async () => {
    const view = mount(
      answering([readVault("alpha", true), readVault("beta"), catalogRow]),
    );
    await elapse(0);

    const cards = [...view.container.querySelectorAll("section h2")].map(
      (heading) => heading.textContent,
    );
    expect(cards).toEqual(["Catalog memory-catalog", "alpha", "beta"]);
  });

  it("puts a catalog that cannot be read first as well, in the hole's words", async () => {
    const view = mount(answering([readVault("alpha"), catalogHole]));
    await elapse(0);

    const first = view.container.querySelector("section") as HTMLElement;
    expect(first.querySelector("h2")?.textContent).toBe(
      "Catalog memory-catalog",
    );
    expect(first.textContent).toContain("unavailable — no stamp");
  });

  it("offers the catalog as no vault to open or to make the default", async () => {
    const view = mount(answering([readVault("alpha", true), catalogRow]));
    await elapse(0);

    const card = view.container.querySelector(".catalog-card") as HTMLElement;
    expect(card.querySelector("a")).toBeNull();
    expect(card.querySelector(".make-default")).toBeNull();
    expect(view.container.querySelectorAll(".make-default-act")).toHaveLength(
      0,
    );
  });

  it("counts the knowledge vaults only on the section line", async () => {
    const view = mount(
      answering([readVault("alpha", true), readVault("beta"), catalogRow]),
    );
    await elapse(0);

    expect(text(view.container, ".overview-section > span:nth-child(2)")).toBe(
      "2 vaults configured on this machine",
    );
  });

  it("shows no catalog card on a machine with no catalog, and the vault cards as before", async () => {
    const view = mount(answering([readVault("alpha", true)]));
    await elapse(0);

    expect(view.container.querySelector(".catalog-card")).toBeNull();
    expect(view.container.querySelectorAll(".vault-card")).toHaveLength(1);
  });
});

function topicRow(
  name: string,
  autonomy: string,
  signals: OverviewTopicRead["signals"],
): OverviewTopicRead {
  return {
    name,
    status: "read",
    score: null,
    band: { state: "none" },
    trend: { direction: "level" },
    last_activity: { status: "unavailable" },
    signals,
    autonomy,
  };
}
