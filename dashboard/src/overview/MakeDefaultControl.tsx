import type { JSX } from "preact";
import { useEffect, useId, useState } from "preact/hooks";

import { ArmedButton } from "../lanes/ArmedButton";
import { ProcessBrief } from "../lanes/ProcessBrief";
import { ProcessOutcome } from "../lanes/ProcessOutcome";
import type { ToolClient } from "../toolClient";
import { ToolRefusal } from "../toolClientCore";
import type { OverviewVault } from "./types";

// The dashboard's one way to move the configured default, which chooses the
// vault an act acts on when it names none. The loop does not follow it: it
// works on every topic switched on, in every vault. The act arms before it
// fires and names what it moves. The mark of which vault is the default is
// never drawn from here: only the overview's next read draws it.

/** How one act ended, told from `use`'s answer or from how it failed. */
export type DefaultOutcome =
  | { kind: "default" }
  | { kind: "not-ready" }
  | { kind: "refused"; message: string }
  | { kind: "no-answer" };

/** The overview's one act under way, or how the last one ended. */
export type DefaultAct =
  | { vault: string; phase: "in-flight" }
  | { vault: string; phase: "settled"; outcome: DefaultOutcome };

// Both are raised before the configuration is written, so the default is
// known to be unchanged. Any other failure may come after the write.
const REFUSED_BEFORE_WRITE: ReadonlySet<string> = new Set([
  "ACCESS_DENIED",
  "INVALID_ARGUMENT",
]);

/**
 * Holds the overview's act and runs it: one `use` call, then a read at once
 * unless `use` was refused, since only then is the default known unchanged.
 */
export function useMakeDefault(
  client: Pick<ToolClient, "vaultUse">,
  readNow: () => void,
): { act: DefaultAct | null; make: (vault: string) => Promise<void> } {
  const [act, setAct] = useState<DefaultAct | null>(null);
  async function make(vault: string): Promise<void> {
    setAct({ vault, phase: "in-flight" });
    let outcome: DefaultOutcome;
    try {
      outcome = answeredOutcome(await client.vaultUse(vault));
    } catch (cause) {
      outcome = failedOutcome(cause);
    }
    setAct({ vault, phase: "settled", outcome });
    if (outcome.kind !== "refused") readNow();
  }
  return { act, make };
}

const answeredOutcome = (answer: Record<string, unknown>): DefaultOutcome => {
  if (answer.ready === true) return { kind: "default" };
  return answer.ready === false ? { kind: "not-ready" } : { kind: "no-answer" };
};

const failedOutcome = (cause: unknown): DefaultOutcome =>
  cause instanceof ToolRefusal && REFUSED_BEFORE_WRITE.has(cause.code)
    ? { kind: "refused", message: cause.message }
    : { kind: "no-answer" };

export interface MakeDefaultControlProps {
  vault: OverviewVault;
  /** The configured default as the last overview read it; `null` for none. */
  defaultNow: string | null;
  /** The overview's act, on whichever card it was made. */
  act: DefaultAct | null;
  onMake: (vault: string) => void;
}

/**
 * Offered on a vault that was read and is not the default. It also carries the
 * outcome of an act made on its vault, which outlives the offer: a vault made
 * the default loses its control at the next read but keeps saying so.
 */
export function MakeDefaultControl({
  vault,
  defaultNow,
  act,
  onMake,
}: MakeDefaultControlProps): JSX.Element | null {
  const [armed, setArmed] = useState(false);
  const panelId = useId();
  const offered = vault.status === "read" && !vault.default;
  // A read that takes the offer away disarms, so a later offer starts at rest.
  useEffect(() => {
    if (!offered) setArmed(false);
  }, [offered]);

  const name = vault.name;
  const busy = act?.vault === name && act.phase === "in-flight";
  const outcome =
    act?.vault === name && act.phase === "settled" ? act.outcome : null;
  if (!offered && !busy && outcome === null) return null;
  return (
    <div class="make-default">
      {offered || busy ? (
        <span class="make-default-act">
          <ArmedButton
            armed={armed}
            busy={busy}
            disabled={act?.phase === "in-flight" && !busy}
            label="Make default"
            armedLabel={`Make ${name} the default`}
            busyLabel={`Making ${name} the default…`}
            title={`Make ${name} the default`}
            // At rest the visible words name no vault; armed they do, and the
            // panel below tells what the act moves.
            ariaLabel={armed || busy ? undefined : `Make ${name} the default`}
            describedBy={armed && !busy ? panelId : undefined}
            onArm={() => setArmed(true)}
            onConfirm={() => {
              setArmed(false);
              onMake(name);
            }}
            onCancel={() => setArmed(false)}
          />
          {armed || busy ? null : (
            <ProcessBrief
              process="vault.use"
              term="what it moves"
              align="end"
            />
          )}
        </span>
      ) : null}
      {armed && !busy ? (
        <p id={panelId} class="make-default-panel">
          {consequence(name, defaultNow)}
        </p>
      ) : null}
      {outcome ? <Outcome vault={name} outcome={outcome} /> : null}
    </div>
  );
}

const consequence = (vault: string, defaultNow: string | null): string =>
  `This makes ${vault} the configured default. ` +
  (defaultNow === null
    ? "No vault is the default now. "
    : `The default now is ${defaultNow}. `) +
  "The default chooses the vault an act acts on when it names none. " +
  "The loop works only on topics switched on, whichever vault is the default, " +
  "so this starts no loop work. Nothing in any vault changes.";

function outcomeWords(vault: string, outcome: DefaultOutcome): string {
  switch (outcome.kind) {
    case "default":
      return `${vault} is the default now. An act that names no vault acts on it. The loop works only on topics switched on, in any vault.`;
    case "not-ready":
      return `${vault} is the default now, but it is not ready, so an act that names no vault finds nothing to work on there until it is. Its card below says why.`;
    case "refused":
      return `The default was not changed. ${outcome.message}`;
    case "no-answer":
      return `No answer came back, so whether ${vault} became the default is not known. The overview is reading again; the default mark shows what it finds.`;
  }
}

// Only an act that made a ready vault the default has the process's next step
// to tell; a refusal or a missing answer would make it a claim nothing backs,
// and a default that is not ready leaves nothing to follow until it is.
function Outcome({
  vault,
  outcome,
}: {
  vault: string;
  outcome: DefaultOutcome;
}): JSX.Element {
  const words = outcomeWords(vault, outcome);
  return outcome.kind === "default" ? (
    <ProcessOutcome process="vault.use" message={words} />
  ) : (
    <span class="process-outcome-line" role="status">
      {words}
    </span>
  );
}
