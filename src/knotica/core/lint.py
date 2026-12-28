"""Deterministic mechanical lint -- violations as data, never as errors.

Read-only pure functions over the :class:`~knotica.store.VaultStore` protocol:
no git, no locking, no config resolution, zero mutation. :func:`lint_vault`
runs every check over the whole vault (or one topic) and returns a list of
:class:`Violation` records -- an empty list means mechanically clean. A
non-empty list is a *successful* result; adapters carry it inside a success
envelope, never inside ``{"error": ...}``.

Scope is strictly the constitution's mechanically checkable rules: frontmatter
conformance on content pages, wikilink resolution (same-directory-only bare
links, dot-folder links, the bare-``[[SCHEMA]]`` ban from subdirectories),
reserved top-level names, root/overlay ``schema_version`` agreement, index
coverage, log-entry path existence, and orphaned pages. Semantic linting
(contradictions between claims, staleness) is deliberately absent -- that is
the client LLM's job, guided by the schemas (see the vault's lint operation
prompt).

Check ids (:class:`LintCheck`) are stable: downstream consumers count
violations per check, so ids never change meaning and the same vault always
yields the same violations in the same order.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from knotica.core.links import (
    Link,
    iter_page_paths,
    mask_code,
    mask_wikilinks,
    outbound_links,
)
from knotica.core.page import TopicNotFoundError, parse_page, validate_frontmatter
from knotica.core.schema import (
    ROOT_SCHEMA_PATH,
    SchemaLayer,
    overlay_path,
    read_root_schema,
    read_topic_overlay,
    validated_topic,
)
from knotica.core.topics import topic_directories

# RESERVED_TOP_LEVEL_NAMES is declared once in vault_layout and re-exported here
# unchanged, so every existing `from knotica.core.lint import RESERVED_TOP_LEVEL_NAMES`
# consumer keeps working without a code change.
from knotica.core.vault_layout import (
    RESERVED_TOP_LEVEL_NAMES,
    SCORED_FAMILIES,
    TOP_LEVEL_FAMILY_DIRS,
    family_of,
)
from knotica.okf.log_fmt import iter_log_touched_paths
from knotica.store import PathOutsideVaultError, VaultStore

__all__ = [
    "INDEX_PATH",
    "LOG_PATH",
    "RESERVED_TOP_LEVEL_NAMES",
    "LintCheck",
    "Violation",
    "lint_vault",
    "topic_of_violation",
]

#: Vault-relative path of the global catalog.
INDEX_PATH = "index.md"

#: Citation-key shape: a whole word of author surname(s) + year + optional tag/section
#: suffix (e.g. ``wang2024awm``, ``hu2025memory-s3-forms``). The four digits are a year from
#: 1500 on, which tells a key from the name of a driver, a port or a standard (``pg8000``).
_CITATION_KEY_RE = re.compile(r"(?<![\w-])[a-z]{2,}(?:1[5-9]|20)\d{2}(?!\d)[a-z0-9-]*(?!\w)")

#: Vault-relative path of the append-only operation log.
LOG_PATH = "log.md"

#: The source store is the one reserved directory that legitimately exists at
#: the vault root -- it is reserved *because* it is claimed, never a violation.
_SOURCES_DIR = "sources"

#: Filename of a topic's schema overlay (exempt from content-page checks).
_OVERLAY_FILENAME = "SCHEMA.md"

#: Meta concept pages that satisfy OKF with ``type`` only (no Knotica core fields).
_OKF_FRONTMATTER_EXEMPT: frozenset[str] = frozenset({"SCHEMA.md", "START_HERE.md"})

#: YAML block-scalar indicators. The strict-subset parser silently mis-parses a
#: block-scalar opener whose continuation lines contain colons (they become
#: separate fields), so a field whose *value* is one of these tokens is the
#: telltale of a block scalar that escaped the parser's error paths.
_BLOCK_SCALAR_TOKENS: frozenset[str] = frozenset({"|", "|-", "|+", ">", ">-", ">+"})

_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_MARKDOWN_SUFFIX = ".md"


class LintCheck(StrEnum):
    """Stable ids for the mechanical checks -- consumers count and branch on these."""

    FRONTMATTER_MISSING = "frontmatter-missing"
    FRONTMATTER_MALFORMED = "frontmatter-malformed"
    FRONTMATTER_FIELD = "frontmatter-field"
    FRONTMATTER_BLOCK_SCALAR = "frontmatter-block-scalar"
    LINK_UNRESOLVED = "link-unresolved"
    LINK_DOT_PATH = "link-dot-path"
    LINK_BARE_SCHEMA = "link-bare-schema"
    RESERVED_TOP_LEVEL_NAME = "reserved-top-level-name"
    SCHEMA_VERSION_MISSING = "schema-version-missing"
    OVERLAY_VERSION_CONFLICT = "overlay-version-conflict"
    INDEX_MISSING_ENTRY = "index-missing-entry"
    LOG_MISSING_PATH = "log-missing-path"
    PAGE_ORPHANED = "page-orphaned"
    CITATION_UNRESOLVED = "citation-unresolved"


@dataclass(frozen=True)
class Violation:
    """One mechanical lint finding, as data.

    ``check`` is the stable id; ``path`` is the vault-relative file the
    violation lives in (for reserved names, the offending top-level entry);
    ``line`` is 1-based where a specific line is known, else ``None``.
    ``message`` states what is wrong and why; ``fix`` is the concrete next
    action -- the same grammar as the error contract, riding on success.
    """

    check: LintCheck
    path: str
    message: str
    fix: str
    line: int | None = None

    def render(self) -> dict[str, object]:
        """Render as the plain-dict shape carried in the tool result."""
        return {
            "check": self.check.value,
            "path": self.path,
            "line": self.line,
            "message": self.message,
            "fix": self.fix,
        }


def lint_vault(
    store: VaultStore,
    topic: str = "",
    *,
    profile: Literal["knotica", "okf"] = "knotica",
) -> list[Violation]:
    """Run every mechanical check over the vault (or one topic); findings as data.

    An empty ``topic`` lints the whole vault. A named topic scopes page-level
    checks to that topic's pages and log checks to that topic's entries --
    though the link graph is always computed vault-wide, because index lines
    and cross-topic backlinks live outside the topic directory.

    Raises :class:`~knotica.core.page.TopicNotFoundError` for a missing or
    reserved ``topic`` and the typed ``NOT_CONFIGURED`` error (via schema
    resolution) for a vault with no root constitution. Never mutates and never
    takes the vault lock -- lint is a pure read.
    """
    scope = _validated_scope(store, topic)
    root = read_root_schema(store)
    topics = [scope] if scope else topic_directories(store)
    vault_links = _vault_link_map(store)
    content_pages = [path for path in _content_page_paths(store, topics) if path in vault_links]
    scoped_pages = [
        path
        for path in vault_links
        if (scope is None or _in_topic(path, scope)) and family_of(path) in SCORED_FAMILIES
    ]

    violations: list[Violation] = []
    if scope is None:
        violations.extend(_check_reserved_names(store))
    if profile == "okf":
        violations.extend(_check_frontmatter_okf(store, content_pages))
        violations.extend(_check_okf_links(store, scoped_pages))
    else:
        violations.extend(_check_frontmatter(store, content_pages))
        violations.extend(_check_source_citations(store, content_pages))
        for page in scoped_pages:
            violations.extend(_check_page_links(page, vault_links[page]))
    violations.extend(_check_schema_layers(store, root, topics))
    violations.extend(_check_index(content_pages, vault_links))
    if profile != "okf":
        violations.extend(_check_orphans(content_pages, vault_links))
    violations.extend(_check_log(store, scope))
    return violations


def topic_of_violation(path: str) -> str | None:
    """The topic a violation is attributable to, or ``None`` for a vault-level one.

    THE counting rule for per-topic lint numbers, shared by the eval harness
    (the scalar's ``lint_violations`` input) and ``wiki_status`` -- the two once
    disagreed structurally (0 vs 12 on one generation) because the harness
    counted everything its scoped run returned, vault-level findings included,
    while the status walk bucketed by first path segment, dropping vault-level
    findings *and* mis-bucketing ``sources/<topic>/…`` under a non-topic. A
    topic owns what lives under its directory and its stored sources; findings
    on ``log.md``, ``index.md``, root schema, or reserved names belong to the
    vault, not to any topic's cleanliness score.
    """
    first, _, rest = path.partition("/")
    if first == _SOURCES_DIR:
        # A topic segment only: a file sitting directly under ``sources/`` has
        # no topic to attribute to, and naming one after it would invent a
        # phantom topic whose count no surface reads back -- the finding would
        # vanish from the per-topic buckets AND from the vault-level remainder.
        topic, separator, _ = rest.partition("/")
        return topic if separator else None
    if first and rest and not first.startswith("."):
        return first
    return None


def _vault_link_map(store: VaultStore) -> dict[str, list[Link]]:
    """Outbound links for every readable page in the vault.

    A ``.md``-named *directory* is yielded by the page walk but is not a page;
    it is skipped here (and flagged by the reserved-name check when its name
    is reserved) so lint never crashes on the malformed shapes it exists to
    report.

    The map deliberately spans *every* folder family, unscored ones included:
    a whole-vault lint reports link violations inside a note just as it does
    inside a page. Checks that must not treat an unscored family as an equal
    citizen filter at their own point of use (see
    :func:`_is_scored_link_source`), so narrowing the map here would silently
    change more than one check's findings.
    """
    vault_links: dict[str, list[Link]] = {}
    for path in iter_page_paths(store):
        try:
            vault_links[path] = outbound_links(store, path)
        except IsADirectoryError:
            continue
    return vault_links


def _validated_scope(store: VaultStore, topic: str) -> str | None:
    """Return the validated topic scope, or ``None`` for a whole-vault lint."""
    if not topic.strip():
        return None
    cleaned = validated_topic(topic)
    if cleaned in RESERVED_TOP_LEVEL_NAMES or not store.exists(cleaned):
        raise TopicNotFoundError(cleaned)
    return cleaned


def _content_page_paths(store: VaultStore, topics: Iterable[str]) -> list[str]:
    """Content pages: every page under a topic directory except its schema overlay."""
    pages: list[str] = []
    for topic in topics:
        overlay = f"{topic}/{_OVERLAY_FILENAME}"
        pages.extend(path for path in iter_page_paths(store, topic) if path != overlay)
    return pages


def _check_reserved_names(store: VaultStore) -> list[Violation]:
    """Flag visible top-level directories claiming a reserved name.

    Every folder family directory (``sources``, ``notes``) is exempt: each is
    reserved *for* its family store, so its presence is the sanctioned use,
    not a misuse.
    """
    return [
        Violation(
            check=LintCheck.RESERVED_TOP_LEVEL_NAME,
            path=name,
            message=(
                f"Top-level directory '{name}' uses a reserved name -- reserved"
                " names can never be topic directories."
            ),
            fix="Rename the directory to a non-reserved kebab-case topic name.",
        )
        for name in store.list_dir("")
        if not name.startswith(".")
        and name in RESERVED_TOP_LEVEL_NAMES
        and name not in TOP_LEVEL_FAMILY_DIRS
        and _is_directory(store, name)
    ]


def _is_okf_frontmatter_exempt(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return name in _OKF_FRONTMATTER_EXEMPT or path.endswith(f"/{_OVERLAY_FILENAME}")


def _check_frontmatter_okf(store: VaultStore, content_pages: Iterable[str]) -> list[Violation]:
    """OKF profile: concept files need parseable frontmatter with non-empty ``type``."""
    violations: list[Violation] = []
    for path in content_pages:
        if _is_okf_frontmatter_exempt(path):
            continue
        frontmatter, error, _body = parse_page(store.read_text(path))
        if error is not None:
            violations.append(
                Violation(
                    check=LintCheck.FRONTMATTER_MALFORMED,
                    path=path,
                    message=f"Frontmatter does not parse because {error}",
                    fix="Rewrite frontmatter using the vault's strict YAML subset.",
                )
            )
            continue
        if frontmatter is None:
            violations.append(
                Violation(
                    check=LintCheck.FRONTMATTER_MISSING,
                    path=path,
                    message="Concept file lacks YAML frontmatter.",
                    fix="Add frontmatter with a non-empty type field.",
                )
            )
            continue
        type_value = frontmatter.get("type")
        if not isinstance(type_value, str) or not type_value.strip():
            violations.append(
                Violation(
                    check=LintCheck.FRONTMATTER_FIELD,
                    path=path,
                    message="Frontmatter field 'type' is missing or empty.",
                    fix="Set type to a non-empty string (OKF-required).",
                )
            )
    return violations


def _check_okf_links(store: VaultStore, scoped_pages: list[str]) -> list[Violation]:
    """OKF profile: unresolved internal links via OKF resolution tiers."""
    from knotica.okf.index import build_vault_index
    from knotica.okf.links import extract_internal_links, resolve_internal_link

    index = build_vault_index(store)
    violations: list[Violation] = []
    for path in scoped_pages:
        body = store.read_text(path)
        for link in extract_internal_links(path, body):
            if link.is_external:
                continue
            resolved = resolve_internal_link(link, index)
            if resolved.resolved:
                continue
            message = f"Unresolved internal link {link.raw!r}" + (
                " (ambiguous)" if resolved.ambiguous else ""
            )
            violations.append(
                Violation(
                    check=LintCheck.LINK_UNRESOLVED,
                    path=path,
                    message=message,
                    fix="Point the link at an existing concept file or use a full vault path.",
                )
            )
    return violations


def _check_frontmatter(store: VaultStore, content_pages: Iterable[str]) -> list[Violation]:
    """Validate every content page's frontmatter against the core field set."""
    violations: list[Violation] = []
    for path in content_pages:
        frontmatter, error, _body = parse_page(store.read_text(path))
        if error is not None:
            violations.append(
                Violation(
                    check=LintCheck.FRONTMATTER_MALFORMED,
                    path=path,
                    message=f"Frontmatter does not parse because {error}",
                    fix=(
                        "Rewrite the frontmatter using only 'key: value' scalars,"
                        " flow lists ([a, b]), or '- item' block lists."
                    ),
                )
            )
            continue
        if frontmatter is None:
            violations.append(
                Violation(
                    check=LintCheck.FRONTMATTER_MISSING,
                    path=path,
                    message=(
                        "Content page has no frontmatter block, but every content"
                        " page must carry the core fields."
                    ),
                    fix="Add the core frontmatter block defined in root SCHEMA.md.",
                )
            )
            continue
        violations.extend(_block_scalar_violations(path, frontmatter))
        violations.extend(
            Violation(
                check=LintCheck.FRONTMATTER_FIELD,
                path=path,
                message=f"Frontmatter field '{problem.field}' {problem.problem}.",
                fix=f"Fix '{problem.field}' to match root SCHEMA.md's core frontmatter table.",
            )
            for problem in validate_frontmatter(frontmatter)
        )
    return violations


def _check_source_citations(store: VaultStore, content_pages: Iterable[str]) -> list[Violation]:
    """Every source a page cites must be stored under ``sources/<topic>/``.

    Catches a page that outruns its evidence -- a claim citing a source (or a
    section chunk) that was never stored, so the citation resolves to nothing a
    reader can verify. The cited keys are the page's declared ``sources``
    frontmatter plus any citation-key-shaped tokens in the body; each must
    resolve to a stored ``sources/<topic>/<key>.md`` under the page's own topic.
    """
    violations: list[Violation] = []
    for path in content_pages:
        topic = path.split("/", 1)[0]
        frontmatter, error, body = parse_page(store.read_text(path))
        if error is not None or frontmatter is None:
            continue  # a malformed/absent frontmatter is a separate check's finding
        for key in sorted(_cited_source_keys(frontmatter, body)):
            source_path = f"{_SOURCES_DIR}/{topic}/{key}.md"
            if store.exists(source_path):
                continue
            violations.append(
                Violation(
                    check=LintCheck.CITATION_UNRESOLVED,
                    path=path,
                    message=(
                        f"Page cites source '{key}' but no stored source exists at "
                        f"{source_path} -- the claim cannot be verified against the vault."
                    ),
                    fix=(
                        f"Store the source before citing it (store_source with citation_key "
                        f"'{key}'), or correct the citation to a stored source. For a long "
                        "paper, store each cited section as its own chunk."
                    ),
                )
            )
    return violations


def _cited_source_keys(frontmatter: Mapping[str, object], body: str) -> set[str]:
    """Citation keys a page references: declared ``sources`` plus inline tokens.

    Code is masked out before the inline scan, and so are wikilinks. Page slugs and citation
    keys share a shape -- ``simon1955-behavioral-model-of-rational-choice`` is a
    perfectly ordinary page name and also matches :data:`_CITATION_KEY_RE`
    exactly -- so scanning the raw body read every author-year *page link* as a
    citation and demanded a stored source under the linked page's own name.

    Two Simon paper-pages citing each other produced two permanent violations
    that could not be cleared without deleting legitimate cross-references, and
    the remediation text compounded it by advising a source keyed to a page
    name. Concept pages were never affected only because their slugs carry no
    four-digit year -- a coincidence of naming, not a rule.

    A wikilink's resolution is :func:`_check_page_links`' concern; an unresolved
    one is already reported there, as a broken *link*, with a fix that matches.
    """
    keys: set[str] = set()
    declared = frontmatter.get("sources")
    if isinstance(declared, list):
        keys.update(str(item).strip() for item in declared if str(item).strip())
    keys.update(_CITATION_KEY_RE.findall(mask_wikilinks(mask_code(body))))
    return keys


def _block_scalar_violations(path: str, frontmatter: dict[str, object]) -> list[Violation]:
    """Flag values that are block-scalar indicators (mis-parsed block scalars)."""
    violations: list[Violation] = []
    for key, value in frontmatter.items():
        items = value if isinstance(value, list) else [value]
        if any(isinstance(item, str) and item in _BLOCK_SCALAR_TOKENS for item in items):
            violations.append(
                Violation(
                    check=LintCheck.FRONTMATTER_BLOCK_SCALAR,
                    path=path,
                    message=(
                        f"Frontmatter field '{key}' holds a block-scalar indicator"
                        f" ({value!r}) because the page uses a YAML block scalar,"
                        " which is outside the vault's strict subset and is"
                        " mis-parsed rather than rejected."
                    ),
                    fix="Replace the block scalar with a quoted single-line scalar.",
                )
            )
    return violations


def _check_page_links(page: str, links: Iterable[Link]) -> list[Violation]:
    """Flag dot-folder links, bare-``[[SCHEMA]]`` links, and unresolved links.

    The three shapes are mutually exclusive per link, in that precedence order:
    a dot-path or bare-``SCHEMA`` link gets its specific violation (whose fix
    also resolves any resolution failure), so a single bad link never produces
    two findings.
    """
    in_subdirectory = "/" in page
    violations: list[Violation] = []
    for link in links:
        if not link.resolved and ".." in link.target.split("/"):
            violations.append(_unresolved_violation(page, link))
        elif _has_dot_segment(link.target):
            violations.append(_dot_path_violation(page, link))
        elif in_subdirectory and link.raw_target == "SCHEMA":
            violations.append(_bare_schema_violation(page, link))
        elif not link.resolved and _is_scored_link_target(link.target):
            violations.append(_unresolved_violation(page, link))
    return violations


def _is_scored_link_target(target: str) -> bool:
    """Whether a wikilink's *target* must resolve for the wiki to be healthy.

    A third question about scored families, distinct from the two already
    asked here: :func:`_is_scored_link_source` asks whether a link written in
    some file may count as an inbound edge, :func:`_is_scored_touched_path`
    asks whether a log entry's touched path is worth existence-checking, and
    this asks whether the *absence* of a link's destination is a wiki defect.

    It is not, when the destination lies outside the scored families. Every
    capture stamps ``log.md`` -- itself a scored page -- with a wikilink to the
    note file it wrote, so deleting or renaming that note in Obsidian, an
    entirely ordinary act on a private file, otherwise raises
    ``LINK_UNRESOLVED`` against ``log.md`` in ``doctor`` and the whole-vault
    health view. That is the same story as ``LOG_MISSING_PATH``, reached
    through a different check: a private note's identity in a shared file
    manufacturing a defect in the shared file.

    An unclassifiable target (absolute, or escaping via ``..``) is treated as
    scored, mirroring :func:`_is_scored_touched_path`, so a genuinely broken
    link keeps being reported.
    """
    try:
        return family_of(target) in SCORED_FAMILIES
    except ValueError:
        return True


def _dot_path_violation(page: str, link: Link) -> Violation:
    return Violation(
        check=LintCheck.LINK_DOT_PATH,
        path=page,
        line=link.line,
        message=(
            f"Wikilink [[{link.raw_target}]] points into a dot-folder, which"
            " Obsidian hard-ignores -- the link renders broken and hides the"
            " target from the reader."
        ),
        fix="Move the target out of the dot-folder or remove the link.",
    )


def _bare_schema_violation(page: str, link: Link) -> Violation:
    topic = page.split("/", 1)[0]
    return Violation(
        check=LintCheck.LINK_BARE_SCHEMA,
        path=page,
        line=link.line,
        message=(
            "Wikilink [[SCHEMA]] uses the bare form, which is ambiguous between"
            " the root constitution and a topic overlay -- SCHEMA files must be"
            " linked by full vault path."
        ),
        fix=f"Link the overlay as [[{topic}/SCHEMA]] or the constitution as [[SCHEMA]] full-path"
        " from a root page.",
    )


def _unresolved_violation(page: str, link: Link) -> Violation:
    hint = (
        " Bare links resolve only within the same directory; use the full"
        " vault path for anything else."
        if "/" not in link.raw_target
        else ""
    )
    return Violation(
        check=LintCheck.LINK_UNRESOLVED,
        path=page,
        line=link.line,
        message=(
            f"Wikilink [[{link.raw_target}]] does not resolve because no page"
            f" exists at '{link.target}'.{hint}"
        ),
        fix="Fix the target path, create the target page, or remove the link.",
    )


def _check_schema_layers(
    store: VaultStore, root: SchemaLayer, topics: Iterable[str]
) -> list[Violation]:
    """Check root/overlay ``schema_version`` presence and agreement.

    A version mismatch is the one *mechanically* detectable root/overlay
    contradiction: the layers must be at the same constitution version.
    Prose-level contradictions are the client's semantic pass.
    """
    violations: list[Violation] = []
    if root.schema_version is None:
        violations.append(_missing_version_violation(ROOT_SCHEMA_PATH))
    for topic in topics:
        overlay = read_topic_overlay(store, topic)
        if overlay is None:
            continue  # no overlay is a normal state -- divergence is earned
        if overlay.schema_version is None:
            violations.append(_missing_version_violation(overlay_path(topic)))
        elif root.schema_version is not None and overlay.schema_version != root.schema_version:
            violations.append(
                Violation(
                    check=LintCheck.OVERLAY_VERSION_CONFLICT,
                    path=overlay_path(topic),
                    message=(
                        f"Overlay schema_version {overlay.schema_version} contradicts"
                        f" the root constitution's {root.schema_version} -- overlays"
                        " extend the root and never contradict it."
                    ),
                    fix="Run `knotica tend migrate` to bring the overlay to the root's schema_version.",
                )
            )
    return violations


def _missing_version_violation(path: str) -> Violation:
    return Violation(
        check=LintCheck.SCHEMA_VERSION_MISSING,
        path=path,
        message=(
            "Schema file carries no integer 'schema_version' frontmatter, so its"
            " constitution version cannot be checked."
        ),
        fix="Add 'schema_version: <integer>' frontmatter to the schema file.",
    )


def _check_index(
    content_pages: Iterable[str], vault_links: dict[str, list[Link]]
) -> list[Violation]:
    """Every content page must have a full-path catalog line in ``index.md``.

    Stale index lines pointing at deleted pages are already covered by the
    unresolved-link check (``index.md`` is a page like any other).
    """
    indexed = {link.target for link in vault_links.get(INDEX_PATH, ())}
    return [
        Violation(
            check=LintCheck.INDEX_MISSING_ENTRY,
            path=path,
            message=(
                f"Content page '{path}' has no catalog line in {INDEX_PATH},"
                " but every content page must be indexed."
            ),
            fix="Call write_page on the page with an index_entry to add its catalog line.",
        )
        for path in content_pages
        if path not in indexed
    ]


def _is_scored_link_source(path: str) -> bool:
    """Whether wikilinks written in ``path`` may count as inbound edges.

    Only the scored folder families (``page``, ``source``) qualify. The vault
    link map is built vault-wide, so it also carries the unscored families --
    today the private ``notes/`` tree, which is written outside the measured
    corpus by design. Without this predicate a note's wikilink de-orphans a
    content page: the ``PAGE_ORPHANED`` finding disappears, the lint-violation
    count the eval scalar reads drops, and the loop records a KB quality gain
    the KB never earned. Under a ratcheting baseline policy that inflation is
    permanent, and nothing errors or logs. Deleting this predicate re-opens
    exactly that leak.

    The filter must also stay this narrow. Excluding any family that *is*
    scored would stop reporting genuine orphans, which moves the same scalar in
    the same direction for the same silent reason -- the two failure modes are
    mirror images, so widen nothing here without a new scored-family decision.
    """
    return family_of(path) in SCORED_FAMILIES


def _check_orphans(
    content_pages: Iterable[str], vault_links: dict[str, list[Link]]
) -> list[Violation]:
    """Flag content pages no scored page links to (self-links do not count).

    Links originating outside the scored families do not count as inbound; see
    :func:`_is_scored_link_source` for why that exclusion is load-bearing.
    """
    inbound_targets = {
        link.target
        for source, links in vault_links.items()
        if _is_scored_link_source(source)
        for link in links
        if link.target != source
    }
    return [
        Violation(
            check=LintCheck.PAGE_ORPHANED,
            path=path,
            message=(
                f"Content page '{path}' has no inbound wikilinks -- nothing in"
                " the vault leads a reader to it."
            ),
            fix="Link the page from a related page and give it an index catalog line.",
        )
        for path in content_pages
        if path not in inbound_targets
    ]


def _check_log(store: VaultStore, scope: str | None) -> list[Violation]:
    """Every log entry's touched paths must exist in the vault.

    Fenced code blocks are masked (the log's own header shows the entry format
    as an example). A missing ``log.md`` is a vault-shape problem for
    ``doctor``, not a lint violation -- the check degrades to no findings.
    """
    if not store.exists(LOG_PATH):
        return []
    violations: list[Violation] = []
    for line_number, entry_topic, touched_path in iter_log_touched_paths(store.read_text(LOG_PATH)):
        if scope is not None and entry_topic != scope:
            continue
        if not _is_scored_touched_path(touched_path):
            continue
        if not _path_exists(store, touched_path):
            violations.append(
                Violation(
                    check=LintCheck.LOG_MISSING_PATH,
                    path=LOG_PATH,
                    line=line_number,
                    message=(
                        f"Log entry for topic '{entry_topic}' touches"
                        f" '{touched_path}', but no such file exists in the vault."
                    ),
                    fix="Restore the missing file or correct the log entry's path.",
                )
            )
    return violations


def _is_scored_touched_path(path: str) -> bool:
    """Whether a log entry's touched path is this check's business.

    Only the scored folder families (``page``, ``source``) qualify, mirroring
    :func:`_is_scored_link_source`. The log records that a file *was written*,
    which stays true forever; whether it still exists is the wiki's concern
    only for files the wiki measures. A personal note is deleted or renamed in
    Obsidian as a matter of course, and every capture stamps its log entry with
    the note's KB topic -- so without this filter that ordinary act raises a
    ``LOG_MISSING_PATH`` against the *scored* topic, depressing the
    ``lint_violations`` leg of the eval scalar for a file the eval has no
    standing over. The loop sleeps through note changes, so the drop would land
    silently and resurface later as an unearned regression.

    An unclassifiable path (absolute, or escaping via ``..``) is treated as
    scored, so a genuinely corrupt log entry keeps being reported.
    """
    try:
        return family_of(path) in SCORED_FAMILIES
    except ValueError:
        return True


def _path_exists(store: VaultStore, path: str) -> bool:
    """Existence check that treats vault-escaping paths as missing, not fatal."""
    try:
        return store.exists(path)
    except (PathOutsideVaultError, ValueError):
        return False


def _in_topic(path: str, topic: str) -> bool:
    return path.startswith(f"{topic}/")


def _has_dot_segment(path: str) -> bool:
    return any(segment.startswith(".") for segment in path.split("/"))


def _is_directory(store: VaultStore, name: str) -> bool:
    """Whether the top-level entry ``name`` is a directory (via the store protocol).

    Survives the ``topic_directories`` consolidation on purpose: the reserved-name
    check needs the *complement* of ``is_topic`` -- a directory that claims a
    reserved name -- which the topic predicate answers ``False`` to by design.
    """
    try:
        store.list_dir(name)
    except NotADirectoryError:
        return False
    return True
