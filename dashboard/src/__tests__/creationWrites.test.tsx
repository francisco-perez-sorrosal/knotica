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
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The Improve lane pulls in `uplot`, which calls `window.matchMedia` at import
// time -- unimplemented by jsdom. Mocked as the other lane-rendering suites do.
vi.mock("uplot", () => ({ default: class {} }));

import { BridgeToolClient, type ToolClient } from "../toolClient";
import type { AvailableVault, PaneId, WikiStatus } from "../types";
import { VaultLevel } from "../VaultLevel";

/**
 * Creating a topic or a knowledge base from the chrome writes where the person
 * is looking and nowhere else. The topic goes into the vault shown, however
 * that differs from the configured default; a new knowledge base is added to
 * the machine's vaults and shown, and never made the default -- which is what a
 * billed loop follows, so only the overview's control may move it.
 */

const SHOWN = "agentic-systems";
const DEFAULT = "decision-making";

function vaultEntry(name: string): AvailableVault {
  return { name, path: `/vaults/${name}`, ready: true, detail: "" };
}

const VAULTS = [vaultEntry(SHOWN), vaultEntry(DEFAULT)];

interface RecordedCall {
  name: string;
  args: Record<string, unknown>;
}

/**
 * A real client over a host that records every call. The vault-wide read is
 * answered; the two creations are answered at once; every other read (the
 * lanes' own) never settles, so only the level's reads land.
 */
function recordingClient() {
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
        const name = (args.vault as string) || DEFAULT;
        return {
          structuredContent: {
            vault_name: name,
            vault: `/vaults/${name}`,
            vault_path: `/vaults/${name}`,
            default_vault: DEFAULT,
            available_vaults: VAULTS,
            topics: [],
          } as unknown as WikiStatus,
        };
      }
      return new Promise(() => {});
    },
  } as unknown as App;
  return { client: new BridgeToolClient(app), calls };
}

/** Holds the address the way the shell does, so a creation's selection re-renders. */
function Harness({
  client,
  onVaultChange,
}: {
  client: BridgeToolClient;
  onVaultChange: (vault: string) => void;
}) {
  const [vault, setVault] = useState(SHOWN);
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

async function elapse(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

async function openDrawer() {
  const { client, calls } = recordingClient();
  const onVaultChange = vi.fn();
  const view = render(
    <Harness client={client} onVaultChange={onVaultChange} />,
  );
  await elapse(0);
  fireEvent.click(
    screen.getByRole("button", { name: "Create a knowledge base or topic" }),
  );
  return { view, calls, onVaultChange };
}

function formTitled(title: RegExp): HTMLFormElement {
  const label = screen.getByText(title, { selector: "p.microlabel" });
  return label.closest("form") as HTMLFormElement;
}

async function submitTopic(name: string) {
  const field = screen.getByPlaceholderText("pretraining");
  fireEvent.input(field, { target: { value: name } });
  fireEvent.submit(field.closest("form") as Element);
  await elapse(0);
}

async function submitKb(path: string) {
  const field = screen.getByPlaceholderText("/path/to/vault");
  fireEvent.input(field, { target: { value: path } });
  fireEvent.submit(field.closest("form") as Element);
  await elapse(0);
}

function callsOf(calls: RecordedCall[], action: string): RecordedCall[] {
  return calls.filter(
    ({ name, args }) =>
      (name === "vault" || name === "learn") && args.action === action,
  );
}

beforeEach(() => {
  vi.useFakeTimers();
  window.history.replaceState({}, "", "/");
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("a topic created while another vault than the default is shown", () => {
  it("is named in the form's title", async () => {
    await openDrawer();

    expect(
      formTitled(new RegExp(`New topic in ${SHOWN}`)).textContent,
    ).toContain(`New topic in ${SHOWN}`);
  });

  it("is created in the vault shown", async () => {
    const { calls } = await openDrawer();

    await submitTopic("pretraining");

    const [created, ...others] = callsOf(calls, "create_topic");
    expect(others).toEqual([]);
    expect(created.args).toMatchObject({
      topic: "pretraining",
      vault: SHOWN,
    });
  });

  it("says in its success line which vault it was created in", async () => {
    const { view } = await openDrawer();

    await submitTopic("pretraining");

    const line = view.container.querySelector("header .process-outcome-line");
    expect(line?.textContent).toContain(SHOWN);
    expect(line?.textContent).not.toContain(DEFAULT);
  });

  it("is not creatable before the vault shown is known", async () => {
    const { client, calls } = recordingClient();
    render(
      <VaultLevel
        client={client}
        mount="bridge"
        vault=""
        topic=""
        pane="tend"
        initialArrival={null}
        onVaultChange={() => {}}
        onTopicChange={() => {}}
        onPaneChange={() => {}}
      />,
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Create a knowledge base or topic" }),
    );
    const field = screen.getByPlaceholderText("pretraining");
    fireEvent.input(field, { target: { value: "pretraining" } });

    const create = formTitled(/New topic/).querySelector(
      "button[type=submit]",
    ) as HTMLButtonElement;
    expect(create.disabled).toBe(true);
    expect(callsOf(calls, "create_topic")).toEqual([]);
  });
});

describe("a knowledge base created from the chrome", () => {
  it("says under its form that it is shown and does not become the default", async () => {
    await openDrawer();

    expect(
      within(formTitled(/New knowledge base/)).getByText(
        "It is added to this machine's vaults and shown here. It does not become the default.",
      ),
    ).not.toBeNull();
  });

  it("is created without being made the default", async () => {
    const { calls } = await openDrawer();

    await submitKb("/vaults/atlas");

    const [created, ...others] = callsOf(calls, "create");
    expect(others).toEqual([]);
    expect(created.args).toMatchObject({
      name: "atlas",
      path: "/vaults/atlas",
      make_default: false,
    });
  });

  it("is then the vault shown, through the same selection as any other", async () => {
    const { onVaultChange } = await openDrawer();

    await submitKb("/vaults/atlas");

    expect(onVaultChange).toHaveBeenCalledWith("atlas");
    expect(new URLSearchParams(window.location.search).get("vault")).toBe(
      "atlas",
    );
  });
});

describe("what the creation drawer sends", () => {
  it("never passes make_default true and never calls use, over both creations", async () => {
    const { calls } = await openDrawer();

    await submitKb("/vaults/atlas");
    fireEvent.click(
      screen.getByRole("button", { name: "Create a knowledge base or topic" }),
    );
    await submitTopic("pretraining");

    expect(callsOf(calls, "create")).toHaveLength(1);
    expect(callsOf(calls, "create_topic")).toHaveLength(1);
    expect(callsOf(calls, "use")).toEqual([]);
    expect(calls.filter(({ args }) => args.make_default === true)).toEqual([]);
  });
});

describe("the two guarantees, by the type", () => {
  type CreateTopicArgs = Parameters<ToolClient["createTopic"]>;
  type VaultCreateArgs = Parameters<ToolClient["vaultCreate"]>;

  it("makes a topic without a vault a type error", () => {
    // @ts-expect-error -- a topic is created in a vault, and the call names it.
    const withoutVault: CreateTopicArgs = ["physics"];
    const withVault: CreateTopicArgs = ["physics", SHOWN];

    expect([withoutVault, withVault]).toHaveLength(2);
  });

  it("makes a knowledge base's being made the default a type error", () => {
    // @ts-expect-error -- the call has no way to ask for the default.
    const makesDefault: VaultCreateArgs = ["kb", "/vaults/kb", "", true];
    const plain: VaultCreateArgs = ["kb", "/vaults/kb", ""];

    expect([makesDefault, plain]).toHaveLength(2);
  });
});
