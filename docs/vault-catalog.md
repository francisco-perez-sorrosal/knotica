# Vault charters, the catalog and the check

A vault states what it covers in a charter its owner approves. The catalog is a generated listing of every configured vault, built from those charters, from each topic's charter and from each vault's index. The check asks the catalog which vault or topic covers a question. It uses search alone, with no model, and writes nothing.

The acts are on the `vault` tool (`vault action=charter`, `catalog_build`, `catalog_create`, `coverage`) and on the command line (`knotica vault charter`, `knotica vault catalog`, `knotica vault coverage`). The plugin command `/knotica:charter --vault <name>` drafts a charter with the owner. This page explains how the pieces fit. Every argument and default, every answer field, every refusal and the full list of limits are in the [reference](reference.md).

> [!IMPORTANT]
> The catalog answers from its last build, not from the vaults as they stand. A vault that gained commits since the last build still answers from the older listing until a build refreshes it. The check's answer says how current the catalog is.

## The vault charter

A vault's charter lives at `.knotica/charter.json` at the vault's root. It holds the vault's kind (`subject`, `project` or `personal`), a `summary`, the areas it `covers`, the areas it `leaves_out` and the owner's own sentences in `owner_words`. The limits on each field are in the reference.

**Read it:**

```bash
knotica vault charter --vault main
```

A charter is `set`, `absent` (the vault has none) or `unreadable`, with the reason in the answer. A charter written by a newer build of knotica reads `set`, with the fields this build knows and a mark that it is newer; this build refuses to approve over it.

**Approve it.** Only a person approves a charter. A dry run is the default; `--apply` commits it.

```bash
knotica vault charter approve --vault main --kind subject --summary "What the vault is for" --covers "First area" --covers "Second area"
knotica vault charter approve --vault main --kind subject --summary "What the vault is for" --apply
```

The approval is class `instrument`. Any caller that is not a person is refused with the fix "ask the person". The plugin command drafts the fields from the owner's words, shows the draft and applies it only after the owner approves it in the conversation.

Only the charter's own act writes `.knotica/charter.json`. The merge guard refuses any merge that would add, change, delete or link it.

## The catalog

The catalog is a small git vault, registered in the machine's configuration under `catalog_vault`, beside `default_vault`. It holds:

- `SCHEMA.md`, its fixed constitution, and `log.md`, its log;
- `vaults/`, the scored listing and nothing else: for each knowledge vault a `vault.md`, and one page per topic under its `topics/`;
- `about/`, the pages of what the check does not score;
- `.knotica/catalog.json`, the stamp of what each build listed: each vault's commit, or the reason it could not be read.

A build reads each knowledge vault at the newest commit of its default branch, through git and never the working tree. The build's dry run is the default; `--apply` commits the listing as one commit. When nothing changed, nothing is committed. A build refuses while the catalog holds changes that are not committed.

```bash
knotica vault catalog
knotica vault catalog --apply
```

**Create it.** Creating the catalog is also a person's act (class `instrument`). It makes the folder, writes the first build in one commit and registers the catalog. The folder must not exist yet, or must be empty. A dry run is the default.

```bash
knotica vault catalog create --name catalog --path ~/vaults/catalog
knotica vault catalog create --name catalog --path ~/vaults/catalog --apply
```

With no catalog registered, `knotica vault catalog` offers to create one. At a terminal it asks; `--yes` accepts the proposed name and folder without asking.

**Keep it read-only.** The catalog is never a machine's default vault. `search`, `read_page` and `vault action=status` may read it by name. Other units refuse it. A person who edits the catalog by hand is reported as a change by hand; the next build restores the listing.

## The check

```bash
knotica vault coverage "How do I rotate a signing key?"
```

The check reads the catalog and each knowledge vault's tip, and none of their content. It answers one of three verdicts:

| Verdict | Meaning | What follows |
|---------|---------|--------------|
| `covered` | A topic of a vault covers the question. | The answer names the vault and the topic to open. |
| `no_topic` | A vault is the question's home, and none of its topics covers it. | The answer names the vault as home and says to search it first. A gap report for it is offered only if its pages do not answer. |
| `uncovered` | Nothing covers the question. | With a nearest vault, the answer names it and says to search it first. With none near, the answer says the question is not answered here and that a new topic or vault is wanted. |

With no usable catalog the state is `no_catalog`, with the reason `not_built` (the answer offers to create one) or `unreadable` (nothing relies on the catalog). Every answer that has a catalog also says how current it is: `current`, `stale` (a build would refresh some vaults) or `changed_by_hand`.

Question length, the thresholds that grade how well an entry covers a question, and the rule behind each verdict are in the reference.

## Filing a gap

An `uncovered` or `no_topic` answer carries a ready gap report with four fields. The check never files it. File the report with the `gap_report` tool only when the person agrees; filing is a separate write.

## The control center

`knotica overview` and `vault action=overview` show each configured vault's `managed` value:

- `connected`: the catalog lists the vault at its present state.
- `stale`: the catalog lists the vault at an older state.
- `standalone`: the vault is on its own, with a reason: `no_charter`, `charter_unreadable`, `no_catalog`, `catalog_unreadable` or `not_listed`.

The catalog's own row has `managed: catalog` and a `catalog_state`: `current`, `stale` or `changed_by_hand`. A vault or the catalog that cannot be read appears with `status: unavailable` and a reason. The full field list is in the [overview section of the reference](reference.md#the-overview-every-configured-vault-in-one-read).

## Limits

Every limit, every default and every refusal with its code and fix is in the [reference](reference.md#the-vault-charter-and-the-catalog). Limits that bear on what a person can rely on:

- The check answers from the catalog's last build.
- The check grades each entry by search's score and by its share of the question's words; it asks no model.
- Only a person approves a charter or creates the catalog.
- No unit writes a topic's charter, goals or any other record of a topic. The configuration changes only when the catalog is created.
