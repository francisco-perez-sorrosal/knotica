import type { JSX } from "preact";

import { Icon } from "../icons";
import { levelAddress } from "../paneRouting";
import { TermHint } from "../TermHint";
import { ActivityHint, type ReadActivity } from "./ActivityHint";
import {
  ACTIVITY_ORDER,
  ACTIVITY_WORDS,
  managedWords,
  relativeTime,
  VAULT_HOLE_FIX,
  vaultReasonWords,
  type WordTone,
} from "./overviewWords";
import { TopicTable } from "./TopicTable";
import type {
  OverviewActivity,
  OverviewAttention,
  OverviewVault,
} from "./types";

// One vault, as the server read it. It takes data and a slot and calls nothing;
// its border tone only repeats the attention line's words.

export interface VaultCardProps {
  vault: OverviewVault;
  /** Ms since the epoch, passed in so the card reads no clock. */
  now: number;
  /** The address the page was opened on; links keep its connection. */
  base: string;
  /** The make-default control, built and owned by the parent. */
  makeDefault?: JSX.Element;
}

export function VaultCard({
  vault,
  now,
  base,
  makeDefault,
}: VaultCardProps): JSX.Element {
  const headingId = `vault-card-${vault.name}`;
  const lanes = levelAddress(
    {
      kind: "vault",
      vault: vault.name,
      topic: null,
      anchor: { lane: "home", stage: null },
    },
    base,
  );
  const managed = managedWords(
    vault.managed,
    vault.status === "read" ? vault.managed_reason : undefined,
    vault.name,
  );
  return (
    <section
      class="vault-card"
      aria-labelledby={headingId}
      data-tone={
        vault.status === "read" ? attentionTone(vault.attention) : "neutral"
      }
      data-default={vault.default ? "true" : undefined}
    >
      <header class="vault-card-head">
        <h2 id={headingId}>
          {vault.status === "read" ? (
            <a href={lanes}>{vault.name}</a>
          ) : (
            vault.name
          )}
        </h2>
        {vault.default ? <span class="vault-card-mark">default</span> : null}
        <span class="vault-card-managed" data-tone={managed.tone}>
          {managed.sentence === null ? (
            managed.text
          ) : (
            <TermHint
              id={`overview:${vault.name}:managed`}
              term={managed.text}
              title="Managed"
              body={managed.sentence}
            />
          )}
        </span>
        {makeDefault}
      </header>
      {vault.status === "read" ? (
        <div class="vault-card-body">
          <AttentionLine attention={vault.attention} />
          <ActivityLine
            id={`overview:${vault.name}:activity`}
            activity={vault.last_activity}
            now={now}
          />
          {vault.topics.length === 0 ? (
            <p class="vault-card-empty">
              No topics yet. Open it to create one.
            </p>
          ) : (
            <TopicTable
              vault={vault.name}
              topics={vault.topics}
              now={now}
              base={base}
            />
          )}
        </div>
      ) : vault.status === "unavailable" ? (
        <p class="vault-card-hole">
          <Icon name="state:unknown" /> {vaultReasonWords(vault.reason)}{" "}
          <span class="vault-card-fix">{VAULT_HOLE_FIX}</span>
        </p>
      ) : null}
    </section>
  );
}

// The most urgent row sets it; nothing waiting sets none, which is not "good".
function attentionTone(rows: OverviewAttention): WordTone | undefined {
  if (rows.blocked > 0) return "bad";
  if (rows.waiting > 0) return "warn";
  return rows.running > 0 ? "running" : undefined;
}

/** Keyed items on one line, set apart by a dot. */
const dotted = (items: JSX.Element[]): (JSX.Element | string)[] =>
  items.flatMap((item, index) => (index === 0 ? [item] : [" · ", item]));

// The glyph repeats the word beside it, so a screen reader skips it.
const Glyph = ({ mark }: { mark: string }) => (
  <span aria-hidden="true">{`${mark} `}</span>
);

function AttentionLine({
  attention,
}: {
  attention: OverviewAttention;
}): JSX.Element {
  const { blocked, waiting, running } = attention;
  const runner = running === 1 ? "runner" : `${running} runners`;
  return (
    <p class="vault-attention">
      <Glyph mark="▲" />
      {`${blocked} blocked · `}
      <Glyph mark="◌" />
      {`${waiting} waiting · `}
      {running === 0 ? (
        "no runner"
      ) : (
        <>
          <Glyph mark="▶" />
          {`${runner} running`}
        </>
      )}
    </p>
  );
}

// Newest first. Each kind keeps its own word: the gate's and the loop's
// commits are never folded into a person's or an agent's.
const told = (activity: ReadActivity, now: number): JSX.Element[] =>
  ACTIVITY_ORDER.flatMap((kind) => {
    const iso = activity[kind];
    return iso === null ? [] : [{ kind, iso }];
  })
    .sort((a, b) => Date.parse(b.iso) - Date.parse(a.iso))
    .map(({ kind, iso }) => (
      <time key={kind} dateTime={iso}>
        {`${ACTIVITY_WORDS[kind]} ${relativeTime(iso, now)}`}
      </time>
    ));

function ActivityLine({
  id,
  activity,
  now,
}: {
  id: string;
  activity: OverviewActivity;
  now: number;
}): JSX.Element {
  const line = (words: JSX.Element | (JSX.Element | string)[]) => (
    <p class="vault-activity-line">
      <span class="microlabel">last activity</span> {words}
    </p>
  );
  if (activity.status === "unavailable")
    return line(<span data-tone="neutral">history unreadable</span>);
  const times = told(activity, now);
  return line(
    <>
      {times.length === 0 ? (
        <span data-tone="muted">no commit yet</span>
      ) : (
        dotted(times)
      )}{" "}
      <ActivityHint id={id} activity={activity} />
    </>,
  );
}
