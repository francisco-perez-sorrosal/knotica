/**
 * The overview's half of `ToolClient`: the one read that lists every
 * configured vault, and the one write that changes which of them is the
 * default.
 *
 * Both go to the `vault` dispatcher, which is registered beside the lanes
 * rather than among them, so this group sits beside the lane groups too.
 */

import type { ToolCallGroup } from "../toolClientCore";

import type { VaultOverview } from "./types";

export interface OverviewToolCalls {
  vaultOverview(): Promise<VaultOverview>;
  vaultUse(name: string): Promise<Record<string, unknown>>;
}

export const overviewToolCalls: ToolCallGroup<OverviewToolCalls> = {
  vaultOverview(): Promise<VaultOverview> {
    return this.call("vault", { action: "overview" });
  },

  vaultUse(name: string): Promise<Record<string, unknown>> {
    return this.call("vault", { action: "use", name });
  },
};
