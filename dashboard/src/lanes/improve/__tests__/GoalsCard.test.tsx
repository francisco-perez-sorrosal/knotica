import type { App } from "@modelcontextprotocol/ext-apps";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import { BridgeToolClient } from "../../../toolClient";
import { ToolRefusal } from "../../../toolClientCore";
import { GoalsCard } from "../GoalsCard";
import {
  type GoalEvidence,
  type GoalItem,
  type GoalsCharter,
  type GoalsRead,
  goalStateWords,
  reasonWords,
  shortDate,
} from "../goalsWords";
import { ObserveStage } from "../ObserveStage";

/**
 * The GOALS card: one `goals.read`, a charter, the current goals in words, and
 * the command that checks them. It carries no control that checks.
 */

vi.mock("uplot", () => ({ default: class {} }));

afterEach(cleanup);

const TOPIC = "memory-core";
const VAULT = "knotica-memory";
const READ_LIMIT = 50;

const CHARTER: GoalsCharter = {
  state: "set",
  summary: "Durable memory for coding agents across sessions.",
  covers: ["what is kept", "how it is found again"],
  leaves_out: ["model training"],
  owner_words: "Keep it honest.",
  approved_at: "2026-12-10T09:00:00Z",
  approved_by: { kind: "human", id: "owner", surface: "mcp" },
};

function evidence(over: Partial<GoalEvidence> = {}): GoalEvidence {
  return { at: "2026-12-16T10:00:00Z", verdict: "fail", reasons: [], ...over };
}

function goal(over: Partial<GoalItem> = {}): GoalItem {
  return {
    id: "g-001",
    rank: 1,
    question: "What does AWM store for each workflow step?",
    must_cite: ["wang2024awm", "wang2024awm-s02"],
    passes: false,
    closed_at: null,
    checks_run: 0,
    checks_passed: 0,
    last_check: null,
    ...over,
  };
}

function answer(over: Partial<GoalsRead> = {}): GoalsRead {
  const items = over.items ?? [goal()];
  return {
    topic: TOPIC,
    goals: { state: "counted", passing: 0, total: items.length },
    charter: CHARTER,
    items,
    total_count: items.length,
    has_more: false,
    next_cursor: null,
    ...over,
  };
}

function clientReading(read: GoalsRead | Error) {
  return {
    goalsRead: vi.fn(() =>
      read instanceof Error ? Promise.reject(read) : Promise.resolve(read),
    ),
  };
}

function show(read: GoalsRead | Error, topic = TOPIC, vault = VAULT) {
  const client = clientReading(read);
  const view = render(
    <GoalsCard client={client} topic={topic} vault={vault} />,
  );
  return { client, ...view };
}

/** Every row of the goals list, as its question, state words and counts. */
function rows(container: Element) {
  return Array.from(container.querySelectorAll(".state-list-row")).map(
    (row) => ({
      text: row.querySelector(".state-list-name")?.textContent ?? "",
      state: row.querySelector(".chip")?.textContent ?? "",
      tone: row.querySelector(".chip")?.getAttribute("data-tone"),
      value: row.querySelector(".state-list-value")?.textContent ?? "",
    }),
  );
}

describe("the card's one read", () => {
  it("reads once, for the topic and vault on screen, with a limit of 50", async () => {
    const { client } = show(answer());

    await screen.findByText("GOALS");
    await waitFor(() => expect(client.goalsRead).toHaveBeenCalledTimes(1));
    expect(client.goalsRead).toHaveBeenCalledWith(TOPIC, VAULT, READ_LIMIT);
  });

  it("reads again for another topic, once, and never on a rerender", async () => {
    const client = clientReading(answer());
    const { rerender } = render(
      <GoalsCard client={client} topic={TOPIC} vault={VAULT} />,
    );
    await waitFor(() => expect(client.goalsRead).toHaveBeenCalledTimes(1));

    rerender(<GoalsCard client={client} topic={TOPIC} vault={VAULT} />);
    expect(client.goalsRead).toHaveBeenCalledTimes(1);

    rerender(<GoalsCard client={client} topic="other" vault={VAULT} />);
    await waitFor(() => expect(client.goalsRead).toHaveBeenCalledTimes(2));
    expect(client.goalsRead).toHaveBeenLastCalledWith(
      "other",
      VAULT,
      READ_LIMIT,
    );
  });

  it("puts goals.read on the wire as the improve lane's goals action", async () => {
    const calls: { name: string; args: Record<string, unknown> }[] = [];
    const app = {
      async callServerTool(request: {
        name: string;
        arguments?: Record<string, unknown>;
      }) {
        calls.push({ name: request.name, args: request.arguments ?? {} });
        return { structuredContent: answer() };
      },
    };
    const client = new BridgeToolClient(app as unknown as App);

    await client.goalsRead(TOPIC, VAULT);

    expect(calls).toHaveLength(1);
    expect(calls[0].name).toBe("improve");
    expect(calls[0].args).toMatchObject({
      action: "goals",
      goals_action: "read",
      topic: TOPIC,
      vault: VAULT,
      limit: READ_LIMIT,
    });
  });

  it("shows a spinner in the header until the answer arrives", async () => {
    let settle: (read: GoalsRead) => void = () => {};
    const client = {
      goalsRead: vi.fn(
        () => new Promise<GoalsRead>((resolve) => (settle = resolve)),
      ),
    };
    const { container } = render(
      <GoalsCard client={client} topic={TOPIC} vault={VAULT} />,
    );

    expect(container.querySelector("svg.spin")).not.toBeNull();
    expect(screen.getByRole("status").textContent).toContain("Reading goals");

    await act(async () => settle(answer()));

    expect(container.querySelector("svg.spin")).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
  });
});

describe("each state of the pass rate", () => {
  it("tells a topic with no goals how they are drafted, and offers the charter command", async () => {
    const { container } = show(
      answer({
        goals: { state: "absent" },
        charter: { state: "absent" },
        items: [],
      }),
    );

    await screen.findByText("No goals yet");
    expect(container.textContent).toContain(
      "A topic's goals are drafted with its owner; each closes only when a check answers it through query, citing its source.",
    );
    expect(container.textContent).toContain(
      `/knotica:charter ${TOPIC} ${VAULT}`,
    );
  });

  it("shows the charter and says no goal is approved yet", async () => {
    const { container } = show(
      answer({ goals: { state: "none_approved" }, items: [] }),
    );

    await screen.findByText("The charter is set and no goal is approved yet.");
    expect(container.textContent).toContain(CHARTER.summary);
    expect(container.textContent).toContain(
      `/knotica:charter ${TOPIC} ${VAULT}`,
    );
  });

  it("shows the rate beside the title and the table of goals when goals are counted", async () => {
    const { container } = show(
      answer({
        goals: { state: "counted", passing: 1, total: 6 },
        items: [goal()],
      }),
    );

    await screen.findByText("1 of 6 passing");
    expect(rows(container)).toHaveLength(1);
    expect(container.textContent).toContain(
      "What does AWM store for each workflow step?",
    );
    expect(container.textContent).toContain("wang2024awm, wang2024awm-s02");
  });

  it("states 0 of 6 passing as it is, never as an absence", async () => {
    show(answer({ goals: { state: "counted", passing: 0, total: 6 } }));

    await screen.findByText("0 of 6 passing");
  });

  it.each([
    [
      "malformed",
      "The goals record was changed outside knotica and cannot be read. Ask the owner to restore it from the vault's history.",
    ],
    ["read_failed", "The file could not be read; try again."],
  ])(
    "says why the record is unreadable when it is %s",
    async (reason, said) => {
      const { container } = show(
        answer({
          goals: { state: "unreadable", reason },
          charter: { state: "unreadable", reason },
          items: [],
        }),
      );

      await screen.findByText(said);
      expect(rows(container)).toEqual([]);
    },
  );

  it("shows a state this build does not know as itself, spaced", async () => {
    show(
      answer({
        goals: { state: "half_counted" } as unknown as GoalsRead["goals"],
        items: [],
      }),
    );

    await screen.findAllByText("half counted");
  });
});

describe("the charter", () => {
  it("shows what the topic is for and lists what it covers and leaves out", async () => {
    const { container } = show(answer());

    await screen.findByText(CHARTER.summary);
    const details = container.querySelector("details");
    expect(details?.textContent).toContain("what is kept");
    expect(details?.textContent).toContain("how it is found again");
    expect(details?.textContent).toContain("model training");
  });
});

describe("each condition of a goal, in words", () => {
  const words = (item: GoalItem) => goalStateWords(item);

  it("says a goal never checked", () => {
    expect(words(goal())).toEqual({
      text: "failing, never checked",
      tone: "neutral",
    });
  });

  it("says when the last check failed and what it did not do", () => {
    const failed = goal({
      checks_run: 1,
      last_check: evidence({ reasons: ["must_cite_not_cited"] }),
    });
    expect(words(failed)).toEqual({
      text: "failing: last check 16 Dec did not cite any of wang2024awm, wang2024awm-s02",
      tone: "neutral",
    });
  });

  it("says a goal closed, by its first close", () => {
    const closed = goal({
      passes: true,
      closed_at: "2026-12-16T11:00:00Z",
      checks_run: 3,
      checks_passed: 3,
      last_check: evidence({ at: "2026-12-17T08:00:00Z", verdict: "pass" }),
    });
    expect(words(closed)).toEqual({
      text: "passing, closed 16 Dec",
      tone: "good",
    });
  });

  it("says a closed goal that the newest check failed was reopened", () => {
    const reopened = goal({
      closed_at: "2026-12-16T11:00:00Z",
      checks_run: 4,
      checks_passed: 3,
      last_check: evidence({
        at: "2026-12-17T08:00:00Z",
        reasons: ["unresolved_citation"],
      }),
    });
    expect(words(reopened)).toEqual({
      text: "failing: reopened 17 Dec, closed 16 Dec",
      tone: "warn",
    });
  });

  it.each([
    [["no_citations"], "cited nothing"],
    [["unresolved_citation"], "cited a source that is not stored"],
    [
      ["unresolved_citation", "must_cite_not_cited"],
      "cited a source that is not stored and did not cite any of a, b",
    ],
    [["something_new"], "something new"],
    [[], ""],
  ])("words the reasons %j as %j", (reasons, said) => {
    expect(reasonWords(reasons, ["a", "b"])).toBe(said);
  });

  it("shows a date it cannot read as itself", () => {
    expect(shortDate("sometime")).toBe("sometime");
    expect(shortDate("2026-01-05T23:59:59Z")).toBe("5 Jan");
  });
});

describe("the goals in the table", () => {
  it("shows each goal's words, tone and its check counts, in the order given", async () => {
    const { container } = show(
      answer({
        goals: { state: "counted", passing: 1, total: 3 },
        items: [
          goal({ id: "g-001", rank: 1, question: "First?" }),
          goal({
            id: "g-002",
            rank: 2,
            question: "Second?",
            passes: true,
            closed_at: "2026-12-16T11:00:00Z",
            checks_run: 4,
            checks_passed: 3,
            last_check: evidence({ verdict: "pass" }),
            sibling: "A sibling question?",
            sibling_check: "not_answered",
          }),
          goal({
            id: "g-003",
            rank: 3,
            question: "Third?",
            closed_at: "2026-12-16T11:00:00Z",
            checks_run: 1,
            checks_passed: 1,
            last_check: evidence({
              at: "2026-12-17T08:00:00Z",
              reasons: ["no_citations"],
            }),
            sibling: "Another sibling?",
            sibling_check: evidence({ verdict: "fail" }),
          }),
        ],
      }),
    );

    await screen.findByText("1 of 3 passing");
    const shown = rows(container);
    expect(shown.map((row) => row.state)).toEqual([
      "failing, never checked",
      "passing, closed 16 Dec",
      "failing: reopened 17 Dec, closed 16 Dec",
    ]);
    expect(shown.map((row) => row.tone)).toEqual(["neutral", "good", "warn"]);
    expect(shown.map((row) => row.value)).toEqual([
      "—",
      "4 checks, 3 passed",
      "1 check, 1 passed",
    ]);
    expect(shown[0].text.startsWith("1")).toBe(true);
    expect(shown[2].text.startsWith("3")).toBe(true);
  });

  it("shows the sibling's question and its verdict once a goal has closed, and never before", async () => {
    const { container } = show(
      answer({
        items: [
          goal({ id: "g-001", question: "Open?" }),
          goal({
            id: "g-002",
            rank: 2,
            question: "Shut?",
            passes: true,
            closed_at: "2026-12-16T11:00:00Z",
            sibling: "A sibling question?",
            sibling_check: evidence({ verdict: "pass" }),
          }),
          goal({
            id: "g-003",
            rank: 3,
            question: "Shut too?",
            passes: true,
            closed_at: "2026-12-16T11:00:00Z",
            sibling: "An unanswered sibling?",
            sibling_check: "not_answered",
          }),
        ],
      }),
    );

    await screen.findByText(/Open\?/);
    const text = rows(container).map((row) => row.text);
    expect(text[0]).not.toContain("Sibling");
    expect(text[1]).toContain("Sibling: A sibling question?");
    expect(text[1]).toContain("passed");
    expect(text[2]).toContain("Sibling: An unanswered sibling?");
    expect(text[2]).toContain("not answered");
  });

  it("says how many goals were left out of a page", async () => {
    const { container } = show(
      answer({
        goals: { state: "counted", passing: 0, total: 80 },
        items: [goal()],
        total_count: 80,
        has_more: true,
        next_cursor: "c",
      }),
    );

    await screen.findByText(/1 of 80 goals shown/);
    expect(container.textContent).toContain("knotica improve goals");
  });
});

describe("a read that failed", () => {
  it("shows the message and the fix, and reads again on Retry", async () => {
    const refusal = new ToolRefusal("message To fix: fix", "TOPIC_NOT_FOUND", {
      message: "There is no such topic.",
      fix: "Name a topic.",
    });
    const client = {
      goalsRead: vi
        .fn()
        .mockRejectedValueOnce(refusal)
        .mockResolvedValue(answer()),
    };
    const { container } = render(
      <GoalsCard client={client} topic={TOPIC} vault={VAULT} />,
    );

    await screen.findByText("There is no such topic.");
    expect(container.textContent).toContain("To fix: Name a topic.");

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    await screen.findByText(CHARTER.summary);
    expect(client.goalsRead).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  it("shows a transport failure's message with no fix", async () => {
    const { container } = show(new Error("the server is not there"));

    await screen.findByText("the server is not there");
    expect(container.textContent).not.toContain("To fix");
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });
});

describe("the card's footer", () => {
  it("names the command that checks the failing goals, and has no control that checks", async () => {
    const { client, container } = show(answer());

    await screen.findByText(CHARTER.summary);
    expect(container.textContent).toContain(
      `knotica improve goals check --topic ${TOPIC} --failing --vault ${VAULT}`,
    );
    expect(container.textContent).toContain("A check is billed");
    const buttons = Array.from(container.querySelectorAll("button"));
    expect(buttons.length).toBeGreaterThan(0);
    for (const button of buttons) {
      expect(button.getAttribute("aria-label") ?? "").toMatch(/^Copy /);
      fireEvent.click(button);
    }
    expect(Object.keys(client)).toEqual(["goalsRead"]);
    expect(client.goalsRead).toHaveBeenCalledTimes(1);
  });

  it("leaves the vault out of the command when none is named", async () => {
    const { container } = show(answer(), TOPIC, "");

    await screen.findByText(CHARTER.summary);
    expect(container.textContent).toContain(
      `knotica improve goals check --topic ${TOPIC} --failing`,
    );
    expect(container.textContent).not.toContain("--vault");
  });
});

describe("the Observe stage's mount of the card", () => {
  it("makes exactly one goals read, and no other call than the stage already made", async () => {
    const client = {
      ...clientReading(answer()),
      loopCadenceRead: vi.fn(async () => ({
        topic: TOPIC,
        eval_min_interval_hours: 6,
        eval_window: "",
        eval_num_threads: 4,
        arena_scorer: "heuristic",
      })),
      loopCadence: vi.fn(),
      loopRunEval: vi.fn(),
      diagnosticsRead: vi.fn(async () => ({
        topic: TOPIC,
        generations: [],
        has_more: false,
      })),
    };
    render(
      <ObserveStage
        client={client}
        topic={TOPIC}
        vault={VAULT}
        status={null}
        metrics={null}
      />,
    );

    await screen.findByText(CHARTER.summary);
    expect(client.goalsRead).toHaveBeenCalledTimes(1);
    expect(client.loopCadenceRead).toHaveBeenCalledTimes(1);
    expect(client.diagnosticsRead).toHaveBeenCalledTimes(1);
    expect(client.loopCadence).not.toHaveBeenCalled();
    expect(client.loopRunEval).not.toHaveBeenCalled();
  });
});
