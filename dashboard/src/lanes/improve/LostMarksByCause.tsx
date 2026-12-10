import type { JSX } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";

import type { ToolClient } from "../../toolClient";
import { LostMarksTable } from "./LostMarksTable";
import type { DiagnosticsWindow } from "./types";

/**
 * The body of the observe stage's `Lost marks by cause` card, and the owner of
 * its one read of `diagnostics_read` (always the default window: no `limit`).
 *
 * It reads at two moments and no other: when it opens on a topic (again on a
 * topic or vault change), and each time the topic's newest generation rises
 * from a known value. A status poll, a theme flip or a disclosure re-renders
 * it without reading. The read is keyed on `readTick`, which only a rise
 * increments, so that rule lives in one comparison rather than in the
 * effect's dependencies.
 */

type LostMarksClient = Pick<ToolClient, "diagnosticsRead">;

type Reading =
  | { kind: "answered"; window: DiagnosticsWindow }
  | { kind: "failed"; message: string };

/** A reading, or a mark, belongs to the topic and vault it was taken on. */
interface Scope {
  topic: string;
  vault: string;
}

const LOADING = "Reading lost marks by cause…";
const EMPTY =
  "no evaluation recorded for this topic yet — run one from EVAL RUN above, and its lost marks appear here.";

export function LostMarksByCause({
  client,
  topic,
  vault,
  newestGeneration,
}: {
  client: LostMarksClient | null;
  topic: string;
  vault: string;
  /** The topic's newest evaluated generation; `null` while unknown. */
  newestGeneration: number | null;
}): JSX.Element {
  const [readTick, setReadTick] = useState(0);
  const [scoped, setScoped] = useState<(Scope & Reading) | null>(null);
  const mark = useRef<Scope & { generation: number | null }>({
    topic,
    vault,
    generation: null,
  });

  useEffect(() => {
    const previous = mark.current;
    const known = sameScope(previous, { topic, vault })
      ? previous.generation
      : null;
    mark.current = {
      topic,
      vault,
      generation: newestGeneration ?? known,
    };
    if (known !== null && newestGeneration !== null && newestGeneration > known)
      setReadTick((tick) => tick + 1);
  }, [topic, vault, newestGeneration]);

  // `readTick` is a trigger, not a value the read uses: a rise asks for it.
  useEffect(() => {
    if (!client) return;
    let cancelled = false;
    const keep = (reading: Reading): void => {
      if (!cancelled) setScoped({ topic, vault, ...reading });
    };
    client.diagnosticsRead(topic, vault).then(
      (answer) => keep({ kind: "answered", window: answer }),
      (error: unknown) =>
        keep({
          kind: "failed",
          message: error instanceof Error ? error.message : String(error),
        }),
    );
    return () => {
      cancelled = true;
    };
  }, [client, topic, vault, readTick]);

  // Derived in render, not reset in an effect: an effect runs after paint, so
  // the previous topic's rows would flash under the new one.
  const reading = scoped && sameScope(scoped, { topic, vault }) ? scoped : null;
  return <LostMarksState reading={reading} />;
}

function LostMarksState({ reading }: { reading: Reading | null }): JSX.Element {
  if (reading === null) {
    return (
      <p class="muted lost-marks-state" role="status">
        {LOADING}
      </p>
    );
  }
  if (reading.kind === "failed") {
    // The client has already joined the envelope's message and its fix as
    // `<message> To fix: <fix>`. No retry: the next opening or rise reads.
    return <p class="muted lost-marks-state">{reading.message}</p>;
  }
  if (reading.window.generations.length === 0) {
    return <p class="muted lost-marks-state">{EMPTY}</p>;
  }
  return <LostMarksTable generations={reading.window.generations} />;
}

function sameScope(left: Scope, right: Scope): boolean {
  return left.topic === right.topic && left.vault === right.vault;
}
