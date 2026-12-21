import { cleanup, fireEvent, render } from "@testing-library/preact";
import type { JSX } from "preact";
import { afterEach, describe, expect, it } from "vitest";

import { resolveLevel } from "../../paneRouting";
import { VaultCard } from "../VaultCard";
import type {
  OverviewActivity,
  OverviewAttention,
  OverviewTopic,
  OverviewVault,
  OverviewVaultRead,
} from "../types";

/**
 * One vault's card: a labelled section that opens the vault's lanes, says in
 * words how many things want a person and when anyone last acted, holds the
 * topic table, and says why a vault that cannot be read cannot. It takes data
 * and a slot and calls nothing; its border tone only repeats the words.
 */

afterEach(() => {
  for (const trigger of document.querySelectorAll(
    '.term-hint-trigger[aria-expanded="true"]',
  ))
    fireEvent.click(trigger);
  cleanup();
});

const NOW = Date.parse("2026-12-15T12:00:00Z");
const BASE = "http://localhost:8765/?mcp=http";

const NO_ACTIVITY: OverviewActivity = {
  status: "read",
  human: null,
  agent: null,
  gate: null,
  policy: null,
  unattributed: null,
};

const ACTIVE: OverviewActivity = {
  ...NO_ACTIVITY,
  human: "2026-12-14T12:00:00Z",
  agent: "2026-12-15T10:00:00Z",
  gate: "2026-12-15T10:30:00Z",
  policy: "2026-12-15T09:00:00Z",
  unattributed: "2026-12-06T12:00:00Z",
};

const attention = (
  over: Partial<OverviewAttention> = {},
): OverviewAttention => ({
  blocked: 0,
  waiting: 0,
  running: 0,
  ...over,
});

const readVault = (
  name: string,
  over: Partial<OverviewVaultRead> = {},
): OverviewVaultRead => ({
  name,
  default: false,
  managed: "standalone",
  status: "read",
  last_activity: NO_ACTIVITY,
  attention: attention(),
  topics: [],
  ...over,
});

const hole = (
  name: string,
  reason: string,
  over: { default?: boolean } = {},
): OverviewVault => ({
  name,
  default: false,
  managed: "standalone",
  status: "unavailable",
  reason,
  ...over,
});

const topic = (name: string): OverviewTopic => ({
  name,
  status: "read",
  score: {
    scalar: 0.9644,
    generation: 2,
    timestamp: "t",
    harness_version: "h",
  },
  band: { state: "none" },
  trend: { direction: "level" },
  last_activity: NO_ACTIVITY,
  signals: [],
});

function show(vault: OverviewVault, makeDefault?: JSX.Element) {
  const view = render(
    <VaultCard vault={vault} now={NOW} base={BASE} makeDefault={makeDefault} />,
  );
  const card = view.container.querySelector("section") as HTMLElement;
  return { ...view, card };
}

const text = (card: Element, selector: string) =>
  card.querySelector(selector)?.textContent ?? "";

/** The line's words alone: the second look beside them is tested apart. */
function activityWords(card: Element): string {
  const line = card.querySelector(".vault-activity-line")?.cloneNode(true);
  (line as Element).querySelector(".term-hint")?.remove();
  return line?.textContent?.trim() ?? "";
}

describe("the card's frame", () => {
  it("is a section labelled by its own heading", () => {
    const { card } = show(readVault("agentic-systems"));
    const heading = card.querySelector("h2");
    expect(card.getAttribute("aria-labelledby")).toBe(heading?.id);
    expect(heading?.textContent).toBe("agentic-systems");
  });

  it("opens the vault's lanes from the heading, keeping the connection", () => {
    const { card } = show(readVault("agentic-systems"));
    const href = card.querySelector("h2 a")?.getAttribute("href") ?? "";
    expect(resolveLevel(new URL(href, BASE).searchParams)).toEqual({
      kind: "vault",
      vault: "agentic-systems",
      topic: null,
      anchor: { lane: "home", stage: null },
    });
    expect(new URL(href, BASE).searchParams.get("mcp")).toBe("http");
  });

  it("gives each card a heading of its own, so two are told apart", () => {
    const first = show(readVault("a"));
    const second = show(readVault("b"));
    expect(first.card.getAttribute("aria-labelledby")).not.toBe(
      second.card.getAttribute("aria-labelledby"),
    );
  });
});

describe("the default mark", () => {
  it("is on the configured default and nowhere else", () => {
    const marked = show(readVault("decision-making", { default: true }));
    expect(text(marked.card, ".vault-card-head")).toContain("default");
    cleanup();
    const plain = show(readVault("knotica-memory"));
    expect(text(plain.card, ".vault-card-head")).not.toContain("default");
  });

  it("stays on a default that cannot be read, so the loop's vault is seen", () => {
    const { card } = show(hole("old-notes", "missing", { default: true }));
    expect(text(card, ".vault-card-head")).toContain("default");
  });
});

describe("how the vault is managed", () => {
  it("is said as words, with the sentence behind a button named by its term", () => {
    const { card, getByRole } = show(
      readVault("a", { managed_reason: "no_charter" }),
    );
    const button = getByRole("button", { name: /^standalone — no charter/ });
    expect(card.querySelector(".vault-card-head")?.textContent).toContain(
      "standalone — no charter",
    );
    fireEvent.click(button);
    expect(getByRole("note").textContent).toContain(
      "A person approves one with /knotica:charter --vault a.",
    );
  });

  it("is shown as itself, with no sentence, when it is not known", () => {
    const { card, queryByRole } = show(
      readVault("a", { managed: "catalog_linked" }),
    );
    expect(text(card, ".vault-card-head")).toContain("catalog linked");
    expect(queryByRole("button", { name: /catalog linked/ })).toBeNull();
  });
});

describe("the make-default slot", () => {
  it("holds nothing the parent did not pass", () => {
    const { card } = show(readVault("a"));
    expect(card.querySelector("[data-slot]")).toBeNull();
    expect(card.querySelector("button:not(.term-hint-trigger)")).toBeNull();
  });

  it("renders what the parent passes, in the head", () => {
    const { card } = show(
      readVault("a"),
      <button type="button" data-slot="make-default">
        Make default
      </button>,
    );
    expect(text(card, ".vault-card-head [data-slot]")).toBe("Make default");
  });
});

describe("the attention line", () => {
  const line = (over: Partial<OverviewAttention>) =>
    text(
      show(readVault("a", { attention: attention(over) })).card,
      ".vault-attention",
    );

  it("says the three counts, zeros shown, and a runner running", () => {
    expect(line({ waiting: 2, running: 1 })).toBe(
      "▲ 0 blocked · ◌ 2 waiting · ▶ runner running",
    );
  });

  it("says no runner when none runs", () => {
    expect(line({ blocked: 1 })).toBe("▲ 1 blocked · ◌ 0 waiting · no runner");
  });

  it("counts runners when more than one runs", () => {
    expect(line({ running: 2 })).toBe(
      "▲ 0 blocked · ◌ 0 waiting · ▶ 2 runners running",
    );
  });

  it("hides the glyphs from a screen reader, which reads the words", () => {
    const { card } = show(
      readVault("a", { attention: attention({ running: 1 }) }),
    );
    const hidden = Array.from(
      card.querySelectorAll(".vault-attention [aria-hidden]"),
    );
    expect(hidden.map((glyph) => glyph.textContent?.trim())).toEqual([
      "▲",
      "◌",
      "▶",
    ]);
  });
});

describe("the activity line", () => {
  const line = (last_activity: OverviewActivity) =>
    activityWords(show(readVault("a", { last_activity })).card);

  it("tells each kind that holds a time, newest first", () => {
    expect(line(ACTIVE)).toBe(
      "last activity gate 1 h ago · agent 2 h ago · loop 3 h ago · person 1 d ago · unattributed 9 d ago",
    );
  });

  it("leaves out a kind with no time, and keeps the loop and the gate apart", () => {
    expect(line({ ...NO_ACTIVITY, gate: "2026-12-15T11:00:00Z" })).toBe(
      "last activity gate 1 h ago",
    );
    cleanup();
    expect(line({ ...NO_ACTIVITY, policy: "2026-12-15T11:00:00Z" })).toBe(
      "last activity loop 1 h ago",
    );
  });

  it("never folds the gate or the loop into a person or an agent", () => {
    const words = line({
      ...NO_ACTIVITY,
      gate: "2026-12-15T11:59:00Z",
      policy: "2026-12-15T11:58:00Z",
    });
    expect(words).not.toMatch(/person|agent/);
  });

  it("holds each time as a machine-readable one", () => {
    const { card } = show(readVault("a", { last_activity: ACTIVE }));
    const times = Array.from(
      card.querySelectorAll(".vault-activity-line time"),
    );
    expect(times.map((time) => time.getAttribute("datetime"))).toEqual([
      ACTIVE.status === "read" ? ACTIVE.gate : null,
      ACTIVE.status === "read" ? ACTIVE.agent : null,
      ACTIVE.status === "read" ? ACTIVE.policy : null,
      ACTIVE.status === "read" ? ACTIVE.human : null,
      ACTIVE.status === "read" ? ACTIVE.unattributed : null,
    ]);
  });

  it("says there is no commit yet when every kind is empty", () => {
    expect(line(NO_ACTIVITY)).toBe("last activity no commit yet");
  });

  it("says the history is unreadable, which no commit is not", () => {
    expect(line({ status: "unavailable" })).toBe(
      "last activity history unreadable",
    );
  });
});

describe("the activity second look", () => {
  it("is a button named by its term, holding all five kinds and the sentence", () => {
    const { card, getByRole } = show(readVault("a", { last_activity: ACTIVE }));
    const button = getByRole("button", { name: /all five kinds/ });
    expect(button.textContent).toBe("all five kinds");
    fireEvent.click(button);
    const lines = Array.from(card.querySelectorAll(".activity-hint-line"));
    expect(lines.map((line) => line.textContent)).toEqual([
      "person 2026-12-14 12:00:00 UTC",
      "agent 2026-12-15 10:00:00 UTC",
      "gate 2026-12-15 10:30:00 UTC",
      "loop 2026-12-15 09:00:00 UTC",
      "unattributed 2026-12-06 12:00:00 UTC",
      "The newest commit of each kind on the default branch, by its committer date. Unattributed: a commit with no trailer saying who made it, which is all history from before trailers.",
    ]);
  });

  it("says none for a kind with no time", () => {
    const { card, getByRole } = show(
      readVault("a", {
        last_activity: { ...NO_ACTIVITY, human: "2026-12-14T12:00:00Z" },
      }),
    );
    fireEvent.click(getByRole("button", { name: /all five kinds/ }));
    expect(
      card.querySelector(".activity-hint-line:nth-child(4)")?.textContent,
    ).toBe("loop none");
  });

  it("is not there where the history cannot be read", () => {
    const { queryByRole } = show(
      readVault("a", { last_activity: { status: "unavailable" } }),
    );
    expect(queryByRole("button", { name: /all five kinds/ })).toBeNull();
  });
});

describe("the topics", () => {
  it("holds the vault's topic table, captioned with its name", () => {
    const { card } = show(
      readVault("agentic-systems", { topics: [topic("t1")] }),
    );
    expect(card.querySelector("table caption")?.textContent).toMatch(
      /^Topics of agentic-systems\./,
    );
    expect(card.querySelector("tbody th a")?.textContent).toBe("t1");
  });

  it("says how to make one when the vault has none, and draws no table", () => {
    const { card } = show(readVault("a"));
    expect(card.textContent).toContain("No topics yet. Open it to create one.");
    expect(card.querySelector("table")).toBeNull();
  });
});

describe("a vault that cannot be read", () => {
  it.each([
    ["no_path", "unavailable — no path is configured for it"],
    ["missing", "unavailable — its folder is missing"],
    ["not_git", "unavailable — its folder is not a git repository"],
    ["not_vault", "unavailable — its folder has no SCHEMA.md at its root"],
    [
      "unreadable",
      "unavailable — it cannot be read (a permission or system error)",
    ],
    ["half_open", "unavailable — half open"],
  ])("says %s in words and the one thing to run", (reason, words) => {
    const { card } = show(hole("old-notes", reason));
    expect(card.textContent).toContain(words);
    expect(card.textContent).toContain(
      "Run /knotica:use with no name to see what is wrong with it.",
    );
  });

  it("is no link, shows no counts, no activity and no table", () => {
    const { card } = show(hole("old-notes", "missing"));
    expect(card.querySelector("h2 a")).toBeNull();
    expect(card.querySelector("h2")?.textContent).toBe("old-notes");
    expect(
      card.querySelector(".vault-attention, .vault-activity-line"),
    ).toBeNull();
    expect(card.querySelector("table")).toBeNull();
  });
});

describe("the card's tone", () => {
  const tone = (vault: OverviewVault) =>
    show(vault).card.getAttribute("data-tone");

  it.each([
    ["a blocked row", { blocked: 1, waiting: 3, running: 1 }, "bad"],
    ["a waiting row", { waiting: 2, running: 1 }, "warn"],
    ["a running row", { running: 1 }, "running"],
  ])("repeats %s as its urgency's tone", (_words, counts, expected) => {
    expect(tone(readVault("a", { attention: attention(counts) }))).toBe(
      expected,
    );
  });

  it("has none when nothing waits, which is not a green mark", () => {
    expect(tone(readVault("a"))).toBeNull();
  });

  it("is neutral for a vault that cannot be read, never a failure", () => {
    expect(tone(hole("a", "missing"))).toBe("neutral");
  });

  it("marks the default's card by an attribute of its own, not by a tone", () => {
    const { card } = show(readVault("a", { default: true }));
    expect(card.getAttribute("data-default")).toBe("true");
    expect(show(readVault("b")).card.getAttribute("data-default")).toBeNull();
  });
});
