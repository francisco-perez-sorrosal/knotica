import type { App as ExtApp } from "@modelcontextprotocol/ext-apps";
import { act, cleanup, render } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";

import { BuildBadge } from "../BuildBadge";
import {
  forgetServerBuild,
  noteServerBuild,
  serverBuild,
} from "../serverBuild";
import { BridgeToolClient } from "../toolClient";

/**
 * The server names its build in the metadata of every tool result. The page
 * shows it beside the brand from whatever it already asked, and follows a
 * server that was restarted under it.
 */

const STARTED = "2026-12-25T10:02:00Z";
const resultNaming = (version: string, started_at = STARTED) => ({
  structuredContent: {},
  _meta: { "knotica/server": { version, started_at } },
});

function badge(): HTMLElement | null {
  return render(<BuildBadge />).container.querySelector(".build-version");
}

afterEach(() => {
  cleanup();
  forgetServerBuild();
});

describe("BuildBadge", () => {
  it("draws nothing before a server has named its build", () => {
    expect(badge()).toBeNull();
  });

  it("shows the version a tool result names, with the start time in its title", () => {
    noteServerBuild(resultNaming("0.7.0"));

    const shown = badge();

    expect(shown?.textContent).toBe("0.7.0");
    expect(shown?.getAttribute("title")).toBe(
      `Server running since ${new Date(STARTED).toLocaleString()}`,
    );
  });

  it("shows a start that is no time as the server wrote it", () => {
    noteServerBuild(resultNaming("0.7.0", "not a time"));

    expect(badge()?.getAttribute("title")).toBe(
      "Server running since not a time",
    );
  });

  it("appears on a page already drawn, when the first answer arrives", () => {
    const { container } = render(<BuildBadge />);
    expect(container.querySelector(".build-version")).toBeNull();

    act(() => noteServerBuild(resultNaming("0.7.0")));

    expect(container.querySelector(".build-version")?.textContent).toBe(
      "0.7.0",
    );
  });

  it("follows a restarted server at its next answer", () => {
    noteServerBuild(resultNaming("0.6.1"));
    noteServerBuild(resultNaming("0.7.0", "2026-12-25T12:30:00Z"));

    expect(serverBuild()).toEqual({
      version: "0.7.0",
      started_at: "2026-12-25T12:30:00Z",
    });
    expect(badge()?.textContent).toBe("0.7.0");
  });
});

describe("a tool result that names no build", () => {
  it.each([
    ["no metadata", { structuredContent: {} }],
    ["metadata without the build", { structuredContent: {}, _meta: {} }],
    [
      "a build with no start",
      { structuredContent: {}, _meta: { "knotica/server": { version: "1" } } },
    ],
    ["no result at all", undefined],
  ])("keeps what is shown: %s", (_case, result) => {
    noteServerBuild(resultNaming("0.7.0"));

    noteServerBuild(result);

    expect(serverBuild()?.version).toBe("0.7.0");
  });
});

describe("the client", () => {
  it("reads the build from the answer to any call it makes", async () => {
    const host = {
      getHostCapabilities: () => ({}),
      callServerTool: async () => resultNaming("0.7.0"),
    } as unknown as ExtApp;

    await new BridgeToolClient(host).vaultOverview();

    expect(serverBuild()?.version).toBe("0.7.0");
  });

  it("reads the build from a refused call too", async () => {
    const host = {
      getHostCapabilities: () => ({}),
      callServerTool: async () => ({
        ...resultNaming("0.7.0"),
        isError: true,
        content: [{ type: "text", text: '{"error":{"message":"refused"}}' }],
      }),
    } as unknown as ExtApp;

    await expect(new BridgeToolClient(host).vaultOverview()).rejects.toThrow();

    expect(serverBuild()?.version).toBe("0.7.0");
  });
});
