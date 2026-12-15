import { describe, expect, it } from "vitest";

import { type Level, levelAddress, resolveLevel } from "../paneRouting";
import type { PaneId } from "../types";

/**
 * The level above the lanes: which of the two surfaces an address opens, and
 * the address that opens each one. The overview is the bare address; anything
 * that names a vault, a topic or a lane is the vault level.
 *
 * Pure functions of a query and a base address, so this file has no DOM.
 */

const BASE = "http://127.0.0.1:8765/";
const query = (search: string) => new URLSearchParams(search);

const vaultLevel = (
  vault: string | null,
  topic: string | null,
  lane: PaneId,
  stage: string | null,
): Level => ({
  kind: "vault",
  vault,
  topic,
  anchor: { lane, stage },
});

describe("an address that names no destination opens the overview", () => {
  it("is the bare address", () => {
    expect(resolveLevel(query(""))).toEqual({ kind: "overview" });
  });

  it("stays the overview when only a connection parameter is present", () => {
    expect(resolveLevel(query("mcp=http://h/mcp&mount=http"))).toEqual({
      kind: "overview",
    });
  });

  it("treats an empty value as not named", () => {
    expect(resolveLevel(query("vault=&topic=&lane=&pane=&focus="))).toEqual({
      kind: "overview",
    });
  });
});

describe("an address that names a destination opens the vault level", () => {
  it.each([
    "vault=kb",
    "topic=t",
    "lane=improve",
    "pane=tend",
    "focus=observe",
  ])("opens it for ?%s", (search) => {
    expect(resolveLevel(query(search)).kind).toBe("vault");
  });

  it("carries the vault, the topic and the anchor", () => {
    expect(
      resolveLevel(query("vault=kb&topic=t&lane=improve&focus=observe")),
    ).toEqual(vaultLevel("kb", "t", "improve", "observe"));
  });

  it("opens the configured default's lanes for a topic with no vault", () => {
    expect(resolveLevel(query("topic=t"))).toEqual(
      vaultLevel(null, "t", "home", null),
    );
  });

  it("opens the configured default's lanes for a lane with no vault", () => {
    expect(resolveLevel(query("lane=fill"))).toEqual(
      vaultLevel(null, null, "fill", null),
    );
  });

  it("lands a vault alone on Home", () => {
    expect(resolveLevel(query("vault=kb"))).toEqual(
      vaultLevel("kb", null, "home", null),
    );
  });

  it("reads a pane alias as the lane it was absorbed into", () => {
    expect(resolveLevel(query("pane=loop"))).toEqual(
      vaultLevel(null, null, "improve", null),
    );
  });

  it("prefers ?lane= to ?pane= when both are present", () => {
    expect(resolveLevel(query("lane=fill&pane=tend"))).toEqual(
      vaultLevel(null, null, "fill", null),
    );
  });

  it("degrades an unrecognised lane to Home without discarding the vault", () => {
    expect(resolveLevel(query("vault=kb&lane=nope"))).toEqual(
      vaultLevel("kb", null, "home", null),
    );
  });

  it("degrades an unrecognised focus to the lane's own landing", () => {
    expect(resolveLevel(query("lane=improve&focus=nope"))).toEqual(
      vaultLevel(null, null, "improve", null),
    );
  });

  it("opens the vault level for a focus alone, landing on Home", () => {
    expect(resolveLevel(query("focus=observe"))).toEqual(
      vaultLevel(null, null, "home", null),
    );
  });
});

describe("a level's address", () => {
  it("is the bare address for the overview", () => {
    expect(levelAddress({ kind: "overview" }, BASE)).toBe(BASE);
  });

  it("is ?vault=<name> for a vault", () => {
    expect(levelAddress(vaultLevel("kb", null, "home", null), BASE)).toBe(
      `${BASE}?vault=kb`,
    );
  });

  it("is the vault, topic, improve lane and observe stage for a topic", () => {
    expect(
      levelAddress(vaultLevel("kb", "t", "improve", "observe"), BASE),
    ).toBe(`${BASE}?vault=kb&topic=t&lane=improve&focus=observe`);
  });

  it("names a lane without a stage by ?lane= alone", () => {
    expect(levelAddress(vaultLevel("kb", null, "fill", null), BASE)).toBe(
      `${BASE}?vault=kb&lane=fill`,
    );
  });

  it("keeps the base path and replaces its query and fragment", () => {
    const base = "http://host/app/?vault=old&topic=x&lane=tend#frag";
    expect(levelAddress(vaultLevel("kb", null, "home", null), base)).toBe(
      "http://host/app/?vault=kb",
    );
  });

  it("returns to the bare address from a deep one", () => {
    const base = "http://host/app/?vault=kb&topic=t&lane=improve&focus=observe";
    expect(levelAddress({ kind: "overview" }, base)).toBe("http://host/app/");
  });

  it("encodes a name that needs it", () => {
    const address = levelAddress(
      vaultLevel("my kb", "a&b", "home", null),
      BASE,
    );
    expect(address).toBe(`${BASE}?vault=my+kb&topic=a%26b`);
  });
});

describe("a level's address keeps the connection", () => {
  const connected = `${BASE}?mcp=http%3A%2F%2Fh%2Fmcp&mount=bridge&vault=old`;

  it("keeps mcp and mount on a vault's link", () => {
    expect(levelAddress(vaultLevel("kb", null, "home", null), connected)).toBe(
      `${BASE}?vault=kb&mcp=http%3A%2F%2Fh%2Fmcp&mount=bridge`,
    );
  });

  it("keeps mcp and mount on the return", () => {
    expect(levelAddress({ kind: "overview" }, connected)).toBe(
      `${BASE}?mcp=http%3A%2F%2Fh%2Fmcp&mount=bridge`,
    );
  });

  it("adds neither when the base has neither", () => {
    expect(
      levelAddress(vaultLevel("kb", null, "home", null), BASE),
    ).not.toMatch(/mcp|mount/);
  });
});

describe("a level round-trips through its address", () => {
  const levels: readonly Level[] = [
    { kind: "overview" },
    vaultLevel("kb", null, "home", null),
    vaultLevel("kb", "t", "improve", "observe"),
    vaultLevel(null, "t", "home", null),
    vaultLevel(null, null, "fill", null),
    vaultLevel("my kb", "a&b", "tend", null),
  ];

  it.each(levels)("recovers %j", (level) => {
    const address = levelAddress(level, `${BASE}?mount=http`);
    expect(resolveLevel(new URL(address).searchParams)).toEqual(level);
  });
});
