import type { ProcessId, ProcessMeta } from "../processContract";

/**
 * The two vault-level processes: creating a vault, from the app chrome, and
 * making one the configured default, from the overview.
 *
 * Keyed by `Extract<ProcessId, "vault.*">` rather than by a hand-written union:
 * the `Record` is exhaustive over exactly the ids in this namespace, so a new
 * `vault.*` id added to `ProcessId` is a compile error here until its row is
 * written, and a row belonging to another namespace cannot be filed here by
 * accident. The id namespace is the split axis because rows change together
 * per lane -- which is how every migration wave was scoped.
 */
export const VAULT_PROCESSES: Record<
  Extract<ProcessId, `vault.${string}`>,
  ProcessMeta
> = {
  "vault.create": {
    lane: "learn",
    stage: null,
    // Ships under the same `Create` label as the topic form beside it; they
    // are two forms in one drawer, told apart by which fields they carry.
    title: "Create",
    spend: "free",
    mutates: true,
    dispatch: "client",
    clientMethod: "vaultCreate",
    why: "A wiki lives in its own git repository at a path you choose, and until one exists there is nowhere for a topic, a page, a note or an eval to be written.",
    willDo:
      "Creates the vault at the path you gave, seeds its first topic if you named one, and shows it here. The default stays as it is. Nothing is billed. It writes a new repository and never touches a vault that already exists.",
    previewMode: "none",
    progressMode: "busy",
    outcomeMode: "refresh",
    outcomeFallback:
      "The knowledge base is created and shown. The default is unchanged.",
    next: {
      kind: "always",
      go: {
        lane: "learn",
        stage: "source",
        why: "A new knowledge base has no pages — storing a source is what gives it something to be a wiki about.",
      },
    },
  },

  "vault.use": {
    // Per-vault and mechanical, which is Tend's half of the lane
    // discriminator; `lane` must be a pane and the overview, where the
    // make-default control sits, is none.
    lane: "tend",
    stage: null,
    title: "Make default",
    // The act bills nothing and arms nothing: the loop works only on topics
    // switched on, in every vault, whichever one is the default.
    spend: "free",
    // Rewrites which vault is the default in the config; no wiki content changes.
    mutates: false,
    dispatch: "client",
    clientMethod: "vaultUse",
    why: "The configured default is the vault an act acts on when it names none, and only an act of its own may move it.",
    willDo:
      "Writes this vault as the configured default in config.toml. The default is the vault an act acts on when it names none. The loop works only on topics switched on, in every vault, so this starts no loop work and bills nothing. Nothing in any vault changes; making another vault the default is the same control.",
    previewMode: "armed",
    progressMode: "busy",
    // The control composes the sentence from `use`'s own answer.
    outcomeMode: "result",
    next: {
      kind: "terminal",
      why: "Nothing follows here: the overview shows the new default mark.",
    },
  },
};
