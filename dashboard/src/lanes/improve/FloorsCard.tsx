import type { JSX } from "preact";
import { useEffect, useState } from "preact/hooks";

import { CopyBlock } from "../../CopyBlock";
import { EmptyState } from "../../EmptyState";
import type { IconName } from "../../icons";
import { Spinner } from "../../icons";
import {
  floorsSwitchSentence,
  relativeTime,
  spaced,
} from "../../overview/overviewWords";
import type { TopicFloors } from "../../overview/types";
import { SectionCard, type SectionTone } from "../../SectionCard";
import { StateList, type StateListRow } from "../../StateList";
import type { ToolClient } from "../../toolClient";
import { ToolRefusal } from "../../toolClientCore";

/**
 * The gate stage's FLOORS card, and the owner of its one read of
 * `floors_action=read`. It reads when the stage opens on a topic or vault, after
 * a gate cycle and on Retry, and never on a status poll.
 *
 * It is read-only: the switch is a person's to turn, so it is shown and never
 * set. It lists and does not open a verdict; the footer names the command that
 * does.
 */

/** One recorded verdict as the list gives it; a row has one of the two subjects. */
export interface VerdictRow {
  id: string;
  kind: string;
  work_item?: string;
  suggestion_id?: string;
  commit: string;
  judged_at: string;
  outcome: string;
  failed_floors: string[];
  switch: string;
  result: { state: string };
  /** The verdict that replaced this one, or `null` for the one that stands. */
  superseded_by: string | null;
}

export interface FloorsRead {
  topic: string;
  floors: TopicFloors;
  items: VerdictRow[];
  total_count: number;
  has_more: boolean;
  next_cursor: string | null;
  /** Records that could not be read; the others are still listed. */
  skipped: number;
}

type FloorsClient = Pick<ToolClient, "floorsRead">;

type Reading =
  | { kind: "answered"; read: FloorsRead }
  | { kind: "failed"; message: string; fix?: string };

/** A reading belongs to the topic and vault it was taken on. */
type Scoped = Reading & { topic: string; vault: string };

const ROWS_SHOWN = 10;

const LOADING = "Reading the verdicts";
const EMPTY_SENTENCE =
  "No candidate has been judged yet. The gate judges the next work or source it takes up.";

const OUTCOME_LOOK = new Map<string, { icon: IconName; tone: SectionTone }>([
  ["failed", { icon: "state:blocked", tone: "bad" }],
  ["doubtful", { icon: "state:unknown", tone: "warn" }],
  ["passed", { icon: "state:complete", tone: "good" }],
  ["not_applicable", { icon: "state:pending", tone: "neutral" }],
]);

export function FloorsCard({
  client,
  topic,
  vault,
  gateCycles,
}: {
  client: FloorsClient | null;
  topic: string;
  vault: string;
  /** How many gate cycles have run here: each one may have recorded a verdict. */
  gateCycles: number;
}): JSX.Element {
  const [scoped, setScoped] = useState<Scoped | null>(null);
  const [retries, setRetries] = useState(0);

  useEffect(() => {
    if (!client) return;
    let cancelled = false;
    const keep = (reading: Reading): void => {
      if (!cancelled) setScoped({ topic, vault, ...reading });
    };
    client.floorsRead(topic, vault, ROWS_SHOWN).then(
      (read) => keep({ kind: "answered", read }),
      (error: unknown) => keep(failure(error)),
    );
    return () => {
      cancelled = true;
    };
  }, [client, topic, vault, gateCycles, retries]);

  // Derived in render, so one topic's verdicts never show under another.
  const reading =
    scoped && scoped.topic === topic && scoped.vault === vault ? scoped : null;

  const retry = (): void => {
    setScoped(null);
    setRetries((count) => count + 1);
  };

  return (
    <SectionCard
      title="FLOORS"
      icon="stage:gate"
      headerActions={<HeaderWords reading={reading} />}
      footer={
        reading?.kind === "answered" && reading.read.items.length > 0 ? (
          <Footer read={reading.read} vault={vault} />
        ) : undefined
      }
    >
      <Body reading={reading} onRetry={retry} />
    </SectionCard>
  );
}

function failure(error: unknown): Reading {
  if (error instanceof ToolRefusal) return { kind: "failed", ...error.said };
  const message = error instanceof Error ? error.message : String(error);
  return { kind: "failed", message };
}

function HeaderWords({ reading }: { reading: Reading | null }): JSX.Element {
  if (reading === null) return <Spinner />;
  return (
    <span class="muted">
      {reading.kind === "failed"
        ? "unread"
        : `switch ${spaced(reading.read.floors.switch)}`}
    </span>
  );
}

function Body({
  reading,
  onRetry,
}: {
  reading: Reading | null;
  onRetry: () => void;
}): JSX.Element {
  if (reading === null) {
    return (
      <p class="muted" role="status">
        {LOADING}
      </p>
    );
  }
  if (reading.kind === "failed") {
    return (
      <EmptyState
        icon="state:blocked"
        title="Verdicts could not be read"
        sentence={reading.message}
        action={
          <button type="button" onClick={onRetry}>
            Retry
          </button>
        }
      >
        {reading.fix === undefined ? null : <p>{`To fix: ${reading.fix}`}</p>}
      </EmptyState>
    );
  }
  return <Verdicts read={reading.read} />;
}

function Verdicts({ read }: { read: FloorsRead }): JSX.Element {
  const { items, skipped } = read;
  if (items.length === 0 && skipped === 0) {
    return <p class="muted">{EMPTY_SENTENCE}</p>;
  }
  const sentence = floorsSwitchSentence(read.floors.switch);
  const now = Date.now();
  return (
    <>
      {sentence === null ? null : <p class="muted">{sentence}</p>}
      <StateList
        label="Verdicts"
        rows={items.map((item) => verdictRow(item, now))}
      />
      {skipped > 0 ? (
        <p class="muted">
          {`${skipped} ${skipped === 1 ? "record" : "records"} could not be read`}
        </p>
      ) : null}
    </>
  );
}

function verdictRow(item: VerdictRow, now: number): StateListRow {
  const outcome = spaced(item.outcome);
  const look = OUTCOME_LOOK.get(item.outcome);
  // A replaced verdict stays `waiting` for good, so that word would mislead.
  const result =
    item.superseded_by !== null && item.result.state === "waiting"
      ? "judged again"
      : spaced(item.result.state);
  const failed = item.failed_floors.map(spaced).join(", ");
  return {
    id: item.id,
    state: item.outcome,
    icon: look?.icon ?? "state:unknown",
    name: (
      <>
        {`${spaced(item.kind)} ${item.work_item ?? item.suggestion_id ?? ""}`}
        {failed ? <span class="muted">{` · ${failed}`}</span> : null}
      </>
    ),
    stateLabel: outcome,
    tone: look?.tone ?? "neutral",
    value: `${result} · ${relativeTime(item.judged_at, now)}`,
  };
}

function Footer({
  read,
  vault,
}: {
  read: FloorsRead;
  vault: string;
}): JSX.Element {
  const scope = vault === "" ? "" : ` --vault ${vault}`;
  const newest = read.items[0]!.id;
  return (
    <>
      <p class="muted">{`Showing ${read.items.length} of ${read.total_count}.`}</p>
      <CopyBlock
        code={`knotica improve floors --topic ${read.topic}${scope} --verdict ${newest}`}
      />
    </>
  );
}
