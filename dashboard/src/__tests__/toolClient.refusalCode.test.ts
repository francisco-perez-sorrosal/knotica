import { describe, expect, it, vi } from "vitest";

/**
 * A refusal is the server answering "no", with a code a caller can branch on;
 * a transport failure or a timeout is no answer at all. The client keeps the
 * two apart so a caller can tell them without reading the message.
 */

const wire = vi.hoisted(() => ({
  callTool: undefined as (() => Promise<unknown>) | undefined,
}));

vi.mock("@modelcontextprotocol/sdk/client/index.js", () => ({
  Client: class {
    connect(): Promise<void> {
      return Promise.resolve();
    }
    callTool(): Promise<unknown> {
      return (wire.callTool ?? (() => Promise.resolve({})))();
    }
    close(): Promise<void> {
      return Promise.resolve();
    }
  },
}));

vi.mock("@modelcontextprotocol/sdk/client/streamableHttp.js", () => ({
  StreamableHTTPClientTransport: class {},
}));

import { extractToolPayload, HttpToolClient } from "../toolClient";
import { ToolRefusal } from "../toolClientCore";

const REFUSAL = {
  error: {
    code: "not_granted",
    message: "That action is not allowed here.",
    fix: "Ask the owner to grant it.",
  },
};

const envelope = (body: unknown) => ({
  isError: true,
  content: [{ type: "text", text: JSON.stringify(body) }],
});

const thrownBy = (run: () => unknown): unknown => {
  try {
    run();
  } catch (cause) {
    return cause;
  }
  throw new Error("expected the call to throw");
};

describe("a refusal keeps its code", () => {
  it("is thrown as a ToolRefusal from an isError result", () => {
    const cause = thrownBy(() => extractToolPayload(envelope(REFUSAL), "tool"));

    expect(cause).toBeInstanceOf(ToolRefusal);
    expect(cause).toBeInstanceOf(Error);
    expect((cause as ToolRefusal).code).toBe("not_granted");
    expect((cause as ToolRefusal).message).toBe(
      "That action is not allowed here. To fix: Ask the owner to grant it.",
    );
  });

  it("is thrown as a ToolRefusal from a structured error payload", () => {
    const cause = thrownBy(() =>
      extractToolPayload({ structuredContent: REFUSAL }, "tool"),
    );

    expect(cause).toBeInstanceOf(ToolRefusal);
    expect((cause as ToolRefusal).code).toBe("not_granted");
  });

  it("keeps a message with no fix as it was", () => {
    const cause = thrownBy(() =>
      extractToolPayload(
        envelope({ error: { code: "busy", message: "Try later." } }),
        "tool",
      ),
    );

    expect((cause as ToolRefusal).message).toBe("Try later.");
  });
});

describe("a refusal keeps what the server said apart", () => {
  it("holds the message alone and the fix, with no cause when none was named", () => {
    const cause = thrownBy(() => extractToolPayload(envelope(REFUSAL), "tool"));

    expect((cause as ToolRefusal).said).toEqual({
      message: "That action is not allowed here.",
      fix: "Ask the owner to grant it.",
    });
  });

  it("holds the cause the server named", () => {
    const cause = thrownBy(() =>
      extractToolPayload(
        envelope({
          error: {
            code: "NOT_CONFIGURED",
            message: "Config file c.toml is not valid TOML.",
            fix: "Run setup.",
            cause: "invalid_file",
          },
        }),
        "tool",
      ),
    );

    expect((cause as ToolRefusal).said).toEqual({
      message: "Config file c.toml is not valid TOML.",
      fix: "Run setup.",
      cause: "invalid_file",
    });
    expect((cause as ToolRefusal).message).toBe(
      "Config file c.toml is not valid TOML. To fix: Run setup.",
    );
  });

  it("holds no fix when the server gave none", () => {
    const cause = thrownBy(() =>
      extractToolPayload(
        envelope({ error: { code: "busy", message: "Try later." } }),
        "tool",
      ),
    );

    expect((cause as ToolRefusal).said).toEqual({ message: "Try later." });
  });

  it("holds the formatted message when built from it alone", () => {
    expect(new ToolRefusal("No. To fix: ask.", "ACCESS_DENIED").said).toEqual({
      message: "No. To fix: ask.",
    });
  });
});

describe("no code means no refusal", () => {
  it("throws a plain error when the envelope has no code", () => {
    const cause = thrownBy(() =>
      extractToolPayload(envelope({ error: { message: "Broke." } }), "tool"),
    );

    expect(cause).not.toBeInstanceOf(ToolRefusal);
    expect((cause as Error).message).toBe("Broke.");
  });

  it("throws a plain error for a text-only failure", () => {
    const cause = thrownBy(() =>
      extractToolPayload(
        { isError: true, content: [{ type: "text", text: "boom" }] },
        "tool",
      ),
    );

    expect(cause).not.toBeInstanceOf(ToolRefusal);
    expect((cause as Error).message).toBe("boom");
  });

  it.each([
    ["blank", ""],
    ["whitespace", "  "],
    ["non-string", 42],
  ])("does not treat a %s code as a refusal", (_label, code) => {
    const cause = thrownBy(() =>
      extractToolPayload(envelope({ error: { code, message: "No." } }), "t"),
    );

    expect(cause).not.toBeInstanceOf(ToolRefusal);
  });
});

describe("no answer is not a refusal", () => {
  it.each([
    ["a transport rejection", "Failed to fetch"],
    ["a timeout", "Request timed out"],
  ])("leaves %s a plain error", async (_label, message) => {
    wire.callTool = () => Promise.reject(new Error(message));
    const client = new HttpToolClient("http://127.0.0.1:8765/mcp");

    const cause = await client.wikiStatus("", "").catch((error) => error);

    expect(cause).not.toBeInstanceOf(ToolRefusal);
    expect(cause.message).toBe(message);
  });
});
