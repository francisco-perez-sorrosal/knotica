import type { App } from "@modelcontextprotocol/ext-apps";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/preact";
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

import { BridgeToolClient } from "../../toolClient";
import { OverviewView } from "../OverviewView";
import type { OverviewVault, VaultOverview } from "../types";

/**
 * The make-default control is the dashboard's one way to move the configured
 * default, which chooses the vault an act acts on when it names none. It is offered only on a vault the
 * overview read that is not the default, arms before it acts, calls `use` of
 * `vault` once per act, says how the act ended in words drawn from `use`'s
 * answer, and leaves the default mark to the next `overview` read.
 *
 * The client is the real one over a recording host, so what is counted is
 * the wire: the tool, its `action` and its `name`.
 */

const BASE = "http://localhost:8765/?mcp=http";
const START = new Date(2026, 11, 15, 19, 32, 10);
const INTERVAL_MS = 10_000;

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

const hole = (name: string): OverviewVault => ({
  name,
  default: false,
  managed: "standalone",
  status: "unavailable",
  reason: "unreadable",
});

const withDefault = (name: string | null): VaultOverview => ({
  vaults: [
    readVault("decision-making", name === "decision-making"),
    readVault("knotica-memory", name === "knotica-memory"),
    readVault("agentic-systems", name === "agentic-systems"),
    hole("old-notes"),
  ],
});

interface WireCall {
  name: string;
  args: Record<string, unknown>;
}

type Answer = () => Promise<unknown>;

const answered =
  (payload: unknown): Answer =>
  () =>
    Promise.resolve({ structuredContent: payload });

const refused = (code: string, message: string, fix: string): Answer =>
  answered({ error: { code, message, fix } });

/** A real client over a host that records every tool call and answers by action. */
function host() {
  const calls: WireCall[] = [];
  let overview: Answer = answered(withDefault("decision-making"));
  let use: Answer = answered({ active_vault: "knotica-memory", ready: true });
  const app = {
    callServerTool(request: {
      name: string;
      arguments?: Record<string, unknown>;
    }) {
      const args = request.arguments ?? {};
      calls.push({ name: request.name, args });
      if (request.name === "vault" && args.action === "overview")
        return overview();
      if (request.name === "vault" && args.action === "use") return use();
      return Promise.reject(new Error(`unexpected call: ${request.name}`));
    },
  } as unknown as App;
  return {
    client: new BridgeToolClient(app),
    calls,
    answerOverview: (next: Answer) => {
      overview = next;
    },
    answerUse: (next: Answer) => {
      use = next;
    },
  };
}

const uses = (calls: WireCall[]) =>
  calls.filter((call) => call.name === "vault" && call.args.action === "use");
const reads = (calls: WireCall[]) =>
  calls.filter(
    (call) => call.name === "vault" && call.args.action === "overview",
  ).length;

async function elapse(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

async function shown(wire = host()) {
  render(<OverviewView client={wire.client} mount="http" base={BASE} />);
  await elapse(0);
  return wire;
}

const card = (vault: string) => screen.getByRole("region", { name: vault });

const controlOf = (vault: string) =>
  within(card(vault)).getByRole("button", { name: /^Mak(e|ing) / });

async function click(element: Element) {
  await act(async () => {
    fireEvent.click(element);
  });
  await elapse(0);
}

/** Arms the control on `vault`, then confirms it. */
async function makeDefault(vault: string) {
  await click(controlOf(vault));
  await click(controlOf(vault));
}

beforeEach(() => {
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
});

describe("where the make-default control is offered", () => {
  it.each(["knotica-memory", "agentic-systems"])(
    "is offered on %s, a read vault that is not the default",
    async (vault) => {
      await shown();
      expect(controlOf(vault).textContent).toBe("Make default");
    },
  );

  it("is not offered on the configured default", async () => {
    await shown();
    expect(
      within(card("decision-making")).queryByRole("button", {
        name: /default/,
      }),
    ).toBeNull();
  });

  it("is not offered on a vault that could not be read", async () => {
    await shown();
    expect(
      within(card("old-notes")).queryByRole("button", { name: /default/ }),
    ).toBeNull();
  });

  it("is offered on no entry of the catalog, whether it was read or not", async () => {
    const catalogRow: OverviewVault = {
      name: "knotica-catalog",
      default: false,
      managed: "catalog",
      status: "catalog",
      catalog_state: "current",
      built_at: "2026-12-15T10:00:00Z",
      built_commit: "a1b2c3d4e5f6",
      vaults_listed: 3,
    };
    const catalogHole: OverviewVault = {
      name: "other-catalog",
      default: false,
      managed: "catalog",
      status: "unavailable",
      reason: "missing",
    };
    const wire = host();
    const overview = withDefault("decision-making");
    wire.answerOverview(
      answered({ vaults: [catalogRow, ...overview.vaults, catalogHole] }),
    );
    await shown(wire);
    const offered = screen
      .getAllByRole("button", { name: /^Make .* the default$/ })
      .map((offer) => offer.getAttribute("aria-label"));
    expect(offered).toEqual([
      "Make knotica-memory the default",
      "Make agentic-systems the default",
    ]);
  });

  it("is a control of its own, apart from the link that opens the vault", async () => {
    await shown();
    const control = controlOf("knotica-memory");
    const opening = within(card("knotica-memory")).getByRole("link", {
      name: "knotica-memory",
    });
    expect(control.closest("a, h2")).toBeNull();
    expect(opening.contains(control)).toBe(false);
  });

  it("is named for its vault at rest while it reads Make default", async () => {
    await shown();
    const control = within(card("knotica-memory")).getByRole("button", {
      name: "Make knotica-memory the default",
    });
    expect(control.textContent).toBe("Make default");
  });

  it("says what it moves beside it, never repeating its verb", async () => {
    await shown();
    expect(
      within(card("knotica-memory")).getByRole("button", {
        name: /^what it moves/,
      }),
    ).toBeTruthy();
  });
});

describe("arming the make-default control", () => {
  it("arms on the first click and calls nothing", async () => {
    const wire = await shown();
    await click(controlOf("knotica-memory"));
    expect(controlOf("knotica-memory").textContent).toBe(
      "Make knotica-memory the default",
    );
    expect(
      within(card("knotica-memory")).getByRole("button", { name: "Cancel" }),
    ).toBeTruthy();
    expect(uses(wire.calls)).toEqual([]);
  });

  it("names the vault, the default now, what the default chooses and what the loop works on before it acts", async () => {
    await shown();
    await click(controlOf("knotica-memory"));
    expect(card("knotica-memory").textContent).toContain(
      "This makes knotica-memory the configured default. The default now is decision-making. " +
        "The default chooses the vault an act acts on when it names none. " +
        "The loop works only on topics switched on, whichever vault is the default, " +
        "so this starts no loop work. Nothing in any vault changes.",
    );
  });

  it("no longer says that the loop follows the default or that its runs bill", async () => {
    await shown();
    await click(controlOf("knotica-memory"));
    const armed = card("knotica-memory").textContent ?? "";
    expect(armed).not.toMatch(/follows the configured default/);
    expect(armed).not.toMatch(/may bill/);
  });

  it("is described by its consequence panel while armed, and by nothing at rest", async () => {
    await shown();
    expect(controlOf("knotica-memory").hasAttribute("aria-describedby")).toBe(
      false,
    );
    await click(controlOf("knotica-memory"));
    const panel = within(card("knotica-memory")).getByText(/^This makes /);
    expect(controlOf("knotica-memory").getAttribute("aria-describedby")).toBe(
      panel.id,
    );
    expect(
      within(card("knotica-memory")).getByRole("button", {
        description: panel.textContent ?? "",
      }),
    ).toBe(controlOf("knotica-memory"));
  });

  it("says so when no vault is the default now", async () => {
    const wire = host();
    wire.answerOverview(answered(withDefault(null)));
    await shown(wire);
    await click(controlOf("decision-making"));
    expect(card("decision-making").textContent).toContain(
      "No vault is the default now.",
    );
  });

  it("names the new default when a read moves it while armed", async () => {
    const wire = await shown();
    await click(controlOf("knotica-memory"));
    wire.answerOverview(answered(withDefault("agentic-systems")));
    await elapse(INTERVAL_MS);
    expect(card("knotica-memory").textContent).toContain(
      "The default now is agentic-systems.",
    );
  });

  it("disarms on Cancel and calls nothing", async () => {
    const wire = await shown();
    await click(controlOf("knotica-memory"));
    await click(
      within(card("knotica-memory")).getByRole("button", { name: "Cancel" }),
    );
    expect(controlOf("knotica-memory").textContent).toBe("Make default");
    expect(card("knotica-memory").textContent).not.toContain("This makes");
    expect(uses(wire.calls)).toEqual([]);
  });
});

describe("one act on the make-default control", () => {
  it("calls vault with action use and that vault's name exactly once", async () => {
    const wire = await shown();
    await makeDefault("knotica-memory");
    expect(uses(wire.calls).map((call) => call.args.name)).toEqual([
      "knotica-memory",
    ]);
  });

  it("calls no other action of vault than overview and use", async () => {
    const wire = await shown();
    await makeDefault("knotica-memory");
    await elapse(INTERVAL_MS);
    const actions = new Set(
      wire.calls.map((call) => `${call.name}.${call.args.action}`),
    );
    expect(actions).toEqual(new Set(["vault.overview", "vault.use"]));
  });

  it("says it is making that vault the default while use is in flight", async () => {
    const wire = await shown();
    wire.answerUse(() => new Promise(() => {}));
    await makeDefault("knotica-memory");
    const control = controlOf("knotica-memory");
    expect(control.textContent).toBe("Making knotica-memory the default…");
    expect(control.getAttribute("aria-busy")).toBe("true");
  });

  it("disables every other card's control while one is in flight", async () => {
    const wire = await shown();
    wire.answerUse(() => new Promise(() => {}));
    await makeDefault("knotica-memory");
    expect((controlOf("agentic-systems") as HTMLButtonElement).disabled).toBe(
      true,
    );
  });

  it("enables the other cards' controls again once the act ends", async () => {
    await shown();
    await makeDefault("knotica-memory");
    expect((controlOf("agentic-systems") as HTMLButtonElement).disabled).toBe(
      false,
    );
  });
});

describe("how an act on the make-default control ends", () => {
  it("says the vault is the default now when use answers ready", async () => {
    await shown();
    await makeDefault("knotica-memory");
    expect(within(card("knotica-memory")).getByRole("status").textContent).toBe(
      "knotica-memory is the default now. An act that names no vault acts on it. " +
        "The loop works only on topics switched on, in any vault.",
    );
    expect(card("knotica-memory").textContent).toContain(
      "Nothing follows here: the overview shows the new default mark.",
    );
  });

  it("says the vault is the default but not ready when use answers not ready", async () => {
    const wire = host();
    wire.answerUse(answered({ active_vault: "knotica-memory", ready: false }));
    await shown(wire);
    await makeDefault("knotica-memory");
    expect(within(card("knotica-memory")).getByRole("status").textContent).toBe(
      "knotica-memory is the default now, but it is not ready, so an act that names no vault " +
        "finds nothing to work on there until it is. Its card below says why.",
    );
  });

  it("tells no next step when the new default is not ready", async () => {
    const wire = host();
    wire.answerUse(answered({ active_vault: "knotica-memory", ready: false }));
    await shown(wire);
    await makeDefault("knotica-memory");
    const text = card("knotica-memory").textContent;
    expect(text).not.toContain("NEXT STEP");
    expect(text).not.toContain("Nothing follows here");
  });

  it.each(["ACCESS_DENIED", "INVALID_ARGUMENT"])(
    "says the default was not changed, in the refusal's own words, for %s",
    async (code) => {
      const wire = host();
      wire.answerUse(
        refused(code, "Cannot switch the active vault.", "Add it first."),
      );
      await shown(wire);
      await makeDefault("knotica-memory");
      expect(
        within(card("knotica-memory")).getByRole("status").textContent,
      ).toBe(
        "The default was not changed. Cannot switch the active vault. To fix: Add it first.",
      );
    },
  );

  it.each([
    [
      "a transport failure",
      () => Promise.reject(new Error("connection reset")),
    ],
    [
      "a refusal of any other code",
      refused("INTERNAL", "Something broke.", "Retry."),
    ],
    [
      "an answer that says nothing of ready",
      answered({ active_vault: "knotica-memory" }),
    ],
  ] as const)(
    "says whether it became the default is not known after %s",
    async (_case, use) => {
      const wire = host();
      wire.answerUse(use);
      await shown(wire);
      await makeDefault("knotica-memory");
      expect(
        within(card("knotica-memory")).getByRole("status").textContent,
      ).toBe(
        "No answer came back, so whether knotica-memory became the default is not known. " +
          "The overview is reading again; the default mark shows what it finds.",
      );
    },
  );

  it("offers the control again after a refusal", async () => {
    const wire = host();
    wire.answerUse(refused("ACCESS_DENIED", "Not allowed.", "Ask."));
    await shown(wire);
    await makeDefault("knotica-memory");
    expect(controlOf("knotica-memory").textContent).toBe("Make default");
  });

  it("stays on the overview whatever the answer", async () => {
    const before = window.location.href;
    await shown();
    await makeDefault("knotica-memory");
    expect(window.location.href).toBe(before);
    expect(screen.getAllByRole("region")).toHaveLength(4);
  });

  it("draws the default mark only from the overview read that follows", async () => {
    const wire = host();
    let settle: (answer: unknown) => void = () => {};
    await shown(wire);
    wire.answerOverview(
      () =>
        new Promise((resolve) => {
          settle = resolve;
        }),
    );
    await makeDefault("knotica-memory");
    expect(within(card("knotica-memory")).queryByText("default")).toBeNull();
    await act(async () => {
      settle({ structuredContent: withDefault("knotica-memory") });
    });
    await elapse(0);
    expect(within(card("knotica-memory")).getByText("default")).toBeTruthy();
    expect(within(card("decision-making")).queryByText("default")).toBeNull();
  });

  it("keeps its outcome on the card once the read marks it the default", async () => {
    const wire = await shown();
    wire.answerOverview(answered(withDefault("knotica-memory")));
    await makeDefault("knotica-memory");
    expect(within(card("knotica-memory")).getByText("default")).toBeTruthy();
    expect(
      within(card("knotica-memory")).getByRole("status").textContent,
    ).toContain("knotica-memory is the default now.");
  });
});

describe("the read after an act on the make-default control", () => {
  it.each([
    ["ready", answered({ ready: true })],
    ["not ready", answered({ ready: false })],
    ["no answer", () => Promise.reject(new Error("timed out"))],
  ] as const)("reads at once after %s", async (_case, use) => {
    const wire = host();
    wire.answerUse(use);
    await shown(wire);
    await makeDefault("knotica-memory");
    expect(reads(wire.calls)).toBe(2);
  });

  it("does not read after a refusal", async () => {
    const wire = host();
    wire.answerUse(refused("INVALID_ARGUMENT", "No.", "Name one."));
    await shown(wire);
    await makeDefault("knotica-memory");
    expect(reads(wire.calls)).toBe(1);
  });

  it("waits for a read in flight before the read after the act", async () => {
    const wire = await shown();
    let settle: (answer: unknown) => void = () => {};
    wire.answerOverview(
      () =>
        new Promise((resolve) => {
          settle = resolve;
        }),
    );
    await elapse(INTERVAL_MS);
    expect(reads(wire.calls)).toBe(2);
    await makeDefault("knotica-memory");
    expect(reads(wire.calls)).toBe(2);
    wire.answerOverview(answered(withDefault("knotica-memory")));
    await act(async () => {
      settle({ structuredContent: withDefault("decision-making") });
    });
    await elapse(0);
    expect(reads(wire.calls)).toBe(3);
  });
});

describe("nothing else calls use", () => {
  it("calls use zero times over reads, under a fake clock", async () => {
    const wire = await shown();
    await elapse(5 * INTERVAL_MS);
    expect(reads(wire.calls)).toBeGreaterThan(1);
    expect(uses(wire.calls)).toEqual([]);
  });

  it("calls use zero times when the view is shown at an address naming a vault", async () => {
    const wire = host();
    render(
      <OverviewView
        client={wire.client}
        mount="http"
        base={`${BASE}&vault=knotica-memory&topic=physics`}
      />,
    );
    await elapse(INTERVAL_MS);
    expect(uses(wire.calls)).toEqual([]);
  });

  it("calls use zero times when every vault is selected and opened", async () => {
    const wire = await shown();
    for (const link of screen.getAllByRole("link")) {
      await click(link);
      fireEvent.keyDown(link, { key: "Enter" });
    }
    expect(uses(wire.calls)).toEqual([]);
  });

  it("calls use zero times on an act on any other control", async () => {
    const wire = await shown();
    const others = screen
      .getAllByRole("button")
      .filter((button) => button.textContent !== "Make default");
    for (const button of others) await click(button);
    expect(uses(wire.calls)).toEqual([]);
  });

  it("calls use zero times when a topic or a knowledge base is created", async () => {
    const wire = host();
    const settle = (call: Promise<unknown>) => call.catch(() => undefined);
    await settle(wire.client.vaultCreate("atlas", "/vaults/atlas", "physics"));
    await settle(wire.client.createTopic("chemistry", "atlas"));
    expect(wire.calls.length).toBe(2);
    expect(uses(wire.calls)).toEqual([]);
  });
});

describe("the make-default control's place in the dashboard", () => {
  interface Fs {
    readdirSync(path: string): string[];
    statSync(path: string): { isDirectory(): boolean };
    readFileSync(path: string, encoding: string): string;
  }
  interface PathModule {
    dirname(path: string): string;
    join(...parts: string[]): string;
    relative(from: string, to: string): string;
  }
  // Dynamic specifiers: `@types/node` is not a dependency of the dashboard.
  const FS = "fs";
  const PATH = "path";
  const URL_MODULE = "url";
  let sources: { path: string; text: string }[] = [];

  beforeAll(async () => {
    const fs = (await import(FS)) as unknown as Fs;
    const path = (await import(PATH)) as unknown as PathModule;
    const url = (await import(URL_MODULE)) as unknown as {
      fileURLToPath(url: string): string;
    };
    const src = path.join(
      path.dirname(url.fileURLToPath(import.meta.url)),
      "..",
      "..",
    );
    const walk = (dir: string): string[] =>
      fs.readdirSync(dir).flatMap((entry) => {
        const full = path.join(dir, entry);
        if (entry === "__tests__") return [];
        if (fs.statSync(full).isDirectory()) return walk(full);
        return /\.tsx?$/.test(entry) ? [full] : [];
      });
    sources = walk(src).map((full) => ({
      path: path.relative(src, full),
      text: fs.readFileSync(full, "utf-8"),
    }));
  });

  it("is mounted by the overview alone, so no lane and no chrome control offers it", () => {
    const mounting = sources
      .filter(({ text }) => /<MakeDefaultControl\b/.test(text))
      .map(({ path }) => path);
    expect(mounting).toEqual(["overview/OverviewView.tsx"]);
  });

  it("is the one component of the overview that calls use", () => {
    const calling = sources
      .filter(({ path }) => path.startsWith("overview/"))
      .filter(({ text }) => /\.vaultUse\(/.test(text))
      .map(({ path }) => path);
    expect(calling).toEqual(["overview/MakeDefaultControl.tsx"]);
  });
});
