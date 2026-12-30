import type { JSX } from "preact";

import { Icon } from "../icons";
import { levelAddress } from "../paneRouting";
import { TermHint } from "../TermHint";
import { ActivityHint, type ReadActivity } from "./ActivityHint";
import {
  ACTIVITY_WORDS,
  autonomyWords,
  floorsWords,
  goalsWords,
  inFlightWords,
  relativeTime,
  scoreHint,
  scoreWords,
  signalWords,
  topicReasonWords,
  trendHint,
  trendWords,
} from "./overviewWords";
import type {
  ActivityKind,
  GoalsSummary,
  OverviewActivity,
  OverviewTopic,
  OverviewTopicRead,
  Signal,
  TopicFloors,
  Trend,
  WorkInFlight,
} from "./types";

// A table of scores, never a ranking: no bar, no sort, no colour by value.
// Every state is said in words; colour and shape only repeat them.

export interface TopicTableProps {
  vault: string;
  topics: OverviewTopic[];
  /** Ms since the epoch, passed in so the table reads no clock. */
  now: number;
  /** The address the page was opened on; a topic's link keeps its connection. */
  base: string;
}

const COLUMNS = [
  "autonomy",
  "score",
  "trend",
  "goals",
  "in flight",
  "floors",
  "last activity",
  "needs you",
] as const;

// A person's or an agent's commit says more than a gate's or the loop's, so
// the cell names the newest of the first pair and falls back to the rest.
const ACTED: readonly ActivityKind[] = ["human", "agent"];
const OTHERS: readonly ActivityKind[] = ["gate", "policy", "unattributed"];

export function TopicTable({
  vault,
  topics,
  now,
  base,
}: TopicTableProps): JSX.Element {
  const href = (topic: string) =>
    levelAddress(
      {
        kind: "vault",
        vault,
        topic,
        anchor: { lane: "improve", stage: "observe" },
      },
      base,
    );
  return (
    <table class="topic-table">
      <caption>
        {`Topics of ${vault}. Each score is on its topic's own golden set; scores of two topics are not comparable.`}
      </caption>
      <thead>
        <tr>
          <th scope="col">topic</th>
          {COLUMNS.map((name) => (
            <th scope="col" key={name}>
              {name}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {topics.map((topic) =>
          topic.status === "read" ? (
            <ReadRow
              key={topic.name}
              vault={vault}
              topic={topic}
              href={href(topic.name)}
              now={now}
            />
          ) : (
            <tr key={topic.name}>
              <th scope="row">{topic.name}</th>
              <td colSpan={COLUMNS.length} class="topic-hole">
                {topicReasonWords(topic.reason)}
              </td>
            </tr>
          ),
        )}
      </tbody>
    </table>
  );
}

function ReadRow({
  vault,
  topic,
  href,
  now,
}: Pick<TopicTableProps, "vault" | "now"> & {
  topic: OverviewTopicRead;
  href: string;
}): JSX.Element {
  const id = (part: string) => `overview:${vault}:${topic.name}:${part}`;
  return (
    <tr>
      <th scope="row">
        <a href={href}>{topic.name}</a>
      </th>
      <td data-label="autonomy">
        <AutonomyCell autonomy={topic.autonomy} />
      </td>
      <td data-label="score" class="topic-score">
        <Worded
          id={id("score")}
          title="Score"
          words={scoreWords(topic.score, topic.band)}
          hint={scoreHint(topic.score, topic.band)}
        />
      </td>
      <td data-label="trend">
        <TrendCell id={id("trend")} trend={topic.trend} />
      </td>
      <td data-label="goals">
        <GoalsCell id={id("goals")} goals={topic.goals} />
      </td>
      <td data-label="in flight">
        <InFlightCell id={id("in-flight")} counts={topic.work_in_flight} />
      </td>
      <td data-label="floors">
        <FloorsCell id={id("floors")} floors={topic.floors} />
      </td>
      <td data-label="last activity">
        {lastActivity(id("activity"), topic.last_activity, now)}
      </td>
      <td data-label="needs you">
        <SignalList signals={topic.signals} />
      </td>
    </tr>
  );
}

function AutonomyCell({ autonomy }: { autonomy: string | undefined }) {
  const { text, tone } = autonomyWords(autonomy);
  return <span data-tone={tone}>{text}</span>;
}

function GoalsCell({
  id,
  goals,
}: {
  id: string;
  goals: GoalsSummary | undefined;
}) {
  // A server that predates the field says nothing, so nothing is claimed.
  if (goals === undefined) return <span data-tone="muted">—</span>;
  const { text, tone, hint } = goalsWords(goals, "cell");
  return (
    <span data-tone={tone}>
      <Worded id={id} title="Goals" words={text} hint={hint} />
    </span>
  );
}

function InFlightCell({
  id,
  counts,
}: {
  id: string;
  counts: WorkInFlight | null | undefined;
}) {
  const { text, tone, hint } = inFlightWords(counts);
  return (
    <span data-tone={tone}>
      <Worded id={id} title="In flight" words={text} hint={hint} />
    </span>
  );
}

function FloorsCell({
  id,
  floors,
}: {
  id: string;
  floors: TopicFloors | undefined;
}) {
  if (floors === undefined) return <span data-tone="muted">—</span>;
  const { text, tone, hint } = floorsWords(floors);
  return (
    <span data-tone={tone}>
      <Worded id={id} title="Floors" words={text} hint={hint} />
    </span>
  );
}

/** Words that are their own term when a sentence explains them, plain when not. */
function Worded({
  id,
  title,
  words,
  hint,
}: {
  id: string;
  title: string;
  words: string;
  hint: string | null;
}): JSX.Element | string {
  if (hint === null) return words;
  return <TermHint id={id} term={words} title={title} body={hint} />;
}

function TrendCell({ id, trend }: { id: string; trend: Trend }) {
  const { arrow, text, tone } = trendWords(trend);
  return (
    <span class="topic-trend" data-tone={tone}>
      {arrow === null ? (
        <Icon name="state:unknown" />
      ) : (
        <span aria-hidden="true">{arrow}</span>
      )}
      <Worded id={id} title="Trend" words={text} hint={trendHint(trend)} />
    </span>
  );
}

type Stamped = readonly [kind: ActivityKind, iso: string];

function newestOf(
  activity: ReadActivity,
  kinds: readonly ActivityKind[],
): Stamped | null {
  const stamped = kinds.flatMap((kind): Stamped[] => {
    const iso = activity[kind];
    return iso === null ? [] : [[kind, iso]];
  });
  stamped.sort((a, b) => Date.parse(b[1]) - Date.parse(a[1]));
  return stamped[0] ?? null;
}

function lastActivity(
  id: string,
  activity: OverviewActivity,
  now: number,
): JSX.Element {
  if (activity.status === "unavailable")
    return <span data-tone="neutral">history unreadable</span>;
  return (
    <>
      {newestCommit(activity, now)} <ActivityHint id={id} activity={activity} />
    </>
  );
}

function newestCommit(activity: ReadActivity, now: number): JSX.Element {
  const found = newestOf(activity, ACTED) ?? newestOf(activity, OTHERS);
  if (found === null) return <span data-tone="muted">no commit yet</span>;
  const [kind, iso] = found;
  const words = `${ACTIVITY_WORDS[kind]} ${relativeTime(iso, now)}`;
  return <time dateTime={iso}>{words}</time>;
}

function SignalList({ signals }: { signals: Signal[] }) {
  if (signals.length === 0) return <span data-tone="muted">nothing</span>;
  return (
    <ul class="topic-signals">
      {signals.map((signal) => {
        const { text, icon, tone } = signalWords(signal);
        return (
          <li key={signal.kind} data-tone={tone}>
            <Icon name={icon} />
            <span class="sr-only">{`${signal.urgency}: `}</span>
            {text}
          </li>
        );
      })}
    </ul>
  );
}
