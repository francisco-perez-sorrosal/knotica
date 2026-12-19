import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AttentionRow } from "../../../types";
import { AttentionTable } from "../AttentionTable";
import { ATTENTION_KIND_META } from "../attentionMeta";

/**
 * `AttentionTable`'s rank column and per-row rationale `TermHint`
 * (`ATTENTION_KIND_META`) -- rows arrive pre-sorted from `HomeLane`
 * (`sortAttentionRows`), so this suite only asserts the table renders rank
 * in the order it is given, never re-sorts.
 */

afterEach(cleanup);

const BLOCKED_ROW: AttentionRow = {
  topic: "rag-patterns",
  lane: "fill",
  urgency: "blocked",
  kind: "refused_rework",
  narration: "1 suggestion(s) refused, awaiting rework.",
  action: "Open",
};

const WAITING_ROW: AttentionRow = {
  topic: "gap-fill",
  lane: "fill",
  urgency: "waiting",
  kind: "pending_suggestions",
  narration: "4 suggestion(s) pending review.",
  action: "Open",
};

const RUNNING_ROW: AttentionRow = {
  topic: "agentic-systems",
  lane: "improve",
  urgency: "running",
  kind: "runner_active",
  narration: "A loop runner is active.",
  action: "Watch",
};

describe("rank column", () => {
  it("renders a leading #1..#N rank cell in the given (already-sorted) order", () => {
    const { container } = render(
      <AttentionTable
        rows={[BLOCKED_ROW, WAITING_ROW, RUNNING_ROW]}
        onOpenAnchor={vi.fn()}
      />,
    );

    const ranks = Array.from(
      container.querySelectorAll(".attention-table-rank"),
    ).map((cell) => cell.textContent);
    expect(ranks).toEqual(["#1", "#2", "#3"]);
  });

  it("does not re-sort -- rank tracks array position, not urgency", () => {
    const { container } = render(
      <AttentionTable
        rows={[RUNNING_ROW, BLOCKED_ROW]}
        onOpenAnchor={vi.fn()}
      />,
    );

    const rowEls = container.querySelectorAll("tbody tr");
    expect(rowEls[0].getAttribute("data-urgency")).toBe("running");
    expect(rowEls[0].querySelector(".attention-table-rank")?.textContent).toBe(
      "#1",
    );
    expect(rowEls[1].getAttribute("data-urgency")).toBe("blocked");
    expect(rowEls[1].querySelector(".attention-table-rank")?.textContent).toBe(
      "#2",
    );
  });
});

describe("per-row rationale TermHint", () => {
  it("opens onto its kind's why/unlocks copy", () => {
    render(<AttentionTable rows={[BLOCKED_ROW]} onOpenAnchor={vi.fn()} />);

    fireEvent.click(
      screen.getByRole("button", { name: "blocked — what this means" }),
    );

    const meta = ATTENTION_KIND_META.refused_rework;
    const note = screen.getByRole("note");
    expect(note.textContent).toContain(meta.why);
    expect(note.textContent).toContain(meta.unlocks);
  });

  it("a different row's hint carries its own kind's copy, not another row's", () => {
    render(<AttentionTable rows={[WAITING_ROW]} onOpenAnchor={vi.fn()} />);

    fireEvent.click(
      screen.getByRole("button", { name: "waiting — what this means" }),
    );

    const meta = ATTENTION_KIND_META.pending_suggestions;
    const note = screen.getByRole("note");
    expect(note.textContent).toContain(meta.why);
    expect(note.textContent).not.toContain(
      ATTENTION_KIND_META.refused_rework.why,
    );
  });
});

describe("Urgency column header", () => {
  it("hosts a TermHint stating the blocked > waiting > running ordering rule", () => {
    render(<AttentionTable rows={[BLOCKED_ROW]} onOpenAnchor={vi.fn()} />);

    fireEvent.click(
      screen.getByRole("button", { name: "Urgency — what this means" }),
    );

    expect(screen.getByRole("note").textContent).toMatch(
      /blocked outranks waiting outranks running/i,
    );
  });
});

describe("row action routes to the stage its kind names, not just the lane", () => {
  it("[Open] on the blocked row lands on fill's Gate -- where the refusal verdict is written", () => {
    const onOpenAnchor = vi.fn();
    render(<AttentionTable rows={[BLOCKED_ROW]} onOpenAnchor={onOpenAnchor} />);

    fireEvent.click(screen.getByRole("button", { name: /^open$/i }));

    expect(onOpenAnchor).toHaveBeenCalledWith("fill", "gate");
  });

  it("[Open] on the pending row lands on fill's Approve -- the same lane, a different stage", () => {
    const onOpenAnchor = vi.fn();
    render(<AttentionTable rows={[WAITING_ROW]} onOpenAnchor={onOpenAnchor} />);

    fireEvent.click(screen.getByRole("button", { name: /^open$/i }));

    expect(onOpenAnchor).toHaveBeenCalledWith("fill", "approve");
  });

  it("[Watch] on the running row lands on improve's Observe, where the trend is", () => {
    const onOpenAnchor = vi.fn();
    render(<AttentionTable rows={[RUNNING_ROW]} onOpenAnchor={onOpenAnchor} />);

    fireEvent.click(screen.getByRole("button", { name: /^watch$/i }));

    expect(onOpenAnchor).toHaveBeenCalledWith("improve", "observe");
  });
});

describe("the rows of an unattended writer", () => {
  const INSTRUMENT_ROW: AttentionRow = {
    topic: "rag-patterns",
    lane: "improve",
    urgency: "blocked",
    kind: "instrument_changed",
    narration:
      "1 part(s) changed. Preview the repair: knotica tend doctor unattended --vault kb",
    action: "Open",
  };
  const COMMITS_ROW: AttentionRow = {
    topic: "gap-fill",
    lane: "tend",
    urgency: "waiting",
    kind: "unattended_commits",
    narration:
      "3 unpushed commit(s). Preview the repair: knotica tend doctor unattended --vault kb",
    action: "Open",
  };

  it("shows each row's sentence and its lane", () => {
    const { container } = render(
      <AttentionTable
        rows={[INSTRUMENT_ROW, COMMITS_ROW]}
        onOpenAnchor={vi.fn()}
      />,
    );

    const cells = Array.from(container.querySelectorAll("td.muted")).map(
      (cell) => cell.textContent,
    );
    expect(cells).toEqual([INSTRUMENT_ROW.narration, COMMITS_ROW.narration]);
    expect(screen.getByText("tend")).toBeTruthy();
  });

  it.each([
    [INSTRUMENT_ROW, "improve", "instrument"],
    [COMMITS_ROW, "tend", "doctor"],
  ])("[Open] on %j lands on its stage", (row, lane, stage) => {
    const onOpenAnchor = vi.fn();
    render(<AttentionTable rows={[row]} onOpenAnchor={onOpenAnchor} />);

    fireEvent.click(screen.getByRole("button", { name: /^open$/i }));

    expect(onOpenAnchor).toHaveBeenCalledWith(lane, stage);
  });

  it("carries a rationale on each urgency label", () => {
    render(
      <AttentionTable
        rows={[INSTRUMENT_ROW, COMMITS_ROW]}
        onOpenAnchor={vi.fn()}
      />,
    );

    expect(
      screen.getByRole("button", { name: "blocked — what this means" }),
    ).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "waiting — what this means" }),
    ).toBeTruthy();
  });
});

describe("a row of a kind or lane this build does not know", () => {
  const FUTURE_ROW: AttentionRow = {
    topic: "rag-patterns",
    lane: "tend",
    urgency: "waiting",
    kind: "from_the_future",
    narration: "from the future",
    action: "Open",
  };

  it("shows its urgency as plain words, with no rationale to open", () => {
    const { container } = render(
      <AttentionTable rows={[FUTURE_ROW]} onOpenAnchor={vi.fn()} />,
    );

    expect(container.querySelector("tbody")?.textContent).toContain("waiting");
    expect(
      screen.queryByRole("button", { name: "waiting — what this means" }),
    ).toBeNull();
  });

  it("lands on the top of its own lane, there being no stage to name", () => {
    const onOpenAnchor = vi.fn();
    render(<AttentionTable rows={[FUTURE_ROW]} onOpenAnchor={onOpenAnchor} />);

    fireEvent.click(screen.getByRole("button", { name: /^open$/i }));

    expect(onOpenAnchor).toHaveBeenCalledWith("tend", null);
  });

  it.each(["from_the_future", "refused_rework"])(
    "has no button when its lane is not one of the six (%s)",
    (kind) => {
      render(
        <AttentionTable
          rows={[{ ...FUTURE_ROW, kind, lane: "elsewhere" }]}
          onOpenAnchor={vi.fn()}
        />,
      );

      expect(screen.queryByRole("button", { name: /^open$/i })).toBeNull();
      expect(screen.getByText("elsewhere")).toBeTruthy();
    },
  );
});
