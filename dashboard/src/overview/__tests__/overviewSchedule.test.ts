import { describe, expect, it } from "vitest";

import { nextReadDelay, OVERVIEW_READ_INTERVAL_MS } from "../overviewSchedule";

/**
 * The overview's read schedule, under explicit times: no timer, no clock, no
 * page. A delay is how long to wait before the next read; `null` is a hold,
 * which is not a delay of any length.
 */

const SETTLED_AT = 1_000_000;

describe("the interval", () => {
  it("is ten seconds", () => {
    expect(OVERVIEW_READ_INTERVAL_MS).toBe(10_000);
  });
});

describe("the first read", () => {
  it("is asked for at once", () => {
    expect(nextReadDelay(null, SETTLED_AT, false, true)).toBe(0);
  });

  it("is asked for at once whatever the time is", () => {
    expect(nextReadDelay(null, 0, false, true)).toBe(0);
    expect(nextReadDelay(null, Number.MAX_SAFE_INTEGER, false, true)).toBe(0);
  });
});

describe("a later read", () => {
  it("waits out what is left of ten seconds after the last one settled", () => {
    expect(nextReadDelay(SETTLED_AT, SETTLED_AT + 3_000, false, true)).toBe(
      7_000,
    );
  });

  it("waits the whole ten seconds when it settled just now", () => {
    expect(nextReadDelay(SETTLED_AT, SETTLED_AT, false, true)).toBe(10_000);
  });

  it("is due at once when exactly ten seconds have gone by", () => {
    expect(nextReadDelay(SETTLED_AT, SETTLED_AT + 10_000, false, true)).toBe(0);
  });

  it("is due at once, not owed, when much longer has gone by", () => {
    expect(nextReadDelay(SETTLED_AT, SETTLED_AT + 600_000, false, true)).toBe(
      0,
    );
  });

  it("counts from the settle, so a clock that reads earlier waits longer", () => {
    expect(nextReadDelay(SETTLED_AT, SETTLED_AT - 5_000, false, true)).toBe(
      15_000,
    );
  });
});

describe("a read in flight", () => {
  it("holds, so that no two reads are ever at once", () => {
    expect(
      nextReadDelay(SETTLED_AT, SETTLED_AT + 60_000, true, true),
    ).toBeNull();
  });

  it("holds even when no read has settled yet", () => {
    expect(nextReadDelay(null, SETTLED_AT, true, true)).toBeNull();
  });
});

describe("a hidden page", () => {
  it("holds, however long ago the last read settled", () => {
    expect(
      nextReadDelay(SETTLED_AT, SETTLED_AT + 60_000, false, false),
    ).toBeNull();
  });

  it("holds the first read too", () => {
    expect(nextReadDelay(null, SETTLED_AT, false, false)).toBeNull();
  });

  it("holds when a read is in flight as well", () => {
    expect(nextReadDelay(SETTLED_AT, SETTLED_AT, true, false)).toBeNull();
  });
});

describe("the read after the make-default act", () => {
  // The view forgets when the last read settled, so the next one is a first
  // read: asked for at once, and still held while another is in flight.
  it("is asked for at once, with no settled read to wait out", () => {
    expect(nextReadDelay(null, SETTLED_AT + 1_000, false, true)).toBe(0);
  });

  it("never overlaps a read in flight", () => {
    expect(nextReadDelay(null, SETTLED_AT + 1_000, true, true)).toBeNull();
  });

  it("is asked for at once when the in-flight read settles", () => {
    expect(nextReadDelay(null, SETTLED_AT + 2_000, false, true)).toBe(0);
  });
});
