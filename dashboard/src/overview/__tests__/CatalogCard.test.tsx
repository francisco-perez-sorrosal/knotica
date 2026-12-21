import { cleanup, render } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";

import { CatalogCard, isCatalogEntry } from "../CatalogCard";
import type {
  OverviewCatalogRead,
  OverviewVault,
  OverviewVaultHole,
  OverviewVaultRead,
} from "../types";

/**
 * The catalog's card, apart from the vaults': what the catalog is, its state in
 * words as well as by colour, when it was last built and how many vaults it
 * lists. It is never a place to open and never a vault to make the default, and
 * for a state a build mends it holds the command that runs one.
 */

afterEach(cleanup);

const NOW = Date.parse("2026-12-15T12:00:00Z");
const BUILD_COMMAND = "knotica vault catalog --apply";

const catalog = (
  over: Partial<OverviewCatalogRead> = {},
): OverviewCatalogRead => ({
  name: "memory-catalog",
  default: false,
  managed: "catalog",
  status: "catalog",
  catalog_state: "current",
  built_at: "2026-12-13T12:00:00Z",
  built_commit: "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678",
  vaults_listed: 3,
  ...over,
});

const catalogHole = (
  reason: string,
  over: Partial<OverviewVaultHole> = {},
): OverviewVaultHole => ({
  name: "memory-catalog",
  default: false,
  managed: "catalog",
  status: "unavailable",
  reason,
  ...over,
});

const knowledgeVault: OverviewVaultRead = {
  name: "alpha",
  default: false,
  managed: "connected",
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
};

function show(entry: OverviewCatalogRead | OverviewVaultHole) {
  const view = render(<CatalogCard catalog={entry} now={NOW} />);
  const card = view.container.querySelector("section") as HTMLElement;
  return { ...view, card };
}

const stateOf = (card: Element) =>
  card.querySelector(".vault-card-managed") as HTMLElement;

describe("the catalog's card", () => {
  it("is a section labelled by the word Catalog and the catalog's name", () => {
    const { card } = show(catalog());

    const heading = card.querySelector("h2") as HTMLElement;
    expect(heading.textContent).toBe("Catalog memory-catalog");
    expect(card.getAttribute("aria-labelledby")).toBe(heading.id);
  });

  it("offers no link to the lanes and no control to make it the default", () => {
    const { card, queryByRole } = show(catalog());

    expect(card.querySelector("a")).toBeNull();
    expect(queryByRole("button", { name: /default/i })).toBeNull();
    expect(card.querySelector(".make-default")).toBeNull();
  });

  it.each([
    ["current", "current", "good"],
    ["stale", "stale", "neutral"],
    ["changed_by_hand", "changed by hand", "warn"],
  ])("says the state %s in words with its tone", (state, words, tone) => {
    const { card } = show(catalog({ catalog_state: state }));

    expect(stateOf(card).textContent).toBe(words);
    expect(stateOf(card).getAttribute("data-tone")).toBe(tone);
  });

  it("shows a state this build does not know as itself, spaced", () => {
    const { card } = show(catalog({ catalog_state: "being_rebuilt" }));

    expect(stateOf(card).textContent).toBe("being rebuilt");
  });

  it("tells when it was built, the commit it was built at and the vaults it lists", () => {
    const { card } = show(catalog());

    const facts = card.querySelector(".catalog-card-facts") as HTMLElement;
    expect(facts.textContent).toBe("built 2 d ago · a1b2c3d4 · lists 3 vaults");
    const time = facts.querySelector("time") as HTMLElement;
    expect(time.getAttribute("datetime")).toBe("2026-12-13T12:00:00Z");
    expect(time.textContent).toBe("built 2 d ago");
  });

  it("says a vault, not vaults, when it lists one", () => {
    const { card } = show(catalog({ vaults_listed: 1 }));

    expect(text(card, ".catalog-card-facts")).toContain("lists 1 vault");
    expect(text(card, ".catalog-card-facts")).not.toContain("lists 1 vaults");
  });

  it("says there is no build yet, with no time, when its history holds none", () => {
    const { card } = show(
      catalog({ built_at: null, built_commit: null, vaults_listed: 0 }),
    );

    expect(text(card, ".catalog-card-facts")).toBe(
      "no build yet · lists 0 vaults",
    );
    expect(card.querySelector("time")).toBeNull();
  });

  it.each([
    ["stale", "A build refreshes it:"],
    ["changed_by_hand", "A build restores it:"],
  ])("holds the build command to copy when it is %s", (state, lead) => {
    const { card } = show(catalog({ catalog_state: state }));

    expect(text(card, ".copy-block-code")).toBe(BUILD_COMMAND);
    expect(text(card, ".catalog-card-act")).toContain(lead);
  });

  it("holds no command when it is current", () => {
    const { card } = show(catalog());

    expect(card.querySelector(".copy-block")).toBeNull();
    expect(card.textContent).not.toContain(BUILD_COMMAND);
  });

  it("holds no command for a state this build does not know", () => {
    const { card } = show(catalog({ catalog_state: "being_rebuilt" }));

    expect(card.querySelector(".copy-block")).toBeNull();
  });

  it("marks the card as the default only when the configuration says so", () => {
    const plain = show(catalog());
    expect(plain.card.querySelector(".vault-card-mark")).toBeNull();
    cleanup();

    const marked = show(catalog({ default: true }));
    expect(text(marked.card, ".vault-card-mark")).toBe("default");
  });

  it("is in no tone of the card's border, which only the attention line sets", () => {
    const { card } = show(catalog({ catalog_state: "changed_by_hand" }));

    expect(card.getAttribute("data-tone")).toBeNull();
  });

  it("tells a catalog that cannot be read in the hole's layout, with the reason", () => {
    const { card } = show(catalogHole("missing"));

    expect(card.querySelector("h2")?.textContent).toBe(
      "Catalog memory-catalog",
    );
    expect(text(card, ".vault-card-hole")).toContain(
      "unavailable — its folder is missing",
    );
    expect(card.getAttribute("data-tone")).toBe("neutral");
    expect(card.querySelector(".catalog-card-facts")).toBeNull();
    expect(card.querySelector(".copy-block")).toBeNull();
  });

  it("shows the reason of a catalog's own history or stamp spaced", () => {
    const { card } = show(catalogHole("newer_stamp"));

    expect(text(card, ".vault-card-hole")).toContain(
      "unavailable — newer stamp",
    );
  });
});

describe("which entries are the catalog's", () => {
  it("takes the catalog's row and its hole, and no knowledge vault", () => {
    const entries: OverviewVault[] = [
      catalog(),
      catalogHole("no_stamp"),
      knowledgeVault,
      { ...knowledgeVault, status: "unavailable", reason: "missing" } as never,
    ];

    expect(entries.map(isCatalogEntry)).toEqual([true, true, false, false]);
  });
});

function text(card: Element, selector: string): string {
  return card.querySelector(selector)?.textContent ?? "";
}
