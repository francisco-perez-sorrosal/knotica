// When the overview next reads: a pure answer, no timer and no page.
//
// The view owns the timer and the state; it asks this function after every
// change (a read settled, a read began, the page hid or showed) and arms one
// timeout with the delay, or none for a hold. `lanes/visibilityPausedPoll.ts`
// is the page-visibility half of that, which this module does not repeat.

/** The least time between one read settling and the next beginning. */
export const OVERVIEW_READ_INTERVAL_MS = 10_000;

/**
 * How long to wait before the next read, or `null` to hold.
 *
 * A hold is not a delay: while a read is in flight there must be no second
 * one, and while the page is hidden there must be none at all. The caller
 * asks again when that changes, so a hold forgets nothing.
 *
 * `lastSettledAt` is when the last read settled, or `null` when there is no
 * settled read to wait out: the first read, and the read after the
 * make-default act, which forgets the last one so as to be asked for at once.
 * A read that is due, however late, is due now and is never owed twice.
 */
export function nextReadDelay(
  lastSettledAt: number | null,
  now: number,
  inFlight: boolean,
  visible: boolean,
): number | null {
  if (inFlight || !visible) {
    return null;
  }
  if (lastSettledAt === null) {
    return 0;
  }
  return Math.max(lastSettledAt + OVERVIEW_READ_INTERVAL_MS, now) - now;
}
