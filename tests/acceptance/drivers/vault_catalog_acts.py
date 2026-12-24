"""Reach the vault catalog's five acts on both surfaces: the vault charter's act and read,
creating the catalog, the build and the check.

The specification names none of these acts on any surface, nor their arguments' names:
those belong to the design, which names them here and only here. On the tool surface each act
is an action of ``vault`` (``charter``, ``charter_read``, ``catalog_create``,
``catalog_build``, ``coverage``); on the command line each is a command under ``knotica
vault``. No clock is injected into an act here: a scenario about a time reads the time before
and after the act and holds the act's time between the two readings (the day a log entry
carries is set by ``drivers.vault_catalog_world.the_clock_on``).

What the specification names is bound as it says: the existing tools (``vault``, ``search``,
``read_page``, ``gap_report``, ``wiki_status``), the record's place
(``.knotica/charter.json``), the charter's fields, the modes, the principal declaration, the
error codes, and the test policies a scenario hands the server builder.

Scenarios pass every argument in the specification's words: ``vault``, ``mode``, ``draft``
(a mapping of the charter's fields, its kind under ``kind``), ``name`` and ``folder`` (for
creating the catalog) and ``question``. An argument a scenario leaves out is not sent.

A reply that is a surface's refusal of an action or a command it does not publish is not an
answer of the act: it fails the scenario saying so, so that a scenario expecting a refusal
is never met by it. A refusal on the command line prints no document, so its code is read
from the exit status where that status stands for one code alone (6 ``ACCESS_DENIED``,
3 ``NOT_CONFIGURED``).
"""

from __future__ import annotations

import io
import json
import subprocess
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

from drivers.access_calls import vault_lock_held as vault_lock_held
from drivers.diagnostics import child_environment, knotica_command
from drivers.entry_points import Declaration, McpClient, _cli_declaration_arguments
from drivers.goals_world import model_replaced as model_replaced
from drivers.session_answers import Reply
from drivers.session_protocol import _cli_reply, _mcp_reply
from drivers.session_protocol import policy_granting_only_read as policy_granting_only_read

MCP, CLI = "mcp", "cli"
DRY_RUN, APPLY = "dry-run", "apply"

CHARTER_ACT = "the charter's act"
CHARTER_READ = "the charter's read"
CREATE = "creating the catalog"
BUILD = "the build"
CHECK = "the check"
ACTS = (CHARTER_ACT, CHARTER_READ, CREATE, BUILD, CHECK)

VAULT_CHARTER = ".knotica/charter.json"
#: The draft's key for the kind, in the specification's word; ``kind_field`` names the stored one.
KIND = "kind"

A_PERSON = Declaration("human", "the-owner")
AN_AGENT = Declaration("agent", "night-run")
A_GATE = Declaration("gate", "some-gate")
A_POLICY = Declaration("policy", "some-policy")
NOT_PERSONS = (AN_AGENT, A_GATE, A_POLICY)
EVERY_KIND = (A_PERSON, *NOT_PERSONS)

# ---------------------------------------------------------------------------
# The five acts
# ---------------------------------------------------------------------------


def charter_act(
    vault: str,
    draft: Mapping[str, Any] | None = None,
    *,
    mode: str = DRY_RUN,
    declaration: Declaration | None = None,
    surface: str = MCP,
) -> Reply:
    """The vault charter's act; ``draft`` ``None`` is a call with nothing drafted."""
    arguments: dict[str, Any] = {"vault": vault, "mode": mode}
    if draft is not None:
        arguments["draft"] = dict(draft)
    return act(CHARTER_ACT, arguments, declaration, surface)


def charter_read(
    vault: str, *, declaration: Declaration | None = None, surface: str = MCP
) -> Reply:
    return act(CHARTER_READ, {"vault": vault}, declaration, surface)


def create_catalog(
    name: str | None,
    folder: Path | None,
    *,
    mode: str = DRY_RUN,
    declaration: Declaration | None = None,
    surface: str = MCP,
) -> Reply:
    """Creating the catalog; a ``None`` name or folder is not given."""
    arguments: dict[str, Any] = {"mode": mode}
    if name is not None:
        arguments["name"] = name
    if folder is not None:
        arguments["folder"] = str(folder)
    return act(CREATE, arguments, declaration, surface)


def build(
    *,
    mode: str = DRY_RUN,
    declaration: Declaration | None = None,
    surface: str = MCP,
    name: str | None = None,
    folder: Path | None = None,
) -> Reply:
    """The build; a ``name`` or ``folder`` given is sent as creating the catalog sends it."""
    arguments: dict[str, Any] = {"mode": mode}
    if name is not None:
        arguments["name"] = name
    if folder is not None:
        arguments["folder"] = str(folder)
    return act(BUILD, arguments, declaration, surface)


def check(question: str, *, declaration: Declaration | None = None, surface: str = MCP) -> Reply:
    return act(CHECK, {"question": question}, declaration, surface)


def act(
    name: str, arguments: dict[str, Any], declaration: Declaration | None, surface: str
) -> Reply:
    """Call the act ``name`` with ``arguments`` (in the specification's words) on ``surface``."""
    if surface == MCP:
        tool, request = _mcp_request(name, arguments)
        reply = _mcp_reply(McpClient().call(tool, request, declaration))
        return _published(name, request, reply)
    return _on_the_command_line(name, run_act_on_the_command_line(name, arguments, declaration))


def run_act_on_the_command_line(
    name: str,
    arguments: dict[str, Any],
    declaration: Declaration | None = None,
    flags: Sequence[str] = ("--json",),
) -> subprocess.CompletedProcess[str]:
    """The act ``name`` run as ``knotica vault ...`` with ``flags``; the finished run."""
    argv = [*_cli_argv(name, arguments), *flags]
    if declaration is not None:
        argv += _cli_declaration_arguments(declaration)
    return _published_on_the_command_line(name, run_knotica(argv))


#: The exit statuses that stand for one refusal's code alone.
_CODE_OF_EXIT = {6: "ACCESS_DENIED", 3: "NOT_CONFIGURED"}


def _on_the_command_line(name: str, run: subprocess.CompletedProcess[str]) -> Reply:
    reply = _cli_reply(run)
    if reply.refused and reply.code is None:
        code = _CODE_OF_EXIT.get(run.returncode)
        return Reply(reply.refused, code, reply.message, reply.answer, reply.text)
    return reply


#: Each act's action of the ``vault`` tool.
_ACTIONS = {
    CHARTER_ACT: "charter",
    CHARTER_READ: "charter_read",
    CREATE: "catalog_create",
    BUILD: "catalog_build",
    CHECK: "coverage",
}
#: Each of the specification's words as the ``vault`` tool's argument.
_ARGUMENTS = {"vault": "name", "folder": "path", "draft": "charter"}


def _mcp_request(name: str, arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """``vault`` with the act's action; ``vault`` is ``name``, ``folder`` is ``path`` and the
    draft is ``charter``. Every other word keeps its name."""
    request: dict[str, Any] = {"action": _ACTIONS[name]}
    for word, value in arguments.items():
        request[_ARGUMENTS.get(word, word)] = value
    return "vault", request


#: Each act's words under ``knotica vault``.
_COMMANDS = {
    CHARTER_ACT: ["vault", "charter", "approve"],
    CHARTER_READ: ["vault", "charter"],
    CREATE: ["vault", "catalog", "create"],
    BUILD: ["vault", "catalog"],
    CHECK: ["vault", "coverage"],
}
_DRAFT_FLAGS = {"kind": "--kind", "summary": "--summary", "owner_words": "--owner-words"}
_LIST_FLAGS = {"covers": "--covers", "leaves_out": "--leaves-out"}


def _cli_argv(name: str, arguments: dict[str, Any]) -> list[str]:
    """The act under ``knotica vault``: ``--vault`` names the vault, ``--name`` and ``--path``
    the catalog, the question is positional, each draft field a flag (a list's flag once per
    entry), and apply is ``--apply``."""
    argv = list(_COMMANDS[name])
    for word, value in arguments.items():
        if word == "mode":
            argv += ["--apply"] if value == APPLY else []
        elif word == "question":
            argv.append(value)
        elif word == "draft":
            argv += _draft_flags(value)
        else:
            argv += [{"vault": "--vault", "name": "--name", "folder": "--path"}[word], value]
    return argv


def _draft_flags(draft: Mapping[str, Any]) -> list[str]:
    flags: list[str] = []
    for field, value in draft.items():
        if field in _LIST_FLAGS:
            for entry in value:
                flags += [_LIST_FLAGS[field], entry]
        else:
            flags += [_DRAFT_FLAGS[field], value]
    return flags


def kind_field() -> str:
    """The name under which a vault charter (stored, drafted and read) holds its kind."""
    return "kind"


# ---------------------------------------------------------------------------
# Times: the test's own readings around an act, never a clock inside it
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Readings:
    """The time read just before an act (to the second, as a stamp holds it) and after it."""

    before: datetime
    after: datetime

    def hold(self, stamp: str) -> bool:
        """Whether ``stamp`` (ISO 8601) is a time between the two readings."""
        instant = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        return self.before <= instant.astimezone(UTC) <= self.after


@contextmanager
def read_the_time_around() -> Iterator[list[Readings]]:
    """Read the time before and after the body; the readings land in the yielded list."""
    held: list[Readings] = []
    before = datetime.now(UTC).replace(microsecond=0)
    yield held
    held.append(Readings(before, datetime.now(UTC)))


# ---------------------------------------------------------------------------
# At a terminal: the command line in this process, its input a terminal that answers
# ---------------------------------------------------------------------------


class _Terminal(io.StringIO):
    """Input that says it is a terminal, as a person's would, and holds their answers."""

    def isatty(self) -> bool:
        return True


@dataclass(frozen=True)
class AtTheTerminal:
    exit: int
    stdout: str
    stderr: str


def at_a_terminal(argv: Sequence[str], answers: Sequence[str]) -> AtTheTerminal:
    """``knotica <argv>`` in this process, its input a terminal answering ``answers`` one line
    each, as a person at it would; a command the parser does not know fails the scenario
    saying so."""
    import sys

    from knotica.cli import main

    out, err = io.StringIO(), io.StringIO()
    with patch.object(sys, "stdin", _Terminal("".join(f"{a}\n" for a in answers))):
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = main(list(argv))
            except SystemExit as exited:
                code = exited.code if isinstance(exited.code, int) else 2
    if code == 2 and "invalid choice" in err.getvalue():
        raise AssertionError(
            f"the command line has no command for {' '.join(argv)}: {err.getvalue()}"
        )
    return AtTheTerminal(code, out.getvalue(), err.getvalue())


def _published(name: str, request: Mapping[str, Any], reply: Reply) -> Reply:
    """``reply``, unless it is the tool's refusal of an action it does not publish."""
    action = str(request.get("action", ""))
    if reply.code == "INVALID_ARGUMENT" and "must be one of" in reply.message:
        if action and f"'{action}'" in reply.message:
            raise AssertionError(f"the tool does not publish {name}: {reply.message}")
    return reply


def _published_on_the_command_line(
    name: str, run: subprocess.CompletedProcess[str]
) -> subprocess.CompletedProcess[str]:
    """``run``, unless the parser refused the command itself: there is no such command."""
    if run.returncode == 2 and "invalid choice" in run.stderr:
        raise AssertionError(f"the command line has no command for {name}: {run.stderr}")
    return run


def run_knotica(argv: list[str]) -> subprocess.CompletedProcess[str]:
    """``knotica <argv>`` in a child with the test's own home and configuration."""
    env = {**child_environment(), "NO_COLOR": "1"}
    return subprocess.run(
        [*knotica_command(), *argv],
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
        stdin=subprocess.DEVNULL,
    )


# ---------------------------------------------------------------------------
# Drafts, and a charter's bytes as a person or a newer knotica would write them
# ---------------------------------------------------------------------------


def stored_form(draft: Mapping[str, Any]) -> dict[str, Any]:
    """``draft`` with its kind under the design's name for it."""
    named = kind_field()
    return {(named if key == KIND else key): value for key, value in draft.items()}


def charter_bytes(fields: Mapping[str, Any], schema_version: int, **unknown: Any) -> bytes:
    """A vault charter's bytes as written outside this build (by hand, or by a newer
    knotica): ``fields`` with the kind under its stored name, ``schema_version``, a stamp, and
    any field this build does not know."""
    record = {
        "schema_version": schema_version,
        **stored_form(fields),
        "approved_at": "2026-12-01T10:00:00Z",
        "approved_by": {"kind": "human", "id": "the-owner", "surface": "cli"},
        **unknown,
    }
    return json.dumps(record, indent=2, ensure_ascii=False).encode("utf-8")


# ---------------------------------------------------------------------------
# Policies a test hands the server builder (the command line, a child, takes none)
# ---------------------------------------------------------------------------


@contextmanager
def policy_granting_instrument_to_agent() -> Iterator[None]:
    """The shipped policy, with ``instrument`` granted to ``agent`` too."""
    from knotica.core.access import SHIPPED_POLICY, Policy
    from knotica.mcp_server import server as server_module

    grants = dict(SHIPPED_POLICY.grants)
    grants["agent"] = grants["agent"] | {"instrument"}
    widened = Policy(grants)
    build_server = server_module.build_server

    def _build_widened(policy: Policy = widened) -> Any:
        return build_server(policy)

    with patch.object(server_module, "build_server", _build_widened):
        yield


# ---------------------------------------------------------------------------
# The lean installation
# ---------------------------------------------------------------------------


def on_the_lean_installation(name: str, arguments: dict[str, Any]) -> tuple[Reply, list[str]]:
    """The act ``name`` on the command line, in a child where no package of the ``evals``
    extra can be imported; its reply and the heavy packages it loaded."""
    import sys

    from drivers.session_protocol import _LEAN_CHILD, HEAVY_PACKAGES

    argv = [*_cli_argv(name, arguments), "--json"]
    env = {**child_environment(), "NO_COLOR": "1"}
    done = subprocess.run(
        [sys.executable, "-c", _LEAN_CHILD, json.dumps(HEAVY_PACKAGES), *argv],
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
    )
    done = _published_on_the_command_line(name, done)
    stderr, _, marker = done.stderr.rpartition("LOADED ")
    loaded = json.loads(marker.splitlines()[0]) if marker else ["unknown"]
    run = subprocess.CompletedProcess(done.args, done.returncode, done.stdout, stderr)
    return _cli_reply(run), loaded


# ---------------------------------------------------------------------------
# Worlds built through the acts: an approved vault charter, a created catalog, a build
# ---------------------------------------------------------------------------

#: The catalog's name and folder name in every scenario that does not say otherwise.
CATALOG = "atlas"


def approved(vault: str, draft: Mapping[str, Any]) -> Any:
    """``draft`` approved as the vault's charter by a person, with apply; the answer."""
    from drivers.vault_catalog_answers import drafted

    reply = charter_act(vault, draft, mode=APPLY, declaration=A_PERSON)
    assert not reply.refused, reply.text
    answered = drafted(reply)
    assert answered.committed is True, answered
    return answered


def catalog_created(folder: Path, name: str = CATALOG) -> Any:
    """The catalog created by a person, with apply, at ``folder`` under ``name``."""
    from drivers.vault_catalog_answers import created

    reply = create_catalog(name, folder, mode=APPLY, declaration=A_PERSON)
    assert not reply.refused, reply.text
    return created(reply)


def rebuilt(knowledge_vaults: list[str], declaration: Declaration | None = None) -> Any:
    """A build with apply; its answer, held to what every build answers: it lists exactly the
    configured knowledge vaults, in name order, and never names the catalog."""
    from drivers.vault_catalog_answers import built

    reply = build(mode=APPLY, declaration=declaration)
    assert not reply.refused, reply.text
    answered = built(reply)
    names = [listed.name for listed in answered.listed]
    assert names == sorted(knowledge_vaults), f"the build lists {names}"
    assert CATALOG not in names, f"the build lists the catalog among its vaults: {names}"
    return answered


def listing_text(vault: str) -> str:
    """The text of ``vault``'s listing in the catalog, read through ``read_page`` on the
    catalog's own name, page after page in the listing's order."""
    from drivers.entry_points import McpClient, _data
    from drivers.vault_catalog_answers import listing_pages

    texts = []
    for topic, page in listing_pages(vault, CATALOG):
        result = McpClient().call("read_page", {"topic": topic, "page": page, "vault": CATALOG})
        assert not result.is_error, result.payload
        texts.append(str(_data(result.payload).get("content", "")))
    return "\n".join(texts)


def search(query: str, vault: str = CATALOG) -> list[dict[str, Any]]:
    """``search`` with ``vault`` named; its hits."""
    from drivers.entry_points import McpClient, _data

    result = McpClient().call("search", {"query": query, "vault": vault, "limit": 50})
    assert not result.is_error, result.payload
    return list(_data(result.payload)["results"])


def read_hit(hit: Mapping[str, Any], vault: str = CATALOG) -> str:
    """``read_page`` on a hit of ``search``: its topic, and its page as its path names it."""
    from drivers.entry_points import McpClient, _data

    topic = str(hit["topic"])
    page = Path(str(hit["path"])).relative_to(topic or ".").with_suffix("").as_posix()
    result = McpClient().call("read_page", {"topic": topic, "page": page, "vault": vault})
    assert not result.is_error, result.payload
    return str(_data(result.payload).get("content", ""))


MOST_LISTED = 20
#: The number of a question's content words, held by one entry alone, that covers it whatever
#: its share.
FLOOR_OF_WORDS = 10


def asked(question: str, declaration: Declaration | None = None) -> Any:
    """The check's answer to ``question``, held to the rules every answer of the suite keeps
    when it answers from a catalog: the cover share and the close threshold it states, each
    entry's share and level, the order of the entries, at most twenty, the verdict its entries
    give, the nearest vault, the ready report, the next act and the sentences the specification
    gives."""
    from drivers import vault_catalog_answers as a

    answered = a.checked(check(question, declaration=declaration))
    if answered.catalog is None:
        _holds_the_levels_and_the_order(question, answered)
        _holds_the_verdict_and_the_report(answered)
        _holds_the_next_act(answered)
    return answered


def _holds_the_levels_and_the_order(question: str, answered: Any) -> None:
    from drivers.vault_catalog_answers import CLOSE, COVERS, listing_texts

    assert answered.cover_share is not None, f"no cover share is stated: {answered.answer}"
    texts = listing_texts(CATALOG)
    words = content_words(question)
    for entry in answered.entries:
        assert entry.share is not None, f"an entry states no share: {entry}"
        covers = entry.vault not in _not_read(texts) and (
            entry.share >= answered.cover_share
            or _held_alone(words, (entry.vault, entry.topic), texts) >= FLOOR_OF_WORDS
        )
        assert entry.level == (COVERS if covers else CLOSE), entry
        assert covers or entry.score >= answered.close_threshold, entry
    order = sorted(
        answered.entries, key=lambda e: (-e.score, e.vault, e.topic is not None, e.topic or "")
    )
    assert answered.entries == order, answered.entries
    assert len(answered.entries) <= MOST_LISTED, len(answered.entries)


def _holds_the_verdict_and_the_report(answered: Any) -> None:
    from drivers import vault_catalog_answers as a

    covering = [e for e in answered.entries if e.level == a.COVERS]
    home = next((e.vault for e in covering if e.topic is None), None)
    if any(e.topic is not None for e in covering):
        assert (answered.verdict, answered.report) == (a.COVERED, None), answered
        return
    assert answered.verdict == (a.HOME_VAULT if home else a.NOTHING_COVERS), answered
    unread = _not_read(a.listing_texts(CATALOG))
    near = next((e.vault for e in answered.entries if e.vault not in unread), None)
    assert (answered.home, answered.nearest_vault) == (home, None if home else near), answered
    named = home or near
    topic = expected_report_topic(answered, named) if named else None
    wants = None if topic else a.NEW_TOPIC if named else a.NEW_TOPIC_OR_VAULT
    report = answered.report
    assert report is not None, answered
    assert (report.vault, report.topic, report.wants) == (named, topic, wants), answered


def _holds_the_next_act(answered: Any) -> None:
    from drivers import vault_catalog_answers as a

    said = answered.next_message
    if answered.verdict == a.COVERED:
        first = next(e for e in answered.entries if e.level == a.COVERS and e.topic is not None)
        assert answered.next_act == a.OPEN, answered
        assert first.vault in said and first.topic in said, said
        return
    assert answered.says_filing_is_a_separate_write_on_a_persons_go_ahead, answered
    assert answered.says_creating_is_a_persons_act, answered
    named = answered.home or answered.nearest_vault
    assert answered.says_not_answered_here is (named is None), answered
    if named is None:
        assert answered.next_act == a.REPORTS_OWN_ACT, answered
        return
    assert answered.next_act == a.SEARCH_FIRST, answered
    assert named in said and "search" in said.lower(), said
    assert answered.says_to_answer_only_from_the_vaults_pages, said
    assert answered.says_what_to_do_when_the_pages_do_not_answer, said


def content_words(question: str) -> list[str]:
    """The words of ``question`` the headless query's builder keeps, in lower case, each once."""
    from knotica.search.retrieval import question_to_search_query

    return list(dict.fromkeys(question_to_search_query(question).lower().split()))


def _held_alone(
    words: Sequence[str],
    entry: tuple[str, str | None],
    texts: Mapping[tuple[str, str | None], str],
) -> int:
    """How many of ``words`` the listing page of ``entry`` holds and no other page does."""
    return sum(
        [holder for holder, text in texts.items() if word in text.lower()] == [entry]
        for word in words
    )


def _not_read(texts: Mapping[tuple[str, str | None], str]) -> set[str]:
    """The listed vaults the build could not read, of those a scenario asks about: the machine
    of three vaults configures gamma at a folder that is not there."""
    from drivers.vault_catalog_world import GAMMA

    return {GAMMA} & {vault for vault, _ in texts}


def expected_report_topic(answered: Any, vault: str) -> str | None:
    """The topic a ready report in ``vault`` names: the vault's first listed topic when one of
    its topics is close, else none."""
    from drivers.vault_catalog_answers import CLOSE

    close = [e.topic for e in answered.entries if e.vault == vault and e.topic and e.level == CLOSE]
    return close[0] if close else None
