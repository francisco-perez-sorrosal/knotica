import type { App as ExtApp } from "@modelcontextprotocol/ext-apps";
import { applyDocumentTheme } from "@modelcontextprotocol/ext-apps";
import { useCallback, useEffect, useState } from "preact/hooks";

import { BuildBadge } from "./BuildBadge";
import { OverviewView } from "./overview/OverviewView";
import {
  DEFAULT_PANE,
  type Level,
  levelAddress,
  resolveLevel,
} from "./paneRouting";
import {
  BridgeToolClient,
  HttpToolClient,
  paneFromToolInput,
  preferBridgeMount,
  type ToolClient,
  topicFromToolInput,
  vaultFromToolInput,
} from "./toolClient";
import type { PaneId } from "./types";
import { type Mount, reportReadFailure, VaultLevel } from "./VaultLevel";
import "./app.css";

type VaultAddress = Extract<Level, { kind: "vault" }>;

const OVERVIEW: Level = { kind: "overview" };
/** What a vault's lanes open on when the address names no topic. */
const DEFAULT_TOPIC = "agentic-systems";
const NO_ADDRESS: VaultAddress = {
  kind: "vault",
  vault: null,
  topic: null,
  anchor: { lane: DEFAULT_PANE, stage: null },
};

/**
 * The HTTP mount is normally served by the same process that answers `/mcp`,
 * so same-origin is the honest default — a hardcoded port polls a *different*
 * server whenever `--port` isn't 8765, and the stale answers it gets are
 * indistinguishable from live ones. The fixed fallback remains only for
 * non-http contexts (e.g. a file:// open of the built artifact).
 */
function mcpEndpoint(query: URLSearchParams): string {
  return (
    query.get("mcp") ||
    (window.location.protocol === "http:" ||
    window.location.protocol === "https:"
      ? new URL("/mcp", window.location.origin).toString()
      : "http://127.0.0.1:8765/mcp")
  );
}

function applyHostTheme(theme: string | undefined) {
  if (theme === "light" || theme === "dark") {
    applyDocumentTheme(theme);
    document.documentElement.dataset.theme = theme;
  }
}

/**
 * `paneFromToolInput` answers its fallback only when the input names no lane,
 * so two different fallbacks agree exactly when one is named.
 */
function namesLane(input: unknown): boolean {
  return paneFromToolInput(input, "home") === paneFromToolInput(input, "tend");
}

/**
 * Where the host's `open_dashboard` input leads. An input naming no vault,
 * topic or lane opens the overview; one naming any opens that vault's lanes,
 * keeping what it leaves unnamed from the lanes already shown.
 */
function levelFromToolInput(input: unknown, current: Level): Level {
  const vault = vaultFromToolInput(input, "");
  const topic = topicFromToolInput(input, "");
  const lane = namesLane(input);
  if (!vault && !topic && !lane) return OVERVIEW;
  const shown = current.kind === "vault" ? current : NO_ADDRESS;
  return {
    kind: "vault",
    vault: vault || shown.vault,
    topic: topic || shown.topic,
    anchor: lane
      ? { lane: paneFromToolInput(input, shown.anchor.lane), stage: null }
      : shown.anchor,
  };
}

/** What `href` opens, when it is one of the addresses `levelAddress` writes. */
function levelOfLink(href: string): Level | null {
  const level = resolveLevel(new URL(href).searchParams);
  return levelAddress(level, href) === href ? level : null;
}

/**
 * A plain click on a link to a level changes the level in place: no reload and
 * no history entry, as every other write of the address. A modified click is
 * the browser's, and opens the link in a new tab.
 */
function followLevelLink(event: MouseEvent, openLevel: (next: Level) => void) {
  const modified =
    event.metaKey || event.ctrlKey || event.shiftKey || event.altKey;
  if (event.defaultPrevented || event.button !== 0 || modified) return;
  const link = (event.target as Element).closest?.("a[href]");
  if (!(link instanceof HTMLAnchorElement)) return;
  const next = link.origin === window.location.origin && levelOfLink(link.href);
  if (!next) return;
  event.preventDefault();
  window.history.replaceState({}, "", link.href);
  openLevel(next);
}

/**
 * Connects the client — the host's bridge when it offers one, HTTP otherwise —
 * and follows the host's theme and its tool input while connected.
 */
function useConnection(onToolInput: (input: unknown) => void): {
  client: ToolClient | null;
  mount: Mount;
} {
  const [mount, setMount] = useState<Mount>(
    preferBridgeMount() ? "connecting" : "http",
  );
  const [client, setClient] = useState<ToolClient | null>(null);

  useEffect(() => {
    let stopped = false;
    let active: ToolClient | undefined;
    let bridgeApp: ExtApp | undefined;

    async function connectBridge(): Promise<boolean> {
      try {
        const { client: bridge, app } = await BridgeToolClient.connect();
        if (stopped) {
          await bridge.close();
          return true;
        }
        active = bridge;
        bridgeApp = app;
        app.ontoolinput = onToolInput;
        applyHostTheme(app.getHostContext()?.theme);
        app.onhostcontextchanged = (ctx) => applyHostTheme(ctx.theme);
        setClient(bridge);
        setMount("bridge");
        return true;
      } catch (cause) {
        if (!stopped) {
          const detail = cause instanceof Error ? cause.message : String(cause);
          reportReadFailure(
            `MCP App bridge unavailable (${detail}); trying HTTP…`,
          );
        }
        return false;
      }
    }

    async function boot() {
      if (preferBridgeMount() && (await connectBridge())) return;
      const query = new URLSearchParams(window.location.search);
      const http = new HttpToolClient(mcpEndpoint(query));
      active = http;
      setClient(http);
      if (!stopped) setMount("http");
    }

    void boot();
    return () => {
      stopped = true;
      if (bridgeApp) {
        bridgeApp.ontoolinput = undefined;
        bridgeApp.onhostcontextchanged = undefined;
      }
      void active?.close();
    };
  }, [onToolInput]);

  return { client, mount };
}

/**
 * The app: it holds the one `Level` — the overview, or one vault's address —
 * that decides what is drawn, and moves it on the host's tool input (the
 * bridge mount has no URL, so this is the only channel a host has to deep-link
 * a level) and on a click on a link to another level.
 */
export function App() {
  const [level, setLevel] = useState<Level>(() =>
    resolveLevel(new URLSearchParams(window.location.search)),
  );
  const followToolInput = useCallback(
    (input: unknown) =>
      setLevel((current) => levelFromToolInput(input, current)),
    [],
  );
  const { client, mount } = useConnection(followToolInput);

  useEffect(() => {
    const follow = (event: MouseEvent) => followLevelLink(event, setLevel);
    document.addEventListener("click", follow);
    return () => document.removeEventListener("click", follow);
  }, []);

  if (level.kind === "overview") {
    return <OverviewLevel client={client} mount={mount} />;
  }
  const inVault = (change: Partial<VaultAddress>) =>
    setLevel((current) =>
      current.kind === "vault" ? { ...current, ...change } : current,
    );
  return (
    <VaultLevel
      client={client}
      mount={mount}
      vault={level.vault ?? ""}
      topic={level.topic ?? DEFAULT_TOPIC}
      pane={level.anchor.lane}
      initialArrival={level.anchor.stage ? level.anchor : null}
      onVaultChange={(vault) => inVault({ vault })}
      onTopicChange={(topic) => inVault({ topic })}
      onPaneChange={(pane: PaneId) =>
        inVault({ anchor: { lane: pane, stage: null } })
      }
    />
  );
}

/**
 * The cross-vault level: a brand row and the overview. It reads every vault
 * and nothing of one, so it has no panes, topic, creation or status chips, and
 * nothing here polls until the client is connected.
 */
function OverviewLevel({
  client,
  mount,
}: {
  client: ToolClient | null;
  mount: Mount;
}) {
  return (
    <>
      <header class="app-chrome">
        <div class="app-chrome-top">
          <div class="brand-block">
            <div class="brand-row">
              <span class="brand-mark" aria-hidden="true">
                ◈
              </span>
              <span class="eyebrow">knotica</span>
              <BuildBadge />
              <span class="brand-sep" aria-hidden="true">
                ·
              </span>
              <h1 class="vault-title">Overview</h1>
            </div>
          </div>
        </div>
      </header>
      {client && mount !== "connecting" ? (
        <OverviewView
          client={client}
          mount={mount}
          base={window.location.href}
        />
      ) : null}
    </>
  );
}
