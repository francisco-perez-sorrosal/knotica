import type { App } from "@modelcontextprotocol/ext-apps";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/preact";
import { useState } from "preact/hooks";
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

// The Improve lane pulls in `uplot`, which calls `window.matchMedia` at import
// time -- unimplemented by jsdom. Mocked as the other lane-rendering suites do.
vi.mock("uplot", () => ({ default: class {} }));

import { BridgeToolClient } from "../toolClient";
import type { AvailableVault, PaneId, WikiStatus } from "../types";
import { VaultLevel } from "../VaultLevel";

/**
 * Choosing a vault in the chrome is looking at it, nothing more. The configured
 * default is what a billed loop follows, so a person who merely opens another
 * vault must not move it -- and the dashboard, in turn, keeps showing the vault
 * a person chose when the default moves elsewhere. Only the overview's control
 * makes a vault the default.
 */

const POLL_MS = 2_000;

/** The `vault` dispatcher's actions that change the configuration. */
const CONFIGURING_ACTIONS = new Set(["use", "add", "create"]);

function vaultEntry(name: string, ready = true): AvailableVault {
  return { name, path: `/vaults/${name}`, ready, detail: "" };
}

const VAULTS: AvailableVault[] = [
  vaultEntry("agentic-systems"),
  vaultEntry("decision-making"),
  vaultEntry("old-notes", false),
];

interface Server {
  defaultVault: string;
  vaults: AvailableVault[];
}

interface RecordedCall {
  name: string;
  args: Record<string, unknown>;
}

/**
 * A real client over a host that records every tool call. The vault-wide
 * status read is answered from `server`; every `vault` call is answered at
 * once so a regression that made one would be seen, and so is a topic created
 * from the chrome; every other read (the lanes' own) never settles, so only
 * the level's reads land.
 */
function recordingClient(server: Server) {
  const calls: RecordedCall[] = [];
  const app = {
    async callServerTool(request: {
      name: string;
      arguments?: Record<string, unknown>;
    }) {
      const args = request.arguments ?? {};
      calls.push({ name: request.name, args });
      const createsTopic =
        request.name === "learn" && args.action === "create_topic";
      if (request.name === "vault" || createsTopic) {
        return { structuredContent: { ready: true } };
      }
      if (request.name === "wiki_status" && args.topic === "") {
        return { structuredContent: statusOf(server, args.vault as string) };
      }
      return new Promise(() => {});
    },
  } as unknown as App;
  return { client: new BridgeToolClient(app), calls };
}

function statusOf(server: Server, vault: string): WikiStatus {
  const name = vault || server.defaultVault;
  return {
    vault_name: name,
    vault: `/vaults/${name}`,
    vault_path: `/vaults/${name}`,
    default_vault: server.defaultVault,
    available_vaults: server.vaults,
    topics: [],
  } as unknown as WikiStatus;
}

function configuringCalls(calls: RecordedCall[]): RecordedCall[] {
  return calls.filter(
    ({ name, args }) =>
      name === "vault" && CONFIGURING_ACTIONS.has(args.action as string),
  );
}

/** Holds the address the way the shell does, so a selection re-renders. */
function Harness({
  client,
  initialVault,
  onVaultChange,
}: {
  client: BridgeToolClient;
  initialVault: string;
  onVaultChange: (vault: string) => void;
}) {
  const [vault, setVault] = useState(initialVault);
  return (
    <VaultLevel
      client={client}
      mount="bridge"
      vault={vault}
      topic="t"
      pane={"tend" satisfies PaneId}
      initialArrival={null}
      onVaultChange={(next) => {
        onVaultChange(next);
        setVault(next);
      }}
      onTopicChange={() => {}}
      onPaneChange={() => {}}
    />
  );
}

async function mountLevel(initialVault: string, server: Server) {
  const { client, calls } = recordingClient(server);
  const onVaultChange = vi.fn();
  const view = render(
    <Harness
      client={client}
      initialVault={initialVault}
      onVaultChange={onVaultChange}
    />,
  );
  await elapse(0);
  return { view, calls, onVaultChange };
}

async function elapse(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function switcher(): HTMLSelectElement {
  return screen.getByRole("combobox", { name: "Vault shown" });
}

async function choose(vault: string) {
  fireEvent.change(switcher(), { target: { value: vault } });
  await elapse(0);
}

function addressedVault(): string | null {
  return new URLSearchParams(window.location.search).get("vault");
}

/** The chrome's own outcome line; a lane below may draw outcome lines of its own. */
function chromeOutcome(container: Element): Element | null {
  return container.querySelector("header .process-outcome");
}

function defaultChip(): HTMLElement | null {
  return screen.queryByText("default", { exact: true });
}

beforeEach(() => {
  vi.useFakeTimers();
  window.history.replaceState({}, "", "/");
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("selecting a vault in the chrome", () => {
  it("calls none of use, add and create of vault", async () => {
    const { calls } = await mountLevel("decision-making", {
      defaultVault: "decision-making",
      vaults: VAULTS,
    });

    await choose("agentic-systems");
    await elapse(POLL_MS * 2);

    expect(configuringCalls(calls)).toEqual([]);
  });

  it("shows the chosen vault and writes it into the address", async () => {
    const { calls } = await mountLevel("decision-making", {
      defaultVault: "decision-making",
      vaults: VAULTS,
    });

    await choose("agentic-systems");

    expect(switcher().value).toBe("agentic-systems");
    expect(addressedVault()).toBe("agentic-systems");
    const reads = calls.filter(({ name }) => name === "wiki_status");
    expect(reads.at(-1)?.args.vault).toBe("agentic-systems");
  });

  it("clears a creation's outcome line, since a selection is no process", async () => {
    const { view } = await mountLevel("decision-making", {
      defaultVault: "decision-making",
      vaults: VAULTS,
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Create a knowledge base or topic" }),
    );
    const topicField = screen.getByPlaceholderText("pretraining");
    fireEvent.input(topicField, { target: { value: "fresh-topic" } });
    fireEvent.submit(topicField.closest("form") as Element);
    await elapse(0);
    expect(chromeOutcome(view.container)).not.toBeNull();

    await choose("agentic-systems");

    expect(chromeOutcome(view.container)).toBeNull();
  });

  it("offers no brief, since looking at a vault needs no reason", async () => {
    await mountLevel("decision-making", {
      defaultVault: "decision-making",
      vaults: VAULTS,
    });

    expect(screen.queryByRole("button", { name: /why switch/ })).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Switch vault" })).toBeNull();
  });
});

describe("the switcher's words", () => {
  it("lists each vault by name, marks the default and disables a vault that is not ready", async () => {
    await mountLevel("agentic-systems", {
      defaultVault: "decision-making",
      vaults: VAULTS,
    });

    const options = within(switcher()).getAllByRole(
      "option",
    ) as HTMLOptionElement[];
    expect(options.map((option) => option.textContent)).toEqual([
      "agentic-systems",
      "decision-making (default)",
      "old-notes (not ready)",
    ]);
    expect(options.map((option) => option.disabled)).toEqual([
      false,
      false,
      true,
    ]);
  });

  it("keeps the default mark on a default vault that is not ready", async () => {
    await mountLevel("agentic-systems", {
      defaultVault: "old-notes",
      vaults: VAULTS,
    });

    const options = within(switcher()).getAllByRole(
      "option",
    ) as HTMLOptionElement[];
    expect(options.map((option) => option.textContent)).toEqual([
      "agentic-systems",
      "decision-making",
      "old-notes (default, not ready)",
    ]);
    expect(options[2].disabled).toBe(true);
  });

  it("never calls the default active", async () => {
    const { view } = await mountLevel("decision-making", {
      defaultVault: "decision-making",
      vaults: VAULTS,
    });

    expect(view.container.querySelector("header")?.textContent).not.toMatch(
      /active/i,
    );
  });

  it("shows a default chip when the vault shown is the default", async () => {
    await mountLevel("decision-making", {
      defaultVault: "decision-making",
      vaults: VAULTS,
    });

    expect(defaultChip()).not.toBeNull();
  });

  it("shows no default chip when the vault shown is not the default", async () => {
    await mountLevel("agentic-systems", {
      defaultVault: "decision-making",
      vaults: VAULTS,
    });

    expect(defaultChip()).toBeNull();
  });
});

describe("a default changed elsewhere", () => {
  it("leaves the vault shown where it is, and only the mark moves at the next read", async () => {
    const server = { defaultVault: "decision-making", vaults: VAULTS };
    const { onVaultChange } = await mountLevel("decision-making", server);
    expect(defaultChip()).not.toBeNull();

    server.defaultVault = "agentic-systems";
    await elapse(POLL_MS);

    expect(onVaultChange).not.toHaveBeenCalled();
    expect(switcher().value).toBe("decision-making");
    expect(addressedVault()).toBeNull();
    const marked = within(switcher())
      .getAllByRole("option")
      .filter((option) => option.textContent?.endsWith("(default)"))
      .map((option) => option.textContent);
    expect(marked).toEqual(["agentic-systems (default)"]);
    expect(defaultChip()).toBeNull();
  });
});

describe("an address that names no vault", () => {
  it("is given the vault shown as soon as the first read knows it", async () => {
    const { onVaultChange } = await mountLevel("", {
      defaultVault: "decision-making",
      vaults: VAULTS,
    });

    expect(onVaultChange).toHaveBeenCalledWith("decision-making");
    expect(addressedVault()).toBe("decision-making");
  });
});

describe("a knowledge base created from the chrome", () => {
  it("is shown through the same selection, with the creation's outcome line", async () => {
    const { view, calls } = await mountLevel("decision-making", {
      defaultVault: "decision-making",
      vaults: VAULTS,
    });

    fireEvent.click(
      screen.getByRole("button", { name: "Create a knowledge base or topic" }),
    );
    fireEvent.input(screen.getByLabelText("path"), {
      target: { value: "/vaults/fresh" },
    });
    fireEvent.submit(screen.getByLabelText("path").closest("form") as Element);
    await elapse(0);

    expect(addressedVault()).toBe("fresh");
    expect(configuringCalls(calls).map(({ args }) => args.action)).toEqual([
      "create",
    ]);
    expect(chromeOutcome(view.container)).not.toBeNull();
  });
});

describe("who calls use", () => {
  // Dynamic specifiers: `@types/node` is not a dependency of the dashboard.
  const FS = "fs";
  const PATH = "path";
  const URL_MODULE = "url";
  let callers: string[] = [];

  beforeAll(async () => {
    const fs = (await import(FS)) as {
      readdirSync(dir: string): string[];
      statSync(path: string): { isDirectory(): boolean };
      readFileSync(path: string, encoding: string): string;
    };
    const path = (await import(PATH)) as {
      join(...parts: string[]): string;
      dirname(path: string): string;
      relative(from: string, to: string): string;
    };
    const url = (await import(URL_MODULE)) as {
      fileURLToPath(url: string): string;
    };
    const src = path.join(
      path.dirname(url.fileURLToPath(import.meta.url)),
      "..",
    );
    const walk = (dir: string): string[] =>
      fs.readdirSync(dir).flatMap((entry) => {
        const full = path.join(dir, entry);
        if (entry === "__tests__") return [];
        if (fs.statSync(full).isDirectory()) return walk(full);
        return /\.tsx?$/.test(entry) ? [full] : [];
      });
    callers = walk(src)
      .filter((full) => /\.vaultUse\(/.test(fs.readFileSync(full, "utf-8")))
      .map((full) => path.relative(src, full));
  });

  it("finds the overview's make-default control the one caller in the dashboard", () => {
    expect(callers).toEqual(["overview/MakeDefaultControl.tsx"]);
  });
});
