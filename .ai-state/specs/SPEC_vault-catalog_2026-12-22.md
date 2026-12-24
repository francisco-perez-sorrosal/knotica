# SPEC — knotica charters and the vault catalog: a vault states in a charter its owner approves what it covers, a generated catalog lists every vault, and an answerability check routes a question from search alone

| Field | Value |
|---|---|
| **Feature** | A vault states, in a charter its owner approves, what it covers and which kind it is (subject, project or personal). A catalog, generated mechanically from those charters, from each topic's charter and from each vault's index, lists every configured vault with its repository, its topics and what each covers, as a small git vault the existing search reads by name. An answerability check over that catalog tells, from search alone and with no model, which vaults and topics cover a question and how well, or that nothing does, naming the nearest vault and a gap report ready to file on a person's go-ahead. The control center shows which vaults are connected, on their own or stale; the server's routing spans vaults; and the falsifier's rule is fixed before its first, offline reading. |
| **Status** | Built and verified: pass with findings (see "Verification"). The build is committed on the branch `lane/vc-G` of the clone `tmp/lanes/vc-G` (base `497a7fdc`; head `193a84c6` when this record was written; 84 commits, 156 files, +26,798 and -930 lines, documents included). The plan ran as 61 steps in lane folders `0`, `a`, `b`, `c`, `d`, `e`, `g`, `h`, `i`, `j`, `k`, `l`, `m`, `n`, `p` and `s`, with five steps added by amendment (17b, 17c, 17d, 23b, 37b); its 30 coordinator amendments (CA-1 to CA-30) record what changed. The eight acceptance files hold 329 nodes (collected at the head): 308 at the plan, 328 after the acceptance stage added the refused build and the wider addresses, 329 after the last correction. Of the 33 requirements and 57 criteria, REQ-30 and AC-46 to AC-48 are the owner's, after landing. Not done, and the owner's: a charter approved on each of his vaults, the first build from his configuration and the "See" read once on five questions he writes (AC-46 to AC-48), with its dated row of `ROADMAP.md` § 4; the push; the restart of the loop's daemon and of Claude Desktop, which picks up the new build. The checkpoints after the documents and the verifier's run follow this record. |
| **Tier** | Full |
| **Sources** | The pipeline's `SYSTEMS_PLAN.md` (33 requirements, 57 acceptance criteria, its amendments A-1 to A-17 and "Fitted to the trials"), its `INTERFACE_DESIGN.md` (the public contract), its `TRIAL_OUTCOME.md` (six trials run before any production code), its `ACCEPTANCE_TESTS.md` (the outer loop: 329 nodes in eight files), its `traceability.yml` (1,091 entries, merged from 15 lane fragments), its `IMPLEMENTATION_PLAN.md` (61 steps and the coordinator's amendments CA-1 to CA-30), its `PIN_MOVES.md` and the lanes' `LEARNINGS.md` |
| **Date** | 2026-12-22 |

Roadmap step: "Charters and the vault catalog" in `ROADMAP.md` § 10 (step 2.3).

## Goal

A vault states, in a charter its owner approves, what it covers and which kind it is (subject, project or personal). A catalog, generated mechanically from those charters, from each topic's charter and from each vault's index, lists every configured vault with its repository, its topics and what each covers, as a small git vault the existing search reads by name. An answerability check over that catalog tells, from search alone and with no model, which vaults and topics cover a question and how well, or that nothing does, naming the nearest vault and a gap report ready to file on a person's go-ahead. The control center shows which vaults are connected, on their own or stale; the server's routing spans vaults; and the falsifier's rule is fixed before its first, offline reading.

## Acceptance criteria

The criteria stand as they are in force after the amendments in "Amended during the build".

Every criterion except AC-46 to AC-48 is verified on scratch vaults and a scratch configuration that a test builds. The test writes whatever vault charters, topic charters, index entries, pages, remotes and history the criterion needs. No criterion asks a model: where a unit could reach one, `FakeLLMClient` records no request. No criterion contacts a network: a remote is an address set on a scratch repository and never fetched. No criterion reads or writes the owner's vaults or the owner's configuration.

**Landed steps' acceptance tests.** A landed step's acceptance test may hold a pin on a total or a closed set that this step grows by necessity: the census totals and the exact set of person-only units; the top-level command names, which move by exactly `vault`, and their count, which moves from 13 to 14; the fields of the overview's vault row and the values of a vault's management state; the values of `Knotica-Operation`; the merge guard's list; and the dashboard's sentence for a vault managed on its own. The count of plugin commands does not move. Each such pin moves by exactly what this step adds, and each move is listed in the step's archive. No other line of a landed acceptance test changes.

**Writes nothing.** To write nothing is to make no commit; to create, move or delete no branch or other ref; to change no file that git tracks; and to create no file that git would show as untracked, in any configured vault and in the catalog; and to leave the machine's configuration unchanged. Files that git ignores are not counted, and neither are git's own internal files.

**Thresholds.** The check's cover share is fixed by its own record, and its close threshold follows from the falsifier's measurement (REQ-18, REQ-26). A criterion about levels reads both from the check's own answer and never assumes their values.

**The vault's charter**

- [ ] AC-01 (REQ-01): On a vault with no charter, the charter's act in dry run with nothing drafted answers its rules, one sentence for each of the kind, `summary`, `covers`, `leaves_out` and `owner_words`. It answers one problem for each required field that is missing (the kind, `summary`, `covers` and `owner_words`), and writes nothing.
- [ ] AC-02 (REQ-01): With a valid draft, the dry run answers no problem; the charter exactly as an apply with the same arguments would store it, with the stamp it would carry; its changes against the stored charter (on a vault with none, that the charter is new, naming no field); and that it would commit. It writes nothing, `FakeLLMClient` records no request, and it answers the same while another process holds the vault's lock.
- [ ] AC-03 (REQ-02): An apply with a valid draft, made once by a caller declared `human` and once by a call that declares no principal, each on a scratch vault of its own, writes the vault's charter at `.knotica/charter.json` in exactly one new commit on the default branch. The commit carries the caller's principal and, in `Knotica-Operation`, a value of its own for a vault charter's approval. The stored `approved_at` is the injected clock's time and `approved_by` is the caller's principal (`owner` for the undeclared call). No file other than the charter and the vault's `log.md` changes. The answer says that it committed and names the commit.
- [ ] AC-04 (REQ-02, REQ-27): An apply by a principal of each of the kinds `agent`, `gate` and `policy` is refused with `ACCESS_DENIED`, on the tool surface and on the command line, writing nothing. The refusal says that approving a vault's charter is a person's act and to ask the person, and never tells the caller to declare itself as another principal. Under a test policy that grants `instrument` to `agent`, the agent's apply is still refused where the commit is made, writing nothing.
- [ ] AC-05 (REQ-02): An apply whose draft equals the stored charter makes no commit, answers that it committed nothing, and leaves the stored `approved_at` and `approved_by` unchanged. An apply that changes one entry of `covers`, and then one that changes the kind from `subject` to `project`, each make one commit that replaces the whole charter with a new stamp, and each answer's changes name what changed.
- [ ] AC-06 (REQ-02): An apply whose dry run would answer any problem is refused with `INVALID_ARGUMENT`, naming the first problem and how many there are, and writes nothing; it is refused the same way while another process holds the vault's lock. With a valid draft and the lock held past its wait, the apply answers `LOCK_BUSY` and writes nothing. On a vault whose writer floor is above this build's level, it answers `WRITER_FLOOR` and writes nothing. With a merge in progress in the vault, whether it was there at the first look or began while the apply waited for the lock, it is refused with `GIT_ERROR`, naming the merge and its fix, writes nothing, and the merge is still in progress afterwards.
- [ ] AC-07 (REQ-03): Each draft below differs from a valid draft in one way, and its dry run answers exactly one problem, which names the field, says what is wrong and gives the fix:
  - no kind; a kind of "team"; a kind of "Subject";
  - an empty `summary`; a `summary` of 1,025 code points;
  - an empty `covers`; 13 entries in `covers`; an entry of `covers` of 121 code points; an entry of `covers` holding a line break; the same entry twice in `covers`;
  - 13 entries in `leaves_out`; an entry of `leaves_out` holding a line break;
  - an empty `owner_words`; `owner_words` of 2,001 code points.

  For each of the three kinds, a draft with a `summary` of 1,024 code points, each a character outside the Basic Multilingual Plane, 12 entries in `covers` of 120 code points each, no entry in `leaves_out`, and `owner_words` of 2,000 code points answers no problem.
- [ ] AC-08 (REQ-04): The charter's read answers, on each surface: `absent` for a vault with no charter; after an apply, `set` with the kind, `summary`, `covers`, `leaves_out`, `owner_words`, `approved_at` and `approved_by` as stored, each list in its stored order; `unreadable` with `malformed` for a charter that is not valid JSON; and `unreadable` with `read_failed` for one that is not UTF-8 text. It writes nothing. A principal of each of the four kinds gets the answer, and so does one under a test policy that grants only `read`.
- [ ] AC-09 (REQ-05): All of the following hold:
  - A stored charter of `schema_version` 2 holding a field this build does not know reads `set` with the fields it knows. An apply over it is refused with `INVALID_FRONTMATTER`, saying a newer knotica wrote it, and writes nothing.
  - A stored charter of `schema_version` 1 holding a field this build does not know: an apply that changes `summary` keeps that field and its value unchanged.
  - A stored charter whose fields break a rule of REQ-03 (a kind of "team"; 13 entries in `covers`) reads `unreadable` with `malformed`. An apply over it, and over a charter that is not valid JSON, is refused with `INVALID_FRONTMATTER`, writing nothing.
  - A link at `.knotica/charter.json` that points at a valid charter outside the vault reads `unreadable`. After a build, no file of the catalog holds a word found only in the linked file, and an apply on that vault is refused, writing nothing.
- [ ] AC-10 (REQ-06): Three pieces of published work (step 2.2), each holding a commit made by hand: one adds the vault's charter, one changes it and one deletes it. When the gate judges each, the merge guard refuses the merge, naming `.knotica/charter.json`; the work is kept as refused work, as it is for a topic's charter; and the charter on the default branch is unchanged. Published work that changes only a page is judged as at the base.
- [ ] AC-11 (REQ-07): Take a word found only in a vault's charter. `search` on that vault returns no hit for it; `wiki_status` in its `scope` view does not list the vault's `.knotica` folder as a topic; lint of the vault reports nothing about the charter; and the request `FakeLLMClient` records for a `query` on that vault holds no such word.
- [ ] AC-12 (REQ-08): The plugin's conversation for a vault's charter, read from the plugin's command text, does all of the following: it reads the vault's charter; asks the owner for a few sentences; learns the rules from a dry run with nothing drafted; drafts the kind, `summary`, `covers` and `leaves_out`, with the owner's sentences in `owner_words` verbatim; dry-runs until no problem is left; shows the owner the draft and its changes; asks Approve, Edit or Cancel; applies only after Approve; leaves every principal field empty; and offers to build the catalog as a next step without doing it. Its conversation for a topic is unchanged.
- [ ] AC-56 (REQ-01, REQ-02): On a vault whose checkout is on another branch, and on one whose head is detached, each with a valid draft: the dry run answers one problem that names the vault, what is checked out and the default branch, with the fix to check out the default branch, and answers that it would not commit; the apply by a person, on the tool surface and on the command line, is refused with `INVALID_ARGUMENT` naming that problem. No commit is made on any branch, and the checkout and every ref are as they were. After the default branch is checked out, the same apply commits the charter there.

**The catalog**

- [ ] AC-13 (REQ-09, REQ-10, REQ-12): The scratch configuration names, beside the catalog, three knowledge vaults:
  - alpha, with a charter of kind `subject` and the topics t1 (with an approved topic charter), t2 (no topic charter; an index description line and two pages with index entries) and t3 (created with no description, no pages);
  - beta, with no charter and two topics, each with an index description line and one page with an index entry;
  - gamma, configured at a folder that does not exist.

  After a build, the build's answer lists alpha, beta and gamma, in that order, and the catalog holds, as `search` on the catalog finds it and `read_page` reads it:
  - for alpha: its kind, `summary`, `covers` and `leaves_out`; its repository; the newest commit of its default branch; and the topics t1, t2 and t3, in that order. t1 shows its topic charter's `summary`, `covers` and `leaves_out`; t2 shows its index description line and its two pages' entries in the index's order; t3 is listed by name and says it has no description;
  - for beta: its name, its repository, its newest commit and its two topics with their index description lines and page entries, and that it has no charter;
  - for gamma: its name and the reason `missing`, with no topic and no repository.
- [ ] AC-14 (REQ-09): In alpha, a file changed and not committed, a page committed only on a claim's branch, and the vault's checkout detached at an older commit change nothing the catalog lists for alpha. What it lists is what a build lists when none of them exists, at the newest commit of the default branch.
- [ ] AC-15 (REQ-09): alpha's `index.md` is replaced by a link to a file outside the vault that holds a unique marker. After a build, no file of the catalog holds the marker, and alpha's topics are listed by name with no index description and no page entry.
- [ ] AC-58 (REQ-10): A vault's index holds entries of topic t2 under t1's heading and entries of topic t3 above the first heading, and t3 has no heading. After a build, t2's page holds t2's entries and t3's page holds t3's, each in the index's order, and t1's page holds neither.
- [ ] AC-59 (REQ-10): An entry under a section that names no topic of the vault is on no topic's page, whatever its link names. An entry whose link names no topic of the vault is on the page of the topic whose section holds it.
- [ ] AC-16 (REQ-11): With `origin` set on a scratch vault to each address in the first column, the catalog lists the repository in the second:

  | The vault's `origin` | Repository listed |
  |---|---|
  | `https://example.invalid/team/a.git` | the same |
  | `https://tok3n@example.invalid/team/a.git` | `https://example.invalid/team/a.git` |
  | `https://user:s3cret@example.invalid/team/a.git` | `https://example.invalid/team/a.git` |
  | `git@example.invalid:team/a.git` | the same |
  | `ssh://git@example.invalid/team/a.git` | the same |
  | `ssh://user:s3cret@example.invalid/team/a.git` | `ssh://user@example.invalid/team/a.git` |
  | the first address, followed by a query string that carries "tok3n" and by a fragment | the first address |
  | a local path to a bare repository, with no scheme | the same |
  | no remote at all | none, and the catalog says the vault has no remote |
  | only a remote named `upstream` | none, and the catalog says the vault has no remote |

  No file of the catalog holds "tok3n" or "s3cret", and the build succeeds with every address unreachable.
- [ ] AC-17 (REQ-12): With a catalog registered, the build in dry run answers the vaults whose listing it would add, change and remove, each list in name order, and whether it would commit; it writes nothing. With apply, it makes exactly one new commit in the catalog, carrying the caller's principal and, in `Knotica-Operation`, a value of its own for the build. It makes no commit in any knowledge vault and leaves the configuration unchanged. Its answer lists every vault it lists, in name order, each with its charter's state, its repository and its topics' names, and says whether it committed and the commit. A second apply with nothing changed makes no commit and says that nothing changed.
- [ ] AC-18 (REQ-12): Two scratch configurations name the same three vaults, under the same names and at the same commits, each with a new catalog of its own. Built with the injected clock one day apart, the two catalogs hold the same bytes in every file other than their `log.md`, and no file of either other than `log.md` holds the time of its build; each `log.md` holds one dated entry for each build of its catalog, as every vault's log does (entries of one day share a heading, and a newer entry replaces an older one that names the same page). After a page is committed in alpha, the next build makes one commit, and its answer names alpha, and only alpha, as changed. A third catalog, built ten times through other states of the same vaults and then at the same final commits, gives the check, for a fixed question, the same entries with the same scores as the catalog built once.
- [ ] AC-19 (REQ-13): On a configuration with no catalog registered, creating the catalog, once by a caller declared `human` and once by a call that declares no principal, each on a scratch configuration of its own, given a name and a folder that does not exist:
  - in dry run, answers that it would create the catalog in that folder and register it under that name, and writes nothing: the folder is not created and the configuration is unchanged;
  - with apply, creates the folder as a git repository, registers it in the configuration under that name, and makes the catalog's first commit, which holds the listing and carries the caller's principal and the build's value of `Knotica-Operation`. `vault` with `list` then names it, and `search` with that name as `vault` answers from it.

  Creating the catalog is refused, writing nothing and naming the cause and the fix, when it is given no name or no folder, when the name is already configured, when the folder exists and holds files, and when a catalog is already registered; the last refusal names the registered catalog.
- [ ] AC-49 (REQ-13, REQ-27): All of the following hold, on the tool surface and on the command line:
  - Creating the catalog by a principal of each of the kinds `agent`, `gate` and `policy`, in dry run and with apply, whatever its arguments, is refused with `ACCESS_DENIED`. The refusal says that creating the catalog is a person's act and to ask the person, and never tells the caller to declare itself as another principal. No folder is created, the configuration is unchanged, and nothing else is written.
  - Under a test policy that grants `instrument` to `agent`, the agent's apply is still refused where the folder and the configuration would be written, and nothing is written.
  - With no catalog registered, the build by a caller of each of the four kinds, in dry run and with apply, is not refused and writes nothing: no folder is created and the configuration is unchanged. It answers the offer of REQ-13 (AC-50).
  - With a catalog registered, the build with apply by a principal of each of the four kinds makes its commit, carrying that principal. On the tool surface, a name and a folder given to it change nothing it does, and its answer names the registered catalog; on the command line, `knotica vault catalog` given a name or a folder option exits 2, writing nothing.
- [ ] AC-50 (REQ-13, REQ-20): On a configuration naming vaults alpha (the default, at a folder F) and beta and no catalog, the build in either mode answers the offer: that the machine has no catalog; the question for the person; a name and a folder as what creating needs, proposed as "knotica-catalog" and that name beside F's parent folder; the creating call, in dry run; and that creating is a person's act. With "knotica-catalog" configured, the proposed name is "knotica-catalog-2". With no default vault, the folder is proposed beside beta's or alpha's folder, whichever name comes first. The check on the same configuration carries the same offer, word for word. Neither writes anything.
- [ ] AC-51 (REQ-31): With no catalog registered:
  - `knotica vault catalog` at a terminal asks whether to create the catalog, then a name and a folder, each offering its proposed value (an empty answer takes it), shows what creating would do, and asks once more. On yes it creates the catalog as the person at the terminal, with one commit and no second build, and exits 0; on no, or at any question, it writes nothing and exits 0.
  - With `--no-input`, with `--json`, or with input that is not a terminal, it asks nothing and writes nothing; it prints the offer (with `--json`, the tool's answer) and the command that creates the catalog, and exits 2.
  - With `--yes`, it asks nothing and creates the catalog with the proposed name and folder, as the person at the terminal. Declared as a principal that is not a person, it is refused with `ACCESS_DENIED` (exit 6), writing nothing.
- [ ] AC-52 (REQ-32): With a catalog registered, each of these is refused with `INVALID_ARGUMENT`, naming the catalog and a fix, and leaves the configuration unchanged: `vault` with `use` and the catalog's name; `vault` with `add` and with `create` given the catalog's name and asked to make it the default; `knotica init`, which registers its vault under one fixed name, `main`, whatever the folder is called, when the catalog is registered as `main`; and `knotica init` given the catalog's own folder. `vault` with `use` on a knowledge vault answers as at the base.
- [ ] AC-53 (REQ-32): A configuration edited by hand so that `default_vault` names the catalog: `vault` with `status` lists it in `misconfig` with its fix, and answers every other field as at the base; a write by a lane tool called with no vault is refused as REQ-15 says; and no unit of knotica rewrites the configuration because of it.
- [ ] AC-20 (REQ-14): After every build in the suite, the vaults the build's answer lists do not include the catalog, and their number equals the number of knowledge vaults the configuration names. (The answer's own field saying which catalog was built is not a listed vault.)
- [ ] AC-21 (REQ-15): Each of these, called with the catalog's name as its vault, is refused with an existing error code, naming the catalog and the fix, and writes nothing: `write_page`, `store_source`, `gap_report`, creating a topic, and the vault charter's apply.
- [ ] AC-22 (REQ-15, REQ-12, REQ-20, REQ-23): A person commits by hand, in the catalog, a changed file, an added file and a deleted file. The overview's catalog row then reads changed by hand, and the check's answer says the catalog was changed by hand. The next build makes one commit, after which every file of the catalog other than `log.md` equals what a fresh build from the same vaults holds, and the row reads current. With a file of the catalog changed and not committed, the build in dry run and with apply names that file and the fix, and the apply is refused, writing nothing.
- [ ] AC-23 (REQ-16): `search` with the catalog's name as `vault` and a word found only in t1's `covers` returns a hit, and `read_page` on that hit answers a page whose path names alpha and whose text names t1 and does not name alpha. The same word searched on alpha itself is answered as `search` answers at the base.
- [ ] AC-54 (REQ-33): With a catalog registered, each of `list_topics`, `wiki_status` in its `scope` view and in its default view, `lint_check`, `query`, `datasets` with `bootstrap` and the charter's read, called with the catalog's name as `vault`, is refused with `INVALID_ARGUMENT`, naming the catalog and the fix; `FakeLLMClient` records no request, no spend or evaluation record is written, and nothing is written. On the same machine `search` and `read_page` with that `vault` answer from the catalog (AC-23), and `knotica improve bootstrap-train` given the catalog's name with `--vault` exits 3, naming the catalog and the fix, and writes nothing.
- [ ] AC-55 (REQ-33): With a catalog registered beside two knowledge vaults alpha and beta, each with one topic switched on: `vault` with `list` names the three and says which is the catalog; `wiki_status` on alpha lists alpha and beta in `available_vaults` and not the catalog; and `knotica service status` lists the topics of alpha and beta and nothing of the catalog. `knotica improve loop` given the catalog's folder with `--vault`, its folder `vaults` with `--topic` and `--autonomy on`, run by a person, is refused naming the catalog, and writes nothing. With `default_vault` set by hand to the catalog, `query` called with no `vault` is refused as AC-54 says and `FakeLLMClient` records no request.
- [ ] AC-57 (REQ-12): A configuration edited by hand so that it names knowledge vault alpha as the catalog, where alpha holds pages and no catalog record: the build, in dry run and with apply, by a caller of each kind the policy grants `write`, is refused with `INVALID_ARGUMENT`, naming alpha's folder and the fix; no commit is made in alpha and every file and ref of alpha is as it was. The same holds when the configuration names as the catalog a folder that is not a git repository.

**The answerability check and filing**

- [ ] AC-24 (REQ-17): The check answers on the tool surface and on the command line, and its output with `--json` holds the same fields and values as the tool's answer. In every state the suite builds for these criteria, it writes nothing, `FakeLLMClient` records no request, and no spend or evaluation record is written. A principal of each of the four kinds gets the answer, and so does one under a test policy that grants only `read`. Two calls with the same question, on unchanged vaults and an unchanged catalog, with the injected clock moved one day between them, give the same answer.
- [ ] AC-25 (REQ-17): An empty question, a question of only spaces and a question of 1,001 code points are each refused with `INVALID_ARGUMENT`, naming the rule and its fix, and write nothing. A question of 1,000 code points is answered. With no vault configured, the check answers `NOT_CONFIGURED`.
- [ ] AC-26 (REQ-18): For every question the suite asks, all of the following hold:
  - the answer states the cover share and the close threshold it applied;
  - a listed entry states its score and its share, and its level is "covers" exactly when its share is at or above the cover share or REQ-18's floor of ten words holds for it, and "close" exactly when it does not cover and its score is at or above the close threshold; no entry that neither covers nor is close is listed;
  - the listed entries are ordered by score, highest first; equal scores by vault name; then a vault's own entry before its topics; then by topic name;
  - at most twenty entries are listed, and the answer gives the number of further entries that cover or are close.

  A fixture of two vaults whose names have the same length, with identical charters and identical topics, shows the order of equal scores.
- [ ] AC-27 (REQ-18): A question made only of words found in alpha's `leaves_out` and nowhere else in the catalog lists no entry of alpha. So does a question made only of words found in alpha's `owner_words`, and one made only of words found in t1's `leaves_out`. A question that shares no word with any coverage text lists no entry.
- [ ] AC-28 (REQ-18): A question made of words found only in t1's `covers` lists t1 of alpha above every entry of beta. A question made of words found only in t2's page entries lists t2 first. A question that is the name of one of beta's topics lists that topic.
- [ ] AC-60 (REQ-10, REQ-17): On the vault of AC-58, a question made of words that only t3's entries hold is answered `covered` by t3.
- [ ] AC-61 (REQ-18): A question made only of words the query builder drops ("how is it that this is so") lists no entry and is answered that nothing covers it, with no nearest vault. Two questions that differ only in such words, in the case of their letters and in punctuation at the edges of their words get the same entries with the same scores, shares and levels, and the same verdict.
- [ ] AC-62 (REQ-18): On a fixture whose listing the test states, a question of five content words, three of them held by t1's coverage text alone and two held by no page, gives t1 the share REQ-18's rule computes from the listing, to four decimals, and t1 covers exactly when that share is at or above the cover share the answer states. A question of one content word that only alpha's and t1's coverage texts hold is answered `covered` by t1, whatever its score. A question of six content words, of which t1's coverage text holds one and no page holds the others, is not covered by t1.
- [ ] AC-63 (REQ-19): For every question the suite asks, the answer's next act is: to open the vault and topic, when the verdict is covered; to search first, naming the home, when a vault is its home and no topic covers it; to search first, naming the nearest vault, when nothing covers it and a vault is nearest; and the ready report's own act, as before the amendment of 2026-12-24, when nothing covers it and no vault is nearest. A next act that says to search first says to answer only from what that vault's pages hold and what to do when they do not answer, and the answer still holds the ready report.
- [ ] AC-29 (REQ-19): Each question below yields the verdict and the ready gap report shown:

  | Question | Verdict | Ready gap report |
  |---|---|---|
  | (a) words found in no coverage text | nothing covers it; no nearest vault | no vault and no topic; it says a new topic or a new vault is wanted |
  | (b) ten words, each found only in t1's `covers` | covered; t1 of alpha is the first entry | none |
  | (c) ten words, each found only in alpha's own `covers`, none in any topic of alpha | alpha is its home and no topic covers it | vault alpha and no topic, with the words that a new topic in alpha is wanted |

  Rows (a) to (c) hold whatever the thresholds: (a) shares no word with any entry; (b) and (c) are covered by REQ-18's floor of ten words unique to one entry; and in the world of (c) no topic of alpha shares a word with the question, so no topic is close and the report names none. Whether another question is close depends on the measured thresholds, so a report that names a topic is asserted by the rule on every question the suite asks, never on a fixed question: for every question the suite asks whose verdict is "nothing covers it" and whose first listed entry is close and belongs to a vault the build read, the nearest vault is that entry's vault, and the ready report names that vault and its first listed topic, or no topic with the words that a new topic in that vault is wanted. The answer names its reader's next act: to open the covering vault and topic; to search a named home or nearest vault first; or, with no vault near, the ready report's own act. A verdict that names a home or a nearest vault says to search that vault first, to answer only from what its pages hold, and, when they do not answer, to tell the user so and offer the ready report. A verdict that names no vault says that the question is not answered here. Every verdict other than covered says that filing the report is a separate write on a person's go-ahead, and that creating a topic or a vault is a person's act.
- [ ] AC-30 (REQ-19, REQ-21): A ready report holds the question verbatim and a reason that names the verdict. After the check, the gap records of every vault are as they were. Passing the report's vault, topic, question and reason to `gap_report` files exactly one gap, `open` and of origin `reported`, in that topic, in one commit, as `gap_report` does at the base.
- [ ] AC-31 (REQ-20): With no catalog registered, the check answers that there is no catalog, with the reason that none is built, names the act that creates one, says that creating it is a person's act, and carries the build's offer (AC-50). It lists no entry, gives no coverage verdict and no ready report, and writes nothing. With a registered catalog whose folder was removed, it answers the same with the reason that the catalog cannot be read.
- [ ] AC-32 (REQ-20): After a build, a page is committed in alpha, a vault delta is added to the configuration, and beta is removed from it. The check answers from the catalog as built, with the same entries and scores as before these changes, and marks beta's entries as no longer configured. It names, each list in name order, alpha as listed at an older state, delta as not listed and beta as no longer configured, and says that a build would refresh them.
- [ ] AC-33 (REQ-21): When a ready report names no topic, `gap_report` called with that report's vault and a topic that does not exist is refused with `TOPIC_NOT_FOUND`, as at the base, and no topic is created.

**The control center and routing**

- [ ] AC-34 (REQ-22): Each knowledge vault below reads the state shown, on `vault` with `overview` and on `knotica overview` with `--json`, with the same values on both:

  | Vault | State | Reason |
  |---|---|---|
  | (a) no charter; no catalog registered | on its own (`standalone`) | no charter |
  | (b) a charter; no catalog registered | on its own | no catalog |
  | (c) a charter; the registered catalog's folder removed | on its own | catalog unreadable |
  | (d) a charter; configured after the newest build | on its own | not listed |
  | (e) a charter; listed at its newest commit | connected | none |
  | (f) as (e), then a page committed in the vault | stale | none |
  | (g) as (f), then a build | connected | none |
  | (h) a charter that cannot be read; listed at its newest commit | on its own | charter unreadable |
  | (i) no charter; listed at its newest commit | on its own | no charter |
  | (j) the vault's folder missing | on its own | none: its row is a hole with its reason, as at the base |
- [ ] AC-35 (REQ-22): In each of the states (a) to (j), every topic row's fields and the vault row's attention counts are those of a twin vault holding none of this step's records, and no state raises an attention signal. The overview passes its landed time-bound test.
- [ ] AC-36 (REQ-23): The registered catalog is listed in the overview as the catalog, never as a knowledge vault, with its name, its state, the time and commit of its newest build and the number of vaults it lists, and with no topics and no attention counts. Its state reads current after a build; stale after a page is committed in a listed vault, after a vault is added to the configuration, and after a listed vault is removed from it; changed by hand after a commit made by hand in it that changes a tracked file other than its log and its format record, whatever else holds (a hand commit that changes only those two files, or changes nothing, leaves the state as the newest build's stamp says); and current again after the next build. A registered catalog whose folder is missing is a hole with its reason, as any vault is.
- [ ] AC-37 (REQ-24): The dashboard shows each knowledge vault's state on its card in words as well as by colour; for a vault on its own, its reason in words and the act that changes it; and for a stale vault, that a build refreshes it and the command that runs one. It shows the catalog apart from the knowledge vaults, with its state, its newest build and the number of vaults it lists, and does not offer it as a vault to open in the lanes. The sentence "Connecting a vault to a catalog comes later." appears nowhere. The committed build is the build of its source.
- [ ] AC-38 (REQ-25): The server's instructions name the check and say: that knotica may hold several vaults; that the check names the vaults and topics covering a question and is called before any vault is opened for it; that a vault the check names without saying it covers the question is searched first, and the question answered only from what its pages hold; that a question no vault is near, or that this search does not answer, comes back as a gap to offer, filed only on the user's go-ahead and never answered as if covered; and that with no catalog built, `wiki_status` in its `scope` view tells one vault's topics. They hold no numbered steps, and their routing passage stays within its bound of 140 words. The landed tests of the sentence the amendment of 2026-12-24 replaces change with it; every other landed test of the instructions passes unchanged.

**The falsifier, the surfaces and the step**

- [ ] AC-39 (REQ-26): A measurement record under `.ai-state/measurements/` states the rule of "The falsifier's reading" with every parameter filled in. It is committed in a commit earlier than the commit that adds its first reading.
- [ ] AC-40 (REQ-26): The measurement script, run twice with the same seed, prints the same reading byte for byte. It loads no model client and makes no network request; it reads and writes neither the owner's vaults nor the owner's configuration; and it leaves nothing outside its throwaway folder, which it removes. Its reading gives, at 100 pages, each router's count of correct routings, b, c, the verdict and the cover threshold it set, and gives cannot tell at 1,000 and at 10,000 pages.
- [ ] AC-41 (REQ-26, REQ-18): The close threshold the check states equals one half of the cover threshold the falsifier record's first reading set, 2.8935. The cover share it states equals the one `CATALOG_COVER_SHARE.md` fixes, 0.6. Run with the record's seed after the amendment of 2026-12-24, the falsifier's script prints the reading its record holds.
- [ ] AC-42 (REQ-27, REQ-28): All of the following hold:
  - The census grows by exactly eleven units from the step's base: five `read` (the bare `knotica vault` among them), two `write` and four `instrument`. Each new unit has a class.
  - The number of published tools is as at the base, and the top-level command names are the base's thirteen and `vault`, and nothing else.
  - The set of error codes is as at the base.
  - The values of `Knotica-Operation` grow by exactly two, and the merge guard's list by exactly one entry, the vault's charter.
  - For each act, the command line with `--json` prints the same fields and values as the tool's answer for the same arguments, setting aside only the value that names the surface.
  - The plugin has as many commands as at the base; the vault's charter conversation is a form of `/knotica:charter`.
  - On the lean installation, the server imports and lists its tools with no package of the `evals` extra loaded, on Python 3.12 and on 3.13, and the check, the charter's read and the build answer there.
  - The comparison members are unchanged. No unit of the step writes a topic's charter or goal list, a golden set, a canary, a baseline, a band, an autonomy record, a loop-state file or a gap record, and only creating the catalog writes the configuration.
  - `make verify` passes.
- [ ] AC-43 (REQ-12, REQ-17, REQ-27): On a scratch configuration of 20 knowledge vaults of 20 topics each, with five pages in each topic, creating the catalog with apply, the build in dry run and with apply, the check, and the charter's read each return within 60 seconds.
- [ ] AC-44 (REQ-28): The landed acceptance tests of steps 1.6, 2.1, 2.2 and 2.4 pass with no line changed except the pin moves allowed above. On a knowledge vault, `read_page` and `wiki_status` in its `scope` view answer the same, and `search` answers the same pages in the same order with scores within 0.001, before and after a vault charter is approved and a catalog is built; `gap_report` files as at the base.
- [ ] AC-45 (REQ-29): The documents and records listed in REQ-29 hold what it lists.

**Observed after the build, on the owner's vaults**

- [ ] AC-46 (REQ-30): Each of the owner's vaults holds a charter the owner approved, in a commit that carries a person's principal.
- [ ] AC-47 (REQ-30): A build from the owner's configuration lists each of his vaults with its repository, its kind and its topics, in one commit, and the overview then shows each vault connected.
- [ ] AC-48 (REQ-30): The step's "See", read once by the owner on his vaults with five questions he writes, three that one of his vaults covers and two that none does: for each of the three, the check names first the vault he expects; for each of the two, it answers that nothing covers it, with a ready gap report. The reading is a dated row of `ROADMAP.md` § 4.

**What depends on real data.** The vault charter, the topic charters and the catalog exist on none of the owner's vaults today, and the 2.1 landing records that `memory-core` has no topic charter yet. Every criterion but AC-46 to AC-48 therefore builds those records on its scratch vaults. A check run on the owner's vaults today would answer that there is no catalog.

## Requirements

### Observable Surface

These are the names a requirement may cite. Each one is already public, or is fixed by the roadmap or by the owner. The plain words "the charter's act", "the charter's read", "creating the catalog", "the build" and "the check" stand in for the step's five acts until the design names them; each act's name on each surface, its command group and its arguments' names belong to the design, with the interface designer.

- `vault`: the existing unlaned tool, with its actions `overview`, `list`, `status`, `create`, `add` and `use`. `knotica overview`: the control center on the command line. `knotica vault`: the 14th top-level command, the `vault` tool's twin (the owner's amendment of 2026-12-19), and `knotica vault charter`, `knotica vault charter approve`, `knotica vault catalog`, `knotica vault catalog create` and `knotica vault coverage`: the command-line forms of the step's five acts. `knotica`: the command line. `--json`, `--apply`, `--principal-kind`, `--principal-id`, `--yes`, `--no-input`: its flags (`--yes` accepts proposed defaults without asking, as `knotica init` and `knotica tend migrate` use it; `--no-input` forbids every prompt). `knotica init`: the command that sets up a vault and makes it the default. It registers the vault under one fixed name, `main`, whatever the folder is called. `default_vault`: the configuration's name of the machine's default vault. `misconfig`: the list of misconfigurations `vault` `status` answers.
- `search`, `read_page`, `write_page`, `store_source`, `gap_report`, `query`: existing tools. `wiki_status`, with `view` and its view `scope`: the existing one-vault scope check; `available_vaults`: its field naming the vaults a person may switch to. `list_topics`, `lint_check`: existing reads. `datasets` with `bootstrap`: an existing billed act. `knotica improve bootstrap-train`, `knotica improve loop` with `--topic` and `--autonomy on`, `knotica service status`: existing commands, and `--vault` the flag by which a command names a vault (a configured name, or a folder for `knotica improve loop`). `vaults`: the folder of the catalog that the existing search and the loop take for a topic.
- `topic`, `vault`, `question`, `reason`: existing argument names. `mode`, with `dry-run` (the default) and `apply`: the two modes every write has. `principal_kind`, `principal_id`: how a principal is declared on the tool surface.
- `.knotica/charter.json`: the vault charter's place at the vault's root, fixed by the owner. `.knotica`: the vault's and each topic's folder of machine records. `index.md`, `log.md`, `SCHEMA.md`: the vault's index, log and constitution.
- `summary`, `covers`, `leaves_out`, `owner_words`, `approved_at`, `approved_by`, `schema_version`: the fields of a topic's charter (step 2.1), which a vault's charter shares. `subject`, `project`, `personal`: the three kinds of vault, fixed by the owner.
- `set`, `absent`, `unreadable`, `malformed`, `read_failed`: a charter's states and the reasons of `unreadable` (step 2.1).
- `goals.charter`, `goals.read`: step 2.1's units for a topic's charter and goals. `/knotica:charter`: the plugin's charter command.
- `managed`: the overview's field saying how a vault is managed. `standalone`: its value at the base, "managed on its own".
- `no_path`, `missing`, `not_git`, `not_vault`, `unreadable`: the closed set of reasons a configured vault cannot be read (step 1.6).
- `origin`: the git remote whose address names a vault's repository. `upstream`: another remote's name. `https://example.invalid/team/a.git`, `https://tok3n@example.invalid/team/a.git`, `https://user:s3cret@example.invalid/team/a.git`, `git@example.invalid:team/a.git`, `ssh://git@example.invalid/team/a.git`, `ssh://user:s3cret@example.invalid/team/a.git`, `ssh://user@example.invalid/team/a.git`: example addresses the criteria set on scratch vaults.
- `open`, `reported`: a gap's status and origin.
- `human`, `agent`, `gate`, `policy`: the four principal kinds. `owner`: the id of an undeclared call.
- `read`, `write`, `operate`, `admin`, `instrument`: the capability classes.
- `Knotica-Operation`: the commit trailer naming a commit's operation.
- `INVALID_ARGUMENT`, `NOT_CONFIGURED`, `ACCESS_DENIED`, `LOCK_BUSY`, `INVALID_FRONTMATTER`, `WRITER_FLOOR`, `TOPIC_NOT_FOUND`, `GIT_ERROR`: existing error codes.
- `FakeLLMClient`: the test double of the model client. `evals`: the package's optional extra. `mcp`, `pydantic`: the two runtime dependencies of the lean installation. `harness_version`: an evaluation's pin.
- `make verify`; `docs/reference.md`, `docs/architecture.md`, `.ai-state/DESIGN.md`, `.ai-state/TEST_TOPOLOGY.md`, `ROADMAP.md`: documents this step updates. `.ai-state/measurements/`: the folder of measurement records. `.ai-state/specs/`: the folder of archived specifications.
- `knotica-memory`, `build-journal`, `memory-core`: the evidence base and two of its topics.

### Terms

- **Knowledge vault.** A configured vault that is not the catalog.
- **The catalog.** The vault this step generates, registered in the machine's configuration (REQ-13). In this specification "catalog" never names the configuration's list of vaults. The catalog is a folder, whatever name an entry of the configuration gives it: an entry whose folder is the catalog's (the same path, a link to it, or a case variant of its path on a case-insensitive volume) is the catalog for every rule that names the catalog (REQ-32, REQ-33).
- **Person.** A caller whose declared principal kind is `human`. A call that declares no principal is the owner, a person, as on every other unit.
- **Present state.** A vault's present state is the newest commit of its default branch, or, for a vault that cannot be read, the reason it cannot. The catalog lists a vault at its present state when its newest build recorded that commit, or that reason, for the vault. Otherwise it lists the vault at an older state.
- **Entry.** Each knowledge vault the catalog lists is an entry, and so is each of that vault's listed topics.
- **Coverage text.** For a vault: its name and, when its charter reads `set`, its `summary` and `covers`. For a topic: its name and what REQ-10 lists as what it covers, never its vault's name. Coverage text never holds what a vault or topic leaves out, and never `owner_words`.
- **Name order.** Names are ordered by their Unicode code points.
- **Characters.** Lengths are counted in Unicode code points.
- **Writes nothing.** As in the preamble of the acceptance criteria: no commit; no branch or other ref created, moved or deleted; no tracked file changed; no untracked file created, in any configured vault or in the catalog; and the machine's configuration unchanged. Files git ignores are not counted.
- **Refusals.** Every refusal of the step's units names its cause and its fix. When the fix is a person's act, it says so and says to ask the person. It never tells a caller to declare itself as a different principal (decision of 2026-12-07).
- **"Never".** Every "never" and "no unit" covers only the routes knotica offers: its tools, its commands, its loop and its dashboard. It never covers a person editing files or git by hand.

### Scope and limits

- **In scope:**
  - the vault's charter: drafting, approving, revising and reading it, the records this build cannot read, and the merge guard;
  - the catalog: creating and registering it on a machine, a person's act; what its build reads and writes; and that only those two acts write it;
  - the answerability check, and filing an uncovered question through the existing gap report;
  - each vault's state and the catalog's own row in the control center;
  - the server's routing instructions across vaults;
  - each act's command-line form, and the plugin's conversation for a vault's charter;
  - the falsifier's record and its first, offline reading.
- **Out of scope.** Each belongs to a later step or is left out on purpose:
  - the catalog's hosted form (step 6.8);
  - pushing or sharing a catalog, or cloning a vault from it (step 3.7);
  - the falsifier's readings at 1,000 and 10,000 pages (step 3.6);
  - a coverage score made by a model; the roadmap builds one only "when a measurement asks for it";
  - a gap queue for a vault rather than a topic, and a new gap origin;
  - creating a topic or a vault from the check: that stays a person's act, through the acts that exist;
  - a rebuild made by anything but a caller of the build: no rebuild on a vault's change, at session start or by the loop;
  - removing a vault's charter: no unit does it;
  - reconciling a topic's charter with the topic's own `SCHEMA.md`. Decided by the owner on 2026-12-19: the promise in step 2.1's specification that this step reconciles them is withdrawn, the catalog reads charters and the index only, and the coordinator files a debt row for it;
  - a search across vaults: the catalog is read as one vault.
- **Limit: one machine's catalog.** A catalog lists the vaults its own machine's configuration names. Another machine builds its own, which may differ.
- **Limit: coverage is only as good as its text.** A topic without an approved charter is described by its index line, written once when the topic was created and never revised, and by the index entries of its pages, which a writer may leave out. A topic created with no description has only its name until a page or a charter describes it. No topic of the owner's vaults has an approved charter today.
- **Limit: lexical routing.** The check matches words, not meaning. A question worded differently from a coverage text is not covered by it: when the two share words the answer names that vault to search first, and when they share none the right vault is not named. A question that shares most of its content words with a coverage text is covered by it, whatever it means. A score and a share are relative to the catalog's whole content, so adding a vault changes both. The cover share was chosen on 29 questions asked of the owner's catalog; the close threshold is set on synthetic text.
- **Limit: covered is not answered.** "Covers" means a vault's or topic's coverage text matched the question, not that its pages hold the answer. The check routes; it never answers.
- **Limit: stale follows every commit.** A vault reads stale after any commit on its default branch, even one that changes nothing the catalog shows, until the next build. Stale is a state to rebuild, never an alarm.
- **Limit: committed state only.** The build reads each vault's default branch at its newest commit. Claims, refused work, other branches and files not committed are not read.
- **Limit: the repository is what `origin` says.** The catalog contacts no remote; an address may be private, wrong or unreachable. A remote under another name is not read. In an http or https address the whole user part is removed. In an address of another scheme the password is removed and the user name kept; the query and the fragment are removed from every address with a scheme. A credential carried in any other form or place is not detected. An address handed to a remote helper (`hg::https://...`) is read by the same rule after the helper's name. An address with a scheme whose host and port cannot be read (a port that is not a number) is listed with no repository: git cannot use it, and what stands there may be part of a password.
- **Limit: hand edits.** knotica's own units refuse to write the catalog. A person editing its files or its git by hand is not stopped. A change to a file the build generates is shown as changed by hand and undone by the next build; a hand commit that changes nothing a build generates (only `log.md`, only the format record, nothing, or a file changed and put back) is not reported.
- **Limit: a moved catalog.** A catalog folder moved or removed by hand leaves its registration in the configuration; the check and the overview then say the catalog cannot be read.
- **Limit: principals are declared, not proven.** The class of the charter's act stops an honest agent's mistake, not forgery. A commit made by hand on the default branch can change the charter, its stamp included.
- **Limit: an older build.** A knotica build from before this step does not know the vault's charter: its merges do not protect it, and it may write over a vault where this build would refuse. This step does not raise the vault's writer floor: the format level stays 1.
- **Limit: the person-only rule covers the catalog alone.** Creating and registering the catalog is refused to every caller that is not a person. `vault` with `add` and with `create`, which also put a vault in a machine's configuration, keep their class at the base, which the shipped policy grants to every kind; this step does not change them.
- **Limit: reading heads is not opening.** The check reads each configured vault's newest commit to say whether the catalog is current; it reads no vault's content. "Names the right vault before opening any" holds in that sense.
- **Limit: a default set by hand to the catalog.** The commands that work through the default vault (`improve compile`, `improve promote`, `improve loop`, `fill discover`, `tend okf`, `tend migrate`, `tend doctor repair`) print only the setup hint when the default names the catalog. They write and bill nothing.
- **Limit: git's own cherry-pick, rebase or revert.** One stopped on a conflict is neither refused nor protected by the transaction that refuses a merge in progress (REQ-02, REQ-12).
- **Limit: an approval moves a search score in its last digit.** Approving a vault's charter adds an entry to the vault's `log.md`, as every operation does, and an unscoped search counts that file's length. After an approval and a build, `search` answers the same pages in the same order, with scores within 0.001 of what they were.
- **Where the roadmap's words cannot be met as written**, and what this specification does instead:
  - "listing every vault with its repository": a vault with no `origin` is listed with no repository, and the catalog says so (REQ-11). The configuration holds no repository, and no code reads one today.
  - "what nothing covers, which is filed as a gap": the check does not file. It answers a gap report ready to file; filing is a separate write, through the existing gap report, on a person's go-ahead, into an existing topic the caller names (REQ-19, REQ-21). Where no topic fits, no gap is filed: the answer says a new topic or a new vault is wanted, because every gap belongs to one topic and the gap report refuses a topic that does not exist, on purpose.
  - "a small generated vault that the existing search reads": the search reads the catalog by its configured name as one vault, with no new argument; the catalog is registered in the configuration so the search can resolve it (REQ-13, REQ-16). It is not a search across vaults.
  - "never edited by hand, so it cannot drift": a hand edit cannot be prevented, only seen and undone (REQ-15).
  - "managed on its own or connected to the catalog" (step 1.6): a vault is connected, stale or on its own (REQ-22), and every configured vault is listed in the catalog whether or not it has a charter; listing and connection are different facts.
  - "the charter is also the topic's self-description which step 2.3 reads" (step 2.1): read when it exists; until then a topic is described by the index (REQ-10).
  - The server's routing, which today equates "in scope" with one vault's topics, now names the check first and keeps the one-vault scope check for a machine with no catalog (REQ-25).

### The falsifier's reading (approved by the owner on 2026-12-19)

The roadmap's falsifier: "If routing through the catalog is no more accurate than searching every vault directly at the sizes of step 3.6, the catalog is overhead and only the shared list of vaults should be kept." The rule below is fixed in the record of REQ-26 before any reading.

- **Vaults.** A script builds, from a fixed seed, at least four synthetic knowledge vaults of about a hundred pages each, with four to six topics each. Part of their vocabulary is shared between vaults. Each vault has an approved charter, and half of each vault's topics have an approved topic charter; the other topics are described only by their index line and their pages' entries. The record names the seed and the generator's version.
- **Questions.** In-scope questions are each made from the body of one page, never from a charter or from the index, and are labelled with that page's vault and topic: at least 20 for each vault. Out-of-scope questions are made from words found in no vault, and are labelled none: at least 20 in all.
- **Split.** The seed splits the questions into a calibration half and a reading half. Each half holds half of each vault's in-scope questions and half of the out-of-scope ones.
- **Routing through the catalog.** The check, asked the question, names the vault of its first entry that covers it, and names nothing when nothing covers it.
- **Routing directly, and the rule for merging per-vault results.** The existing search, asked the question once on each knowledge vault, gives each vault the score of its best hit. The direct router names the vault with the highest such score, equal scores in name order, and names nothing when that score is below the direct threshold. Other merging rules may be reported beside the verdict, descriptive only.
- **Thresholds.** On the calibration half, the cover threshold is the value at which routing through the catalog routes the most questions correctly, and the direct threshold is the value at which the direct router does; equal counts go to the lower value. The cover threshold set at 100 pages is the one the check applies until step 3.6.
- **Correct.** An in-scope question is routed correctly when the vault named is its vault, and an out-of-scope one when nothing is named.
- **Verdict at one size**, read on the reading half, where b is the number of questions routed correctly through the catalog and not directly, and c the number routed correctly directly and not through the catalog. The first that applies:
  1. **cannot tell**, when the reading half holds fewer than 40 questions;
  2. **fired**, when b is at most c: the catalog is no more accurate;
  3. **not fired**, when b minus c is at least 3 and at least twice the square root of b plus c;
  4. **cannot tell**, otherwise.
- **Sizes.** Read now at 100 pages for each vault. Read at step 3.6 at 1,000 and at 10,000 pages, with the same generator, the same form of questions and the same rule, and with the thresholds set again on each size's calibration half. Until then both of those sizes read cannot tell.
- **The step's verdict** is the verdict at 10,000 pages; until step 3.6 it is cannot tell. The readings at 100 and at 1,000 pages are recorded beside it.
- **Reported beside the verdict, descriptive only:** each router's accuracy on in-scope and on out-of-scope questions; how often the catalog's first covering topic is the question's topic; the time a question takes each way.
- **What it cannot tell:**
  - Synthetic text is not the owner's, and one generator supplies the words of both routers' inputs.
  - Questions made from page bodies favour direct search, on purpose: the catalog sees only coverage text.
  - The owner's vaults are not read.
  - A reading at 100 pages cannot fire the falsifier on its own.
  - Deterministic routers have no run-to-run noise; the bound in rule 3 is about the sample of questions, not about repeated runs.

### Part A: the vault's charter (REQ-01 to REQ-08)

### REQ-01: Drafting a vault's charter

**When** a caller calls the charter's act with `mode` `dry-run` (its default) and a `vault`, with or without a draft,
**the system** does the following:

- It answers the rules: one sentence for each field, the drafting guidance. A dry run with nothing drafted is how a client learns them.
- It answers the problems, each with its kind from a closed set, the field it concerns, a message and a fix. The list is empty exactly when an apply with the same arguments would succeed. While the vault's checkout is off its default branch, on another branch or detached, one of the problems says so, naming the vault, what is checked out and the default branch, with the fix to check out the default branch.
- It answers the draft exactly as an apply with the same arguments would store it at the vault's present state, with the stamp it would carry; its changes against the stored charter; and whether it would commit.
- It writes nothing, asks no model, and does not wait on the vault's lock.

**so that** the owner reads exactly what will be approved, the draft lives only in the conversation (rule D1), and an agent with tools alone learns the rules (rule D7).

### REQ-02: Approving and revising a vault's charter

**When** a caller calls the charter's act with `mode` `apply`,
**the system** does the following:

- It refuses with `INVALID_ARGUMENT`, naming the first problem and how many there are, when the dry run with the same arguments would answer any problem. It refuses before it takes the vault's lock, and writes nothing.
- It refuses in the same way while the vault's checkout is off its default branch, on another branch or detached, read again where the commit would be made. It writes nothing on any branch and leaves the checkout and every ref as they were. A charter committed on another branch could never reach the default branch, since no merge may change it (REQ-06), and the catalog reads a vault at its default branch.
- Otherwise it writes the vault's charter at `.knotica/charter.json` in one commit on the default branch. The commit names the caller's principal and, in `Knotica-Operation`, an operation of its own. It stamps `approved_at` with the time of the call and `approved_by` with the caller's principal, and answers the dry run's fields with whether it committed and the commit.
- An apply over a stored charter replaces it whole, with a new stamp. An apply that would store what is already stored makes no commit, answers that it committed nothing, and leaves the stamp as it was.
- It is of class `instrument`. It is refused with `ACCESS_DENIED` to every principal that is not a person, on each surface, and refused again where the commit is made, whatever a policy grants. The refusal says that approving a vault's charter is a person's act and to ask the person.
- It answers `LOCK_BUSY` when the vault's lock is held past its wait, and `WRITER_FLOOR` on a vault whose writer floor is above this build's level. With a merge in progress in the vault, whether it was there at the first look or began while the call waited for the lock, it refuses with `GIT_ERROR`, naming the merge and its fix (finish or abort it), and leaves the merge as it found it. It refuses the catalog (REQ-15). Each refusal writes nothing.

**so that** a vault's charter is its owner's word, approved in one revertable act that records who approved it and when.

### REQ-03: What a vault's charter holds

**When** a draft is validated,
**the system** requires all of the following, and reports every failure as a problem of its kind:

- a kind, exactly one of `subject`, `project` and `personal`, in lower case;
- a `summary` of 1 to 1,024 characters;
- `covers`, of 1 to 12 entries, and `leaves_out`, of 0 to 12 entries; each entry of 1 to 120 characters on one line, and no entry twice in one list;
- `owner_words` of 1 to 2,000 characters: the owner's sentences, verbatim.

**so that** a vault describes itself in the terms a topic does (step 2.1), plus its kind, and a charter is valid or not the same way on every machine.

### REQ-04: Reading a vault's charter

**When** a caller calls the charter's read with a `vault`,
**the system** answers the charter's state: `set`, with the kind, `summary`, `covers`, `leaves_out`, `owner_words`, `approved_at` and `approved_by`, each list in its stored order; `absent`, when the vault has none; or `unreadable`, with its reason, `malformed` or `read_failed`. The read is of class `read`, and writes nothing.
**so that** what a vault says it covers is read through tools alone (rule D7), by any principal.

### REQ-05: A charter this build cannot read

**When** any unit reads or rewrites a vault's charter,
**the system** does the following:

- It reads a charter of `schema_version` 1, and one of a higher version for the fields it knows.
- It carries every field it does not know through every rewrite, unchanged.
- It refuses with `INVALID_FRONTMATTER` to write over a charter of a higher version, saying a newer knotica wrote it.
- It reads a charter as `unreadable` with `malformed` when it is not valid or its fields break a rule of REQ-03, and with `read_failed` when it cannot be read. The apply refuses with `INVALID_FRONTMATTER` to write over a charter that reads `unreadable`.
- It never follows a link standing at the charter's place: such a charter reads `unreadable`.
- Each refusal writes nothing.

**so that** a field a newer build wrote is never silently dropped, an older build never writes newer meaning, and a damaged charter never reads as the owner's word.

### REQ-06: The merge guard protects a vault's charter

**When** a merge into a vault's default branch would add, change or delete the vault's charter, whatever the branch's history,
**the system** refuses the merge, naming `.knotica/charter.json`, exactly as it refuses one that would change a topic's charter; work the gate judges is then kept as it is for a topic's charter.
**so that** the charter reaches the default branch only through its own act (REQ-02), and a branch built elsewhere cannot carry a forged approval into the vault.

### REQ-07: What reads a vault's charter

**When** search retrieves, `query` answers, an evaluation scores, a compile trains, lint walks, the loop decides whether to wake, or knotica lists a vault's topics,
**the system** reads no vault's charter, and a vault's `.knotica` folder is never a topic. A vault's charter is read only by the charter's act, the charter's read, the build, and the overview for a vault's state.
**so that** the step adds nothing to the answer path, or to what the loop improves and measures.

### REQ-08: The charter conversation in the plugin

**When** the owner asks the plugin to write a vault's charter,
**the system's** command does the following, as a form of `/knotica:charter` that names a vault and no topic; no plugin command is added:

- it reads the vault's charter and, when one exists, shows it and asks what should change; otherwise it asks the owner for a few sentences: what the vault is for, what it should hold and what it leaves out;
- it learns the rules from a dry run with nothing drafted;
- it drafts the kind, `summary`, `covers` and `leaves_out` from the owner's words, and puts the owner's sentences in `owner_words` verbatim;
- it dry-runs until no problem is left, shows the owner the draft and its changes, and asks Approve, Edit or Cancel;
- it applies only after Approve, and leaves every principal field empty;
- it offers to build the catalog as a next step, without doing it.

Its conversation for a topic's charter is unchanged.
**so that** the owner's words become the charter by conversation, approval is the owner's explicit act, and no step is reachable only through the command (rule D7).

### Part B: the catalog (REQ-09 to REQ-16, REQ-31 to REQ-33)

### REQ-09: What a build reads

**When** the build runs,
**the system** reads, for every knowledge vault the machine's configuration names, and for no other folder:

- the vault's charter, where there is one (REQ-04, REQ-05);
- the vault's topics, as knotica lists them, and each topic's charter where there is one, as `goals.read` reads it;
- the vault's `index.md`: for each topic, the description line of its section and its pages' entries;
- the address of the vault's `origin` (REQ-11);
- the newest commit of the vault's default branch.

It reads each as the newest commit of the default branch holds it: files changed and not committed, other branches, claims and the checkout's position are not read. It follows no link standing at a vault's charter, at `index.md` or at a topic's charter. It asks no model and contacts no remote.
**so that** the catalog is generated mechanically from committed facts and the configuration's names, and nothing else.

### REQ-10: What the catalog lists

**When** a build lists the knowledge vaults,
**the system** lists them in name order, each as follows:

- a vault whose charter reads `set`: its name, its kind, its `summary`, `covers` and `leaves_out`, its repository, the newest commit of its default branch, and its topics;
- a vault with no charter, or whose charter reads `unreadable`: its name, its repository, its newest commit and its topics, and that it has no charter or that its charter cannot be read;
- a vault that cannot be read: its name and its reason from the closed set `no_path`, `missing`, `not_git`, `not_vault` and `unreadable`, and nothing else.

Each topic is listed in the order knotica lists them, with its name and what it covers:

- its topic charter's `summary` and `covers`, when it has a topic charter that reads `set`;
- the description line of its section of `index.md`, unless that line is the words given to a topic created with no description;
- its pages' entries in `index.md`, in the index's order. An entry is a bullet that opens with a link. It is listed for the topic its link names (the link's first path segment is the name of a topic of the vault) when it stands in that topic's section, in the section of another topic of the vault, or above the first section. An entry whose link names no topic of the vault is listed for the topic whose section holds it. An entry in a section that names no topic of the vault is not listed;

and, when its topic charter reads `set`, its `leaves_out`. A topic with none of these is listed by name, and says it has no description. A topic whose charter cannot be read is listed from the index alone. A section of `index.md` that names no topic of the vault is not listed. No vault's or topic's `owner_words` is listed.
**so that** the catalog says, for every configured vault, where it lives and what each of its topics covers: from the owner's charters where they exist, and from the index where they do not.

### REQ-11: A vault's repository

**When** a build reads a vault's repository,
**the system** takes the address of the vault's remote named `origin` as git holds it, with these changes. In an address of the http or https form, any user part (a name, a token, or a name and a password) is removed. In an address of any other form that has a scheme, a password is removed and the user's name is kept, so the address still clones. In every address that has a scheme, a query string and a fragment are removed. An address handed to a remote helper (`hg::https://...`) is read the same way after the helper's name, and a scheme may begin with a digit. An address with a scheme whose host and port cannot be read (a port that is not a number, or a port with an `@` further on in the address) is listed with no repository: git cannot use it as meant, and what stands where the host belongs may be part of a password. White space around an address is not part of it. Every other address (the short form of a user, a host and a path; a local path) is listed as git holds it. A vault with no remote named `origin` is listed with no repository, and the catalog says it has none. The build contacts no remote.
**so that** an agent learns where a vault lives (step 3.7 clones from it), and a credential carried in an address never reaches the catalog.

### REQ-12: What a build writes

**When** the build runs with `mode` `dry-run` (its default) or `apply`,
**the system** does the following:

- In dry run, it answers the vaults whose listing it would add, change and remove, each list in name order, and whether it would commit, and it writes nothing.
- With apply, it writes the catalog's content in one commit in the catalog, which names the caller's principal and, in `Knotica-Operation`, an operation of its own. It makes no commit when the content would not change. It makes no commit in any knowledge vault, and never changes the configuration.
- Its answer lists every vault it lists, in name order, each with its charter's state, its repository and its topics' names, and says whether it committed and the commit.
- The same configured names and the same commits give the same content, byte for byte, in every file but `log.md`. No file but `log.md` holds a time: `log.md` holds the dated entry each build's commit adds, as every vault's log does (entries of one day share a heading, and a newer entry replaces an older one that names the same page), and is never part of the scored listing (REQ-18).
- Beside its listing (the pages that describe vaults and topics), the catalog holds only a short constitution saying that it is generated and by what, its log, its own machine record, the vault's format record and a file telling git to ignore the catalog's lock folder; the last two are the same in every catalog that one knotica build makes. Two catalogs with the same listing give every entry the same score, whatever their history (REQ-18).
- After an apply, the catalog's content is exactly what the build generates: a file it does not generate is removed, and a file it generates is restored, whatever the catalog held before.
- It is of class `write`: once a catalog is registered, any caller the policy grants `write` may run it, and it takes neither a name nor a folder.
- It refuses, writing nothing: with `LOCK_BUSY` when the catalog's lock is held past its wait; when a file of the catalog has changes that are not committed, naming the files and the fix; with `GIT_ERROR` when a merge is in progress in the catalog, whether it was there at the first look or began while the build waited for the lock; when two configured vault names differ only in letter case, naming both and the fix; with `INVALID_ARGUMENT` when two topics of one vault differ only in letter case, so that their pages would share a file, or when the file name of a vault's or a topic's page would pass 255 bytes, naming the vault or the topic and the fix; with `NOT_CONFIGURED` when no vault is configured; and with `INVALID_ARGUMENT` when the folder the configuration names as the catalog is not a catalog, that is, its newest commit holds no catalog record, or cannot be read, naming the folder, the reason and the fix (a person removes the catalog's name from the configuration, or restores the folder); with `GIT_ERROR` when the catalog has no commit; with `INVALID_FRONTMATTER` when its record was written by a newer knotica; with `INVALID_ARGUMENT` when the catalog's default branch is not checked out; and with `INVALID_ARGUMENT` when the catalog tracks a link at a path the build would write or delete, naming the path and the fix. The build's rule that a file it does not generate is removed never runs on such a folder: a configuration edited by hand to name a knowledge vault as the catalog loses no page. In dry run it reports the same conditions. With no catalog registered it builds nothing and answers REQ-13's offer instead, in either mode.
- It returns within 60 seconds on a configuration of 20 knowledge vaults of 20 topics.

**so that** the catalog is never edited by hand and so cannot drift, a rebuild is one revertable commit, and a rebuild that finds nothing new makes no commit.

### REQ-13: How a machine comes to have a catalog

**When** a caller asks to create the catalog, with a name and a folder, in `mode` `dry-run` (its default) or `apply`; or calls the build on a configuration in which no catalog is registered,
**the system** does the following:

- Creating the catalog is a person's act, of class `instrument`. It is refused with `ACCESS_DENIED` to every principal that is not a person, on each surface, whatever its arguments, and refused again where the folder and the configuration would be written, whatever a policy grants. The refusal says that creating the catalog is a person's act and to ask the person, and never tells the caller to declare itself as another principal. It writes nothing: no folder is created and the configuration is unchanged.
- In dry run, a person's call answers that it would create the catalog in that folder and register it under that name, and writes nothing: no folder is created and the configuration is unchanged.
- With apply, a person's call creates the folder as a git repository, registers it in the machine's configuration under the name, and makes the catalog's first commit: a build's commit, holding the listing and naming the person's principal. From then on the catalog is a configured vault that `search` and `read_page` resolve by its name. On a machine with no git identity, the catalog's repository keeps a committer of its own (`knotica`), so that its first commit and every later build can commit; where the machine has an identity, that identity is the committer.
- Creating the catalog is refused, in dry run and with apply alike, writing nothing and naming the cause and the fix: when it is given no name or no folder; when the name holds a character other than letters, digits, `-` and `_`; when the name is already configured, or differs from a configured name only in letter case; when the folder is not given as an absolute path or a path under `~`, holds a NUL byte, lies below something that is not a folder, or cannot be read; when the folder exists and holds files, or is a file or a link; when the folder is one another configured vault names, whether it exists or not and whatever its letter case; when a catalog is already registered, which the refusal names; with `NOT_CONFIGURED` when the configuration cannot be used or names no knowledge vault; and when the first listing cannot be built, for the reasons the build refuses one (REQ-12). A dry run never answers what an apply would refuse.
- The build, on a configuration in which no catalog is registered, in dry run or with apply and for a caller of every kind, refuses nothing and writes nothing. It answers an offer: that the machine has no catalog; the question to put to the person, whether to create one; what creating needs from the person, a name and a folder, each with a proposed value; the call that creates it, in dry run first; and that creating is a person's act, so that a caller that is not a person relays the question and creates nothing (its own creation is refused as above).
- The proposed name is "knotica-catalog", or, when that name is configured, the first of "knotica-catalog-2", "knotica-catalog-3" and so on that is not. The proposed folder is that name beside the default vault's folder, or, with no default vault, beside the folder of the first configured vault in name order.
- Once a catalog is registered, the build is open to any caller the policy grants `write` (REQ-12). It takes no name and no folder: on the tool surface a name or a folder given to it is ignored and its answer names the registered catalog; on the command line it has no such option, and giving one is misuse.

**so that** no agent adds or creates a vault in a machine's configuration, a machine gets its catalog by one person's act, at most one catalog is registered on a machine, and keeping it current is open to any caller.

### REQ-14: The catalog never lists itself

**When** a build lists the configured vaults,
**the system** leaves the catalog out: the catalog lists exactly the knowledge vaults.
**so that** the catalog describes the knowledge and not itself.

### REQ-15: Written only by its build

**When** any knotica unit other than creating the catalog and the build would write the catalog,
**the system** refuses it with an existing error code, naming the catalog and the fix (the catalog is generated: write in a knowledge vault, or run the build), and writes nothing. When a tracked file of the catalog other than its log and its format record differs between the newest build's commit and the catalog's newest commit, or the catalog's history holds no build, the overview's catalog row (REQ-23) and the check (REQ-20) say that the catalog was changed by hand, and the next build restores the generated content (REQ-12). A hand commit that changes nothing a build generates (only the log, only the format record, nothing, or a file changed and put back) is not a change by hand.
**so that** the catalog has one writer, and a change made by hand is seen and undone rather than trusted.

### REQ-16: The existing search reads the catalog by name

**When** a caller calls `search` or `read_page` with the catalog's name as `vault`,
**the system** answers from the catalog as it answers from any vault, with no new argument; a hit on what a topic covers leads, through `read_page`, to a page whose path names its vault and whose text names the topic. The page's text never names the vault, which is not part of the topic's coverage text.
**so that** the catalog is read with the tools that exist: "a small generated vault that the existing search reads".

### REQ-31: The offer on the command line

**When** a person runs `knotica vault catalog` on a machine with no catalog registered,
**the system** does the following, in the forms `knotica init` uses for a prompt and its bypass:

- At a terminal, with neither `--no-input` nor `--json`, it asks whether to create the catalog, then the name and the folder, each offering REQ-13's proposed value, which an empty answer takes. It shows what creating would do, and asks to confirm. On yes it creates the catalog as the person at the terminal (REQ-13): one commit holding the first listing, and no second build. On no, at any question, it writes nothing. Either way it exits 0.
- With `--no-input`, with `--json`, or when its input is not a terminal, it asks nothing and writes nothing. It prints the offer and the command that creates the catalog (with `--json`, the tool's answer), and exits 2, as `knotica tend migrate` does when a confirmation is wanted and cannot be asked.
- With `--yes`, it asks nothing and creates the catalog with the proposed name and folder, as the person at the terminal. A declared principal that is not a person is refused (REQ-13).

**so that** a person who asks for a build on a machine with no catalog is asked once and gets one, and no unattended run creates one.

### REQ-32: The catalog is never the machine's default vault

**When** a caller would make the catalog the machine's default vault, through `vault` with `use`, through `vault` with `add` or `create` asked to make it the default, or through `knotica init` (which registers its vault under one fixed name, `main`, whatever the folder is called, so that it is refused when the catalog is registered as `main` and when it is given the catalog's own folder),
**the system** refuses with `INVALID_ARGUMENT`, naming the catalog and the fix (choose a knowledge vault; the catalog is generated and holds nothing to work in), and leaves the configuration unchanged. A configuration edited by hand so that `default_vault` names the catalog is listed by `vault` with `status` in its `misconfig`, with that fix; every other field is answered as at the base, every write that resolves to the catalog is refused as REQ-15 says, and no unit rewrites the configuration because of it.
**so that** no session works in the catalog by default, and a person's own configuration is reported, never rewritten.

### REQ-33: The catalog is read, never worked in

**When** a unit of knotica is given the catalog's name as its vault, or acts on the machine's default vault while the configuration names the catalog there; or an unattended pass walks the configured vaults,
**the system** does the following:

- `search` and `read_page` answer from the catalog (REQ-16), and `vault` with `status` reports it (REQ-32).
- Every other unit refuses before it reads the catalog, asks a model or bills: on the tool surface with `INVALID_ARGUMENT`, naming the catalog and the fix (name a knowledge vault; the build refreshes the catalog); on the command line naming the catalog and the fix, as for a vault that does not resolve. It writes nothing. The build, the check and the overview read the catalog through its registration, not as a vault a caller names, and are unchanged by this rule.
- A configured entry whose folder is the catalog's folder is the catalog, whatever it is called: it is declined as the catalog is, and `search`, `read_page` and `vault` with `status` answer through it as through the catalog. `vault` with `add` and with `create` and `knotica init` refuse, with `INVALID_ARGUMENT`, naming the catalog and the fix, to register a name that is the catalog's or a folder that is the catalog's, and create no folder; the overview, the vaults `wiki_status` offers and the loop's daemon leave such an entry out, as they leave out the catalog.
- `vault` with `list` names every configured vault, the catalog among them, and says which one is the catalog. The vaults `wiki_status` offers in `available_vaults` are the knowledge vaults.
- No unattended pass takes the catalog for a vault, or a folder of it for a topic: the loop's daemon reads the topics of the knowledge vaults only, and no route knotica offers switches on a topic in the catalog (REQ-15).

**so that** the catalog never reads to a caller as a knowledge vault with a topic of its own, and no act that bills can be spent on it.

### Part C: the answerability check (REQ-17 to REQ-21)

### REQ-17: Asking the check

**When** a caller calls the check with a `question`,
**the system** does the following:

- It answers from the catalog alone, through the existing search, in one call. The search runs in the server's own process, so that no word of the question is on a child process's command line. It asks no model, bills nothing and writes nothing. It is of class `read`.
- It refuses with `INVALID_ARGUMENT`, naming the rule and its fix, a question that is empty or holds only spaces, and a question longer than 1,000 characters.
- It refuses with `NOT_CONFIGURED` when no vault is configured, and with `ACCESS_DENIED` a principal that is not granted `read`.
- Two calls with the same question, on unchanged vaults and an unchanged catalog, give the same answer at any time.
- It returns within 60 seconds on a configuration of 20 knowledge vaults of 20 topics.

**so that** routing is free, reproducible, and safe to call before any vault is opened.

### REQ-18: How well an entry covers a question

**When** the check scores a question,
**the system** does the following:

- The existing search over the catalog's listing (the part of the catalog that describes vaults and topics, never its constitution or its log), with the question's content words as its query, gives each entry a score: the search's own score of that entry's coverage text. The content words are the words the query builder of the headless query keeps (`question_to_search_query`), in lower case, each once. A question with no content word gives no entry a score. Two catalogs with the same listing give every entry the same score for the same question, whatever their history. Words found only in what an entry leaves out, or only in `owner_words`, give it no score.
- Each content word has a weight: ln(1 + (N - n + 0.5) / (n + 0.5)), where N is the number of pages of the listing and n the number of them whose text holds the word, matched as the search matches it: anywhere in the text, whatever the case of its letters. An entry's share is the weight of the content words its coverage text holds over the weight of all the question's content words.
- An entry covers the question when its share is at or above the cover share. It is close when it does not cover and its score is at or above the close threshold. An entry that neither covers nor is close is not listed. An entry of a vault the build could not read is close at most, whatever its score and whatever the number of words it alone holds: its only text is its name.
- The cover share is the number its record fixes, `.ai-state/measurements/CATALOG_COVER_SHARE.md`: 0.6. The close threshold is the cover threshold the falsifier's measurement set (REQ-26) times one half. The answer states the cover share and the close threshold it applied.
- Whatever the cover share, a question of ten content words, each found in one entry's coverage text and in no other entry's, is covered by that entry.
- The listed entries are ordered by score, highest first; equal scores by vault name; then a vault's own entry before its topics; then by topic name. Each names its vault, its topic or that it is the vault itself, its level ("covers" or "close"), its score and its share. At most twenty are listed, with the number of further entries that cover or are close.

**so that** "how well" is a rule a test can check from the answer alone, and the only number left open is the one the measurement sets.

### REQ-19: The verdict, the nearest vault and the ready gap report

**When** the check has scored a question,
**the system** answers one verdict, the first that holds:

- **covered**, when a topic's entry covers it. The answer lists the entries and offers no gap report.
- **a vault is its home and no topic covers it**, when no topic's entry covers it and a vault's own entry does. The home is the vault of the first such entry. The answer offers a gap report ready to file in that vault, naming the vault's first listed topic when one of its topics is close, and otherwise naming no topic and saying that a new topic in that vault is wanted.
- **nothing covers it**, when no entry covers it. When an entry of a vault the build read is close, the nearest vault is the vault of the first listed such entry, and the ready report names that vault and its first listed topic when one of its topics is close, and otherwise no topic, saying that a new topic in that vault is wanted. When no entry of a vault the build read is close, there is no nearest vault, and the ready report names no vault and no topic and says that a new topic or a new vault is wanted. When the first listed entry belongs to a vault the build could not read, the verdict's sentence says in one clause that a nearer vault could not be read, and names it.

A vault the build could not read is never a question's home, a nearest vault or the vault of a ready report; its entries stay listed with their reason. A ready report holds the question verbatim and a reason that names the verdict, in the form `gap_report` takes. The answer names its reader's next act: to open the covering vault and topic; to search a named home or nearest vault first; or, with no vault near, the ready report's own act. A verdict that names a home or a nearest vault says to search that vault first, to answer only from what its pages hold, and, when they do not answer, to tell the user so and offer the ready report. A verdict that names no vault says that the question is not answered here. Every verdict other than covered says that filing the report is a separate write on a person's go-ahead, and that creating a topic or a vault is a person's act.
**so that** a question nothing covers comes back as a gap, not a guess, and the next act is named but never taken by a read.

### REQ-20: No catalog, and a catalog that is not current

**When** the check is called and the catalog is not registered, cannot be read, or is not current,
**the system** does the following:

- With no catalog registered, or one that cannot be read, it answers that there is no catalog, with that reason, names the act that creates one, and says that creating it is a person's act. With no catalog registered it also carries REQ-13's offer, in the same words as the build's. It lists no entry, gives no coverage verdict and offers no gap report. It does not refuse.
- When the catalog does not list every knowledge vault at its present state, it answers from the catalog as last built. It names, each list in name order, the vaults listed at an older state, the configured knowledge vaults it does not list, and the listed vaults the configuration no longer names, whose entries it marks as no longer configured. It says that a build would refresh them. The answer's lists name every such vault; the message that says so names the first five of each list and counts the rest, so that a long list cannot swell the answer.
- When the catalog was changed by hand (REQ-15), it answers from the catalog as it is and says so.

**so that** a missing catalog never reads as "nothing covers", and an answer from an old catalog says so.

### REQ-21: Filing an uncovered question

**When** a caller files a ready gap report,
**the system** files it through the existing `gap_report`, unchanged: on a person's go-ahead, into an existing topic of a knowledge vault the caller names, as one gap, `open` and of origin `reported`, in one commit. The check itself never files. A report that names no topic cannot be filed until a person names an existing topic or creates one through the acts that exist; `gap_report` refuses a topic that does not exist, as at the base, and refuses the catalog (REQ-15).
**so that** an uncovered question reaches the fill lane as a gap in a topic, the gap report's guard against stray topics stays as it is, and a read never writes.

### Part D: the control center and routing (REQ-22 to REQ-25)

### REQ-22: A vault's state in the control center

**When** the overview (`vault` with `overview`, or `knotica overview`) reads a knowledge vault,
**the system** answers its state, one of three:

- **connected**, when its charter reads `set` and the catalog lists it at its present state;
- **stale**, when its charter reads `set` and the catalog lists it at an older state;
- **on its own**, the existing value `standalone`, with its reason, the first that holds of: no charter; charter unreadable; no catalog registered; catalog unreadable; not listed.

A vault that cannot be read is a hole as at the base, and reads on its own. No state raises an attention signal or changes the attention counts: stale is a state to rebuild, not an alarm. The overview stays within its landed time bound.
**so that** an operator sees which vaults the catalog speaks for and which need a charter or a rebuild, read through tools alone (rule 10 of the quality bar, rule D7).

### REQ-23: The catalog in the control center

**When** the overview reads the catalog,
**the system** lists it as the catalog, never as a knowledge vault, with its name, its state, the time and commit of its newest build and the number of vaults it lists, and with no topics and no attention counts. Its state is the first that holds of:

- **changed by hand**, when a tracked file other than its log and its format record differs between the newest build's commit and its newest commit, or its history holds no build (REQ-15);
- **stale**, when a knowledge vault is listed at an older state, a configured knowledge vault is not listed, or it lists a vault the configuration no longer names;
- **current**, otherwise.

A registered catalog that cannot be read is a hole with its reason, as any vault is.
**so that** an operator sees whether the catalog is current and when it was built.

### REQ-24: The dashboard

**When** a person opens the dashboard's overview,
**the system** does the following:

- It shows each knowledge vault's state on its card in words as well as by colour.
- For a vault on its own, it shows the reason in words and the act that changes it: a person approving the vault's charter, a person creating the catalog, or a build.
- For a stale vault, it says that a build refreshes it and names the command that runs one.
- It shows the catalog apart from the knowledge vaults, with its state, its newest build and the number of vaults it lists, and does not offer it as a vault to open in the lanes.
- The sentence saying that connecting a vault to a catalog comes later is gone.
- Its committed build is the build of its source.

**so that** the owner sees the catalog's reach where he watches the memory system.

### REQ-25: Routing across vaults

**When** a client reads the server's instructions,
**the system's** instructions say that knotica may hold several vaults; that the check names the vaults and topics that cover a question and is called before any vault is opened for it; that a vault the check names without saying it covers the question is searched first, and the question answered only from what its pages hold; that a question no vault is near, or that this search does not answer, comes back as a gap to offer, filed only on the user's go-ahead and never answered as if covered; and that with no catalog built, the scope view of `wiki_status` tells one vault's topics. They keep every guard they hold at the base, and hold no numbered steps.
**so that** an agent asked about something it has no vault open for names the right vault before opening any (the step's "See").

### Part E: the falsifier and the step as a whole (REQ-26 to REQ-30)

### REQ-26: The falsifier's record and its first reading

**When** the step's falsifier is to be read,
**the system's** records hold a measurement record under `.ai-state/measurements/` that states the rule of "The falsifier's reading" with every parameter filled in, committed before the commit that adds its first reading. That reading is made by a script that builds throwaway synthetic vaults of about a hundred pages, loads no model client, makes no network request, reads and writes neither the owner's vaults nor the owner's configuration, leaves nothing outside its throwaway folder, and gives the same reading for the same seed. The reading sets the cover threshold the check applies (REQ-18), gives the verdict at 100 pages, and records cannot tell at 1,000 and 10,000 pages until step 3.6. Each reading is quoted in a dated row of `ROADMAP.md` § 4. A fired verdict leads to a revision of the plan by the owner, never to a change of the record. The first reading, at 100 pages, read fired (the catalog and direct search each routed 58 of the 60 questions of the reading half correctly; b 2, c 2). The owner decided on 2026-12-21 to record it as it stands, to set the cover threshold from it (2.8935; the direct threshold 15.5052; the close threshold 1.4467) and to finish the step whole; the readings at 1,000 and 10,000 pages stay for step 3.6.
**so that** the rule is fixed before any reading, and the threshold the check ships comes from a measurement and not a guess.

### REQ-27: Classes, census and surfaces

**When** the access decision classifies the step's units,
**the system** does the following:

- It classes the charter's act `instrument`, the charter's read `read`, creating the catalog `instrument`, the build `write` and the check `read`, each on the tool surface and on the command line, and the bare `knotica vault` command, a `read` that writes nothing: eleven units, each listed in the census of `docs/reference.md` with its class, five `read`, two `write` and four `instrument`.
- It keeps the number of published tools as at the base: each act is an action of a tool that exists. The top-level command names are the base's thirteen and `vault`, and nothing else: the five acts' command-line forms are `knotica vault charter`, `knotica vault charter approve`, `knotica vault catalog`, `knotica vault catalog create` and `knotica vault coverage`.
- It adds no error code.
- It adds two values of `Knotica-Operation`, for the charter's approval and for the build (the commit that creates the catalog is a build's commit), and one entry to the merge guard's list, the vault's charter.
- Each act's command-line form takes the same arguments, `--principal-kind` and `--principal-id` among them, and its output with `--json` holds the same fields and values as the tool's answer, setting aside only the value that names the surface.
- The plugin gains the conversation of REQ-08 as a form of `/knotica:charter`; no plugin command is added.
- Creating the catalog and the charter's read return within 60 seconds on a configuration of 20 knowledge vaults of 20 topics, as the build and the check do (REQ-12, REQ-17).

**so that** every unit is classified from birth (rule D3), the published tools do not grow, the command line gains exactly one name, and every act is reachable through tools alone (rule D7).

### REQ-28: What does not change

**When** this change lands,
**the system** keeps the following as they were:

- on a knowledge vault, the arguments, rules and answers of `search`, `read_page`, `write_page`, `store_source`, `gap_report` and `wiki_status`, and of creating a topic;
- a topic's charter and goal list, their rules and answers, and the conversation of `/knotica:charter` for a topic;
- the format of every existing record;
- the base's thirteen top-level commands and their arguments;
- the attention rule and its signals, the nudge, and the session-start hook's one call;
- the comparison members; every scalar, baseline, band and `harness_version`; and what the loop reads and decides;
- every field of the overview's topic rows, and every field of its vault rows at the base other than the vault's state;
- the landed behaviour of steps 1.6, 2.1, 2.2 and 2.4, and of every step landed before this one;
- the server's import on the lean installation: only `mcp`, `pydantic` and what they require, on Python 3.12 and on 3.13, with the published tools listed and no package of the `evals` extra loaded, and with the check, the charter's read and the build answering there.

In addition:

- No unit of the step writes a topic's charter or goal list, a golden set, a canary, a baseline, a band, an autonomy record, a loop-state file or a gap record. Only creating the catalog writes the configuration (REQ-13).
- The step introduces no dependency, and no new use of a subprocess, a file lock, the home directory or the temporary directory outside the modules that use them at the base.

**so that** nothing outside the step moves, and the server stays stateless and deployable.

### REQ-29: What the documents and records say

**When** the step lands,
**the system's** documents hold the following:

- `docs/reference.md` holds the ten units, with every argument and flag and its default; every field and state of their answers; the vault charter's rules; the check's rule, its thresholds and where they come from; every refusal, with its code and its fix; the census rows; and every limit of "Scope and limits".
- A feature page describes the vault's charter, the catalog and the check.
- `docs/architecture.md` and `.ai-state/DESIGN.md` hold every module the step adds.
- `.ai-state/TEST_TOPOLOGY.md` holds every new test file.
- The decision drafts the quality bar asks for, the new record's schema among them, each naming the measurement that would refute it.
- `ROADMAP.md` holds the tracker row of step 2.3, a "Landed" paragraph, and the § 4 rows of the owner's decisions at this review.
- The specification is archived under `.ai-state/specs/`.
- A retrospective is stored in `build-journal` of `knotica-memory` through knotica's own tools.

**so that** nobody reads more into the step than it does.

### REQ-30: Observed after the step lands

**When** the owner acts on his own vaults after the landing,
**the system's** records show: a charter the owner approved on each of his vaults; a build from his configuration that lists each of them with its repository, its kind and its topics, after which each reads connected; and the step's "See" read once by the owner, in which the check, asked five questions he writes, three that one of his vaults covers and two that none does, names first the vault he expects for each of the three, and answers that nothing covers each of the two, with a ready gap report. The reading is a dated row of `ROADMAP.md` § 4.
**so that** the step is shown on the owner's own knowledge, which no scratch vault can stand in for.

## Amended during the build

The criteria and requirements above are as they stand after every amendment below; none is appended to them as an exception. The owner approved the specification on 2026-12-19. It was amended before the build, on 2026-12-19 and 2026-12-20, and the build then amended it again. Each entry says what changed, the date, who decided and the amendment that records it: "CA-n" is the coordinator's amendment n in `IMPLEMENTATION_PLAN.md`; "A-n", "OD-n", "SQ-n" and "Fitted to the trials" are in `SYSTEMS_PLAN.md`. CA-1 to CA-9 carry the date 2026-12-20, as the plan says; the others carry their own.

### Before the build

- **The command line has a 14th top-level command, `knotica vault` (REQ-27, REQ-28, AC-42).** 2026-12-19, the owner, on the interface designer's first challenge. Recorded: "Owner's decisions at the review of the specification" and A-1.
- **The catalog's listing is scored apart from its constitution and log; a topic's page never names its vault; the charter's apply and the build refuse a merge in progress; the build refuses two vault names that differ only in letter case (REQ-02, REQ-12, REQ-16, REQ-18; AC-06, AC-18, AC-23).** 2026-12-19, the design run, on the interface designer's challenges 2 and 3 and the coordinator's merge rule. Recorded: the same section; A-3, A-4, A-7, A-8.
- **A build with no catalog answers an offer and creates nothing; the catalog is never the default vault; `log.md` is the one file that holds a time (REQ-12, REQ-13, REQ-20, REQ-31, REQ-32; AC-18, AC-31, AC-49 to AC-53).** 2026-12-19, the design review, where the owner changed two of the architect's recommendations (OD-1 and OD-4). The owner's words for OD-1: "A build on a machine with no catalog ask the user that if the system should create it for him." Recorded: "Owner's Decisions (design review of 2026-12-19)", A-2, A-9.
- **A unit other than `search`, `read_page` and `vault` with `status` refuses the catalog's name (REQ-33, AC-54, AC-55 new); REQ-12's sentence on what the catalog holds names the format record and the ignore file every catalog carries.** 2026-12-19, fitted to the six trials; the owner adopted REQ-33 on 2026-12-20. Recorded: "Fitted to the trials", A-10 to A-13.
- **Approving a vault's charter is refused while the vault's checkout is off its default branch (REQ-01, REQ-02; AC-56 new).** 2026-12-20, the owner: refuse, as the topic charter does. Recorded: A-15 and "For the owner" in "Fitted to the trials".
- **The format level does not rise (the limit "an older build").** 2026-12-19, the design review (OD-2, accepted as recommended). Recorded: "Owner's Decisions (design review of 2026-12-19)".

### During the build

- **The build refuses a registered folder that is not a catalog (REQ-12; AC-57 new).** The design's look-first listed no commit, merge, uncommitted file or case collision, so a configuration edited by hand to name a knowledge vault as the catalog would have the build's delete rule remove that vault's pages. REQ-12 gains the `INVALID_ARGUMENT` refusal (the newest commit holds no catalog record, or the folder cannot be read) and the sentence that the delete rule never runs on such a folder; AC-57 is its criterion. 2026-12-20, the coordinator, confirming the planner's objection PA-1 and its assumption PA-15. Recorded: CA-1; its scenarios came with CA-15.
- **The repository rule is wider (REQ-11; AC-16's table; the limit "the repository is what `origin` says").** Before, only the user part of an http or https address was removed. Now the whole user part goes from an http or https address; an address of another scheme loses its password and keeps the user name (`ssh://user:pass@host/x` is listed as `ssh://user@host/x`); every address with a scheme loses its query string and fragment; the short form and a local path are listed as git holds them. 2026-12-20, the owner's answer (the plan does not quote it). Recorded: CA-9; step 23 built it, and AC-16's table gained four rows (CA-15).
- **Two address shapes, and an address whose host and port cannot be read (REQ-11; the same limit).** Lane vc-B's review found that an address handed to a remote helper (`hg::https://...`) and a scheme that begins with a digit slipped the rule; the coordinator closed both on 2026-12-21. It then recommended listing no repository when the port is not a number, and the owner answered "List no repository" in the questionnaire of 2026-12-21; the coordinator built that as step 23b. Recorded: CA-20, CA-21 (2), CA-22; decision draft `dec-183`.
- **A transaction or a span can refuse a merge in progress, and under that option no merge is aborted (REQ-02, REQ-12; AC-06).** The forced review of step 20 measured a broken guarantee: the charter's apply looked for a merge before the lock and never again, so a merge begun while it waited for the lock was aborted by the transaction's heal and the charter was committed over it. The root is fixed once: `VaultTransaction` and the span take one option that refuses a merge in progress, before the lock and again under it; the charter's apply, the build and step 2.2's claim pass it (the claim's apply is a landed unit of step 2.2, and this step changes it). The words of REQ-02, AC-06 and REQ-12 say that a merge begun while the call waits is refused and left in progress. The review of step 17b then found that the heal still aborted a merge begun in the instant after the look; a caller that refuses a merge now gets only the clearing of a stale index lock. CA-18 named two further limits besides the one the reference states (git's own cherry-pick, rebase or revert, now in "Scope and limits"): the look before the lock can refuse knotica's own merge in flight under another holder, in words that call it a person's, and the claim names the vault by its folder; I found no statement of these two in `docs/reference.md`. 2026-12-21, the coordinator, after the forced review of step 20 and the review of step 17b. Recorded: CA-12, CA-16, CA-18; decision draft `dec-182`.
- **The catalog's folder under another name is the catalog (Terms, REQ-33).** The forced reviews of steps 8 and 9 found that resolution declined the catalog by name only: an entry whose path was the catalog's folder (`vault action=add name=alias path=<catalog folder>`, a link to it, or a case variant on a case-insensitive volume) resolved as a knowledge vault, and `learn create_topic vault=alias` committed in the catalog while `vault=<catalog>` was refused. The decline now follows the folder's identity (device and inode), the published routes refuse to make such an entry, and the overview, the switcher and the daemon's walk leave it out. 2026-12-21, the coordinator; the owner confirmed it with "Keep both" in the questionnaire of 2026-12-21. Recorded: CA-13, CA-20 (the overview), CA-21 (3); step 17c; decision draft `dec-180`.
- **Two more refusals of the build (REQ-12).** A listing whose generated file name would pass 255 bytes, or whose topic folders within one vault differ only in letter case, is refused with `INVALID_ARGUMENT` naming the vault or the topic; step 13 had left both unhandled. 2026-12-21, the coordinator, in the names for the later steps. Recorded: CA-14 (a).
- **A vault the build could not read is never a question's home, a nearest vault or a report's vault (REQ-18, REQ-19; AC-29).** Step 36 left open that such a vault could be the nearest vault and the vault of a ready report, which could then not be filed. Its entries stay listed with their reason, are close at most, and are passed over wherever the verdict names a vault; the verdict's sentence says in one clause that a nearer vault could not be read. 2026-12-21, the coordinator's ruling; the owner confirmed it with "Keep both". Recorded: CA-19 (2), CA-14 (b), CA-21 (3); step 37b; decision draft `dec-184`.
- **The check bounds the message of its freshness lists, and searches in its own process (REQ-17, REQ-20).** With 60 vaults of 25-character names the message weighed 8,227 bytes, against the 8 KB the answer must fit, so the message names the first five of each list and counts the rest; the answer's lists keep every name. The check also searches with the in-process engine, so that no word of a question reaches a child process's command line. 2026-12-21, the coordinator. Recorded: CA-19 (3) and (4), CA-26.
- **The first reading fired, and the owner chose to record it and keep building (REQ-26; AC-41).** The first reading, at 100 pages, read fired (catalog correct 58 of 60, direct 58, b 2, c 2; cover threshold 2.8935, direct threshold 15.5052, close threshold 1.4467). The owner's answer in the questionnaire of 2026-12-21: "Record it, keep building". The reading is written as it is, the cover threshold is set from it, the step is finished whole, and step 3.6 gives the verdict at 1,000 and 10,000 pages. This supersedes the plan's stop on a fired verdict at step 39. Disclosed with the record: before the script was committed, an earlier draft was run once and also read fired (catalog 50, direct 58, b 2, c 10); the script was then shortened to its line bound, which changed the order of its random draws; nothing was changed after either reading to move the verdict. Recorded: CA-21 (1) and "What the owner decided" in `.ai-state/measurements/CATALOG_FALSIFIER.md`; decision draft `dec-171`.
- **The catalog reads changed by hand only when a generated file differs from its newest build's (REQ-15, REQ-20, REQ-23; AC-36; the limit "hand edits").** The state was read from the newest commit alone, so a hand commit that edited only `log.md`, removed only the format record, or was empty read changed by hand, and stayed so, because a build with nothing to write makes no commit; the criterion says the state reads current after a build. The words "when its newest commit was not made by a build" were narrower in the code than in the specification, and the specification now says the rule as built. CA-25 records one case that still reads changed by hand for ever: a file force-added under the ignored lock folder, because the build never deletes there. 2026-12-21, the coordinator, from the measurement of step 32's implementer. Recorded: CA-23, CA-25; step 17d; decision draft `dec-181`.
- **On a machine with no git identity the catalog's repository keeps a committer of its own (REQ-13).** The first commit of the catalog succeeded and every later build failed for want of an author, which the outer loop exposed and the unit tests could not. 2026-12-22, the coordinator, completing step 52 after its implementer stopped (commit `3e04f13a`). Recorded: CA-27.
- **Two landed pins the plan's table missed (the preamble of the criteria).** The exact set of person-only units gains the four new ones, and the count of top-level command names reads 14. 2026-12-22, the coordinator authorised both, since both follow from what the owner approved at the design review. Recorded: CA-27 and `PIN_MOVES.md`.
- **The catalog's log (AC-18; REQ-12).** The criterion says each build adds a dated entry "as every vault's log does", and every vault's log puts the entries of one day under one heading and replaces an older entry by a newer one that names the same page. The criterion's words gain "(entries of one day share a heading, and a newer entry replaces an older one that names the same page)"; REQ-12's sentence on the log carries the same words, so that the two agree. 2026-12-22, the coordinator's ruling. Recorded: CA-28 (a).
- **A search's scores after an approval and a build (AC-44; a limit).** Approving a charter appends an entry to the vault's `log.md`, as every operation does, and an unscoped search's length statistics count that file, so a score moved in its last digit while the pages and their order stayed. `read_page` and `wiki_status` answer the same; `search` answers the same pages in the same order with scores within 0.001; the reference states the limit; a debt row records that the log counts in an unscoped search's statistics. 2026-12-22, the coordinator's ruling. CA-28 (c) words the criterion "with scores equal to three decimals"; the test-engineer's second run of step 56 found that reading fails on the world (a score of 2.2418 became 2.2412, which round to 2.242 and 2.241) and applied "within 0.001", and the reference says "within 0.001". The archive uses "within 0.001". Recorded: CA-28 (c).
- **Four more refusals of the build (REQ-12).** The build as built refuses four states the requirement did not list: a catalog with no commit (`GIT_ERROR`, from the design's trials), a record written by a newer knotica (`INVALID_FRONTMATTER`), a checkout of the catalog that is off its default branch (`INVALID_ARGUMENT`: the commit would land on the branch checked out and the catalog stay stale) and a tracked link at a path the build would write or delete (`INVALID_ARGUMENT`: the store would otherwise raise its own raw error, and a dangling link would never be deleted). Step 32's implementer added the last two and its forced review measured all four. 2026-12-22, the coordinator accepted them as built and REQ-12 names them. Recorded: CA-29.
- **What creating the catalog refuses, as built (REQ-13).** The requirement listed five refusals; creation as built makes more, each measured by step 33's forced review or added by its revision (`4d265812`): a name that is not a plain key, a name that differs from a configured one only in letter case, a path that is not absolute or holds a NUL byte, a folder below something that is not a folder or one that cannot be read, a file or a link in the folder's place, a folder another configured vault names, an unusable configuration or one with no knowledge vault, and the listing refusals it shares with the build. The verifier found the requirement's words behind the code. 2026-12-22, the coordinator accepted them as built and REQ-13 names them. Recorded: CA-30 (1).
- **A port with an `@` further on, and white space around an address (REQ-11; the limit "the repository is what `origin` says").** The verifier's probe found two shapes that still listed a piece of a password: a password of digits cut at a `#` or a `/` reads as a host and a port, with the real host after a later `@`. Such an address is listed as no repository, as the other unreadable hosts are since the owner's answer "List no repository" of 2026-12-21; white space around an address is not part of it, so an address with a leading space no longer slips the rule. 2026-12-22, the coordinator, in the sense of that answer (commit `6142db42`). Recorded: CA-30 (2).
- **The charter conversation leaves a problem that is not about the draft to the owner (REQ-08).** The conversation told the agent to fix every problem a dry run lists; the checkout being off the default branch is one, and an agent with a shell would have switched the owner's checkout itself. The vault form fixes what is about the draft and stops on the rest, saying what it is (commit `f36937af`). The shared fix text of that problem, which a topic's charter, a goal's check and the hot layer also use, does not yet say it is a person's act: a debt row. 2026-12-22, the coordinator, on the verifier's finding. Recorded: CA-30 (3).
- **The limit "a default set by hand to the catalog" (Scope and limits).** The commands that work through the default vault print only the setup hint when the default was set by hand to the catalog; they write and bill nothing, the design allows it, and the reference states it among the limits. 2026-12-21, the coordinator. Recorded: CA-14 (c).
- **`knotica init` and the catalog's name (REQ-32; AC-52).** `knotica init` registers its vault under one fixed name, `main`, whatever the folder is called, so "given the catalog's name" had two built meanings: it is refused when the catalog is registered as `main`, and refused when it is given the catalog's own folder. 2026-12-22, the coordinator's ruling. Recorded: CA-28 (d).
- **The acceptance suite is 329 nodes (not a word of a requirement; the count of the outer loop).** The plan counted 308. A test-engineer run in acceptance-design mode added, from the specification alone, the four address rows and the refused build of a folder that is not a catalog (2026-12-21, commit `dd7febc7`, integrated with the first checkpoint), which made 328; the second run of step 56 corrected the `knotica init` scenario into two cases, which made 329 (2026-12-22). Every count of the plan that says 308 reads 329. Recorded: CA-15 and step 56's notes.

### Confirmed, with no change of words

- The floor of ten unique words is a count of the distinct question words found in one entry's coverage text and in no other entry's (REQ-18), as the owner approved it with the falsifier's rule. 2026-12-20, the coordinator. Recorded: CA-2.
- The falsifier's free parameters (seed, generator version, vault and topic counts, vocabulary pools, question counts, the close fraction of one half) are the plan's proposals as made; after step 12's commit they never change. 2026-12-20, the coordinator. Recorded: CA-3.

### Brought into line, and found at the check

- AC-43's tag read "(REQ-27)"; the specification's own traceability table also lists it under REQ-12 and REQ-17, whose words hold the same bound. The tag now reads "(REQ-12, REQ-17, REQ-27)". No amendment records this.
- `docs/reference.md`'s table of the build's refusals held four that REQ-12's list did not. They are in REQ-12 now: see "Four more refusals of the build" under "During the build".
- REQ-29 says `docs/reference.md` holds "the ten units", and REQ-27 and AC-42 count eleven. The words are left as the owner approved them.

### After the landing

- **An index entry is listed for the topic its link names (REQ-10; AC-58, AC-59 and AC-60 new).** 2026-12-22, the owner, after the stage's merge. A rehearsal of the owner's acts on copies of the owner's three vaults sent four of twelve questions to the right vault and topic: `decision-making`'s index has no topic heading, and the 48 entries of `memory-core` stand under `### build-journal`, where an older build's writer left them. REQ-10's clause read "its pages' entries in `index.md`, in the index's order", and the build took them from the topic's own section alone. The build now lists an entry for the topic its link names, whether it stands in that topic's section, in another topic's or above the first section; an entry whose link names no topic stays with its section's topic, and a section that names no topic is still not listed. A link is a wikilink, and an entry says something after it, as the build read entries before. Entries standing in a later section of the same name are listed too, where the build listed the first section's only; the first section of a name still gives the description. A topic's description line is unchanged: the paragraph of its own section. The owner chose the fix in code over regrouping the two indexes by hand, and approved the rule and its design before any test or code was written. Recorded: the decision draft "The catalog lists an index entry for the topic its link names" (dec-185), and `td-149` for the index writer, which this amendment does not change.
- **The check covers by the share of content words and names a vault to search first (REQ-18, REQ-19, REQ-25; AC-26, AC-29, AC-38 and AC-41 changed; AC-61, AC-62 and AC-63 new).** 2026-12-24, the owner, after the "See" read of 2026-12-23 (`ROADMAP.md` § 4). The read, on seven questions, named the right vault for four of five questions a vault covers and answered `covered` both questions nothing covers: on a listing of seven pages the search's score lets function words decide, and the cover threshold set on synthetic text also refuses short exact questions. Measured on 29 questions asked of the owner's catalog, no cut on matched words separates a question a page answers in other words (its right entry holds 8% to 39% of its content words by weight) from a question nothing covers (a wrong entry holds 12% to 53%), while the first listed entry is of the right vault for 19 of 19 questions a page holds. So the check now asks the search with the question's content words, says an entry covers exactly when it holds at least 60% of them by weight, keeps the close threshold on the score, and tells its reader to search first a vault it names as home or as nearest, where it said that the question was not answered. The falsifier's record and its reading are not changed, and the cover threshold it set is no longer applied by the check: the falsifier's script keeps the rule it measured. The owner chose "Search that vault first" over keeping "not answered here", and approved the rule and its design before any test or code was written. The cut of 60% is fixed in `.ai-state/measurements/CATALOG_COVER_SHARE.md` before a reading on 24 questions sealed before any experiment. Recorded: the decision draft "The check covers by the share of content words and names a vault to search first", which revises `dec-175` on its own reversal trigger, and `td-150`, which this amendment closes. Not changed: REQ-30 and AC-48, which describe the read as it was planned; the read as made and its repeat are rows of `ROADMAP.md` § 4.

## Settled with the owner

Each was put as a questionnaire; the dates are the roadmap's. `ROADMAP.md` § 4 records the first four groups in its rows of 2026-12-19 and 2026-12-20.

At the intake (2026-12-19): eight choices, each as recommended, recorded in the roadmap's row of that date.

At the review of the specification (2026-12-19): creating the catalog is a person's act of class `instrument`, refused to every caller that is not a person, and a rebuild is of class `write` and open to any caller the policy allows (SQ-2, decided differently from the recommendation; the owner's reason: no agent adds or creates a vault in a machine's configuration); a vault with no charter is listed with what the index gives (SQ-1); the vault charter's conversation is a form of `/knotica:charter` (SQ-3); the falsifier's rule and every number in it, the floor of ten unique words included (SQ-4); a question holds at most 1,000 characters (SQ-5); a chartered topic is matched on its charter's `summary` and `covers` and its index lines, never on what it leaves out or on `owner_words` (SQ-6); the promise that this step reconciles a topic's charter with its `SCHEMA.md` is withdrawn, with a debt row (SQ-7); the build refuses while the catalog holds changes not committed (SQ-8); the "See" is read once after landing, on five questions the owner writes (SQ-9).

At the design review (2026-12-19): approved to build, with two recommendations changed, OD-1 and OD-4 (see "Amended during the build"); accepted as recommended: no raise of the format level (OD-2), the rename of the configured list in one mechanical commit (OD-3), the overview row's shape (OD-5), the interface's contracts C11 and C12 with `knotica vault`, and one static routing text (OD-6), and the two sentences of `DESIGN.md` § 7 (OD-7).

After the trials (2026-12-20): a call that names the catalog is refused except for `search`, `read_page` and `vault` with `status`; approving a vault's charter is refused while its checkout is off the default branch. Each as recommended.

During the build: the repository rule is wider (2026-12-20, CA-9); and in the questionnaire of 2026-12-21, three answers: "Record it, keep building" (the first reading), "List no repository" (an address whose host and port cannot be read) and "Keep both" (the catalog's folder under another name, and an unread vault that is never a home). CA-21 records the three.

## Acceptance tests corrected during the build

The outer loop's files are read-only for an implementer. Between the base `497a7fdc` and the head, sixteen files under `tests/acceptance/` changed: the eight landed files below (the pins), six of this step's eight scenario files, and its two drivers `vault_catalog_acts.py` and `vault_catalog_world.py`. The two scenario files `test_vault_catalog_charter_branch.py` and `test_vault_catalog_never_worked_in.py` did not change.

### The landed pins that moved

Each moved by exactly what the step adds. The line-level diff of the eight landed files between the base and the head equals this table, with one comment (below).

| File | Test | From | To | Step, commit |
|---|---|---|---|---|
| `tests/acceptance/test_unattended_signals.py` | `test_the_operations_grow_by_autonomy_and_unattended_revert_each_a_persons_decision` (`LATER_OPERATIONS`) | 4 | 6 (46 trailer values to 48) | 6, `b303197f` |
| `tests/acceptance/test_goals_surfaces.py` | `test_the_published_surface_and_codes_grow_only_as_the_step_says` (the `INSTRUMENT_OPERATIONS` difference) | `{"goals-approve"}` | plus `vault-charter-approve` | 6, `b303197f` |
| `tests/acceptance/test_control_center_vaults.py` | `ENTRY_OF_A_READ_VAULT` (two tests read it) | the keys of a read vault's row | plus `managed_reason` | 41, `bef8c1b2` |
| `tests/acceptance/test_control_center_vaults.py` | `ALLOWED_KEYS` | `ENTRY_OF_A_READ_VAULT` and `reason` | also `catalog_state`, `built_at`, `built_commit`, `vaults_listed` (the line is re-wrapped) | 41, `bef8c1b2` |
| `tests/acceptance/test_canary_surfaces.py` | `test_the_census_counts_every_unit_and_the_instrument_ones` | `(148, 21)` | `(159, 25)` | 52, `dc3f4ff3` |
| `tests/acceptance/test_control_center_surfaces.py` | `test_the_census_grows_by_exactly_two_read_units_from_the_base` | 148 (admin 8, instrument 21, operate 18, read 62, write 39) | 159 (instrument 25, read 67, write 41) | 52, `dc3f4ff3` |
| `tests/acceptance/test_retrieval_diagnostics_access.py` | `test_the_census_counts_the_read_units` | 62 | 67 | 52, `dc3f4ff3` |
| `tests/acceptance/test_goals_surfaces.py` | `test_the_census_lists_the_twelve_units_with_their_classes_and_grows_by_exactly_them` | `+ 12 + 6`; `6 + 2`; `3 + 4`; `+ 1` | `+ 12 + 6 + 11`; `6 + 2 + 5`; `3 + 4 + 2`; `+ 1 + 4` | 52, `dc3f4ff3` |
| `tests/acceptance/test_session_gate_and_surfaces.py` | `test_the_census_grows_by_exactly_six_units_two_read_and_four_write`; `test_the_published_tools_and_the_top_level_command_names_are_as_at_the_base` | read 62, write 39; the base's command names | read 67, write 41, instrument 25; the base's command names plus `vault` | 52, `dc3f4ff3` |
| `tests/acceptance/test_unattended_signals.py` | `LATER_UNITS`; `test_the_command_set_keeps_the_names_of_the_base` | read `6 + 2`, write `3 + 4`, instrument 1; the base's command names | `6 + 2 + 5`, `3 + 4 + 2`, `1 + 4`; the base's command names plus `vault` | 52, `dc3f4ff3` |
| `tests/acceptance/test_capability_census.py` | `INSTRUMENT_UNITS` (the exact set of person-only units) | 21 units at the base (`PIN_MOVES.md` says 23) | plus `vault.charter`, `vault.catalog_create`, `cli: vault charter approve`, `cli: vault catalog create` | 52, `dc3f4ff3`; missing from the plan's table, authorised by the coordinator on 2026-12-22 |
| `tests/acceptance/test_control_center_surfaces.py` | `test_the_command_set_holds_13_names_overview_among_them` (renamed `..._14_names_...`) | 13 | 14 | 52, `dc3f4ff3`; authorised as the row above |

`PIN_MOVES.md` says the comment above `LATER_OPERATIONS` in `test_unattended_signals.py` ("its four operations") is not changed. The file in the clone shows a comment line extended (`d74e25e7`, 2026-12-21: "then the two operations of a vault's charter and the catalog's build"); no assertion is involved, and the two records disagree.

Landed unit tests changed alongside, each by what the step adds (`PIN_MOVES.md`): `tests/test_operation_classes.py` (the closed set of 46 trailer values becomes 48, `vault-charter-approve` among the human decisions and `catalog-build` among the records) and `tests/test_capability_classification.py` (the eleven hand-set instrument commits become twelve), both at step 6; `tests/test_cli_lanes.py` (the command-name pin, 13 to 14) at step 52; `tests/test_overview_value.py`, `tests/test_goals_status_field.py` and `tests/test_overview_read.py` (a vault now holds a connection: `managed_of` is gone, `core/overview.py` grew 91 lines, the module's line ceiling in `test_overview_value.py` went from 330 to 370) at step 40, commits `90e9ae6d` and `698a889b`; `tests/core/session/test_claim_apply.py` (the stand-in for the span forwards keyword options, so no assertion moved, `4fe1b0d2`) and `tests/test_writer_floor_census.py` (`clear_stale_index_lock` is classed, `b937aafe`) at step 17b. Four more, found by the verifier's diff of every landed test and recorded on 2026-12-22: `tests/test_vault_layout.py` (the scenario `test_what_only_resembles_the_goals_or_the_charter_is_not_one` lost its case of a charter at the vault's root, which is a record now; `f364ec4e`); `tests/test_access_decision.py` (the fitness test `test_every_mcp_unit_classed_instrument_has_a_driver_proving_its_commit` gained one exemption, `vault.catalog_create`, which opens no transaction and so has no transaction backstop: a new test pins that it is refused to a non-person where it writes, and that the exemption holds instrument units only; `dc3f4ff3`); `tests/test_dispatch_vault.py` (two fixture listings gained the `catalog_vault` key the listing now carries; `a4bfe555`); and `tests/test_merge_guard_root_machine_folder.py` (an import widened; `f364ec4e`).

### Scenarios added after the design

- **`dd7febc7`, 2026-12-21 (CA-15).** A test-engineer run added, from the specification alone, the four address rows the table of AC-16 gained and the refused build of a folder that is not a catalog (AC-57): `test_vault_catalog_build.py` went from 39 to 59 nodes and the world driver gained `repoint_in_config`; the address scenario was renamed `test_the_catalog_lists_the_origins_address_with_no_credential_and_none_without_origin`. The suite went from 308 to 328 nodes, and no later step writes those scenarios.

### Scenarios whose oracle or world was corrected

At step 56's first run (`b735721a`, 2026-12-22) 17 of 328 nodes were red; six waited on steps 53 and 54 (five of the plugin's charter conversation, one of the server's instructions) and were left red. Six were classed as driver or scenario errors and fixed in the drivers or the scenario's own world, none by editing a criterion:

- **AC-09** (`test_a_newer_charter_reads_set_with_the_fields_this_build_knows`, `test_an_apply_over_a_newer_charter_is_refused_invalid_frontmatter_naming_a_newer_knotica`, `test_an_apply_over_a_charter_of_version_one_keeps_a_field_this_build_does_not_know`). World: the driver's `charter_bytes` wrote `approved_at` with `+00:00` and `approved_by` as a string, where a stored stamp is `YYYY-MM-DDTHH:MM:SSZ` and `{kind, id, surface}`, which a vault charter shares with a topic charter.
- **AC-22** (`test_the_next_build_after_a_hand_commit_restores_the_generated_content_in_one_commit`). World: the driver's `files_of` listed `.knotica/locks/vault.lock`, a file git ignores that the transaction leaves; it now leaves that folder out.
- **AC-26** (`test_more_than_twenty_entries_list_twenty_and_count_the_rest`). World: 25 identical topics scored 0.19, below the close threshold (the search's idf of a near-ubiquitous word), so `many_topics` now adds a vault of 60 hand-built topics.
- **AC-30** (`test_filing_a_ready_report_through_gap_report_files_one_open_reported_gap_in_one_commit`). Scenario: its helper read `["items"]` from the answer of `gaps_read`, which answers `gaps`; one line, the coordinator's allowance.

The second run of step 56 (`718b1e75`, 2026-12-22) applied the coordinator's five rulings of CA-28, each in the scenario and the drivers, no file under `src/` changed:

- **AC-18** (`test_each_build_of_a_catalog_adds_one_dated_entry_to_its_log`, renamed `test_after_each_build_that_commits_the_log_opens_with_that_builds_entry_on_its_day`). Oracle: it counted `## YYYY-MM-DD` headings, but a vault's log groups entries by day and replaces an older entry that names the same page, so two builds on one day never gave two headings and a rebuild naming the same page kept one bullet. It now reads, after each build that commits, that the log's newest entry is that build's (its day, its operation and its title). World: a new driver `the_clock_on(monkeypatch, day)` binds the specification's injected clock. Ruling: CA-28 (a).
- **AC-26** (`test_equal_scores_order_by_vault_name_then_the_vault_before_its_topics_then_by_topic`). World, oracle unchanged: its six entries did not tie at or above the close threshold (scores 0.1635, 0.1622 and 0.1257), so the twins' world now adds the 60-topic vault and sizes each topic's catalog page to the vault page's bytes (the search's length is bytes). Ruling: CA-28 (b).
- **AC-44** (`test_search_read_page_and_scope_answer_alike_before_and_after_a_charter_and_a_build`). Oracle: `read_page` and `scope` equal exactly; `search` hits equal exactly but for `score`, in the same order, with scores within 0.001. The ruling's wording was "scores equal to three decimals"; the test-engineer recorded an objection that this reading fails on the world and applied "within 0.001" (see "Amended during the build"). Ruling: CA-28 (c).
- **AC-52** (`test_knotica_init_given_the_catalogs_name_is_refused_and_leaves_the_configuration`, now the parametrized `test_knotica_init_given_the_catalogs_name_or_folder_is_refused_and_leaves_the_configuration`, two nodes). Scenario: it gave `knotica init` a fresh folder named as the catalog, but `init` registers under `main` whatever the folder is called; it now covers both built meanings. The suite is 329 nodes. Ruling: CA-28 (d).
- **AC-35** (`test_no_state_changes_a_topic_row_or_the_attention_counts_from_the_twins`, nine nodes). World: the topic row's `last_activity.human` is the time of the topic's newest human commit, and the twins' paired commits were made a second apart whenever they straddled a second boundary, so the scenario failed on a different state each run. The paired commits now share one time. Proven by forcing a 1.1-second pause between them: nine passed. Ruling: CA-28 (e), "a scenario that can fail by the clock is not left in the suite".

A sixth scenario failed by the clock in the same way after that run and was corrected on 2026-12-22 in `153c863f`:

- **AC-02** (`test_a_dry_run_writes_nothing_asks_no_model_and_answers_the_same_under_a_held_lock`). Oracle: a dry run's answer holds the time an apply would stamp, to the second, and the free and the locked dry run fell on two seconds under load; the scenario now compares the two answers but for that time. No amendment records a ruling for it; the commit's message gives the reason, and lane vc-G's notes propose it.

The eight files hold 329 nodes at the head (170 test functions); the count was 308 at the plan, 328 after `dd7febc7` and 329 after `718b1e75`. At the plan's base, 300 of the nodes failed by design and 8 passed as guards (CA-8).

In all: twelve pin rows in the eight landed acceptance files and eight landed unit-test files moved or widened; 20 scenario nodes added after the design; twelve scenarios corrected (six at the first run of step 56, five by ruling at its second, one for the clock after it).

## Key Decisions

Fourteen decision drafts carry the step's reasoning, under `.ai-state/decisions/drafts/` (file names carry the prefixes `20261219-0730-fperezsorrosal-wip-vault-catalog-` and `20261221-0900-fperezsorrosal-wip-vault-catalog-`); they are numbered when the branch merges to `main`. Nine came from the design:

- `dec-178`: a vault's charter is a machine record at the vault root, with one person-only writer.
- `dec-172`: the catalog is a small generated git vault, registered by a top-level key, that only its build writes.
- `dec-175`: the answerability check scores the catalog's listing with the existing search and two thresholds.
- `dec-179`: a vault reads connected, stale or on its own, from its charter and the catalog's stamp, read once per vault.
- `dec-177`: the step's five acts are actions of the `vault` tool and commands of a new `knotica vault` group.
- `dec-171`: the catalog's falsifier is read by a fixed rule on synthetic vaults, now at 100 pages and at step 3.6's sizes.
- `dec-176`: the server's instructions route across vaults with one static text.
- `dec-174`: the configured list of vaults is renamed so that "catalog" means only the generated vault in the code.
- `dec-173`: a build on a machine with no catalog offers to create one, and creates it only on a person's yes.

Five were written during the build, one for each of its amendments that is a design choice:

- `dec-180`: the catalog is known by its folder as well as by its name (CA-13).
- `dec-182`: a transaction or a span can be told to refuse a merge in progress instead of healing it (CA-12, CA-18).
- `dec-183`: the catalog lists a vault's origin address by one rule that keeps no credential and fails closed (CA-9, CA-20, CA-21).
- `dec-184`: a vault the catalog's build could not read is listed with its reason and is never a question's home (CA-19).
- `dec-181`: the catalog reads changed by hand only when a generated file differs from its newest build's (CA-23).

The titles are those of the drafts; the amendment each build draft answers is my reading of its title.

## Verification

What the plan's records hold; this record ran no test of its own beyond collecting the acceptance node ids.

- **The baseline** (CA-8): the whole verify chain was green on `3024b49` (16,847 passed, 2 skipped); on `ce66ac65` the eight acceptance files held 300 red nodes by design and 8 passing guards.
- **The first checkpoint** (CA-17): on `dd7febc7`, 17,628 passed and 2 skipped, with 318 red in the eight acceptance files by design and three failures outside them, fixed in `11739c5f`; green there, with the lean import on Python 3.12 and 3.13.
- **The second checkpoint** (CA-24): on `b12be072`, 18,432 passed and 2 skipped; 312 red, all in the eight acceptance files and all waiting on a published surface; topology, decision records, architecture coverage, surface consistency, mypy, ruff, the dashboard's lint, tests and build, the committed artifact and the lean import passed.
- **Step 56**: the first run on `b735721a` (17 red of 328, 311 passed); the second run on `718b1e75` (328 passed, 1 failed of 329), the failure being the clock-dependent scenario corrected in `153c863f`.
- **The final checkpoint**: on `193a84c6`, under Python 3.12, 19,137 passed and 2 skipped, none failed, in 22 minutes; all 329 acceptance nodes among them; topology, decision records, architecture coverage, surface consistency (21 tools, 38 commands, 18 slash commands), mypy, ruff, the dashboard's lint, tests and build, the committed artifact with no diff, and the lean import on Python 3.12 and 3.13 passed.
- **The verifier** (2026-12-22, on `193a84c6`): pass with findings. Every criterion a test can hold passes; AC-45 (the documents) read WARN until the corrections below; AC-46 to AC-48 are the owner's to observe after landing. The guarantees the forced reviews attacked held on reading and in scratch-vault probes. Two important findings and seven minor, none blocking: the reference said a dry run refuses nothing, which holds for the charter's only (corrected in `27b388e8`, with the refusal rows it lacked and four statements of the feature page); four landed unit-test files had changed with no record (recorded here and in `PIN_MOVES.md`); this record's words for what creating refuses were behind the code (amended above); two residual address shapes (closed in `6142db42`); the charter conversation's step on problems (changed in `f36937af`); the falsifier record names a commit of a lane's clone, `90d1d38a`, where the script is `55637716` in this history, and its header still says nothing has been read (both left to the owner, since the record says changes after a reading are his); 29 commit subjects over 50 characters (accepted as they are).
- **After the verifier's findings**: the address, creation, charter and documents' tests were run again on the corrected head (the address rule's 82 unit tests and the acceptance scenarios on addresses; the documents' gates; the charter's acceptance file), all green; the pushed branch's CI runs the whole chain.

## Traceability

Rendered from the pipeline's `traceability.yml`, merged by the planner from the lanes' fragments by per-requirement union of every list-valued key (1,091 entries: 236 acceptance, 617 unit tests, 238 implementation). The acceptance entries are the 170 test functions of the eight scenario files, which expand to 329 nodes, seeded from `ACCEPTANCE_TESTS.md` by criterion and the table above. Each entry was checked at the head of the clone: every file exists; every Python symbol and test is defined in its file; one entry was repointed after step 17b removed its class (`vault_charter_approve.py::_CharterTransaction._admit` became `::_transaction`). The status says what the record names, not that the tests pass.

**Status vocabulary**: `COVERED`, implementation and tests both present; `TESTED`, tests present and no implementation to name (REQ-07 says what reads a charter, REQ-28 what does not change); `READ`, to be verified by reading the documents against the code; `PENDING`, an act not yet made.

### Matrix

| Requirement | Criteria | Test(s) | Implementation | Status |
|---|---|---|---|---|
| REQ-01 | AC-01, AC-02, AC-56 | 8 acceptance, 11 unit: `test_a_dry_run_off_the_default_branch_answers_one_problem_naming_it_and_would_not_commit`, `test_a_persons_apply_off_the_default_branch_is_refused_naming_it_and_writes_on_no_branch`, `test_after_the_default_branch_is_checked_out_the_same_apply_commits_the_charter_there` (+16 more) | `src/knotica/core/vault_charter.py`, `src/knotica/core/operations/vault_charter_approve.py`, `src/knotica/core/operations/goals_record.py` | COVERED |
| REQ-02 | AC-03, AC-04, AC-05, AC-06, AC-56 | 14 acceptance, 32 unit: `test_a_dry_run_off_the_default_branch_answers_one_problem_naming_it_and_would_not_commit`, `test_a_persons_apply_off_the_default_branch_is_refused_naming_it_and_writes_on_no_branch`, `test_after_the_default_branch_is_checked_out_the_same_apply_commits_the_charter_there` (+43 more) | `src/knotica/core/transaction.py`, `src/knotica/core/operations/vault_charter_approve.py`, `src/knotica/core/operations/goals_record.py` | COVERED |
| REQ-03 | AC-07 | 2 acceptance, 5 unit: `test_a_draft_at_every_upper_bound_in_characters_outside_the_bmp_answers_no_problem`, `test_a_draft_wrong_in_one_way_answers_exactly_one_problem_naming_the_field_and_its_fix`, `test_every_record_shape_is_stated_by_the_format_level` (+4 more) | `src/knotica/core/vault_charter.py` | COVERED |
| REQ-04 | AC-08 | 5 acceptance, 9 unit: `test_a_charter_written_by_hand_that_cannot_be_read_answers_unreadable_with_its_reason`, `test_a_principal_of_every_kind_reads_the_charter`, `test_a_principal_under_a_policy_granting_only_read_reads_the_charter` (+11 more) | `src/knotica/core/vault_charter.py`, `src/knotica/mcp_server/tools_dispatch_vault_catalog.py` | COVERED |
| REQ-05 | AC-09 | 8 acceptance, 12 unit: `test_a_build_carries_no_word_found_only_in_a_charter_reached_through_a_link`, `test_a_link_standing_at_the_charters_place_reads_unreadable`, `test_a_newer_charter_reads_set_with_the_fields_this_build_knows` (+17 more) | `src/knotica/core/format_level.py`, `src/knotica/core/vault_charter.py`, `src/knotica/core/operations/vault_charter_approve.py` | COVERED |
| REQ-06 | AC-10 | 3 acceptance, 7 unit: `test_a_merge_that_would_add_change_or_delete_the_vault_charter_is_refused_naming_it`, `test_published_work_holding_a_hand_commit_to_the_vault_charter_is_refused_and_kept`, `test_published_work_that_changes_only_a_page_is_judged_and_merged_as_at_the_base` (+7 more) | `src/knotica/core/vault_layout.py` | COVERED |
| REQ-07 | AC-11 | 4 acceptance, 0 unit: `test_lint_of_the_vault_reports_nothing_about_its_charter`, `test_search_returns_no_hit_for_a_word_found_only_in_the_vaults_charter`, `test_the_request_a_query_makes_holds_no_word_found_only_in_the_vaults_charter` (+1 more) | none | TESTED |
| REQ-08 | AC-12 | 5 acceptance, 0 unit: `test_the_charter_commands_topic_form_still_calls_the_topics_charter_act`, `test_the_charter_commands_vault_form_applies_only_after_approve_and_offers_the_build`, `test_the_charter_commands_vault_form_drafts_with_the_owners_sentences_verbatim` (+2 more) | `commands/charter.md` | COVERED |
| REQ-09 | AC-13, AC-14, AC-15 | 11 acceptance, 10 unit: `test_alphas_listing_holds_its_charter_but_owner_words_its_repository_and_newest_commit`, `test_alphas_listing_lists_its_topics_in_the_order_knotica_lists_them`, `test_beta_is_listed_with_its_repository_commit_topics_and_entries_and_says_it_has_no_charter` (+18 more) | `src/knotica/core/vcs_content.py`, `src/knotica/core/catalog/index_sections.py`, `src/knotica/core/catalog/gather.py` | COVERED |
| REQ-10 | AC-13, AC-58, AC-59, AC-60 | 15 acceptance, 49 unit: `test_alphas_listing_holds_its_charter_but_owner_words_its_repository_and_newest_commit`, `test_alphas_listing_lists_its_topics_in_the_order_knotica_lists_them`, `test_beta_is_listed_with_its_repository_commit_topics_and_entries_and_says_it_has_no_charter` (+61 more, 33 of them added with the amendment of 2026-12-22) | `src/knotica/core/catalog/listing.py`, `src/knotica/core/catalog/index_sections.py`, `src/knotica/core/catalog/gather.py` | COVERED |
| REQ-11 | AC-16 | 2 acceptance, 9 unit: `test_no_file_of_the_catalog_holds_a_credential_from_an_address`, `test_the_catalog_lists_the_origins_address_with_no_credential_and_none_without_origin`, `test_origin_is_the_address_as_git_holds_it_credentials_included` (+8 more) | `src/knotica/core/vcs_content.py`, `src/knotica/core/catalog/address.py`, `src/knotica/core/catalog/gather.py` | COVERED |
| REQ-12 | AC-13, AC-17, AC-18, AC-22, AC-43, AC-57 | 23 acceptance, 72 unit: `test_a_catalog_built_through_ten_states_scores_a_question_as_one_built_once`, `test_after_a_page_is_committed_in_alpha_the_next_build_commits_once_naming_only_alpha`, `test_two_catalogs_built_apart_from_the_same_commits_hold_the_same_bytes_and_no_time_but_log` (+92 more) | `src/knotica/core/catalog/stamp.py`, `src/knotica/core/catalog/build.py`, `src/knotica/mcp_server/tools_dispatch_vault_catalog.py` | COVERED |
| REQ-13 | AC-19, AC-49, AC-50 | 15 acceptance, 70 unit: `test_creating_a_second_catalog_is_refused_naming_the_registered_one`, `test_creating_the_catalog_in_dry_run_answers_folder_and_name_and_writes_nothing`, `test_creating_the_catalog_is_refused_naming_cause_and_fix_writing_nothing` (+82 more) | `src/knotica/core/config.py`, `src/knotica/mcp_server/tools_dispatch_vault.py`, `src/knotica/core/config_write.py` (+7 more) | COVERED |
| REQ-14 | AC-20 | 1 acceptance, 6 unit: `test_a_build_lists_exactly_the_knowledge_vaults_and_never_names_the_catalog`, `test_the_registered_catalog_is_never_read_nor_listed`, `test_an_entry_on_the_catalogs_folder_under_another_name_is_never_read` (+4 more) | `src/knotica/core/catalog/gather.py` | COVERED |
| REQ-15 | AC-21, AC-22 | 5 acceptance, 19 unit: `test_every_unit_but_the_build_is_refused_on_the_catalog_naming_it_and_the_fix`, `test_a_catalog_changed_by_hand_is_answered_as_it_is_saying_so`, `test_a_dry_run_over_an_uncommitted_change_in_the_catalog_names_the_file_writing_nothing` (+21 more) | `src/knotica/core/catalog/guard.py`, `src/knotica/core/transaction.py`, `src/knotica/core/catalog/state.py` | COVERED |
| REQ-16 | AC-23 | 2 acceptance, 6 unit: `test_a_word_found_only_in_t1s_covers_leads_to_a_page_whose_path_names_alpha_and_text_names_only_t1`, `test_the_same_word_searched_on_alpha_itself_is_answered_as_at_the_base`, `test_search_and_read_page_answer_from_the_catalog` (+5 more) | `src/knotica/mcp_server/tools_read.py`, `src/knotica/core/catalog/render.py` | COVERED |
| REQ-17 | AC-24, AC-25, AC-43, AC-60 | 10 acceptance, 22 unit: `test_a_principal_of_every_kind_gets_the_checks_answer`, `test_a_principal_under_a_policy_granting_only_read_gets_the_checks_answer`, `test_the_check_writes_nothing_asks_no_model_and_records_no_spend_in_every_state` (+29 more) | `src/knotica/core/catalog/coverage.py`, `src/knotica/mcp_server/tools_dispatch_vault_catalog.py` | COVERED |
| REQ-18 | AC-26, AC-27, AC-28, AC-41, AC-61, AC-62 | 8 acceptance, 18 unit: `test_equal_scores_order_by_vault_name_then_the_vault_before_its_topics_then_by_topic`, `test_more_than_twenty_entries_list_twenty_and_count_the_rest`, `test_a_question_sharing_no_word_with_any_coverage_text_lists_no_entry` (+23 more) | `src/knotica/core/catalog/coverage.py`, `src/knotica/core/catalog/thresholds.py`, `src/knotica/mcp_server/tools_dispatch_vault_catalog.py` | COVERED |
| REQ-19 | AC-29, AC-30, AC-63 | 6 acceptance, 23 unit: `test_ten_words_found_only_in_alphas_covers_make_alpha_their_home_with_a_report_in_alpha`, `test_ten_words_found_only_in_t1s_covers_are_covered_by_t1_first_with_no_report`, `test_words_in_no_coverage_text_are_covered_by_nothing_with_no_nearest_vault` (+26 more) | `src/knotica/core/catalog/coverage.py`, `src/knotica/mcp_server/tools_dispatch_vault_catalog.py`, `src/knotica/cli/vault.py` | COVERED |
| REQ-20 | AC-22, AC-31, AC-32, AC-50 | 11 acceptance, 27 unit: `test_with_no_catalog_registered_the_check_says_none_is_built_names_the_act_offers_it_and_lists_nothing`, `test_with_the_catalogs_folder_removed_the_check_says_the_catalog_cannot_be_read`, `test_the_check_with_no_catalog_carries_the_builds_offer_word_for_word_writing_nothing` (+35 more) | `src/knotica/core/catalog/state.py`, `src/knotica/core/catalog/offer.py`, `src/knotica/core/catalog/coverage.py` (+2 more) | COVERED |
| REQ-21 | AC-30, AC-33 | 4 acceptance, 3 unit: `test_a_ready_report_holds_the_question_verbatim_and_a_reason_naming_the_verdict`, `test_filing_a_ready_report_through_gap_report_files_one_open_reported_gap_in_one_commit`, `test_the_check_leaves_every_vaults_gap_records_as_they_were` (+4 more) | `src/knotica/core/catalog/coverage.py` | COVERED |
| REQ-22 | AC-34, AC-35 | 4 acceptance, 18 unit: `test_a_vault_on_its_own_keeps_the_managed_value_standalone`, `test_a_vault_whose_folder_is_missing_is_a_hole_with_its_reason_as_at_the_base`, `test_each_vault_state_reads_the_same_on_the_tool_and_the_command_line` (+19 more) | `src/knotica/core/vcs_content.py`, `src/knotica/core/catalog/state.py`, `src/knotica/core/overview.py` (+2 more) | COVERED |
| REQ-23 | AC-22, AC-36 | 10 acceptance, 20 unit: `test_a_catalog_changed_by_hand_is_answered_as_it_is_saying_so`, `test_a_dry_run_over_an_uncommitted_change_in_the_catalog_names_the_file_writing_nothing`, `test_an_apply_over_an_uncommitted_change_in_the_catalog_is_refused_naming_file_and_fix` (+27 more) | `src/knotica/core/catalog/state.py`, `src/knotica/core/overview.py`, `src/knotica/core/overview_read.py` (+1 more) | COVERED |
| REQ-24 | AC-37 | 2 acceptance, 9 unit: `test_the_dashboard_says_each_state_reason_act_and_the_build_command_in_words`, `test_the_sentence_that_connecting_comes_later_appears_nowhere_in_the_dashboard`, `test_the_switcher_offers_the_knowledge_vaults_and_never_the_catalog` (+8 more) | `src/knotica/mcp_server/tools_status.py`, `dashboard/src/overview/types.ts`, `dashboard/src/overview/overviewWords.ts` (+5 more) | COVERED |
| REQ-25 | AC-38 | 2 acceptance, 6 unit: `test_the_server_instructions_hold_no_numbered_steps`, `test_the_server_instructions_name_the_check_and_the_one_vault_scope_view_without_a_catalog`, `test_coverage_with_no_catalog_answers_so_and_routes_with_one_vault` (+5 more) | `src/knotica/mcp_server/tools_dispatch_vault.py`, `src/knotica/mcp_server/server.py` | COVERED |
| REQ-26 | AC-39, AC-40, AC-41 | 4 acceptance, 13 unit: `test_the_measurement_script_loads_no_model_client_makes_no_request_and_leaves_nothing`, `test_the_measurement_script_prints_the_same_reading_twice_for_the_same_seed`, `test_the_reading_at_a_hundred_pages_gives_every_value_and_cannot_tell_at_the_larger_sizes` (+14 more) | `.ai-state/measurements/CATALOG_FALSIFIER.md`, `scripts/measure_catalog_routing.py`, `src/knotica/core/catalog/thresholds.py` | COVERED |
| REQ-27 | AC-04, AC-42, AC-43, AC-49 | 24 acceptance, 78 unit: `test_creating_the_catalog_in_dry_run_answers_the_same_on_both_surfaces`, `test_on_the_lean_installation_the_act_answers_loading_no_package_of_the_evals_extra`, `test_the_builds_dry_run_answers_the_same_on_both_surfaces` (+99 more) | `src/knotica/core/operation_classes.py`, `src/knotica/core/capabilities.py`, `src/knotica/mcp_server/tools_dispatch_vault_catalog.py` (+3 more) | COVERED |
| REQ-28 | AC-42, AC-44 | 16 acceptance, 5 unit: `test_creating_the_catalog_in_dry_run_answers_the_same_on_both_surfaces`, `test_on_the_lean_installation_the_act_answers_loading_no_package_of_the_evals_extra`, `test_the_builds_dry_run_answers_the_same_on_both_surfaces` (+18 more) | none | TESTED |
| REQ-29 | AC-45 | 0 acceptance, 3 unit: `scripts/check_surface_consistency.py`, `tests/acceptance/test_capability_census.py`, `tests/test_operation_classes.py` | `docs/reference.md`, `docs/configuration.md`, `docs/vault-catalog.md` (+4 more) | READ |
| REQ-30 | AC-46, AC-47, AC-48 | none: observed on the owner's vaults after landing | none | PENDING |
| REQ-31 | AC-51 | 6 acceptance, 23 unit: `test_at_a_terminal_no_at_any_question_writes_nothing_and_exits_0`, `test_at_a_terminal_yes_with_the_proposed_values_creates_the_catalog_in_one_commit`, `test_with_yes_a_principal_that_is_not_a_person_is_refused_access_denied_writing_nothing` (+26 more) | `src/knotica/core/catalog/offer.py`, `src/knotica/cli/vault.py` | COVERED |
| REQ-32 | AC-52, AC-53 | 5 acceptance, 25 unit: `test_making_the_catalog_the_default_vault_is_refused_naming_it_and_leaves_the_configuration`, `test_use_on_a_knowledge_vault_answers_as_at_the_base_with_a_catalog_registered`, `test_knotica_init_given_the_catalogs_name_or_folder_is_refused_and_leaves_the_configuration` (+27 more) | `src/knotica/mcp_server/tools_dispatch_vault.py`, `src/knotica/core/config_write.py`, `src/knotica/cli/init.py` | COVERED |
| REQ-33 | AC-54, AC-55 | 8 acceptance, 34 unit: `test_bootstrap_train_on_the_command_line_given_its_name_exits_3_naming_it_writing_nothing`, `test_each_unit_but_search_and_read_page_given_it_is_refused_asking_no_model_writing_nothing`, `test_search_and_read_page_given_the_catalogs_name_answer_from_it` (+39 more) | `src/knotica/core/config.py`, `src/knotica/mcp_server/tools_read.py`, `src/knotica/mcp_server/tools_status.py` (+1 more) | COVERED |

The amendment of 2026-12-24 added AC-61 and AC-62 to REQ-18 and AC-63 to REQ-19, and changed REQ-25's AC-38. The test counts and names in those three rows are those of 2026-12-22 and were not rendered again. After the amendment `tests/acceptance/test_vault_catalog_check.py` holds 45 nodes, `test_vault_catalog_control_center.py` 40 and `test_vault_catalog_surfaces.py` 24, and the unit tests of the changed rule are in `tests/core/catalog/test_coverage_levels.py`, `test_coverage_verdict.py`, `test_coverage_payload.py`, `test_thresholds.py` and `test_vault_coverage_command.py`. Later that day each entry of the check's answer gained `unread_reason`, which closes the gap between REQ-19's "its entries stay listed with their reason" and the answer (`td-152`): two scenarios in `test_vault_catalog_check.py`, which then holds 47 nodes, and unit tests in `test_coverage_payload.py` and `test_vault_coverage_command.py`.

REQ-30's observation (a charter approved on each of the owner's vaults, a build from his configuration, and the "See" read on five questions) begins with landing and is the owner's. REQ-29 is judged by the verifier's reading of the documents against the code; the scripts and tests it names check part of it.
