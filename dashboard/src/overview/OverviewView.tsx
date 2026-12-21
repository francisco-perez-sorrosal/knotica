import type { JSX } from "preact";
import { useCallback, useEffect, useRef, useState } from "preact/hooks";

import { CopyBlock } from "../CopyBlock";
import { EmptyState } from "../EmptyState";
import { InfoPopover } from "../InfoPopover";
import type { Mount } from "../lanes/hostCapabilities";
import { startVisibilityPausedPoll } from "../lanes/visibilityPausedPoll";
import type { ToolClient } from "../toolClient";
import { ToolRefusal } from "../toolClientCore";
import { CatalogCard, isCatalogEntry } from "./CatalogCard";
import { MakeDefaultControl, useMakeDefault } from "./MakeDefaultControl";
import { nextReadDelay, OVERVIEW_READ_INTERVAL_MS } from "./overviewSchedule";
import { relativeTime } from "./overviewWords";
import type { OverviewVault, VaultOverview } from "./types";
import { VaultCard } from "./VaultCard";

// The overview level: one read of every configured vault, kept fresh while it
// is shown and the page is visible. `vaultOverview` is the only call it makes
// on its own; `vaultUse` is made only by a person's act on the make-default
// control, and the type says those two are all it can make. This view owns the
// reads, the words about their age, and what a failed one leaves on screen;
// the cards only show data.
export interface OverviewViewProps {
  client: Pick<ToolClient, "vaultOverview" | "vaultUse">;
  mount: Mount;
  /** The address the page was opened on; links keep its connection. */
  base: string;
  /** Hands the parent a function that asks for a read now, as an act that changed the answer needs. */
  onRead?: (readNow: () => void) => void;
}

const CLOCK_TICK_MS = 1_000;
const NEXT_READ = `The next read is in ${OVERVIEW_READ_INTERVAL_MS / 1_000} s.`;
const NOT_CONFIGURED = "NOT_CONFIGURED";
const NOT_CONFIGURED_TITLE = "No knowledge base is configured";
/**
 * The causes for which the setup command is the next act: nothing names a
 * vault yet. A file that cannot be read or parsed is told in its own words,
 * and so is any refusal whose cause this build does not know (or that names
 * none), since what the server said is true whatever happened.
 */
const SETUP_CAUSES: ReadonlySet<string> = new Set(["no_file", "no_vault"]);
const SERVER_HINT =
  "Is the knotica server running? Start it with: knotica mcp --http --port 8765";

interface ReadState {
  answer: VaultOverview | null;
  /** When the answer on screen was read, in ms since the epoch. */
  readAt: number | null;
  failure: Error | null;
  reading: boolean;
}

const NOTHING_READ: ReadState = {
  answer: null,
  readAt: null,
  failure: null,
  reading: false,
};

export function OverviewView({
  client,
  mount,
  base,
  onRead,
}: OverviewViewProps): JSX.Element {
  const { state, now, readNow } = useOverviewRead(client, onRead);
  const { act, make } = useMakeDefault(client, readNow);
  const { answer, failure } = state;
  const defaultNow =
    answer?.vaults.find((vault) => vault.default)?.name ?? null;
  return (
    <main class="pane-main overview-view">
      <p class="overview-meta">{metaText(mount, state, now)}</p>
      {answer ? (
        <>
          <SectionLine count={answer.vaults.filter(isVault).length} />
          {failure ? (
            <p class="overview-alert" role="alert">
              {failedRead(failure, state.readAt ?? now, now)}
            </p>
          ) : null}
          {catalogFirst(answer.vaults).map((vault) =>
            isCatalogEntry(vault) ? (
              <CatalogCard key={vault.name} catalog={vault} now={now} />
            ) : (
              <VaultCard
                key={vault.name}
                vault={vault}
                now={now}
                base={base}
                makeDefault={
                  <MakeDefaultControl
                    vault={vault}
                    defaultNow={defaultNow}
                    act={act}
                    onMake={make}
                  />
                }
              />
            ),
          )}
        </>
      ) : (
        <Unanswered failure={failure} />
      )}
    </main>
  );
}

const isVault = (vault: OverviewVault): boolean => !isCatalogEntry(vault);

/** The catalog's card heads the list wherever the answer holds it; the rest keep their order. */
const catalogFirst = (vaults: OverviewVault[]): OverviewVault[] => [
  ...vaults.filter(isCatalogEntry),
  ...vaults.filter(isVault),
];

/**
 * Reads when shown, then again 10 s after each read settles. A chained
 * timeout, not an interval, so a read is never owed twice; the timer is
 * re-asked of `nextReadDelay` whenever anything it depends on changes, and the
 * visibility poll is both the clock for the age and the edge on which a page
 * that comes back is asked again.
 */
function useOverviewRead(
  client: OverviewViewProps["client"],
  onRead: OverviewViewProps["onRead"],
): { state: ReadState; now: number; readNow: () => void } {
  const [state, setState] = useState(NOTHING_READ);
  const [now, setNow] = useState(Date.now);
  const clientRef = useRef(client);
  const onReadRef = useRef(onRead);
  const readNowRef = useRef(() => {});
  clientRef.current = client;
  onReadRef.current = onRead;

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let settledAt: number | null = null;
    let inFlight = false;
    let forgotten = false;
    let stopped = false;

    const delay = () =>
      nextReadDelay(settledAt, Date.now(), inFlight, !document.hidden);
    const arm = () => {
      clearTimeout(timer);
      const wait = delay();
      timer = wait === null ? undefined : setTimeout(due, wait);
    };
    const due = () => {
      timer = undefined;
      return delay() === 0 ? read() : arm();
    };

    async function read(): Promise<void> {
      inFlight = true;
      forgotten = false;
      setState((was) => ({ ...was, reading: true }));
      try {
        const answer = await clientRef.current.vaultOverview();
        const readAt = Date.now();
        if (!stopped)
          setState({ answer, readAt, failure: null, reading: false });
      } catch (cause) {
        if (!stopped)
          setState((was) => ({
            ...was,
            failure: cause instanceof Error ? cause : new Error(String(cause)),
            reading: false,
          }));
      } finally {
        inFlight = false;
        settledAt = forgotten ? null : Date.now();
        if (!stopped) {
          setNow(Date.now());
          arm();
        }
      }
    }

    // Forgetting the last settled read makes the next one due at once; one
    // already in flight is waited for, and its settling forgets too. An act
    // that ends after the view is gone asks for nothing.
    const readNow = () => {
      if (stopped) return;
      settledAt = null;
      forgotten = true;
      arm();
    };

    // Each tick moves the clock; a page that comes back finds no read armed
    // and asks again. A read already armed is left to fire on its own time.
    const stopPoll = startVisibilityPausedPoll(() => {
      setNow(Date.now());
      if (timer === undefined) arm();
    }, CLOCK_TICK_MS);
    readNowRef.current = readNow;
    onReadRef.current?.(readNow);
    arm();
    return () => {
      stopped = true;
      clearTimeout(timer);
      stopPoll();
    };
  }, []);

  const askedNow = useCallback(() => readNowRef.current(), []);
  return { state, now, readNow: askedNow };
}

const clock = (at: number): string => {
  const time = new Date(at);
  return [time.getHours(), time.getMinutes(), time.getSeconds()]
    .map((part) => String(part).padStart(2, "0"))
    .join(":");
};

const ageOf = (at: number, now: number): string =>
  relativeTime(new Date(at).toISOString(), now);

function metaText(
  mount: Mount,
  { readAt, reading }: ReadState,
  now: number,
): string {
  if (readAt === null) return reading ? `${mount} · reading…` : mount;
  return reading
    ? `${mount} · reading… (last ${clock(readAt)})`
    : `${mount} · read ${clock(readAt)} · ${ageOf(readAt, now)}`;
}

const failedRead = (failure: Error, readAt: number, now: number): string =>
  `The last read failed: ${failure.message.replace(/\.$/, "")}. ` +
  `Showing the read of ${clock(readAt)}, ${ageOf(readAt, now)}. ${NEXT_READ}`;

function SectionLine({ count }: { count: number }): JSX.Element {
  return (
    <p class="overview-section">
      <span class="microlabel">overview</span>
      <span>{`${count} ${count === 1 ? "vault" : "vaults"} configured on this machine`}</span>
      <InfoPopover
        id="overview:section"
        title="Overview"
        ariaLabel="About the overview"
        align="end"
        whatThisIs={
          <>
            Every vault this machine's configuration names, read through{" "}
            <code>vault action=overview</code>. Each topic's score is on its own
            golden set, so two scores are never compared.
          </>
        }
        whatTheStatesMean={
          <>
            <p>unknown: no direction can be told, and the reason says why.</p>
            <p>
              unavailable: the vault or topic could not be read; the others are
              real.
            </p>
          </>
        }
      />
    </p>
  );
}

function Unanswered({ failure }: { failure: Error | null }): JSX.Element {
  if (failure === null)
    return (
      <p class="overview-loading" role="status">
        Reading every configured vault…
      </p>
    );
  if (failure instanceof ToolRefusal && failure.code === NOT_CONFIGURED)
    return <NotConfigured refusal={failure} />;
  return (
    <EmptyState
      icon="state:unknown"
      title="The overview could not be read"
      sentence={failure.message}
    >
      <>
        {failure instanceof ToolRefusal ? null : <p>{SERVER_HINT}</p>}
        <p>{NEXT_READ}</p>
      </>
    </EmptyState>
  );
}

function NotConfigured({ refusal }: { refusal: ToolRefusal }): JSX.Element {
  const { message, fix, cause } = refusal.said;
  if (cause !== undefined && SETUP_CAUSES.has(cause))
    return (
      <EmptyState
        icon="state:unknown"
        title={NOT_CONFIGURED_TITLE}
        sentence="knotica lists the vaults its configuration names, and it names none yet."
      >
        <CopyBlock
          code="/knotica:setup"
          actionLabel="Copy the setup command for Claude"
        />
        <p>
          or run <code>knotica init</code> in a terminal.
        </p>
      </EmptyState>
    );
  return (
    <EmptyState
      icon="state:unknown"
      title={NOT_CONFIGURED_TITLE}
      sentence={message}
    >
      {fix === undefined ? null : <p>{`To fix: ${fix}`}</p>}
    </EmptyState>
  );
}
