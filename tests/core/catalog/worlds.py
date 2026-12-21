"""The scratch machines the catalog's unit tests read: vaults, a hand-made catalog, a configuration.

Every lane builds its world here, so a vault, a charter, an index and a catalog commit mean the
same thing in each test. Nothing is billed and nothing leaves the test's folder: a knowledge vault
is a copy of the template vault with its demo topic taken out, its topics made by the real
``create_topic`` and the rest written by hand as a person outside knotica would; the catalog is a
folder of its own git history whose commits carry the build's trailer (or none, as a hand edit
leaves) and the stamp a build writes; the configuration is a file the test passes to
``configured_vaults``. Read-only for every lane after it: a helper a lane needs beyond these is
built in that lane's own test file.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

from support.bound import create_topic
from support.vault import run_git

from knotica.core import vault_charter
from knotica.core.catalog.listing import folder_of
from knotica.core.catalog.stamp import STAMP_PATH, ReadEntry, Stamp, render_stamp
from knotica.core.goals.record import Charter, charter_path, render_charter
from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.principal import Principal
from knotica.store.local import LocalFSStore

DEMO_TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "cli")
BUILDER = Principal("policy", "loop", "loop")
#: The instant a world's first catalog commit is made.
FIRST_BUILD_AT = "2026-12-01T10:00:00Z"


@dataclass(frozen=True)
class Topic:
    """A topic of a world's vault: the index's description of it, its charter, its page entries."""

    description: str | None = None
    charter: Charter | None = None
    entries: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class World:
    """A machine: its configuration file, its knowledge vaults by name and its catalog's folder."""

    config: Path
    vaults: Mapping[str, Path]
    catalog: Path
    stamp: Stamp


def commit_all(repo: Path, message: str, at: str | None = None) -> str:
    """Commit everything in ``repo`` (a commit even when nothing changed); the commit's id."""
    stamped = {"GIT_COMMITTER_DATE": at} if at else {}
    with mock.patch.dict(os.environ, stamped):
        run_git(repo, "add", "-A")
        run_git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return tip_of(repo)


def tip_of(repo: Path) -> str:
    return run_git(repo, "rev-parse", "HEAD").strip()


def knowledge_vault(
    seed: Path,
    root: Path,
    name: str,
    topics: Mapping[str, Topic] | None = None,
    *,
    charter: vault_charter.VaultCharter | None = None,
    origin: str | None = None,
) -> Path:
    """A vault ``name`` under ``root`` holding ``topics`` (name to ``Topic``), a charter and an origin."""
    vault = root / name
    shutil.copytree(seed, vault)
    shutil.rmtree(vault / DEMO_TOPIC)
    shutil.rmtree(vault / "sources" / DEMO_TOPIC, ignore_errors=True)
    index = vault / "index.md"
    index.write_text(
        index.read_text("utf-8").split(f"### {DEMO_TOPIC}")[0].rstrip() + "\n", "utf-8"
    )
    commit_all(vault, "a vault with no topic")
    for topic, spec in (topics or {}).items():
        created = create_topic(LocalFSStore(vault), vault, topic, spec.description, principal=OWNER)
        assert "error" not in created, created
        _write_topic(vault, topic, spec)
    if charter is not None:
        _write(vault / vault_charter.CHARTER_PATH, vault_charter.render(charter))
    commit_all(vault, "charters and pages, by hand")
    if origin is not None:
        run_git(vault, "remote", "add", "origin", origin)
    return vault


def _write_topic(vault: Path, topic: str, spec: Topic) -> None:
    if spec.charter is not None:
        _write(vault / charter_path(topic), render_charter(spec.charter))
    lines = [f"- [[{topic}/{page}]] — {entry}" for page, entry in spec.entries]
    for page, entry in spec.entries:
        _write(vault / topic / f"{page}.md", f"# {page}\n\n{entry}\n")
    if lines:
        index = vault / "index.md"
        index.write_text(_with_entries(index.read_text("utf-8"), topic, lines), "utf-8")


def _with_entries(index: str, topic: str, lines: list[str]) -> str:
    """``index`` with ``lines`` ended on ``topic``'s section, before the next heading."""
    before, after = index.split(f"### {topic}\n", 1)
    section, separator, rest = after.partition("\n### ")
    return (
        f"{before}### {topic}\n{section.rstrip()}\n\n" + "\n".join(lines) + f"\n{separator}{rest}"
    )


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def stamp_of_vaults(vaults: Mapping[str, Path]) -> Stamp:
    """What a build would stamp for ``vaults``: each at its tip now, in name order."""
    return Stamp(tuple(ReadEntry(n, folder_of(n), tip_of(vaults[n])) for n in sorted(vaults)))


def catalog_folder(
    folder: Path, stamp: Stamp, *, at: str = FIRST_BUILD_AT, by_hand: bool = False
) -> Path:
    """A catalog at ``folder``: its schema, ``stamp`` and a first commit made at ``at``.

    The commit is a build's, or a person's (no trailer block) when ``by_hand``.
    """
    folder.mkdir(parents=True)
    run_git(folder, "init", "-q", "-b", "main")
    run_git(folder, "config", "user.name", "knotica-tests")
    run_git(folder, "config", "user.email", "tests@knotica.invalid")
    run_git(folder, "config", "commit.gpgsign", "false")
    _write(folder / "SCHEMA.md", "# The catalog\n\nGenerated; do not edit.\n")
    build_commit(folder, stamp, at, by_hand=by_hand)
    return folder


def build_commit(catalog: Path, stamp: Stamp, at: str, *, by_hand: bool = False) -> str:
    """A commit writing ``stamp``: with the build's trailer block, or with none when ``by_hand``."""
    _write(catalog / STAMP_PATH, render_stamp(stamp))
    subject = f"knotica(catalog_build): root — build lists {len(stamp.vaults)} vaults"
    trailers = render_trailer_block(BUILDER, TransactionOperation.CATALOG_BUILD)
    return commit_all(catalog, subject if by_hand else f"{subject}\n\n{trailers}", at)


def hand_commit(catalog: Path, at: str) -> str:
    """A commit a person makes by hand: a file added, no trailer block."""
    _write(catalog / "note.md", f"Added by hand at {at}.\n")
    return commit_all(catalog, "by hand", at)


def configure(
    config: Path, vaults: Mapping[str, Path | None], default: str, catalog: str = ""
) -> None:
    """Write ``config``: ``vaults`` (a name and its path, or none), the default and the catalog."""
    lines = ["schema_version = 1", f"default_vault = {json.dumps(default)}"]
    if catalog:
        lines.append(f"catalog_vault = {json.dumps(catalog)}")
    for name, path in vaults.items():
        lines += ["", f"[vaults.{json.dumps(name)}]"]
        if path is not None:
            lines.append(f"path = {json.dumps(str(path))}")
    config.write_text("\n".join(lines) + "\n", encoding="utf-8")


def catalogued_machine(
    seed: Path,
    root: Path,
    vaults: Mapping[str, Mapping[str, Topic]],
    catalog: str = "knotica-catalog",
) -> World:
    """Each of ``vaults`` made with its topics, a catalog listing them all at their tips, a config.

    The first name is the default vault; the catalog is registered as ``catalog`` beside them.
    """
    root.mkdir(parents=True, exist_ok=True)
    made = {name: knowledge_vault(seed, root, name, topics) for name, topics in vaults.items()}
    stamp = stamp_of_vaults(made)
    folder = catalog_folder(root / catalog, stamp)
    config = root / "config.toml"
    configure(config, {**made, catalog: folder}, default=next(iter(made)), catalog=catalog)
    return World(config, made, folder, stamp)
