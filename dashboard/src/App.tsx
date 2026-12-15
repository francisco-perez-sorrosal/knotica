import type { App as ExtApp } from "@modelcontextprotocol/ext-apps";
import { applyDocumentTheme } from "@modelcontextprotocol/ext-apps";
import { useEffect, useRef, useState } from "preact/hooks";

import type { LaneAnchor } from "./paneRouting";
import { resolveAnchor, resolvePane } from "./paneRouting";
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

const query = new URLSearchParams(window.location.search);
const initialTopic = query.get("topic") || "agentic-systems";
const initialVault = query.get("vault") || "";
/**
 * `?lane=`/`?focus=` are the deep link `open_dashboard` hands out; `?pane=`
 * stays a bookmark alias for links minted before the lanes existed. A `?lane=`
 * wins when both are present — it is the newer, explicit form.
 */
const initialLane = query.get("lane") || "";
/* `?focus=` used to be accepted and then thrown away. It now seeds the same
   one-shot arrival a Home queue row or a registry `NEXT STEP` produces, so the
   three entry points into a stage — attention row, deep link, `open_dashboard`
   argument — land identically. */
const initialAnchor: LaneAnchor = initialLane
  ? resolveAnchor(initialLane, query.get("focus") || "")
  : { lane: resolvePane(query.get("pane")), stage: null };
const initialPane = initialAnchor.lane;
const initialArrival: LaneAnchor | null = initialAnchor.stage
  ? initialAnchor
  : null;
/**
 * The HTTP mount is normally served by the same process that answers `/mcp`,
 * so same-origin is the honest default — a hardcoded port polls a *different*
 * server whenever `--port` isn't 8765, and the stale answers it gets are
 * indistinguishable from live ones. The fixed fallback remains only for
 * non-http contexts (e.g. a file:// open of the built artifact).
 */
const mcpUrl =
  query.get("mcp") ||
  (window.location.protocol === "http:" || window.location.protocol === "https:"
    ? new URL("/mcp", window.location.origin).toString()
    : "http://127.0.0.1:8765/mcp");

function applyHostTheme(theme: string | undefined) {
  if (theme === "light" || theme === "dark") {
    applyDocumentTheme(theme);
    document.documentElement.dataset.theme = theme;
  }
}

/**
 * The app's boot: it connects the client (the host's bridge when it offers
 * one, HTTP otherwise), follows the host's theme and tool input, and holds the
 * address — vault, topic, pane — that the level beneath it reads and writes.
 */
export function App() {
  const [topic, setTopic] = useState(initialTopic);
  const [vault, setVault] = useState(initialVault);
  const [pane, setPane] = useState<PaneId>(initialPane);
  const [mount, setMount] = useState<Mount>(
    preferBridgeMount() ? "connecting" : "http",
  );
  const [client, setClient] = useState<ToolClient | null>(null);
  /* The host's tool input arrives outside any render, so it compares against
     the address through refs rather than the closure's stale copy. */
  const topicRef = useRef(topic);
  const vaultRef = useRef(vault);
  const paneRef = useRef(pane);
  topicRef.current = topic;
  vaultRef.current = vault;
  paneRef.current = pane;

  useEffect(() => {
    let stopped = false;
    let active: ToolClient | undefined;
    let bridgeApp: ExtApp | undefined;

    function followToolInput(input: Parameters<typeof topicFromToolInput>[0]) {
      const nextTopic = topicFromToolInput(input, topicRef.current);
      const nextVault = vaultFromToolInput(input, vaultRef.current);
      // The bridge mount has no URL, so `lane`/`focus` arrive here —
      // this is the only channel a host has to deep-link a pane.
      const nextPane = paneFromToolInput(input, paneRef.current);
      if (nextPane !== paneRef.current) {
        paneRef.current = nextPane;
        setPane(nextPane);
      }
      if (nextTopic !== topicRef.current) {
        topicRef.current = nextTopic;
        setTopic(nextTopic);
      }
      if (nextVault !== vaultRef.current) {
        vaultRef.current = nextVault;
        setVault(nextVault);
      }
    }

    async function connectBridge(): Promise<boolean> {
      try {
        const { client: bridge, app } = await BridgeToolClient.connect();
        if (stopped) {
          await bridge.close();
          return true;
        }
        active = bridge;
        bridgeApp = app;
        app.ontoolinput = followToolInput;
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
      const http = new HttpToolClient(mcpUrl);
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
  }, []);

  return (
    <VaultLevel
      client={client}
      mount={mount}
      vault={vault}
      topic={topic}
      pane={pane}
      initialArrival={initialArrival}
      onVaultChange={setVault}
      onTopicChange={setTopic}
      onPaneChange={setPane}
    />
  );
}
