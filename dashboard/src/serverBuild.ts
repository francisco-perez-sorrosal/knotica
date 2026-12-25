import { signal } from "@preact/signals";

/** The build the answering server holds: its version and when its process started (ISO 8601, UTC). */
export interface ServerBuild {
  version: string;
  started_at: string;
}

/** Where a tool result's protocol metadata holds the build, as the server writes it. */
const SERVER_BUILD_META_KEY = "knotica/server";

/**
 * The build the server last named. Every tool result carries it in its
 * metadata, beside the payload, so it is read from whatever the page already
 * asked: it costs no call of its own, and a server restarted under an open
 * page is shown as soon as it answers anything.
 */
const lastNamed = signal<ServerBuild | null>(null);

export function serverBuild(): ServerBuild | null {
  return lastNamed.value;
}

/**
 * Reads the build out of a raw tool result. A result that names none (a host
 * that drops the metadata, an older server) changes nothing.
 */
export function noteServerBuild(result: unknown): void {
  const named = buildIn(result);
  if (!named) return;
  const shown = lastNamed.value;
  const unchanged =
    shown?.version === named.version && shown.started_at === named.started_at;
  if (!unchanged) lastNamed.value = named;
}

/** Forgets the build, as a page that has not asked anything yet. */
export function forgetServerBuild(): void {
  lastNamed.value = null;
}

function buildIn(result: unknown): ServerBuild | null {
  const toolResult =
    isRecord(result) && "toolResult" in result ? result.toolResult : result;
  if (!isRecord(toolResult) || !isRecord(toolResult._meta)) return null;
  const named = toolResult._meta[SERVER_BUILD_META_KEY];
  if (!isRecord(named)) return null;
  const { version, started_at } = named;
  if (typeof version !== "string" || typeof started_at !== "string") {
    return null;
  }
  return { version, started_at };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}
