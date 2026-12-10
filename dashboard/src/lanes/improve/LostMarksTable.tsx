import type { JSX } from "preact";
import { useEffect, useRef } from "preact/hooks";

import { TermHint } from "../../TermHint";
import type {
  Cause,
  DiagnosedGeneration,
  GenerationDiagnosis,
  SkippedGeneration,
  SkipReason,
} from "./types";
import { CAUSES } from "./types";

/**
 * The table of lost marks by cause: one row per generation, in the order
 * given (the window arrives oldest first, and the golden-set mark depends on
 * that order, so nothing here re-sorts). It reads nothing: the card that owns
 * the read passes the window's `generations`.
 *
 * Every text uses `--text`, `--heading` or `--muted`; the cause tokens only
 * ever fill the bar and the swatches (`themeContrast.test.ts` holds both).
 */

const ROWS_BEFORE_SCROLL = 24;
const PERCENT = 100;
const CAUSE_COLUMN_COUNT = CAUSES.length;
/** Every column after the generation's own: recall .. the four shares. */
const COLUMNS_AFTER_GENERATION = 8;

const CAPTION =
  "One row per evaluated generation, oldest first. Shares are of the questions that lost marks (answer or citation score below 1). About 1 question in 5 changes score between two runs of an unchanged topic, so a move of one or two questions is noise; recall comes from search alone.";
const SINGLE_GENERATION_NOTE = "One generation so far: nothing to compare yet.";

const SKIP_GLOSS: Record<SkipReason, string> = {
  manifest_unreadable: "its manifest cannot be read",
  no_trace: "its manifest holds no retrieval trace",
  commit_unavailable: "its commit is not in this vault",
  golden_set_unavailable: "its golden set cannot be read",
};

const HINT_TITLE = "Lost marks by cause";
const HINTS = {
  recall:
    "For each question that cites a page, the share of its cited pages found anywhere in the retrieval trace, averaged. Search calls no model, so this does not carry the judge's noise.",
  missed:
    "Questions that missed a cited page and still kept full marks. They lower recall but are not a cause.",
  lost: "A question lost marks when its answer score or its citation score is below 1. About 1 in 5 questions changes score between two runs of an unchanged topic.",
} as const;
const CAUSE_HINTS: Record<Cause, string> = {
  knowledge_absent:
    "None of the pages the reference answer cites existed at the commit this generation evaluated. Ingesting more is the fix.",
  not_retrieved:
    "A cited page existed but none was in the trace. This includes a page pushed out by newer pages.",
  synthesis_wrong:
    "At least one cited page was retrieved and the answer or its citations still lost marks.",
  unclassified:
    "The question cites no page, or has no reference answer in the golden set it was scored on.",
};

/** An identifier read as words: `synthesis_wrong` is `synthesis wrong`. */
function label(identifier: string): string {
  return identifier.replaceAll("_", " ");
}

/**
 * The generations whose golden set differs from the nearest diagnosed one
 * before them. A skipped entry holds no digest, so it neither marks nor
 * resets the comparison, and the first diagnosed entry is never marked.
 */
function newGoldenSetGenerations(
  generations: GenerationDiagnosis[],
): ReadonlySet<number> {
  const marked = new Set<number>();
  let previousDigest: string | null = null;
  for (const entry of generations) {
    if (entry.status !== "diagnosed") continue;
    if (previousDigest !== null && entry.dataset_sha256 !== previousDigest) {
      marked.add(entry.generation);
    }
    previousDigest = entry.dataset_sha256;
  }
  return marked;
}

export function LostMarksTable({
  generations,
}: {
  generations: GenerationDiagnosis[];
}): JSX.Element {
  const marked = newGoldenSetGenerations(generations);
  const overflows = generations.length > ROWS_BEFORE_SCROLL;
  const scrollRef = useRef<HTMLDivElement>(null);

  // Newest row into view when data arrives, by scrolling the container: it
  // never moves focus, and never scrolls the page the way `scrollIntoView` does.
  useEffect(() => {
    const container = scrollRef.current;
    if (overflows && container !== null) {
      container.scrollTop = container.scrollHeight;
    }
  }, [generations, overflows]);

  return (
    <div
      class="lost-marks-scroll"
      role="region"
      aria-label="Lost marks by cause, by generation"
      tabIndex={overflows ? 0 : undefined}
      ref={scrollRef}
    >
      <table class="lost-marks-table">
        <caption class="muted">
          {generations.length === 1
            ? `${CAPTION} ${SINGLE_GENERATION_NOTE}`
            : CAPTION}
        </caption>
        <LostMarksHead />
        <tbody>
          {generations.map((entry) =>
            entry.status === "diagnosed" ? (
              <DiagnosedRow
                key={entry.generation}
                entry={entry}
                isNewGoldenSet={marked.has(entry.generation)}
              />
            ) : (
              <SkippedRow key={entry.generation} entry={entry} />
            ),
          )}
        </tbody>
      </table>
    </div>
  );
}

function hint(id: string, term: string, body: string, end = false) {
  return (
    <TermHint
      id={`improve:observe:lost-marks:${id}`}
      term={term}
      title={HINT_TITLE}
      body={body}
      align={end ? "end" : "start"}
    />
  );
}

/** The four cause headers are the legend: a swatch, then the hinted label. */
function LostMarksHead(): JSX.Element {
  return (
    <thead>
      <tr>
        <th scope="col">gen</th>
        <th scope="col">{hint("recall", "recall", HINTS.recall)}</th>
        <th scope="col">
          {hint("missed", "missed without loss", HINTS.missed)}
        </th>
        <th scope="col" class="lost-marks-loss-start">
          {hint("lost", "lost", HINTS.lost)}
        </th>
        <th scope="col">questions that lost marks</th>
        {CAUSES.map((cause) => (
          <th scope="col" key={cause}>
            <span
              class="lost-marks-swatch"
              data-cause={cause}
              aria-hidden="true"
            />
            {hint(cause, label(cause), CAUSE_HINTS[cause], true)}
          </th>
        ))}
      </tr>
    </thead>
  );
}

function RowHeader({
  generation,
  isNewGoldenSet,
}: {
  generation: number;
  isNewGoldenSet: boolean;
}): JSX.Element {
  return (
    <th scope="row">
      {generation}
      {isNewGoldenSet ? <span class="chip">new golden set</span> : null}
    </th>
  );
}

function DiagnosedRow({
  entry,
  isNewGoldenSet,
}: {
  entry: DiagnosedGeneration;
  isNewGoldenSet: boolean;
}): JSX.Element {
  const { shares } = entry;
  return (
    <tr
      data-generation={entry.generation}
      data-status="diagnosed"
      data-new-golden-set={isNewGoldenSet ? "true" : undefined}
    >
      <RowHeader
        generation={entry.generation}
        isNewGoldenSet={isNewGoldenSet}
      />
      <td>{entry.recall === null ? "—" : entry.recall.toFixed(3)}</td>
      <td class="muted">{entry.missed_without_loss}</td>
      <td class="lost-marks-loss-start">
        {entry.lost_marks}/{entry.questions}
      </td>
      <td>
        <Bar entry={entry} />
      </td>
      {shares === null ? (
        <td colSpan={CAUSE_COLUMN_COUNT} class="muted">
          no lost marks
        </td>
      ) : (
        CAUSES.map((cause) => (
          <td key={cause}>{Math.round(shares[cause] * PERCENT)}%</td>
        ))
      )}
    </tr>
  );
}

/** Its track is all the questions, so one lost question stays one question wide. */
function Bar({ entry }: { entry: DiagnosedGeneration }): JSX.Element {
  return (
    <div class="lost-marks-track" aria-hidden="true">
      {CAUSES.filter((cause) => entry.causes[cause] > 0).map((cause) => (
        <span
          key={cause}
          class="lost-marks-seg"
          data-cause={cause}
          aria-hidden="true"
          style={{
            width: `${(entry.causes[cause] / entry.questions) * PERCENT}%`,
          }}
        />
      ))}
    </div>
  );
}

function SkippedRow({ entry }: { entry: SkippedGeneration }): JSX.Element {
  return (
    <tr data-generation={entry.generation} data-status="skipped">
      <RowHeader generation={entry.generation} isNewGoldenSet={false} />
      <td colSpan={COLUMNS_AFTER_GENERATION} class="muted">
        skipped: {entry.reason} — {SKIP_GLOSS[entry.reason]}
      </td>
    </tr>
  );
}
