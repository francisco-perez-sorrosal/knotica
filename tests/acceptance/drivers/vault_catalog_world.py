"""Build the scratch machines the vault catalog's scenarios read, through surfaces that exist.

Every builder here is bound at the base. Topics are created through ``learn`` with
``create_topic``; a topic's charter is approved through the ``improve`` lane's ``goals``
verb, as step 2.1 lands it; pages, their index entries, remotes and history are written by
hand with git, as a person outside knotica would. Nothing here reaches the step's own acts
(the vault charter's act and read, creating the catalog, the build, the check): a world that
needs one of them goes through ``drivers.vault_catalog_acts``.

A machine is a configuration under the test's isolated home naming knowledge vaults, each a
copy of the repository's template vault with its demo topic taken out, so a vault holds only
the topics a scenario gives it. Every word a scenario routes on is defined here, once, and
each list's words are found in no other text the world writes.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from datetime import UTC, datetime
from typing import Any

import pytest

from drivers.control_center import Configured, write_config
from drivers.entry_points import McpClient, McpResult, _data
from drivers.session_world import Written, written_state
from support.vault import run_git

DEMO_TOPIC = "agentic-systems"

# ---------------------------------------------------------------------------
# The words the routing scenarios ask with: each list's words appear in its text only
# ---------------------------------------------------------------------------

T1_COVERS_WORDS = ("quokka", "narwhal", "axolotl", "pangolin", "okapi",
                   "tapir", "dugong", "fossa", "margay", "numbat")  # fmt: skip
ALPHA_COVERS_WORDS = ("basalt", "gneiss", "obsidian", "pumice", "schist",
                      "feldspar", "quartzite", "dolomite", "rhyolite", "andesite")  # fmt: skip
ALPHA_LEAVES_OUT_WORDS = ("sonata", "fugue", "toccata")
ALPHA_OWNER_WORDS_WORDS = ("lighthouse", "harbour", "seagull")
T1_LEAVES_OUT_WORDS = ("violin", "cello", "oboe")
T2_PAGE_ENTRY_WORDS = ("saffron", "cardamom", "turmeric", "fenugreek")
T2_DESCRIPTION_WORDS = ("glacier", "moraine")
BETA_TOPICS = ("beekeeping", "falconry")
BETA_TOPIC_WORDS = {"beekeeping": ("hive", "nectar"), "falconry": ("jesses", "hood")}
UNCOVERED_WORDS = ("zeppelin", "xylophone", "kumquat", "wombat")
#: A word found only in alpha's charter, in its ``summary``.
ALPHA_SUMMARY_ONLY_WORD = "petrology"

ALPHA, BETA, GAMMA, DELTA = "alpha", "beta", "gamma", "delta"
T1, T2, T3 = "t1", "t2", "t3"


def alpha_charter() -> dict[str, Any]:
    """alpha's vault charter, of kind ``subject``, as a draft: the kind under ``kind``."""
    return {
        "kind": "subject",
        "summary": f"A vault of {ALPHA_SUMMARY_ONLY_WORD}: rocks and the minerals in them.",
        "covers": [
            " ".join(ALPHA_COVERS_WORDS[:5]),
            " ".join(ALPHA_COVERS_WORDS[5:]),
        ],
        "leaves_out": [" ".join(ALPHA_LEAVES_OUT_WORDS)],
        "owner_words": "I keep this vault by the "
        + " and the ".join(ALPHA_OWNER_WORDS_WORDS)
        + ".",
    }


def t1_topic_charter() -> dict[str, Any]:
    return {
        "summary": "Small mammals of odd shapes.",
        "covers": [" ".join(T1_COVERS_WORDS[:5]), " ".join(T1_COVERS_WORDS[5:])],
        "leaves_out": [" ".join(T1_LEAVES_OUT_WORDS)],
        "owner_words": "I want this topic to hold the odd mammals.",
    }


T2_DESCRIPTION = f"Ice and what it leaves: {' and '.join(T2_DESCRIPTION_WORDS)}."
T2_ENTRIES = (
    ("spice-one", f"{T2_PAGE_ENTRY_WORDS[0]} and {T2_PAGE_ENTRY_WORDS[1]} in trade."),
    ("spice-two", f"{T2_PAGE_ENTRY_WORDS[2]} and {T2_PAGE_ENTRY_WORDS[3]} in cooking."),
)

# ---------------------------------------------------------------------------
# Vaults, topics, pages and the configuration
# ---------------------------------------------------------------------------


def knowledge_vault(vault_seed: Path, root: Path, folder: str) -> Path:
    """A fresh git vault from the template with no topic: the demo topic, its stored sources
    and its section of ``index.md`` taken out in one commit made by hand."""
    vault = root / folder
    shutil.copytree(vault_seed, vault)
    shutil.rmtree(vault / DEMO_TOPIC)
    shutil.rmtree(vault / "sources" / DEMO_TOPIC, ignore_errors=True)
    index = vault / "index.md"
    text = index.read_text(encoding="utf-8")
    index.write_text(text.split(f"### {DEMO_TOPIC}")[0].rstrip() + "\n", encoding="utf-8")
    commit_all(vault, "a vault with no topic")
    return vault


def configure(config: Path, vaults: Mapping[str, Path | str | None], default: str = "") -> None:
    """Replace the test's configuration with ``vaults`` (a name and a path, or no path)."""
    named = [Configured(name, path) for name, path in vaults.items()]
    write_config(config, named, default or next(iter(vaults)))


def create_topic(vault: str, topic: str, description: str = "") -> None:
    """``learn`` with ``create_topic`` on the configured vault ``vault``."""
    arguments = {"action": "create_topic", "topic": topic, "vault": vault}
    if description:
        arguments["description"] = description
    _must_answer(McpClient().call("learn", arguments))


def pages_with_entries(vault: Path, topic: str, entries: Sequence[tuple[str, str]]) -> str:
    """Pages of ``topic``, each with its line in the topic's section of ``index.md``, in that
    order, committed by hand; the commit."""
    index = vault / "index.md"
    text = index.read_text(encoding="utf-8")
    heading = f"### {topic}\n"
    assert heading in text, f"index.md has no section for {topic}:\n{text}"
    before, after = text.split(heading, 1)
    section, rest = (after.split("\n### ", 1) + [""])[:2]
    lines = [f"- [[{topic}/{page}]] — {entry}" for page, entry in entries]
    for page, entry in entries:
        (vault / topic / f"{page}.md").write_text(f"# {page}\n\n{entry}\n", encoding="utf-8")
    section = section.rstrip() + "\n\n" + "\n".join(lines) + "\n"
    index.write_text(before + heading + section + (f"\n### {rest}" if rest else ""), "utf-8")
    return commit_all(vault, f"pages of {topic}")


def topic_charter(vault: str, topic: str, charter: Mapping[str, Any]) -> None:
    """Approve ``charter`` for ``topic`` through step 2.1's act, as a person, with one goal
    citing a source stored in the topic first (a goal must cite a stored source)."""
    key = f"{topic}2026source"
    stored = McpClient().call(
        "store_source",
        {
            "topic": topic,
            "citation_key": key,
            "title": f"Source {key}",
            "content": f"The full text of {key}.\n",
            "source_url": f"https://example.org/{key}",
            "vault": vault,
        },
    )
    _must_answer(stored)
    goal = {
        "question": f"What does {topic} hold?",
        "must_cite": [key],
        "sibling": f"Which pages make up {topic}?",
    }
    arguments = {
        "action": "goals",
        "goals_action": "charter",
        "topic": topic,
        "vault": vault,
        "mode": "apply",
        "charter": dict(charter),
        "goal_list": [goal],
    }
    applied = _must_answer(McpClient().call("improve", arguments))
    assert applied.get("committed") is True, applied


def the_clock_on(monkeypatch: pytest.MonkeyPatch, day: datetime) -> None:
    """The specification's injected clock: every writer of a dated log entry reads ``day`` as
    now, until the test ends or the clock is set again. A commit's own time stays the
    machine's."""
    from knotica.core import transaction, vault_scaffold

    class OnTheDay(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> OnTheDay:
            return cls.fromtimestamp(day.timestamp(), UTC)

    monkeypatch.setattr(transaction, "datetime", OnTheDay)
    monkeypatch.setattr(vault_scaffold, "datetime", OnTheDay)


def commit_page(vault: Path, topic: str, page: str, text: str = "A page.\n") -> str:
    """A page committed by hand on the default branch; the commit."""
    (vault / topic).mkdir(parents=True, exist_ok=True)
    (vault / topic / f"{page}.md").write_text(text, encoding="utf-8")
    return commit_all(vault, f"page {page}")


def commit_all(vault: Path, message: str) -> str:
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "--allow-empty", "-m", message)
    return newest_commit(vault)


def newest_commit(vault: Path) -> str:
    branch = default_branch(vault)
    return run_git(vault, "rev-parse", f"refs/heads/{branch}").strip()


def default_branch(vault: Path) -> str:
    """The branch the vault's ``HEAD`` names, or ``main``/``master`` when it is detached."""
    named = subprocess.run(
        ["git", "-C", str(vault), "symbolic-ref", "-q", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    if named:
        return named
    heads = run_git(vault, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()
    return next(name for name in ("main", "master") if name in heads)


def set_remote(vault: Path, name: str, address: str) -> None:
    run_git(vault, "remote", "add", name, address)


def _must_answer(result: McpResult) -> dict[str, Any]:
    assert not result.is_error, result.payload
    return dict(_data(result.payload))


# ---------------------------------------------------------------------------
# Vaults that cannot be read, one for each reason of the closed set
# ---------------------------------------------------------------------------

UNREADABLE_REASONS = ("no_path", "missing", "not_git", "not_vault", "unreadable")


def unreadable_vault(reason: str, vault_seed: Path, root: Path) -> Path | None:
    """A configured place that cannot be read for ``reason``; ``None`` for no path at all.

    ``unreadable`` is a vault whose root the process may not search; the scenario restores
    its permissions in teardown (``drivers.vault_states.permissions``)."""
    if reason == "no_path":
        return None
    if reason == "missing":
        return root / "no-such-folder"
    vault = knowledge_vault(vault_seed, root, f"cannot-read-{reason}")
    if reason == "not_git":
        shutil.rmtree(vault / ".git")
    elif reason == "not_vault":
        (vault / "SCHEMA.md").unlink()
        commit_all(vault, "remove the root schema")
    return vault


# ---------------------------------------------------------------------------
# The worlds
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Machine:
    """One scratch machine: its configuration file and the knowledge vaults it names, by
    name; a vault with no folder (or a folder that cannot be read) maps to its path or None."""

    config: Path
    vaults: dict[str, Path | None]
    root: Path

    def path(self, name: str) -> Path:
        found = self.vaults[name]
        assert found is not None, f"{name} has no folder"
        return found


def three_vaults(config: Path, vault_seed: Path, root: Path) -> Machine:
    """alpha (topics t1 with a topic charter, t2 described by the index, t3 with nothing),
    beta (two topics described by the index) and gamma, configured at a missing folder.

    alpha's vault charter is not approved here: that is the charter's act, which a scenario
    reaches through ``drivers.vault_catalog_acts``."""
    alpha = knowledge_vault(vault_seed, root, ALPHA)
    beta = knowledge_vault(vault_seed, root, BETA)
    gamma = root / "gamma-is-not-here"
    configure(config, {ALPHA: alpha, BETA: beta, GAMMA: gamma})
    create_topic(ALPHA, T1, "Mammals.")
    create_topic(ALPHA, T2, T2_DESCRIPTION)
    create_topic(ALPHA, T3)
    pages_with_entries(alpha, T2, T2_ENTRIES)
    topic_charter(ALPHA, T1, t1_topic_charter())
    for topic in BETA_TOPICS:
        first, second = BETA_TOPIC_WORDS[topic]
        create_topic(BETA, topic, f"Keeping {first} and more.")
        pages_with_entries(beta, topic, [(f"{topic}-page", f"On the {second}.")])
    return Machine(config, {ALPHA: alpha, BETA: beta, GAMMA: gamma}, root)


def twin_charter() -> dict[str, Any]:
    """The twins' vault charter: alpha's, covering estuary, delta and fjord alone."""
    return {**alpha_charter(), "covers": ["estuary delta fjord"]}


def twin_vaults(config: Path, vault_seed: Path, root: Path, names: Sequence[str]) -> Machine:
    """Vaults whose names have the same length, each with the same two topics, beside a vault of
    other topics; the vault charters (``twin_charter``) are the scenario's to approve.

    Every vault and topic holds estuary and fjord once, and each topic's description is filled
    out so that its page (its name and its description, a line each) is as long as its vault's
    page (its name, the charter's summary and its cover, a line each): a score weighs a page's
    length, so the six entries score alike. The other vault makes the two words rare in the
    catalog, so that they score at or above the close threshold."""
    charter = twin_charter()
    vault_page = len("".join(f"{line}\n" for line in (f"# {names[0]}", charter["summary"],
                                                     *charter["covers"])))  # fmt: skip
    folders: dict[str, Path | None] = {}
    for name in names:
        folders[name] = knowledge_vault(vault_seed, root, name)
    configure(config, {**folders, "other": _other_topics(vault_seed, root)})
    for name in names:
        for topic in ("rivers", "lakes"):
            size = vault_page - len(f"# {topic}\n\n")
            filled = ("Water: estuary and delta and fjord" + ", and still water" * 9)[: size - 1]
            create_topic(name, topic, filled + ".")
    return Machine(config, folders, root)


def many_topics(config: Path, vault_seed: Path, root: Path, count: int = 25) -> Machine:
    """One vault whose ``count`` topics are each described by the same line, so more than
    twenty entries share one score."""
    vault = knowledge_vault(vault_seed, root, "many")
    folders: dict[str, Path | None] = {"many": vault, "other": _other_topics(vault_seed, root)}
    configure(config, folders)
    for n in range(count):
        create_topic("many", f"topic-{n:02d}", "Lanterns: the lantern trade.")
    return Machine(config, folders, root)


def _other_topics(vault_seed: Path, root: Path, topics: int = 60) -> Path:
    """A vault of ``topics`` topics that share no word with the scenarios' questions, built by
    hand in one commit: a score is relative to the catalog's whole content, so a word every
    listed entry holds scores nothing until the catalog holds other entries."""
    vault = knowledge_vault(vault_seed, root, "other")
    sections = []
    for t in range(topics):
        topic = f"other-{t:02d}"
        (vault / topic).mkdir()
        (vault / topic / "SCHEMA.md").write_text(f"# {topic}\n", encoding="utf-8")
        sections.append(f"### {topic}\n\nPottery: glazes and kilns, number {t}.")
    index = vault / "index.md"
    index.write_text(index.read_text("utf-8") + "\n" + "\n\n".join(sections) + "\n", "utf-8")
    commit_all(vault, "other topics")
    return vault


def large_machine(
    vault_seed: Path, root: Path, vaults: int = 20, topics: int = 20
) -> dict[str, Path]:
    """``vaults`` knowledge vaults of ``topics`` topics of five pages each, every page with its
    index entry, each vault built in one commit made by hand; the folders by name.

    Built by hand rather than through ``create_topic`` so the session pays for it once and
    quickly; each topic holds the folder and the index section ``create_topic`` gives it."""
    built: dict[str, Path] = {}
    for v in range(vaults):
        name = f"vault-{v:02d}"
        vault = knowledge_vault(vault_seed, root, name)
        sections = []
        for t in range(topics):
            topic = f"topic-{t:02d}"
            (vault / topic).mkdir()
            (vault / topic / "SCHEMA.md").write_text(f"# {topic}\n", encoding="utf-8")
            lines = []
            for p in range(5):
                page = f"page-{p}"
                (vault / topic / f"{page}.md").write_text(
                    f"# {page}\n\nWord{v}x{t}x{p}.\n", "utf-8"
                )
                lines.append(f"- [[{topic}/{page}]] — word{v}x{t}x{p} entry.")
            sections.append(f"### {topic}\n\nTopic {t} of vault {v}.\n\n" + "\n".join(lines))
        index = vault / "index.md"
        index.write_text(index.read_text("utf-8") + "\n" + "\n\n".join(sections) + "\n", "utf-8")
        commit_all(vault, "twenty topics")
        built[name] = vault
    return built


# ---------------------------------------------------------------------------
# "Writes nothing", over the whole machine
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MachineWritten:
    """What "writes nothing" counts on a machine: each configured vault's (and the catalog
    folder's, when it is a repository) refs, tracked and untracked files, whether each
    folder exists, and the configuration's bytes."""

    vaults: dict[str, Written | str]
    config: bytes


def machine_written(config: Path, folders: Mapping[str, Path | None]) -> MachineWritten:
    states: dict[str, Written | str] = {}
    for name, folder in folders.items():
        if folder is None or not folder.exists():
            states[name] = "absent"
        elif not (folder / ".git").exists():
            states[name] = "not a repository: " + ",".join(sorted(p.name for p in folder.iterdir()))
        else:
            states[name] = written_state(folder)
    return MachineWritten(states, config.read_bytes() if config.exists() else b"")


def files_of(folder: Path) -> dict[str, bytes]:
    """Every file under ``folder`` but git's own and the lock folder's (git ignores it, and a
    transaction leaves its lock there), by its path relative to ``folder``."""
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
        and ".git" not in path.relative_to(folder).parts
        and path.relative_to(folder).parts[:2] != (".knotica", "locks")
    }


def delete_on_branch(vault: Path, branch: str, relative: str, at: str) -> str:
    """A commit made by hand on ``branch`` (not checked out) deleting ``relative``."""
    import os
    import tempfile

    env = {**os.environ, "GIT_AUTHOR_DATE": at, "GIT_COMMITTER_DATE": at}
    parent = run_git(vault, "rev-parse", f"refs/heads/{branch}").strip()
    with tempfile.TemporaryDirectory() as scratch:
        index = {**env, "GIT_INDEX_FILE": str(Path(scratch) / "index")}
        for args in (["read-tree", parent], ["update-index", "--force-remove", relative]):
            subprocess.run(["git", "-C", str(vault), *args], env=index, check=True)
        tree = subprocess.run(
            ["git", "-C", str(vault), "write-tree"], env=index, check=True, capture_output=True,
            text=True,
        ).stdout.strip()  # fmt: skip
    made = subprocess.run(
        ["git", "-C", str(vault), "commit-tree", tree, "-p", parent, "-m", "by hand: delete"],
        env=env, check=True, capture_output=True, text=True,
    ).stdout.strip()  # fmt: skip
    run_git(vault, "update-ref", f"refs/heads/{branch}", made, parent)
    return made


def set_remotes(vault: Path, remote: Sequence[str]) -> None:
    """``remote``: a remote's name and address, or nothing for a vault with no remote."""
    if remote:
        set_remote(vault, remote[0], remote[1])


def page_on_a_claim_branch(vault: Path, branch: str, topic: str, page: str) -> None:
    """A page committed by hand on ``branch`` only; the checkout returns where it was."""
    was = default_branch(vault)
    run_git(vault, "checkout", "-q", "-b", branch)
    commit_page(vault, topic, page, "A page on a claim only.\n")
    run_git(vault, "checkout", "-q", was)


def add_to_config(config: Path, name: str, path: Path) -> None:
    """Add one vault's table to the configuration, leaving every other line as it is (the
    catalog's registration among them)."""
    text = config.read_text(encoding="utf-8").rstrip("\n")
    config.write_text(f'{text}\n\n[vaults.{name}]\npath = "{path}"\n', encoding="utf-8")


def repoint_in_config(config: Path, folder: Path, to: Path) -> None:
    """The configuration edited by hand so that what it names at ``folder`` (the catalog's
    registration among them) names ``to`` instead, leaving every other line as it is."""
    text = config.read_text(encoding="utf-8")
    edited = text.replace(str(folder.resolve()), str(to)).replace(str(folder), str(to))
    assert edited != text, f"the configuration names no vault at {folder}:\n{text}"
    config.write_text(edited, encoding="utf-8")


def remove_from_config(config: Path, name: str) -> None:
    """Remove one vault's table from the configuration, leaving every other line as it is."""
    kept, inside = [], False
    for line in config.read_text(encoding="utf-8").splitlines():
        if line.startswith("["):
            inside = line.strip() in (f"[vaults.{name}]", f'[vaults."{name}"]')
        if not inside:
            kept.append(line)
    config.write_text("\n".join(kept) + "\n", encoding="utf-8")
