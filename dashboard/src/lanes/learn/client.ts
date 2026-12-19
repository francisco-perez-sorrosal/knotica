/**
 * Learn's half of `ToolClient`: the read-only ingest-activity feed, and the
 * one write the lane owns, a topic added to a vault.
 *
 * Both go to the **`learn` lane dispatcher** -- its `ingest_activity_read` and
 * `create_topic` actions are lane actions, not registered tools
 * (`docs/reference.md`, "Operator verbs").
 */

import type { ToolCallGroup } from "../../toolClientCore";

import type { IngestActivity } from "./types";

/** The registered tool every call in this group dispatches through. */
const LANE = "learn";

export interface LearnToolCalls {
  ingestActivityRead(
    topic: string,
    vault?: string,
    runId?: string,
  ): Promise<IngestActivity>;
  /**
   * `vault action=create` seeds at most one topic, so every topic after the
   * first comes from here. The vault is required: a topic is written where the
   * person is looking, and an empty name would fall to the configured default,
   * the vault an act acts on when it names none.
   *
   * Deterministic and unbilled -- no server-side model -- so it keeps the
   * default request timeout rather than the LLM deadline.
   */
  createTopic(
    topic: string,
    vault: string,
    description?: string,
  ): Promise<Record<string, unknown>>;
}

export const learnToolCalls: ToolCallGroup<LearnToolCalls> = {
  ingestActivityRead(
    topic: string,
    vault = "",
    runId = "",
  ): Promise<IngestActivity> {
    return this.call(LANE, {
      action: "ingest_activity_read",
      topic,
      vault,
      run_id: runId,
      limit: 120,
    });
  },

  createTopic(
    topic: string,
    vault: string,
    description = "",
  ): Promise<Record<string, unknown>> {
    return this.call(LANE, {
      action: "create_topic",
      topic,
      description,
      vault,
    });
  },
};
