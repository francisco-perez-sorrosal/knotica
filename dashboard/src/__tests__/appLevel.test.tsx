import type { App as ExtApp } from "@modelcontextprotocol/ext-apps";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/preact";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The Improve lane pulls in `uplot`, which calls `window.matchMedia` at import
// time -- unimplemented by jsdom. Mocked as the other lane-rendering suites do.
vi.mock("uplot", () => ({ default: class {} }));

// The shell connects through the host's bridge here, so the one thing replaced
// is the connection: the client over it is the real one, speaking to a host
// that records every call.
const bridge = vi.hoisted(() => ({
  connect: (async () => {
    throw new Error("no host");
  }) as () => Promise<unknown>,
}));
vi.mock("../toolClient", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../toolClient")>()),
  preferBridgeMount: () => true,
  BridgeToolClient: { connect: () => bridge.connect() },
}));

import { App } from "../App";
import type { VaultOverview } from "../overview/types";

/**
 * The dashboard opens on the overview of every vault and goes down into one
 * vault's lanes only when the address, or the host's tool input, names a vault,
 * a topic or a lane. Every lane returns to the overview in one act, and the
 * overview reads nothing but its own answer.
 */

const POLL_MS = 2_000;
/** Long enough for the connection, then one read, to settle; far short of any poll. */
const SETTLE_MS = 50;
const LANES = ["home", "learn", "answer", "improve", "fill", "tend"] as const;
const DEFAULT_VAULT = "alpha";
// Holds the topic the lanes open on and every topic the tests name, so the
// address is rewritten only where a test expects it.
const TOPICS = ["agentic-systems", "t", "notes-a", "notes-b"];

interface RecordedCall {
  name: string;
  args: Record<string, unknown>;
}

interface Host {
  calls: RecordedCall[];
  /** Hands the shell the input `open_dashboard` was called with. */
  openDashboard: (args: Record<string, unknown>) => Promise<void>;
}

const readVault = (name: string, topic: string, isDefault = false) => ({
  name,
  default: isDefault,
  managed: "standalone",
  status: "read" as const,
  last_activity: {
    status: "read" as const,
    human: null,
    agent: null,
    gate: null,
    policy: null,
    unattributed: null,
  },
  attention: { blocked: 0, waiting: 0, running: 0 },
  topics: [
    {
      name: topic,
      status: "read" as const,
      score: null,
      band: { state: "none" as const },
      trend: { direction: "unknown", reason: "no_record" },
      last_activity: {
        status: "read" as const,
        human: null,
        agent: null,
        gate: null,
        policy: null,
        unattributed: null,
      },
      signals: [],
    },
  ],
});

const OVERVIEW: VaultOverview = {
  vaults: [readVault("alpha", "notes-a", true), readVault("beta", "notes-b")],
};

/**
 * A host that answers the overview and the vault-wide status read, and lets
 * every other read (the lanes' own) hang, so only what the shell and its level
 * ask for is seen.
 */
async function connectHost(): Promise<Host> {
  const { BridgeToolClient } =
    await vi.importActual<typeof import("../toolClient")>("../toolClient");
  const calls: RecordedCall[] = [];
  const app = {
    ontoolinput: undefined as ((input: unknown) => void) | undefined,
    getHostContext: () => undefined,
    async callServerTool(request: {
      name: string;
      arguments?: Record<string, unknown>;
    }) {
      const args = request.arguments ?? {};
      calls.push({ name: request.name, args });
      if (request.name === "vault" && args.action === "overview") {
        return { structuredContent: OVERVIEW };
      }
      if (
        request.name === "wiki_status" &&
        args.topic === "" &&
        args.view === "summary"
      ) {
        const name = (args.vault as string) || DEFAULT_VAULT;
        return {
          structuredContent: {
            vault_name: name,
            vault_path: `/vaults/${name}`,
            default_vault: DEFAULT_VAULT,
            available_vaults: [],
            topics: TOPICS.map((topic) => ({ topic })),
          },
        };
      }
      return new Promise(() => {});
    },
  };
  bridge.connect = async () => ({
    client: new BridgeToolClient(app as unknown as ExtApp),
    app,
  });
  return {
    calls,
    openDashboard: async (input) => {
      await act(async () => {
        app.ontoolinput?.({ arguments: input });
      });
    },
  };
}

async function elapse(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

/** Opens the page on `address` and lets the shell connect and read once. */
async function open(address: string): Promise<Host> {
  window.history.replaceState({}, "", address);
  const host = await connectHost();
  render(<App />);
  // One tick lets the shell connect and mount its level; the next, that
  // level's first read.
  await elapse(SETTLE_MS);
  await elapse(SETTLE_MS);
  return host;
}

const onOverview = () => screen.queryByRole("heading", { name: "Overview" });
const onLanes = () =>
  screen.queryByRole("navigation", { name: "Dashboard panes" });
const returnLink = () =>
  screen.getByRole("link", { name: "Overview of every vault" });
const searchOf = () => window.location.search;

function pressed(lane: string): boolean {
  const tab = screen.getByRole("button", { name: new RegExp(`^${lane}`, "i") });
  return tab.classList.contains("active");
}

const isOverviewRead = ({ name, args }: RecordedCall) =>
  name === "vault" && args.action === "overview";

/** The tool calls made since `since` of the `vault` dispatcher. */
function vaultCallsSince(calls: RecordedCall[], since: number) {
  return calls.slice(since).filter(({ name }) => name === "vault");
}

beforeEach(() => {
  // jsdom reports a page that is not visible, which the overview does not read on.
  Object.defineProperty(document, "hidden", {
    configurable: true,
    get: () => false,
  });
  vi.useFakeTimers();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  Reflect.deleteProperty(document, "hidden");
  window.history.replaceState({}, "", "/");
});

describe("which level an address opens", () => {
  it("opens the overview for an address that names no vault, topic or lane", async () => {
    await open("/?mount=bridge");

    expect(onOverview()).not.toBeNull();
    expect(onLanes()).toBeNull();
  });

  it.each([
    ["a vault", "/?vault=beta"],
    ["a topic", "/?topic=t"],
    ["a lane", "/?lane=tend"],
    ["a pane", "/?pane=learn"],
  ])(
    "opens a vault's lanes for an address that names %s",
    async (_what, address) => {
      await open(address);

      expect(onLanes()).not.toBeNull();
      expect(onOverview()).toBeNull();
    },
  );

  it("opens the lane the address names", async () => {
    await open("/?vault=beta&lane=tend");

    expect(pressed("tend")).toBe(true);
    expect(pressed("home")).toBe(false);
  });

  it("opens the configured default's lanes when the address names a topic and no vault", async () => {
    const { calls } = await open("/?topic=t");

    const first = calls.find(({ name }) => name === "wiki_status");
    expect(first?.args.vault ?? "").toBe("");
    expect(new URLSearchParams(searchOf()).get("vault")).toBe(DEFAULT_VAULT);
    expect(new URLSearchParams(searchOf()).get("topic")).toBe("t");
  });

  it("keeps a lane the address names when it adds the vault it resolved", async () => {
    await open("/?lane=tend");

    const query = new URLSearchParams(searchOf());
    expect(query.get("vault")).toBe(DEFAULT_VAULT);
    expect(query.get("lane")).toBe("tend");
  });
});

describe("the overview level", () => {
  it("shows no pane tabs, topic picker, creation control or status chips", async () => {
    await open("/");

    expect(onLanes()).toBeNull();
    expect(screen.queryByLabelText("Topic")).toBeNull();
    expect(
      screen.queryByRole("button", {
        name: "Create a knowledge base or topic",
      }),
    ).toBeNull();
    expect(document.querySelector(".chrome-status")).toBeNull();
    expect(document.querySelector(".health-chip")).toBeNull();
    expect(
      screen.queryByRole("link", { name: "Overview of every vault" }),
    ).toBeNull();
  });

  it("makes no call but the overview's own read, and starts no status poll", async () => {
    const { calls } = await open("/");

    await elapse(POLL_MS * 12);

    expect(calls.length).toBeGreaterThanOrEqual(2);
    expect(calls.every(isOverviewRead)).toBe(true);
  });
});

describe("opening a vault or a topic from the overview", () => {
  it("shows the vault's lanes, writes the address in place and reads nothing of vault", async () => {
    const { calls } = await open("/");
    const history = window.history.length;
    const before = calls.length;

    const clicked = fireEvent.click(screen.getByRole("link", { name: "beta" }));
    await elapse(0);

    expect(clicked).toBe(false);
    expect(onLanes()).not.toBeNull();
    expect(searchOf()).toBe("?vault=beta");
    expect(window.history.length).toBe(history);
    expect(vaultCallsSince(calls, before)).toEqual([]);
    const reads = calls
      .slice(before)
      .filter((call) => call.name === "wiki_status");
    expect(reads[0]?.args.vault).toBe("beta");
  });

  it("opens a topic on its Observe stage of Improve", async () => {
    await open("/");

    fireEvent.click(screen.getByRole("link", { name: "notes-b" }));
    await elapse(0);

    expect(searchOf()).toBe(
      "?vault=beta&topic=notes-b&lane=improve&focus=observe",
    );
    expect(pressed("improve")).toBe(true);
  });

  it("leaves a modified click to the browser", async () => {
    await open("/");
    const keepPage = (event: Event) => event.preventDefault();
    window.addEventListener("click", keepPage);

    fireEvent.click(screen.getByRole("link", { name: "beta" }), {
      ctrlKey: true,
    });
    await elapse(0);
    window.removeEventListener("click", keepPage);

    expect(onOverview()).not.toBeNull();
    expect(searchOf()).toBe("");
  });
});

describe("returning to the overview", () => {
  it.each(LANES)(
    "from the %s lane is one act that reads only the overview",
    async (lane) => {
      const { calls } = await open(`/?vault=beta&lane=${lane}`);
      const before = calls.length;

      fireEvent.click(returnLink());
      await elapse(POLL_MS * 3);

      expect(onOverview()).not.toBeNull();
      expect(onLanes()).toBeNull();
      expect(searchOf()).toBe("");
      const after = calls.slice(before);
      expect(after.length).toBeGreaterThan(0);
      expect(after.every(isOverviewRead)).toBe(true);
    },
  );

  it("is a link to the bare address that keeps the connection", async () => {
    await open("/?vault=beta&lane=tend&mcp=http%3A%2F%2Fhost%2Fmcp");

    const address = new URL((returnLink() as HTMLAnchorElement).href);

    expect([...address.searchParams]).toEqual([["mcp", "http://host/mcp"]]);
  });

  it("leaves a modified click to the browser", async () => {
    await open("/?vault=beta&lane=tend");
    const keepPage = (event: Event) => event.preventDefault();
    window.addEventListener("click", keepPage);

    fireEvent.click(returnLink(), { metaKey: true });
    await elapse(0);
    window.removeEventListener("click", keepPage);

    expect(onLanes()).not.toBeNull();
    expect(searchOf()).toBe("?vault=beta&lane=tend");
  });
});

describe("the host's tool input", () => {
  it("opens the overview when it names no topic, vault or lane", async () => {
    const host = await open("/?vault=beta&lane=tend");

    await host.openDashboard({});

    expect(onOverview()).not.toBeNull();
    expect(onLanes()).toBeNull();
  });

  it.each([
    ["a topic", { topic: "t" }],
    ["a vault", { vault: "beta" }],
    ["a lane", { lane: "learn" }],
  ])("opens the lanes when it names %s", async (_what, input) => {
    const host = await open("/");

    await host.openDashboard(input);

    expect(onLanes()).not.toBeNull();
    expect(onOverview()).toBeNull();
  });

  it("opens the lane it names, and keeps the vault already shown for what it leaves unnamed", async () => {
    const host = await open("/?vault=beta");

    await host.openDashboard({ lane: "tend" });

    expect(pressed("tend")).toBe(true);
    const reads = host.calls.filter(({ name }) => name === "wiki_status");
    expect(reads.at(-1)?.args.vault).toBe("beta");
  });

  it("opens the default's lanes, not those of the vault shown before the overview", async () => {
    const host = await open("/?vault=beta");
    await host.openDashboard({});
    const before = host.calls.length;

    await host.openDashboard({ topic: "t" });

    const first = host.calls
      .slice(before)
      .find(({ name }) => name === "wiki_status");
    expect(first?.args.vault ?? "").toBe("");
  });

  it("opens no lanes for blank names", async () => {
    const host = await open("/");

    await host.openDashboard({ topic: " ", vault: "", lane: " " });

    expect(onOverview()).not.toBeNull();
  });
});
