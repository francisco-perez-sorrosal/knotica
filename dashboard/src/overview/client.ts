/**
 * The overview's half of `ToolClient`: the one read that lists every
 * configured vault, the write that adds one, and the one write that changes
 * which of them is the default.
 *
 * All go to the `vault` dispatcher, which is registered beside the lanes
 * rather than among them, so this group sits beside the lane groups too.
 */

import type { ToolCallGroup } from "../toolClientCore";

import type { VaultOverview } from "./types";

export interface OverviewToolCalls {
  vaultOverview(): Promise<VaultOverview>;
  vaultUse(name: string): Promise<Record<string, unknown>>;
  /**
   * Adds a vault to this machine's and seeds its first topic when one is named.
   * It never becomes the default -- `use` alone moves that -- so the call has
   * no way to ask for it.
   */
  vaultCreate(
    name: string,
    path: string,
    topic?: string,
  ): Promise<Record<string, unknown>>;
}

export const overviewToolCalls: ToolCallGroup<OverviewToolCalls> = {
  vaultOverview(): Promise<VaultOverview> {
    return this.call("vault", { action: "overview" });
  },

  vaultUse(name: string): Promise<Record<string, unknown>> {
    return this.call("vault", { action: "use", name });
  },

  vaultCreate(
    name: string,
    path: string,
    topic = "",
  ): Promise<Record<string, unknown>> {
    return this.call("vault", {
      action: "create",
      name,
      path,
      topic,
      make_default: false,
    });
  },
};
