/** `?pane=` deep-link routing — the single reader of the `pane` search param. */

import { LANE_STAGES } from "./processModel";
import type { PaneId } from "./types";

/**
 * A reachable destination: a lane, and a stage that lane actually declares in
 * `core/process_model.py` (mirrored here as `LANE_STAGES`), or `null` for the
 * lane's own landing surface.
 *
 * This is `ProcessAnchor` minus its `why` — the coordinate without the
 * rationale. `processMeta.ts` carries the rationale because a registry row has
 * to say *why* the destination is the destination; a URL does not.
 */
export interface LaneAnchor {
  readonly lane: PaneId;
  readonly stage: string | null;
}

/**
 * The **single** cross-lane navigation callback (`dec-092`/M4 sharpened, not
 * repealed). No lane may invent its own cross-lane prop; every lane receives
 * this one, and may only pass it a `(lane, stage)` pair sourced from a
 * registry — `PROCESS_META`'s `next` anchors or `ATTENTION_KIND_META`'s row
 * anchors — both of which are census-validated against `LANE_STAGES`.
 */
export type OpenAnchor = (lane: PaneId, stage?: string | null) => void;

/**
 * Every `?pane=` value the dashboard accepts, mapped to the pane it opens.
 * Keys are the allowlist; a key whose value differs from itself is a
 * bookmark minted before a dissolution, degraded to the lane that absorbed
 * the pane it named: `loop`/`arena`/`datasets`/`golden` → `improve`,
 * `notes` → `tend`, and — once M4's removal phase retired the last three
 * tool-shaped panes — `ingest` → `learn`, `ask` → `answer`,
 * `sources` → `fill`. Only the six lane names self-map; every legacy key
 * keeps working and lands somewhere specific rather than falling through to
 * one generic default. Exported so a caller can confirm a key is actually in
 * the allowlist, not merely falling through to the same default an
 * unrecognised value would get.
 *
 * `home` was the one lane key that did not self-map: until Home shipped as a
 * lane of its own it was parked on `tend`, the interim default. It now names
 * the pane it always meant.
 *
 * `vault` is listed for the same reason every other legacy key is, even
 * though it was never written down before: it reached `tend` only because
 * `tend` was also the default, so the moment the default moved to `home` an
 * old `?pane=vault` bookmark would have stopped landing on the lane that
 * absorbed it. An alias that works only while it agrees with the default is
 * not an alias.
 *
 * Resolution is **exact-match, no trimming, no case folding** — uniformly for
 * legacy pane keys and lane keys alike. A mistyped case or stray whitespace
 * falls back to the default pane, exactly as any other unrecognised value
 * always has.
 */
export const PANE_BY_PARAM = new Map<string, PaneId>([
  ["datasets", "improve"],
  ["golden", "improve"],
  ["ingest", "learn"],
  ["loop", "improve"],
  ["ask", "answer"],
  ["arena", "improve"],
  ["sources", "fill"],
  ["notes", "tend"],
  ["vault", "tend"],
  ["home", "home"],
  ["learn", "learn"],
  ["answer", "answer"],
  ["improve", "improve"],
  ["fill", "fill"],
  ["tend", "tend"],
]);

/**
 * The pane a bare URL opens, and the one `?pane=` is omitted for.
 *
 * Home is the landing surface: it is cross-topic and actionable, so it is
 * what a session with no stated destination should open on. It is also where
 * an unrecognised `?pane=`/`?lane=` degrades to (`dec-092`) — a bad value
 * lands on the inbox that can route the user onward, never on an error.
 */
export const DEFAULT_PANE: PaneId = "home";

/** Resolve a raw `?pane=` value (or `null`, when absent) to the pane to open. */
export function resolvePane(param: string | null): PaneId {
  if (param === null) return DEFAULT_PANE;
  return PANE_BY_PARAM.get(param) ?? DEFAULT_PANE;
}

/**
 * Resolve an `open_dashboard(lane=, focus=)` pair to the pane to open.
 *
 * `focus` no longer selects a pane. It used to: three pairs
 * (`improve:heal`, `improve:instrument`, `tend:drift`) opened a tool-shaped
 * pane instead of the lane's own, and all three of those panes were absorbed
 * by the lane that now owns the work. A focus is a *within-lane* coordinate
 * now — which stage that lane expands — so it never changes which pane opens,
 * and the parameter is accepted here only to keep the deep-link contract's
 * shape intact for the caller.
 *
 * Degrade-never-error (`dec-092`) still governs: an unrecognised `lane`
 * degrades to the default pane rather than erroring. Matching is exact, with
 * no trimming or case folding, uniformly with `resolvePane`.
 */
export function resolveLaneFocus(lane: string, focus: string): PaneId {
  return resolveAnchor(lane, focus).lane;
}

/**
 * Resolve an `open_dashboard(lane=, focus=)` pair — or a `?lane=&focus=` deep
 * link — to the full destination, stage included.
 *
 * `resolveLaneFocus` above answers only "which pane opens", which is all its
 * callers ever needed; this answers the whole question, and is what closes the
 * long-standing hole where `?focus=` was accepted and then discarded. Both read
 * the same allowlist: there is one resolution, projected two ways.
 *
 * **Degrade-never-error (`dec-092`), with one ruling worth naming.** An
 * unrecognised `lane` still degrades to the default pane. An unrecognised
 * `focus` degrades to `stage: null` — the lane opens at its own declared-active
 * stage — and **never** discards the lane: a bad *within-lane coordinate* must
 * not throw away a good lane, which would be a worse landing than no deep link
 * at all. Matching is exact, with no trimming or case folding, uniformly with
 * `resolvePane`.
 */
export function resolveAnchor(lane: string, focus: string): LaneAnchor {
  const resolved = PANE_BY_PARAM.get(lane) ?? DEFAULT_PANE;
  const declared = LANE_STAGES[resolved] ?? [];
  const stage = declared.some((entry) => entry.id === focus) ? focus : null;
  return { lane: resolved, stage };
}

/**
 * Which of the dashboard's two surfaces an address opens: the cross-vault
 * overview, or one vault's lanes. Declared here, where the address is read, not
 * in `core/process_model.py`: the lanes are the server's process model, the
 * level above them is only a place to be.
 *
 * `vault` and `topic` are `null` when the address names none; the vault level
 * then opens the configured default's lanes. One that names nothing and sits on
 * Home would share the overview's address, so `resolveLevel` never makes it.
 */
export type Level =
  | { readonly kind: "overview" }
  | {
      readonly kind: "vault";
      readonly vault: string | null;
      readonly topic: string | null;
      readonly anchor: LaneAnchor;
    };

/** Any of these makes the address a destination in a vault. */
const DESTINATION_PARAMS = ["vault", "topic", "lane", "pane", "focus"];
const CONNECTION_PARAMS = ["mcp", "mount"];

/**
 * Resolve an address's query to its level; an empty value is as unnamed as an
 * absent one. The anchor follows the usual rules: `?lane=` (with `?focus=`) wins
 * over the `?pane=` alias, and a `?focus=` alone navigates nowhere.
 */
export function resolveLevel(query: URLSearchParams): Level {
  const named = DESTINATION_PARAMS.some((name) => query.get(name));
  if (!named) return { kind: "overview" };
  const lane = query.get("lane");
  const anchor: LaneAnchor = lane
    ? resolveAnchor(lane, query.get("focus") ?? "")
    : { lane: resolvePane(query.get("pane")), stage: null };
  return {
    kind: "vault",
    vault: query.get("vault") || null,
    topic: query.get("topic") || null,
    anchor,
  };
}

/**
 * The address that opens `level`, built on `base` (usually the current one): its
 * path and `mcp`/`mount` survive, its destination and fragment do not. The
 * overview is the bare address every lane returns to.
 */
export function levelAddress(level: Level, base: string): string {
  const params = new URLSearchParams();
  if (level.kind === "vault") {
    if (level.vault) params.set("vault", level.vault);
    if (level.topic) params.set("topic", level.topic);
    const { lane, stage } = level.anchor;
    if (lane !== DEFAULT_PANE || stage) params.set("lane", lane);
    if (stage) params.set("focus", stage);
  }
  const address = new URL(base);
  for (const name of CONNECTION_PARAMS) {
    const value = address.searchParams.get(name);
    if (value !== null) params.set(name, value);
  }
  address.search = params.toString();
  address.hash = "";
  return address.toString();
}
