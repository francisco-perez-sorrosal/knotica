import { signal } from "@preact/signals";
import { useCallback, useEffect, useRef, useState } from "preact/hooks";

import { useAnchorNavigation } from "./anchorNavigation";
import { BuildBadge } from "./BuildBadge";
import { flywheelLabel, flywheelTone } from "./compileStages";
import { CreateDrawer } from "./CreateDrawer";
import { Icon } from "./icons";
import { InfoPopover } from "./InfoPopover";
import { AnswerLane } from "./lanes/answer/AnswerLane";
import { FillLane } from "./lanes/fill/FillLane";
import { HomeLane } from "./lanes/home/HomeLane";
import { ImproveLane } from "./lanes/improve/ImproveLane";
import { LearnLane } from "./lanes/learn/LearnLane";
import { ProcessOutcome } from "./lanes/ProcessOutcome";
import type { ProcessId } from "./lanes/processMeta";
import { TendLane } from "./lanes/tend/TendLane";
import {
  ObsidianLink,
  type ObsidianContext,
  obsidianOpenVaultFromContext,
} from "./obsidianLinks";
import { DEFAULT_PANE, type LaneAnchor, levelAddress } from "./paneRouting";
import type { ToolClient } from "./toolClient";
import {
  baselineChipPrefix,
  baselineChipTitle,
  baselineChipTone,
  findTopicRow,
  resolveTopicBaseline,
} from "./topicHelpers";
import type {
  AvailableVault,
  MetricsWindow,
  PaneId,
  WikiStatus,
} from "./types";

/**
 * One vault, seen through its six lanes: the chrome, the status read that keeps
 * it current, the outcome line of the chrome's own processes, the lane switch
 * and the way back to the overview. `App` boots the client and holds the
 * level, whose address (vault, topic, pane) this one reads and draws.
 */

/** How often the status is read while this level is on screen. */
const POLL_MS = 2_000;

const TRANSPORT_ERROR_HINT = /fetch|mcp|connect/i;

export type Mount = "http" | "bridge" | "connecting";

export interface VaultLevelProps {
  readonly client: ToolClient | null;
  readonly mount: Mount;
  readonly vault: string;
  readonly topic: string;
  readonly pane: PaneId;
  /** The destination a `?lane=&focus=` deep link named, or `null`. */
  readonly initialArrival: LaneAnchor | null;
  readonly onVaultChange: (vault: string) => void;
  readonly onTopicChange: (topic: string) => void;
  readonly onPaneChange: (pane: PaneId) => void;
}

const catalog = signal<WikiStatus | null>(null);
const status = signal<WikiStatus | null>(null);
const metrics = signal<MetricsWindow | null>(null);
const error = signal<string | null>(null);
const updated = signal<Date | null>(null);
/** Dismissed once per session — reset on full page reload. */
const llmBannerDismissed = signal(false);

/** Lets the boot, which lives above this level, say why a mount fell back. */
export function reportReadFailure(message: string): void {
  error.value = message;
}

function errorRemediationHint(message: string): string | null {
  if (!TRANSPORT_ERROR_HINT.test(message)) return null;
  return "Is the knotica server running? Start it with: knotica mcp --http --port 8765";
}

/** A not-ready vault keeps its place, disabled, and says why; a default keeps its mark. */
function vaultOptionLabel(
  entry: AvailableVault,
  defaultVault: string | undefined,
): string {
  const marks = [
    ...(entry.name === defaultVault ? ["default"] : []),
    ...(entry.ready ? [] : ["not ready"]),
  ];
  return marks.length ? `${entry.name} (${marks.join(", ")})` : entry.name;
}

/** Sets one coordinate of the address in place; a reload lands on it. */
function writeAddress(key: "vault" | "topic", value: string): void {
  const url = new URL(window.location.href);
  url.searchParams.set(key, value);
  window.history.replaceState({}, "", url);
}

function shortenPath(path: string): string {
  if (!path) return "";
  const home = path.startsWith("/Users/")
    ? path.replace(/^\/Users\/[^/]+/, "~")
    : path.replace(/^\/home\/[^/]+/, "~");
  if (home.length <= 48) return home;
  const parts = home.split("/");
  if (parts.length < 4) return `…${home.slice(-44)}`;
  return `${parts[0]}/…/${parts.slice(-2).join("/")}`;
}

export function VaultLevel({
  client,
  mount,
  vault,
  topic,
  pane,
  initialArrival,
  onVaultChange,
  onTopicChange,
  onPaneChange,
}: VaultLevelProps) {
  const [showCreateDrawer, setShowCreateDrawer] = useState(false);
  /* What the last chrome process did. It is held here rather than in
     `CreateDrawer` because both of that drawer's forms close on success --
     an outcome parked inside it would be unmounted by the very click that
     produced it. Superseded by the next chrome action (a vault selection
     clears it), never cleared on a timer. */
  const [chromeOutcome, setChromeOutcome] = useState<ProcessId | null>(null);
  const topicRef = useRef(topic);
  const vaultRef = useRef(vault);
  const clientRef = useRef<ToolClient | null>(null);
  /* The address setters are read through refs so a caller handing in a fresh
     closure each render cannot restart the poll. */
  const onVaultChangeRef = useRef(onVaultChange);
  const onTopicChangeRef = useRef(onTopicChange);
  topicRef.current = topic;
  vaultRef.current = vault;
  clientRef.current = client;
  onVaultChangeRef.current = onVaultChange;
  onTopicChangeRef.current = onTopicChange;

  const resolvedVaultArg = useCallback(
    () =>
      vaultRef.current ||
      catalog.value?.vault_name ||
      status.value?.vault_name ||
      "",
    [],
  );

  const refreshStatus = useCallback(
    async (includeMetrics = true) => {
      const toolClient = clientRef.current;
      if (!toolClient) return;
      const vaultArg = resolvedVaultArg();
      try {
        // Vault-wide status always resolves (no topic) and lists the vault's valid
        // topics — fetch it FIRST so we can reconcile the topic before any
        // topic-scoped read. Switching vaults otherwise leaves a topic from the
        // previous vault, whose topic-scoped reads 404 and break the whole view.
        const vaultWide = await toolClient.wikiStatus("", vaultArg);
        catalog.value = vaultWide;
        // An address with no vault is given the one the read resolved, so a
        // reload shows the same vault even after the default moves.
        if (!vaultRef.current && vaultWide.vault_name) {
          onVaultChangeRef.current(vaultWide.vault_name);
          vaultRef.current = vaultWide.vault_name;
          writeAddress("vault", vaultWide.vault_name);
        }
        const topics = vaultWide.topics.map((row) => row.topic);
        let topicArg = topicRef.current;
        if (topics.length > 0 && !topics.includes(topicArg)) {
          topicArg = topics[0];
          onTopicChangeRef.current(topicArg);
          topicRef.current = topicArg;
          writeAddress("topic", topicArg);
        }
        if (topics.includes(topicArg)) {
          const [topicScoped, nextMetrics] = await Promise.all([
            toolClient.wikiStatus(topicArg, vaultArg),
            includeMetrics
              ? toolClient.metricsRead(topicArg, vaultArg)
              : Promise.resolve(null),
          ]);
          status.value = topicScoped;
          if (nextMetrics) metrics.value = nextMetrics;
        } else {
          // A vault with no topics yet — nothing topic-scoped to show.
          status.value = null;
          metrics.value = null;
        }
        error.value = null;
        updated.value = new Date();
      } catch (cause) {
        error.value = cause instanceof Error ? cause.message : String(cause);
      }
    },
    [resolvedVaultArg],
  );

  // The first read, and a fresh one whenever the address changes.
  useEffect(() => {
    if (!client) return;
    void refreshStatus(true);
  }, [client, topic, vault, refreshStatus]);

  // The poll lives and dies with this level: it starts with the client and
  // stops on unmount, so a level that is not on screen reads nothing.
  useEffect(() => {
    if (!client) return;
    const timer = window.setInterval(() => void refreshStatus(true), POLL_MS);
    return () => window.clearInterval(timer);
  }, [client, refreshStatus]);

  // What this level read is one vault's: the next one shown must not start
  // from it, as it would when the lanes open on a vault the address leaves
  // unnamed.
  useEffect(
    () => () => {
      catalog.value = null;
      status.value = null;
      metrics.value = null;
    },
    [],
  );

  const resolvedVaultName =
    vault || catalog.value?.vault_name || status.value?.vault_name || "";
  const vaultName = resolvedVaultName || "…";
  const vaultPath =
    catalog.value?.vault_path ||
    catalog.value?.vault ||
    status.value?.vault_path ||
    status.value?.vault ||
    "";
  const obsidianCtx: ObsidianContext = {
    vaultPath: vaultPath || undefined,
    vaultName: resolvedVaultName || undefined,
  };
  const vaultOpenUri = obsidianOpenVaultFromContext(obsidianCtx);
  const available = catalog.value?.available_vaults ?? [];
  const defaultVault = catalog.value?.default_vault;
  const topics = catalog.value?.topics.map((row) => row.topic) ?? [topic];
  const topicRow =
    findTopicRow(status.value, topic) ?? findTopicRow(catalog.value, topic);
  const chipLabel = flywheelLabel({
    compiledPresent: Boolean(topicRow?.compiled?.present),
    compileReady: topicRow?.compile_ready,
    stage: status.value?.compile?.stage,
  });
  const chipTone = flywheelTone(chipLabel);
  const { baseline: baselineScalar, source: baselineSource } =
    resolveTopicBaseline(status.value, metrics.value, topicRow);
  const baselineTone = baselineChipTone(baselineSource);
  const baselinePrefix = baselineChipPrefix(baselineSource);
  const baselineLabel =
    baselineScalar != null ? baselineScalar.toFixed(4) : "—";
  const fillPendingCount = topicRow?.suggestions?.pending ?? 0;
  // Open gaps count toward the Fill badge too. A gap you just filed has no
  // suggestion yet — discovery has not run — so counting suggestions alone left
  // the tab bare and the gap unfindable without opening the lane and knowing to
  // look. Both are "something here wants a decision", which is what the badge means.
  const fillOpenGapCount = topicRow?.gaps?.open_total ?? 0;
  const fillAttentionCount = fillPendingCount + fillOpenGapCount;
  // Drifted, not total: the badge is an attention signal, matching Fill's pending count.
  // Absent on a server whose wiki_status predates the notes summary — then no badge.
  const notesDriftedCount = topicRow?.notes?.drifted ?? 0;
  const llm = catalog.value?.llm;
  const llmChip: { label: string; tone: "ok" | "warn" | "bad" } | null =
    llm == null
      ? null
      : llm.available && llm.mode === "oauth"
        ? { label: "LLM · OAuth", tone: "ok" }
        : llm.available && llm.mode === "api_key"
          ? { label: "LLM · API key", tone: "warn" }
          : !llm.available && llm.reason === "credentials"
            ? { label: "LLM · no key", tone: "bad" }
            : !llm.available && llm.reason === "deps"
              ? { label: "LLM · deps", tone: "bad" }
              : null;

  /* Looking at a vault, nothing more: the configured default -- the vault an act acts
     on when it names none -- is moved only by the overview's make-default control. A
     selection is no process, so it clears the last creation's outcome line
     rather than leaving one about a vault no longer shown. */
  function selectVault(name: string) {
    onVaultChange(name);
    setChromeOutcome(null);
    writeAddress("vault", name);
  }

  async function showCreatedKb(name: string) {
    selectVault(name);
    setChromeOutcome("vault.create");
  }

  function selectTopic(name: string, process?: ProcessId) {
    onTopicChange(name);
    if (process) setChromeOutcome(process);
    writeAddress("topic", name);
  }

  function selectPane(next: PaneId) {
    onPaneChange(next);
    const url = new URL(window.location.href);
    // The default pane is the bare URL — no `?pane=` to strip off later.
    if (next === DEFAULT_PANE) url.searchParams.delete("pane");
    else url.searchParams.set("pane", next);
    // A tab click is a fresh destination, so any anchor coordinate left over
    // from a followed `NEXT STEP` is stale: keeping it would make a reload land
    // somewhere the user did not last choose.
    url.searchParams.delete("lane");
    url.searchParams.delete("focus");
    window.history.replaceState({}, "", url);
  }

  /* Cross-lane navigation, whole, in one module: the URL write, the one-shot
     arrival, the publish that lets a `ProcessOutcome` deep in a stage body
     reach the callback without a prop, and the scroll-and-tint on landing. */
  const { openAnchor, arrival } = useAnchorNavigation(
    onPaneChange,
    initialArrival,
  );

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
              {/* A link, not a button: a plain click is followed in place by
                  the shell, and a modified one opens the overview elsewhere. */}
              <a
                class="overview-return"
                href={levelAddress({ kind: "overview" }, window.location.href)}
                aria-label="Overview of every vault"
              >
                <span aria-hidden="true">‹‹ </span>Overview
              </a>
              <span class="brand-sep" aria-hidden="true">
                ·
              </span>
              {available.length >= 1 ? (
                <>
                  <label class="vault-picker vault-picker-inline">
                    <span class="sr-only">Vault shown</span>
                    <select
                      value={vault || vaultName}
                      onChange={(event) =>
                        selectVault((event.target as HTMLSelectElement).value)
                      }
                      aria-label="Vault shown"
                    >
                      {available.map((entry) => (
                        <option
                          value={entry.name}
                          key={entry.name}
                          disabled={!entry.ready}
                        >
                          {vaultOptionLabel(entry, defaultVault)}
                        </option>
                      ))}
                    </select>
                  </label>
                  {/* Only when it is the vault shown: the default otherwise
                      lives on the overview and in the options' mark. */}
                  {resolvedVaultName && resolvedVaultName === defaultVault ? (
                    <span class="health-chip neutral">default</span>
                  ) : null}
                </>
              ) : (
                <h1 class="vault-title">
                  <ObsidianLink
                    href={vaultOpenUri}
                    className="vault-title-link"
                  >
                    {vaultName}
                  </ObsidianLink>
                </h1>
              )}
              <span class="brand-sep" aria-hidden="true">
                ›
              </span>
              <label class="topic-picker topic-picker-inline">
                <span class="sr-only">Topic</span>
                <select
                  value={topic}
                  onChange={(event) =>
                    selectTopic((event.target as HTMLSelectElement).value)
                  }
                  aria-label="Topic"
                >
                  {(topics.includes(topic) ? topics : [topic, ...topics]).map(
                    (name) => (
                      <option value={name} key={name}>
                        {name}
                      </option>
                    ),
                  )}
                </select>
              </label>
              <button
                type="button"
                class="chrome-create-trigger"
                aria-expanded={showCreateDrawer}
                aria-controls="chrome-create-drawer"
                aria-label="Create a knowledge base or topic"
                onClick={() => setShowCreateDrawer((prev) => !prev)}
              >
                <Icon name="plus" size={16} />
              </button>
            </div>
          </div>

          <div class="chrome-status">
            {llmChip ? (
              <span class="chrome-chip">
                <span class={`llm-chip health-chip ${llmChip.tone}`}>
                  {llmChip.label}
                </span>
                <InfoPopover
                  id="chrome:llm"
                  title="Server LLM"
                  ariaLabel="About the server LLM status"
                  align="end"
                  whatThisIs="Server-side LLM powers Ask/query, Compile, Loop/Arena, and live eval."
                  whatToDoNext="Set CLAUDE_CODE_OAUTH_TOKEN (preferred -- subscription, no metered spend) or ANTHROPIC_API_KEY (metered) in the server environment."
                />
              </span>
            ) : null}

            <span class="chrome-chip">
              <span class={`baseline-chip health-chip ${baselineTone}`}>
                {baselinePrefix} · {baselineLabel}
                <span class="baseline-chip-topic"> · {topic}</span>
              </span>
              <InfoPopover
                id="chrome:baseline"
                title="Gate baseline"
                ariaLabel="About the gate baseline"
                align="end"
                whatThisIs={baselineChipTitle(topic, baselineSource)}
                whatToDoNext="Freeze a baseline from Improve once a scalar you trust is in hand."
              />
            </span>

            <span class="chrome-chip">
              <span class={`flywheel-chip health-chip ${chipTone}`}>
                {chipLabel}
              </span>
              <InfoPopover
                id="chrome:flywheel"
                title="Compile flywheel"
                ariaLabel="About compile flywheel status"
                align="end"
                whatThisIs="Tracks whether the selected topic has curated enough training data to compile a DSPy program, and whether that program is compiled."
                whatTheStatesMean={
                  <ul>
                    <li>
                      <strong>Curating</strong> -- still gathering training
                      examples.
                    </li>
                    <li>
                      <strong>Ready</strong> -- enough examples to compile.
                    </li>
                    <li>
                      <strong>Compiling</strong> -- a compile run is in
                      progress.
                    </li>
                    <li>
                      <strong>Compiled</strong> -- a program exists for this
                      topic.
                    </li>
                  </ul>
                }
                whatToDoNext="Curate more pages in Learn, or open Improve to compile once ready."
              />
            </span>

            <span class="mount-meta">
              {mount === "connecting"
                ? "connecting…"
                : `${mount} · ${updated.value ? updated.value.toLocaleTimeString() : "waiting…"}`}
            </span>
          </div>
        </div>

        <CreateDrawer
          open={showCreateDrawer}
          client={client}
          vault={resolvedVaultName}
          onClose={() => setShowCreateDrawer(false)}
          onCreatedKb={showCreatedKb}
          onCreatedTopic={(name) => selectTopic(name, "learn.create_topic")}
          onRefreshStatus={refreshStatus}
        />

        {/* The chrome's own outcome line. Both of its processes replace what
            the rest of the screen means -- a created topic or KB is a surface
            with nothing in it yet -- so each one names where to go and why. */}
        {chromeOutcome ? (
          <ProcessOutcome
            process={chromeOutcome}
            message={
              chromeOutcome === "learn.create_topic"
                ? `The topic is created in ${vaultName} and selected.`
                : undefined
            }
          />
        ) : null}

        <div class="app-chrome-band">
          <div class="chrome-controls">
            <nav class="pane-tabs" aria-label="Dashboard panes">
              <button
                type="button"
                class={pane === "home" ? "active" : ""}
                onClick={() => selectPane("home")}
              >
                <Icon name="lane:home" size={16} />
                <span class="pane-tab-label">Home</span>
              </button>
              <button
                type="button"
                class={pane === "learn" ? "active" : ""}
                onClick={() => selectPane("learn")}
              >
                <Icon name="lane:learn" size={16} />
                <span class="pane-tab-label">Learn</span>
              </button>
              <button
                type="button"
                class={pane === "answer" ? "active" : ""}
                onClick={() => selectPane("answer")}
              >
                <Icon name="lane:answer" size={16} />
                <span class="pane-tab-label">Answer</span>
              </button>
              <button
                type="button"
                class={pane === "improve" ? "active" : ""}
                onClick={() => selectPane("improve")}
              >
                <Icon name="lane:improve" size={16} />
                <span class="pane-tab-label">Improve</span>
              </button>
              <button
                type="button"
                class={pane === "fill" ? "active" : ""}
                onClick={() => selectPane("fill")}
              >
                <Icon name="lane:fill" size={16} />
                <span class="pane-tab-label">Fill</span>
                {fillAttentionCount > 0 ? (
                  <span
                    class="pane-tab-badge"
                    title={`${fillPendingCount} suggestion(s) awaiting review · ${fillOpenGapCount} open gap(s) awaiting discovery`}
                  >
                    {fillAttentionCount}
                  </span>
                ) : null}
              </button>
              <button
                type="button"
                class={pane === "tend" ? "active" : ""}
                onClick={() => selectPane("tend")}
              >
                <Icon name="lane:tend" size={16} />
                <span class="pane-tab-label">Tend</span>
                {notesDriftedCount > 0 ? (
                  <span
                    class="pane-tab-badge"
                    title="Notes whose anchors drifted"
                  >
                    {notesDriftedCount}
                  </span>
                ) : null}
              </button>
            </nav>

            <p class="vault-path" title={vaultPath}>
              <ObsidianLink href={vaultOpenUri} className="vault-path-link">
                {shortenPath(vaultPath) || "resolving vault path…"}
              </ObsidianLink>
              <Icon name="external-link" size={16} />
            </p>
          </div>
        </div>
      </header>

      {catalog.value?.llm?.available === false && !llmBannerDismissed.value ? (
        <aside class="loop-banner tone-argue llm-banner">
          <strong>Headless LLM off</strong>
          <span>
            {catalog.value.llm.reason === "deps" ? (
              <>
                Credentials found but eval dependencies are missing. Restart the
                server with: <code>uv run --extra evals knotica mcp …</code>
              </>
            ) : (
              <>
                Ask, Arena, Compile and live evals need credentials. Set{" "}
                <code>CLAUDE_CODE_OAUTH_TOKEN</code> (preferred) or{" "}
                <code>ANTHROPIC_API_KEY</code> in the server environment.
              </>
            )}
          </span>
          <button
            type="button"
            onClick={() => (llmBannerDismissed.value = true)}
          >
            Dismiss
          </button>
        </aside>
      ) : null}

      {error.value ? (
        <aside role="alert">
          <p>MCP read failed: {error.value}</p>
          {errorRemediationHint(error.value) ? (
            <p class="muted">{errorRemediationHint(error.value)}</p>
          ) : null}
        </aside>
      ) : null}

      {pane === "home" ? (
        // Home owns its own cross-topic `view="attention"` read, so it takes
        // no `status`/`topic` from the app poll — only the client, the vault
        // it reads across, and the one navigation callback. That callback is
        // no longer Home's alone: it is the single `openAnchor` every lane may
        // hold, and Home's privilege is now that it *routes on nothing else*.
        <HomeLane
          client={client}
          vault={resolvedVaultName}
          onOpenAnchor={openAnchor}
        />
      ) : null}
      {pane === "improve" ? (
        <ImproveLane
          client={client}
          topic={topic}
          vault={resolvedVaultName}
          arrivalStage={arrival?.lane === "improve" ? arrival.stage : null}
          status={status.value}
          metrics={metrics.value}
          obsidianCtx={obsidianCtx}
          onStatusRefresh={() => refreshStatus(true)}
        />
      ) : null}
      {pane === "tend" ? (
        <TendLane
          client={client}
          vault={resolvedVaultName}
          topic={topic}
          obsidianCtx={obsidianCtx}
        />
      ) : null}
      {pane === "learn" ? (
        <LearnLane
          client={client}
          topic={topic}
          vault={resolvedVaultName}
          obsidianCtx={obsidianCtx}
        />
      ) : null}
      {pane === "answer" ? (
        <AnswerLane
          client={client}
          topic={topic}
          vault={resolvedVaultName}
          obsidianCtx={obsidianCtx}
          status={status.value}
        />
      ) : null}
      {pane === "fill" ? (
        <FillLane
          client={client}
          topic={topic}
          vault={resolvedVaultName}
          status={status.value}
          onStatusRefresh={() => refreshStatus(false)}
        />
      ) : null}
    </>
  );
}
