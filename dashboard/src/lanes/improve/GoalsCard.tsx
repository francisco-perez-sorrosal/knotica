import type { JSX } from "preact";
import { useEffect, useState } from "preact/hooks";

import { CopyBlock } from "../../CopyBlock";
import { EmptyState } from "../../EmptyState";
import { Spinner } from "../../icons";
import { goalsWords } from "../../overview/overviewWords";
import { SectionCard } from "../../SectionCard";
import { StateList, type StateListRow } from "../../StateList";
import type { ToolClient } from "../../toolClient";
import { ToolRefusal } from "../../toolClientCore";
import {
  checksHint,
  type GoalItem,
  type GoalsCharter,
  type GoalsRead,
  goalStateWords,
  siblingWords,
} from "./goalsWords";

/**
 * The observe stage's GOALS card, and the owner of its one read of
 * `goals.read`. It reads when it opens on a topic or vault (again on a change
 * of either, and on Retry) and never otherwise: a status poll or a rerender
 * re-draws it without reading.
 *
 * It is read-only. A check bills, so the footer names the command that runs
 * one and the card holds no control that does.
 */

type GoalsClient = Pick<ToolClient, "goalsRead">;

type Reading =
  | { kind: "answered"; read: GoalsRead }
  | { kind: "failed"; message: string; fix?: string };

/** A reading belongs to the topic and vault it was taken on. */
type Scoped = Reading & { topic: string; vault: string };

/** The most goals one read asks for: the server's own ceiling. */
const GOALS_PAGE = 50;

const LOADING = "Reading goals…";
const EMPTY_TITLE = "No goals yet";
const EMPTY_SENTENCE =
  "A topic's goals are drafted with its owner; each closes only when a check answers it through query, citing its source.";
const NONE_APPROVED_SENTENCE =
  "The charter is set and no goal is approved yet.";
const BILLING_NOTE =
  "A check is billed: it makes one query call for each goal. Run the failing ones from a terminal:";

export function GoalsCard({
  client,
  topic,
  vault,
}: {
  client: GoalsClient | null;
  topic: string;
  vault: string;
}): JSX.Element {
  const [scoped, setScoped] = useState<Scoped | null>(null);
  // A trigger, not a value the read uses: Retry asks for another read.
  const [readTick, setReadTick] = useState(0);

  useEffect(() => {
    if (!client) return;
    let cancelled = false;
    const keep = (reading: Reading): void => {
      if (!cancelled) setScoped({ topic, vault, ...reading });
    };
    client.goalsRead(topic, vault, GOALS_PAGE).then(
      (read) => keep({ kind: "answered", read }),
      (error: unknown) => keep(failure(error)),
    );
    return () => {
      cancelled = true;
    };
  }, [client, topic, vault, readTick]);

  // Derived in render, not reset in an effect: the previous topic's goals
  // would otherwise flash under the new one until the effect ran.
  const reading =
    scoped && scoped.topic === topic && scoped.vault === vault ? scoped : null;

  const retry = (): void => {
    setScoped(null);
    setReadTick((tick) => tick + 1);
  };

  return (
    <SectionCard
      title="GOALS"
      icon="stage:observe"
      headerActions={<HeaderWords reading={reading} />}
      footer={<CheckRoute topic={topic} vault={vault} />}
    >
      <Body reading={reading} topic={topic} vault={vault} onRetry={retry} />
    </SectionCard>
  );
}

function failure(error: unknown): Reading {
  if (error instanceof ToolRefusal) {
    const { message, fix } = error.said;
    return fix === undefined
      ? { kind: "failed", message }
      : { kind: "failed", message, fix };
  }
  return {
    kind: "failed",
    message: error instanceof Error ? error.message : String(error),
  };
}

function HeaderWords({ reading }: { reading: Reading | null }): JSX.Element {
  if (reading === null) return <Spinner />;
  if (reading.kind === "failed") return <span class="muted">unread</span>;
  return (
    <span class="muted">{goalsWords(reading.read.goals, "stat").text}</span>
  );
}

function Body({
  reading,
  topic,
  vault,
  onRetry,
}: {
  reading: Reading | null;
  topic: string;
  vault: string;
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
        title="Goals could not be read"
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
  return (
    <Answer read={reading.read} charterCommand={charterCommand(topic, vault)} />
  );
}

function Answer({
  read,
  charterCommand,
}: {
  read: GoalsRead;
  charterCommand: string;
}): JSX.Element {
  const { goals } = read;
  if (goals.state === "absent") {
    return (
      <EmptyState
        icon="state:unknown"
        title={EMPTY_TITLE}
        sentence={EMPTY_SENTENCE}
        action={<CopyBlock code={charterCommand} />}
      />
    );
  }
  if (goals.state === "none_approved") {
    return (
      <>
        <Charter charter={read.charter} />
        <p class="muted">{NONE_APPROVED_SENTENCE}</p>
        <CopyBlock code={charterCommand} />
      </>
    );
  }
  if (goals.state === "counted") {
    return (
      <>
        <Charter charter={read.charter} />
        <StateList label="Goals" rows={read.items.map(goalRow)} />
        {read.has_more ? <MoreNote read={read} /> : null}
      </>
    );
  }
  // An unreadable record says why; a state this build does not know says itself.
  return (
    <p class="muted">
      {goalsWords(goals, "stat").hint ?? goalsWords(goals, "stat").text}
    </p>
  );
}

function Charter({ charter }: { charter: GoalsCharter }): JSX.Element | null {
  if (charter.state !== "set") return null;
  return (
    <>
      <p>{charter.summary}</p>
      <details>
        <summary>Covers and leaves out</summary>
        <p class="muted">Covers</p>
        <ul>
          {charter.covers.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
        <p class="muted">Leaves out</p>
        <ul>
          {charter.leaves_out.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </details>
    </>
  );
}

function goalRow(goal: GoalItem): StateListRow {
  const words = goalStateWords(goal);
  const sibling = siblingWords(goal);
  return {
    id: goal.id,
    state: words.text,
    icon: "stage:observe",
    name: (
      <>
        {`${goal.rank}  ${goal.question}`}
        <br />
        <span class="muted">{goal.must_cite.join(", ")}</span>
        {sibling === null ? null : (
          <>
            <br />
            <span class="muted">{sibling}</span>
          </>
        )}
      </>
    ),
    stateLabel: words.text,
    tone: words.tone,
    value: checksHint(goal),
  };
}

function MoreNote({ read }: { read: GoalsRead }): JSX.Element {
  return (
    <p class="muted">
      {`${read.items.length} of ${read.total_count} goals shown. The rest are in knotica improve goals.`}
    </p>
  );
}

function CheckRoute({
  topic,
  vault,
}: {
  topic: string;
  vault: string;
}): JSX.Element {
  const scope = vault === "" ? "" : ` --vault ${vault}`;
  return (
    <>
      <p class="muted">{BILLING_NOTE}</p>
      <CopyBlock
        code={`knotica improve goals check --topic ${topic} --failing${scope}`}
      />
    </>
  );
}

function charterCommand(topic: string, vault: string): string {
  return vault === ""
    ? `/knotica:charter ${topic}`
    : `/knotica:charter ${topic} ${vault}`;
}
