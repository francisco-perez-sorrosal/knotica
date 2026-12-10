import { cleanup, render, screen, within } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import { LostMarksTable } from "../LostMarksTable";
import type {
  CauseCounts,
  DiagnosedGeneration,
  GenerationDiagnosis,
  SkippedGeneration,
  SkipReason,
} from "../types";
import { CAUSES } from "../types";

/**
 * `LostMarksTable` renders the generations it is given and reads nothing:
 * every case here passes plain data and no client.
 */

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const DIGEST_A = "a".repeat(64);
const DIGEST_B = "b".repeat(64);

function shares(counts: CauseCounts): DiagnosedGeneration["shares"] {
  const lost = CAUSES.reduce((sum, cause) => sum + counts[cause], 0);
  if (lost === 0) return null;
  return {
    knowledge_absent: counts.knowledge_absent / lost,
    not_retrieved: counts.not_retrieved / lost,
    synthesis_wrong: counts.synthesis_wrong / lost,
    unclassified: counts.unclassified / lost,
  };
}

function diagnosed(
  generation: number,
  counts: Partial<CauseCounts> = {},
  rest: Partial<DiagnosedGeneration> = {},
): DiagnosedGeneration {
  const full: CauseCounts = {
    knowledge_absent: 0,
    not_retrieved: 0,
    synthesis_wrong: 0,
    unclassified: 0,
    ...counts,
  };
  return {
    status: "diagnosed",
    generation,
    corpus_ref: `git:${"c".repeat(40)}`,
    dataset_sha256: DIGEST_A,
    k: 5,
    questions: 21,
    recall: 0.905,
    mean_reciprocal_rank: 0.8,
    lost_marks: CAUSES.reduce((sum, cause) => sum + full[cause], 0),
    causes: full,
    shares: shares(full),
    missed_without_loss: 0,
    ...rest,
  };
}

function skipped(generation: number, reason: SkipReason): SkippedGeneration {
  return { status: "skipped", generation, reason };
}

function renderTable(generations: GenerationDiagnosis[]) {
  return render(<LostMarksTable generations={generations} />);
}

function row(container: Element, generation: number): HTMLElement {
  const found = container.querySelector<HTMLElement>(
    `tr[data-generation="${generation}"]`,
  );
  if (found === null) throw new Error(`no row for generation ${generation}`);
  return found;
}

function cellTexts(tr: HTMLElement): string[] {
  return Array.from(tr.children).map((cell) => cell.textContent ?? "");
}

describe("the rows", () => {
  it("lists one row per entry in the order given, each with its attributes and a row header", () => {
    const { container } = renderTable([
      diagnosed(2, { synthesis_wrong: 3 }),
      skipped(3, "no_trace"),
      diagnosed(4, { not_retrieved: 1 }),
    ]);

    const rows = Array.from(container.querySelectorAll("tbody tr"));
    expect(
      rows.map((tr) => [
        tr.getAttribute("data-generation"),
        tr.getAttribute("data-status"),
      ]),
    ).toEqual([
      ["2", "diagnosed"],
      ["3", "skipped"],
      ["4", "diagnosed"],
    ]);
    for (const tr of rows) {
      const header = tr.querySelector("th");
      expect(header?.getAttribute("scope")).toBe("row");
      expect(header?.textContent).toContain(tr.getAttribute("data-generation"));
    }
  });

  it("names each cell by its row header and its column header", () => {
    renderTable([diagnosed(23, { synthesis_wrong: 6, not_retrieved: 1 })]);

    const rowHeader = screen.getByRole("rowheader", { name: /23/ });
    expect(rowHeader.textContent).toBe("23");
    expect(screen.getAllByRole("columnheader")).toHaveLength(9);
  });
});

describe("the columns and the legend", () => {
  it("heads nine columns in order, each a column header", () => {
    renderTable([diagnosed(2, { synthesis_wrong: 1 })]);

    const headers = screen.getAllByRole("columnheader");
    expect(headers.map((th) => th.textContent)).toEqual([
      "gen",
      "recall",
      "missed without loss",
      "lost",
      "questions that lost marks",
      "knowledge absent",
      "not retrieved",
      "synthesis wrong",
      "unclassified",
    ]);
    for (const th of headers) expect(th.getAttribute("scope")).toBe("col");
  });

  it("makes the four cause headers the legend: a swatch and a hint each, in the order of the causes", () => {
    renderTable([diagnosed(2, { synthesis_wrong: 1 })]);

    const causeHeaders = screen.getAllByRole("columnheader").slice(5);
    expect(
      causeHeaders.map((th) => {
        const swatch = th.querySelector(".lost-marks-swatch");
        return [
          swatch?.getAttribute("data-cause"),
          swatch?.getAttribute("aria-hidden"),
          th.querySelector("button.term-hint-trigger")?.textContent,
        ];
      }),
    ).toEqual([
      ["knowledge_absent", "true", "knowledge absent"],
      ["not_retrieved", "true", "not retrieved"],
      ["synthesis_wrong", "true", "synthesis wrong"],
      ["unclassified", "true", "unclassified"],
    ]);
  });

  it("puts a hint on recall, missed without loss and lost too", () => {
    renderTable([diagnosed(2, { synthesis_wrong: 1 })]);

    for (const name of ["recall", "missed without loss", "lost"]) {
      const header = screen.getByRole("columnheader", { name });
      expect(within(header).getByRole("button")).toBeTruthy();
    }
  });
});

describe("a diagnosed generation", () => {
  it("shows lost out of questions, recall to three decimals, the costless misses and whole-percent shares", () => {
    const { container } = renderTable([
      diagnosed(
        3,
        { knowledge_absent: 11, not_retrieved: 0, synthesis_wrong: 2 },
        { questions: 21, recall: 0.452381, missed_without_loss: 3 },
      ),
    ]);

    expect(cellTexts(row(container, 3))).toEqual([
      "3",
      "0.452",
      "3",
      "13/21",
      "",
      "85%",
      "0%",
      "15%",
      "0%",
    ]);
  });

  it("holds each cause in turn, so every share column can carry a percentage", () => {
    const { container } = renderTable([
      diagnosed(2, { knowledge_absent: 4 }),
      diagnosed(3, { not_retrieved: 4 }),
      diagnosed(4, { synthesis_wrong: 4 }),
      diagnosed(5, { unclassified: 4 }),
    ]);

    const percents = [2, 3, 4, 5].map((generation) =>
      cellTexts(row(container, generation)).slice(5),
    );
    expect(percents).toEqual([
      ["100%", "0%", "0%", "0%"],
      ["0%", "100%", "0%", "0%"],
      ["0%", "0%", "100%", "0%"],
      ["0%", "0%", "0%", "100%"],
    ]);
  });

  it("rounds a share to a whole percent, so two shares may sum past 100", () => {
    const { container } = renderTable([
      diagnosed(4, { not_retrieved: 1, synthesis_wrong: 7 }),
    ]);

    expect(cellTexts(row(container, 4)).slice(5)).toEqual([
      "0%",
      "13%",
      "88%",
      "0%",
    ]);
  });

  it("writes a dash for a recall that is null", () => {
    const { container } = renderTable([
      diagnosed(2, { unclassified: 2 }, { recall: null }),
    ]);

    expect(cellTexts(row(container, 2))[1]).toBe("—");
  });

  it("keeps the costless misses out of the bar and the shares", () => {
    const { container } = renderTable([
      diagnosed(
        6,
        { synthesis_wrong: 1 },
        { questions: 25, missed_without_loss: 9 },
      ),
    ]);

    const tr = row(container, 6);
    expect(cellTexts(tr)[2]).toBe("9");
    expect(cellTexts(tr).slice(5)).toEqual(["0%", "0%", "100%", "0%"]);
    const widths = Array.from(
      tr.querySelectorAll<HTMLElement>(".lost-marks-seg"),
    ).map((seg) => seg.style.width);
    expect(widths).toEqual(["4%"]);
  });
});

describe("the bar", () => {
  it("is hidden from assistive technology, its segments carrying their cause in the order of the causes", () => {
    const { container } = renderTable([
      diagnosed(
        3,
        {
          unclassified: 1,
          synthesis_wrong: 2,
          knowledge_absent: 4,
          not_retrieved: 3,
        },
        { questions: 20 },
      ),
    ]);

    const track = row(container, 3).querySelector(".lost-marks-track");
    expect(track?.getAttribute("aria-hidden")).toBe("true");
    const segments = Array.from(
      track?.querySelectorAll<HTMLElement>("[data-cause]") ?? [],
    );
    expect(segments.map((seg) => seg.getAttribute("data-cause"))).toEqual([
      "knowledge_absent",
      "not_retrieved",
      "synthesis_wrong",
      "unclassified",
    ]);
    for (const seg of segments)
      expect(seg.getAttribute("aria-hidden")).toBe("true");
  });

  it("scales its track to all the questions, so one lost question stays small", () => {
    const { container } = renderTable([
      diagnosed(6, { synthesis_wrong: 1 }, { questions: 25 }),
      diagnosed(7, { synthesis_wrong: 13 }, { questions: 21 }),
    ]);

    const widthOf = (generation: number) =>
      row(container, generation).querySelector<HTMLElement>(".lost-marks-seg")
        ?.style.width;
    expect(widthOf(6)).toBe("4%");
    expect(widthOf(7)).toBe(`${(13 / 21) * 100}%`);
  });

  it("draws no segment for a cause that holds nothing", () => {
    const { container } = renderTable([
      diagnosed(2, { not_retrieved: 2, synthesis_wrong: 5 }),
    ]);

    const causes = Array.from(
      row(container, 2).querySelectorAll(".lost-marks-seg"),
    ).map((seg) => seg.getAttribute("data-cause"));
    expect(causes).toEqual(["not_retrieved", "synthesis_wrong"]);
  });
});

describe("a generation with no lost marks", () => {
  it("says so across the four cause columns and draws an empty track", () => {
    const { container } = renderTable([
      diagnosed(7, {}, { questions: 25, recall: 1, missed_without_loss: 2 }),
    ]);

    const tr = row(container, 7);
    expect(cellTexts(tr)).toEqual([
      "7",
      "1.000",
      "2",
      "0/25",
      "",
      "no lost marks",
    ]);
    const note = tr.lastElementChild;
    expect(note?.getAttribute("colspan")).toBe("4");
    expect(tr.querySelector(".lost-marks-track")).not.toBeNull();
    expect(tr.querySelectorAll(".lost-marks-seg")).toHaveLength(0);
  });
});

describe("a skipped generation", () => {
  it("reads skipped, the reason verbatim and its gloss, across the eight columns after the generation", () => {
    const { container } = renderTable([skipped(5, "no_trace")]);

    const tr = row(container, 5);
    expect(cellTexts(tr)).toEqual([
      "5",
      "skipped: no_trace — its manifest holds no retrieval trace",
    ]);
    expect(tr.lastElementChild?.getAttribute("colspan")).toBe("8");
  });

  it.each([
    ["manifest_unreadable", "its manifest cannot be read"],
    ["no_trace", "its manifest holds no retrieval trace"],
    ["commit_unavailable", "its commit is not in this vault"],
    ["golden_set_unavailable", "its golden set cannot be read"],
  ] as const)("glosses %s as %s", (reason, gloss) => {
    const { container } = renderTable([skipped(2, reason)]);

    expect(row(container, 2).textContent).toContain(
      `skipped: ${reason} — ${gloss}`,
    );
  });
});

describe("the golden-set mark", () => {
  const markOf = (container: Element, generation: number) =>
    row(container, generation).textContent?.includes("new golden set");

  it("marks a diagnosed row whose digest differs from the diagnosed row before it, never the first", () => {
    const { container } = renderTable([
      diagnosed(2, { synthesis_wrong: 1 }, { dataset_sha256: DIGEST_A }),
      diagnosed(3, { synthesis_wrong: 1 }, { dataset_sha256: DIGEST_B }),
      diagnosed(4, { synthesis_wrong: 1 }, { dataset_sha256: DIGEST_B }),
    ]);

    expect(
      [2, 3, 4].map((generation) => markOf(container, generation)),
    ).toEqual([false, true, false]);
    expect(row(container, 3).getAttribute("data-new-golden-set")).toBe("true");
    expect(row(container, 2).hasAttribute("data-new-golden-set")).toBe(false);
  });

  it("puts the chip in the row header", () => {
    const { container } = renderTable([
      diagnosed(2, { synthesis_wrong: 1 }, { dataset_sha256: DIGEST_A }),
      diagnosed(3, { synthesis_wrong: 1 }, { dataset_sha256: DIGEST_B }),
    ]);

    const header = row(container, 3).querySelector("th");
    expect(header?.textContent).toBe("3new golden set");
    expect(header?.querySelector(".chip")?.textContent).toBe("new golden set");
  });

  it("still marks a change of digest across a skipped entry between the two", () => {
    const { container } = renderTable([
      diagnosed(2, { synthesis_wrong: 1 }, { dataset_sha256: DIGEST_A }),
      skipped(3, "golden_set_unavailable"),
      diagnosed(4, { synthesis_wrong: 1 }, { dataset_sha256: DIGEST_B }),
    ]);

    expect(
      [2, 3, 4].map((generation) => markOf(container, generation)),
    ).toEqual([false, false, true]);
  });

  it("marks neither row when a skipped entry sits between two entries of one digest", () => {
    const { container } = renderTable([
      diagnosed(2, { synthesis_wrong: 1 }, { dataset_sha256: DIGEST_A }),
      skipped(3, "commit_unavailable"),
      diagnosed(4, { synthesis_wrong: 1 }, { dataset_sha256: DIGEST_A }),
    ]);

    expect(
      [2, 3, 4].map((generation) => markOf(container, generation)),
    ).toEqual([false, false, false]);
  });

  it("does not mark a first diagnosed row that follows a skipped one", () => {
    const { container } = renderTable([
      skipped(2, "manifest_unreadable"),
      diagnosed(3, { synthesis_wrong: 1 }, { dataset_sha256: DIGEST_B }),
    ]);

    expect(markOf(container, 3)).toBe(false);
  });

  it("marks a row with no lost marks as well", () => {
    const { container } = renderTable([
      diagnosed(2, { synthesis_wrong: 1 }, { dataset_sha256: DIGEST_A }),
      diagnosed(3, {}, { dataset_sha256: DIGEST_B }),
    ]);

    expect(markOf(container, 3)).toBe(true);
  });
});

describe("the caption", () => {
  it("states the noise of the label and that recall comes from search alone", () => {
    const { container } = renderTable([
      diagnosed(2, { synthesis_wrong: 1 }),
      diagnosed(3, { synthesis_wrong: 1 }),
    ]);

    const caption = container.querySelector("caption");
    expect(caption?.classList.contains("muted")).toBe(true);
    expect(caption?.textContent).toBe(
      "One row per evaluated generation, oldest first. Shares are of the questions that lost marks (answer or citation score below 1). About 1 question in 5 changes score between two runs of an unchanged topic, so a move of one or two questions is noise; recall comes from search alone.",
    );
  });

  it("adds that there is nothing to compare when there is exactly one generation", () => {
    const { container } = renderTable([diagnosed(2, { synthesis_wrong: 9 })]);

    expect(container.querySelector("caption")?.textContent).toMatch(
      / One generation so far: nothing to compare yet\.$/,
    );
  });
});

describe("the scroll container", () => {
  const MANY = 25;
  const entries = (count: number) =>
    Array.from({ length: count }, (_, index) =>
      diagnosed(index + 2, { synthesis_wrong: 1 }),
    );

  it("is a labelled region that takes no tab stop at 24 entries", () => {
    renderTable(entries(24));

    const region = screen.getByRole("region", {
      name: "Lost marks by cause, by generation",
    });
    expect(region.hasAttribute("tabindex")).toBe(false);
  });

  it("takes a tab stop past 24 entries so the keyboard can scroll it", () => {
    renderTable(entries(MANY));

    const region = screen.getByRole("region", {
      name: "Lost marks by cause, by generation",
    });
    expect(region.getAttribute("tabindex")).toBe("0");
  });

  it("scrolls to the newest row when data arrives past 24 entries, without moving focus", () => {
    const writes: number[] = [];
    vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(900);
    vi.spyOn(HTMLElement.prototype, "scrollTop", "set").mockImplementation(
      (value: number) => {
        writes.push(value);
      },
    );
    const outside = document.createElement("button");
    document.body.appendChild(outside);
    outside.focus();

    const { rerender } = renderTable(entries(MANY));
    expect(writes).toEqual([900]);
    expect(document.activeElement).toBe(outside);

    rerender(<LostMarksTable generations={entries(MANY + 1)} />);
    expect(writes).toEqual([900, 900]);
    expect(document.activeElement).toBe(outside);
    outside.remove();
  });

  it("does not scroll at 24 entries or fewer", () => {
    const writes: number[] = [];
    vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(900);
    vi.spyOn(HTMLElement.prototype, "scrollTop", "set").mockImplementation(
      (value: number) => {
        writes.push(value);
      },
    );

    renderTable(entries(24));

    expect(writes).toEqual([]);
  });
});
