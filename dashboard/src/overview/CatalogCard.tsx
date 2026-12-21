import type { JSX } from "preact";

import { CopyBlock } from "../CopyBlock";
import { Icon } from "../icons";
import {
  CATALOG_BUILD_COMMAND,
  catalogStateWords,
  relativeTime,
  vaultReasonWords,
} from "./overviewWords";
import type {
  OverviewCatalogRead,
  OverviewVault,
  OverviewVaultHole,
} from "./types";

// The catalog, apart from the vaults: a card of its own that says its state, its
// newest build and how many vaults it lists. It takes data and calls nothing, and
// it is no place to open and no vault to make the default, so it has no link and
// no control. Its state colours its words only, as the vault cards' states do.

/** What the overview holds for the catalog: its row, or the hole of one that cannot be read. */
export type CatalogEntry = OverviewCatalogRead | OverviewVaultHole;

/** Whether an entry of the answer is the catalog's, however it was read. */
export const isCatalogEntry = (vault: OverviewVault): vault is CatalogEntry =>
  vault.managed === "catalog";

/** The states a build mends, each with the words that lead into its command. */
const BUILD_ACTS = new Map([
  ["stale", "A build refreshes it:"],
  ["changed_by_hand", "A build restores it:"],
]);

const COMMIT_CHARS = 8;

export interface CatalogCardProps {
  catalog: CatalogEntry;
  /** Ms since the epoch, passed in so the card reads no clock. */
  now: number;
}

export function CatalogCard({ catalog, now }: CatalogCardProps): JSX.Element {
  const headingId = `catalog-card-${catalog.name}`;
  const readable = catalog.status === "catalog";
  return (
    <section
      class="vault-card catalog-card"
      aria-labelledby={headingId}
      data-tone={readable ? undefined : "neutral"}
    >
      <header class="vault-card-head">
        <h2 id={headingId}>
          <span class="microlabel">Catalog</span> {catalog.name}
        </h2>
        {catalog.default ? <span class="vault-card-mark">default</span> : null}
        {readable ? <StateWord state={catalog.catalog_state} /> : null}
      </header>
      {readable ? (
        <CatalogBody catalog={catalog} now={now} />
      ) : (
        <p class="vault-card-hole">
          <Icon name="state:unknown" /> {vaultReasonWords(catalog.reason)}
        </p>
      )}
    </section>
  );
}

function StateWord({ state }: { state: string }): JSX.Element {
  const { text, tone } = catalogStateWords(state);
  return (
    <span class="vault-card-managed" data-tone={tone}>
      {text}
    </span>
  );
}

function CatalogBody({
  catalog,
  now,
}: {
  catalog: OverviewCatalogRead;
  now: number;
}): JSX.Element {
  const lead = BUILD_ACTS.get(catalog.catalog_state);
  return (
    <div class="vault-card-body">
      <p class="catalog-card-facts">
        <Built at={catalog.built_at} now={now} />
        {catalog.built_commit === null ? null : (
          <>
            {" · "}
            <code>{catalog.built_commit.slice(0, COMMIT_CHARS)}</code>
          </>
        )}
        {` · lists ${catalog.vaults_listed} ${catalog.vaults_listed === 1 ? "vault" : "vaults"}`}
      </p>
      {lead === undefined ? null : (
        <div class="catalog-card-act">
          <p>{lead}</p>
          <CopyBlock
            code={CATALOG_BUILD_COMMAND}
            actionLabel="Copy the build command"
          />
        </div>
      )}
    </div>
  );
}

function Built({ at, now }: { at: string | null; now: number }): JSX.Element {
  return at === null ? (
    <>no build yet</>
  ) : (
    <time dateTime={at}>{`built ${relativeTime(at, now)}`}</time>
  );
}
