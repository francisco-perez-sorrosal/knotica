import type { JSX } from "preact";

import { InfoPopover } from "../../InfoPopover";
import type { HumanTouch } from "./types";

const LABEL = "Human touches per merged change";
const RATIO_DIGITS = 2;

/**
 * The vault's human-touch metric, told in the words `knotica status` uses.
 * Reads the `human_touch` block the attention view already carries; a server
 * that predates it sends none, and then there is no row rather than a guess.
 *
 * An unreadable history is told as such and never with its `reason`, which
 * holds a machine path.
 */
export function HumanTouchLine({
  touch,
}: {
  touch: HumanTouch | undefined;
}): JSX.Element | null {
  if (touch === undefined) return null;
  return (
    // Shares the drift row's spacing: the two are one footer, a line each.
    <p class="home-drift-row muted">
      {LABEL}: {describe(touch)}
      <InfoPopover
        id="home:human-touch"
        title="Human touch"
        ariaLabel="About human touch"
        align="end"
        whatThisIs="A touch is a commit a person made as a decision, inside a change the vault's history attributes to someone. The ratio is touches over attributed changes: the lower it is, the less the vault needs a person per change. Changes with no complete attribution are counted apart and never enter the ratio."
      />
    </p>
  );
}

function describe(touch: HumanTouch): string {
  if (touch.state === "unavailable") {
    return "unavailable (history could not be read)";
  }
  const unattributed = `${touch.unattributed_changes} unattributed`;
  if (touch.touches_per_change === null) {
    return `no attributed change (${unattributed})`;
  }
  const ratio = touch.touches_per_change.toFixed(RATIO_DIGITS);
  return `${ratio} (${touch.touches} touches over ${touch.attributed_changes} attributed changes; ${unattributed})`;
}
