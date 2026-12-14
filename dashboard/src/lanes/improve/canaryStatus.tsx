import type { JSX } from "preact";

import { Icon, type IconName } from "../../icons";
import type { CanaryAlarm, CanaryReport } from "../../types";

/**
 * The canary's two status lines on the SCALAR TREND card: the alarm (an icon,
 * the state as a word, then the server's own sentence) and the canary's facts.
 * Both sit in one element, `CANARY_STATUS_ID`, which is what both chart canvases
 * are described by, so the text is the canvases' equivalent and shows whether
 * the chart is open or closed.
 *
 * The server decides every state and words every sentence; this file formats
 * the numbers it sent and picks a glyph and a tone for a state it was told. It
 * derives no state, difference or margin. Quiet is not good news -- silence is
 * not absence of damage -- so it takes the neutral tone and no completion glyph.
 */

export const CANARY_STATUS_ID = "observe-canary-status";

const SCALAR_DECIMALS = 4;

/** What an older server's missing `canary` key reads as. */
const NO_CANARY: CanaryReport = { state: "none" };

interface StatusRows {
  readonly topics?: ReadonlyArray<{ topic: string; canary?: CanaryReport }>;
}

/** The topic's canary report, or none when the server predates the key. */
export function canaryReportOf(
  status: StatusRows | null,
  topic: string,
): CanaryReport {
  return (
    status?.topics?.find((row) => row.topic === topic)?.canary ?? NO_CANARY
  );
}

interface AlarmLine {
  readonly icon: IconName | null;
  readonly word: string;
  readonly tone: "neutral" | "warn";
}

function alarmLine(
  canary: Exclude<CanaryReport, { state: "none" }>,
): AlarmLine {
  if (canary.state === "unloadable") {
    return {
      icon: "state:blocked",
      word: `Canary unloadable (${canary.reason})`,
      tone: "warn",
    };
  }
  return alarmWords(canary.alarm);
}

function alarmWords(alarm: CanaryAlarm): AlarmLine {
  switch (alarm.state) {
    case "fired":
      return {
        icon: "state:pending",
        word: "Canary alarm fired",
        tone: "warn",
      };
    case "quiet":
      return { icon: null, word: "Canary alarm quiet", tone: "neutral" };
    case "unarmed":
      return {
        icon: "state:unknown",
        word: "Canary alarm unarmed",
        tone: "neutral",
      };
    default:
      return assertNever(alarm);
  }
}

function assertNever(value: never): never {
  throw new Error(`Unhandled canary alarm: ${JSON.stringify(value)}`);
}

function plural(count: number, noun: string): string {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

/** `Canary <scalar> ± <spread>`, or the two no-band forms, or no look yet. */
function scalarText(canary: Exclude<CanaryReport, { state: "none" }>): string {
  if (canary.scalar === null) {
    return canary.looks ? "Canary: no scored look yet" : "Canary: no look yet";
  }
  const scalar = canary.scalar.toFixed(SCALAR_DECIMALS);
  switch (canary.band.state) {
    case "in_use":
      return `Canary ${scalar} ± ${canary.band.spread.toFixed(SCALAR_DECIMALS)}`;
    case "stale":
      return `Canary ${scalar} (no canary band in use: the adopted band is stale)`;
    case "none":
      return `Canary ${scalar} (no canary band in use)`;
    default:
      return assertNever(canary.band);
  }
}

/** The second line, as plain text (tests read it; the component renders it).
 * Every figure is one the server sent: the canary's baseline is stated here as
 * well as drawn, so the dashed line has a text equivalent. */
export function canaryFactsLine(canary: CanaryReport): string {
  if (canary.state === "none") return "";
  if (canary.state === "unloadable") {
    return canary.looks === null
      ? "Looks are not counted while its manifest cannot be read."
      : plural(canary.looks, "look");
  }
  const parts = [scalarText(canary)];
  if (canary.baseline !== null) {
    parts.push(`baseline ${canary.baseline.toFixed(SCALAR_DECIMALS)}`);
  }
  if (canary.looks) parts.push(plural(canary.looks, "look"));
  return parts.join(" · ");
}

export function CanaryStatus({
  canary,
}: {
  canary: CanaryReport;
}): JSX.Element | null {
  if (canary.state === "none") return null;
  const line = alarmLine(canary);
  return (
    <div
      id={CANARY_STATUS_ID}
      class="canary-status"
      data-state={
        canary.state === "unloadable" ? "unloadable" : canary.alarm.state
      }
    >
      <p class="canary-alarm-line" data-tone={line.tone}>
        {line.icon ? <Icon name={line.icon} size={16} /> : null}
        <strong>{line.word}</strong>
        <span>{canary.alarm.message}</span>
      </p>
      <p class="canary-facts-line muted">{canaryFactsLine(canary)}</p>
      {canary.alarm.state === "fired" ? (
        <p class="canary-facts-line canary-fix-line">
          <strong>What to do next</strong> {canary.alarm.fix}
        </p>
      ) : null}
    </div>
  );
}
