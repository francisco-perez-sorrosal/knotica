"""Build a topic's recorded evaluations, then read the retrieval diagnostic of them.

Building writes what an evaluation leaves in a vault, in the vault's documented
layout, and commits it by hand: the topic's pages and its frozen golden set
(``<topic>/.knotica/datasets/golden.jsonl``) at one commit, then each generation's
``manifest.json`` under ``<topic>/.knotica/eval-runs/gen-<N>/`` naming that commit as
its ``corpus_ref`` (``git:<sha>``) and the golden set's sha256 as its
``dataset_sha256``. A manifest is the shape the evaluation writes (schema 2: each
``per_example`` entry holds its ``id``, ``question``, scores and ``pages`` trace);
a scenario may hand-write any defect into one, or place an entry of another kind (a
symbolic link, a folder, a submodule entry, a plain file) where a page or a generation
folder stands. Such entries are written in the working tree and committed, so the
vault as it stands and its head hold the same ones.

Reading is bound to surfaces that exist: the ``improve`` lane over MCP (as
``action=diagnostics_read``), the command line (``knotica improve diagnose``) in a
child process that gets the test's isolated home and a temporary directory the test
assigns, and the loop's fault classifier through its public functions, read against
the same vault. Nothing here bills: no model is called and no network is opened.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import pytest

from drivers.entry_points import TOPIC, Declaration, McpClient, McpResult, _data, page_content
from drivers.evaluations import CliRun
from support.vault import run_git

DIAGNOSTICS_ACTION = "diagnostics_read"
EVAL_RUNS = f"{TOPIC}/.knotica/eval-runs"
GOLDEN_FILE = f"{TOPIC}/.knotica/datasets/golden.jsonl"

#: The weights the evaluation records; ``quality`` is the weighted sum of the two grades.
W_QA = 0.7
W_CITE = 0.3


# ---------------------------------------------------------------------------
# What a scenario describes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Delta:
    """A question's change against the prior generation, as ``held_out_delta.per_id`` holds it.

    ``earlier_qa`` and ``earlier_cite`` are the prior generation's grades; the deltas
    the manifest records are the current grades minus these.
    """

    earlier_qa: float
    earlier_cite: float
    pages_added: tuple[str, ...] = ()
    pages_removed: tuple[str, ...] = ()


@dataclass(frozen=True)
class Question:
    """One golden question and what the evaluation recorded for it.

    ``cites`` becomes the golden record's ``pages_used`` (repeats kept as written);
    ``trace`` the manifest entry's ``pages``. ``has_golden_record`` false leaves the
    question out of the golden set while the manifest still scores it.
    """

    id: str
    cites: tuple[str, ...] = ()
    trace: tuple[str, ...] = ()
    qa_accuracy: float = 1.0
    citation_validity: float = 1.0
    has_golden_record: bool = True
    delta: Delta | None = None
    newly_frozen: bool = False

    @property
    def text(self) -> str:
        return f"What does the wiki say about {self.id}?"


def source(key: str) -> str:
    """A stored source's name as a retrieval trace writes it."""
    return f"sources/{TOPIC}/{key}"


@dataclass(frozen=True)
class Corpus:
    """The commit a generation evaluated and the digest of the golden set it holds."""

    sha: str
    golden_sha256: str

    @property
    def corpus_ref(self) -> str:
        return f"git:{self.sha}"


# ---------------------------------------------------------------------------
# Building the history
# ---------------------------------------------------------------------------


def commit_corpus(
    vault: Path,
    questions: Sequence[Question],
    *,
    absent: Sequence[str] = (),
    present: Sequence[str] = (),
    golden_text: str | None = None,
    without_golden_set: bool = False,
) -> Corpus:
    """Commit the topic's pages and golden set as one generation will evaluate them.

    Every page a question cites exists after this commit unless named in ``absent``
    (an absent page is deleted when an earlier commit wrote it); ``present`` adds
    pages no question cites. ``golden_text`` replaces the golden set's bytes;
    ``without_golden_set`` removes the file.
    """
    cited = {page for question in questions for page in question.cites}
    for page in sorted((cited | set(present)) - set(absent)):
        write_page_file(vault, page)
    for page in absent:
        (vault / _page_file(page)).unlink(missing_ok=True)
    text = golden_text if golden_text is not None else golden_set_text(questions)
    if without_golden_set:
        (vault / GOLDEN_FILE).unlink(missing_ok=True)
    else:
        _write_golden_set(vault, text, len(questions))
    _commit(vault, "evaluated corpus")
    return Corpus(_head(vault), hashlib.sha256(text.encode("utf-8")).hexdigest())


def _write_golden_set(vault: Path, text: str, size: int) -> None:
    golden = vault / GOLDEN_FILE
    golden.parent.mkdir(parents=True, exist_ok=True)
    golden.write_bytes(text.encode("utf-8"))
    _write_freeze_record(vault, text, size)


def _write_freeze_record(vault: Path, golden_text: str, size: int) -> None:
    """The ``MANIFEST.json`` a freeze writes beside the golden set it froze."""
    record = {
        "sha256": hashlib.sha256(golden_text.encode("utf-8")).hexdigest(),
        "version": "2026-12-09",
        "source": "synthetic",
        "split": "held_out",
        "size": size,
    }
    (vault / GOLDEN_FILE).with_name("MANIFEST.json").write_text(
        json.dumps(record), encoding="utf-8"
    )


def write_page_file(vault: Path, page: str) -> None:
    path = vault / _page_file(page)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page_content(TOPIC, page), encoding="utf-8")


def commit_page(vault: Path, page: str) -> None:
    """A later ingest: one page written and committed after the evaluations."""
    write_page_file(vault, page)
    _commit(vault, f"ingest {page}")


def golden_set_text(questions: Sequence[Question]) -> str:
    """The golden set's lines, one record per question that has one."""
    from knotica.core.records import QARecord

    lines = [
        QARecord(
            id=question.id,
            topic=TOPIC,
            created="2026-12-09",
            query=question.text,
            pages_used=question.cites,
            answer="A reference answer.",
            citations=(),
            verdict="good",
            corrected_answer=None,
            source="curate_example",
            model="test-worker-snapshot-00000000",
        ).to_json_line()
        for question in questions
        if question.has_golden_record
    ]
    return "".join(line + "\n" for line in lines)


def golden_set_text_escaped(questions: Sequence[Question]) -> str:
    """The golden set's lines with every character past ASCII written as a JSON escape.

    A record can then hold a lone surrogate, which no UTF-8 file holds raw.
    """
    lines = golden_set_text(questions).splitlines()
    return "".join(json.dumps(json.loads(line)) + "\n" for line in lines)


def golden_set_text_ending_lines(questions: Sequence[Question], endings: Sequence[str]) -> str:
    """The golden set's lines, each ended by the next of ``endings`` in turn."""
    lines = golden_set_text(questions).splitlines()
    return "".join(line + endings[index % len(endings)] for index, line in enumerate(lines))


def manifest(
    generation: int, questions: Sequence[Question], corpus: Corpus, **overrides: Any
) -> dict[str, Any]:
    """The manifest an evaluation of ``questions`` at ``corpus`` writes, with ``overrides``."""
    with_delta = [q for q in questions if q.delta is not None]
    added = [q.id for q in questions if q.newly_frozen]
    held_out_delta = (
        {
            "ids_added": added,
            "ids_removed": [],
            "prior_generation": generation - 1,
            "scalar_delta": -0.1,
            "per_id": {q.id: _per_id(q) for q in with_delta},
        }
        if with_delta or added
        else None
    )
    body: dict[str, Any] = {
        "manifest_schema_version": 2,
        "generation": generation,
        "topic": TOPIC,
        "corpus_ref": corpus.corpus_ref,
        "dataset_sha256": corpus.golden_sha256,
        "harness_version": "acceptance-fixture",
        "n_examples": len(questions),
        "held_out_delta": held_out_delta,
        "weights": {"w_qa": W_QA, "w_cite": W_CITE, "w_lint": 0.15},
        "scalar": 0.9,
        "per_example": [_entry(question) for question in questions],
    }
    body.update(overrides)
    return body


def commit_generation(
    vault: Path,
    generation: int | str,
    content: Mapping[str, Any] | str | None,
    *,
    other_file: str | None = None,
) -> None:
    """Commit one generation folder (``gen-<generation>``, or a literal folder name).

    ``content`` is the manifest (written as JSON), its raw text, or ``None`` for a
    folder with no ``manifest.json``; ``other_file`` adds a file beside it, so git
    keeps a folder that holds no manifest.
    """
    folder = (
        vault / EVAL_RUNS / (f"gen-{generation}" if isinstance(generation, int) else generation)
    )
    folder.mkdir(parents=True, exist_ok=True)
    if content is not None:
        text = content if isinstance(content, str) else json.dumps(content, indent=2)
        (folder / "manifest.json").write_text(text, encoding="utf-8")
    if other_file is not None:
        (folder / other_file).write_text("not a manifest\n", encoding="utf-8")
    _commit(vault, f"record {folder.name}")


def record_generation(
    vault: Path,
    generation: int,
    questions: Sequence[Question],
    *,
    absent: Sequence[str] = (),
) -> Corpus:
    """Commit a corpus for ``questions`` and the generation that evaluated it."""
    corpus = commit_corpus(vault, questions, absent=absent)
    commit_generation(vault, generation, manifest(generation, questions, corpus))
    return corpus


def record_many_generations(
    vault: Path, generations: Sequence[int], questions: Sequence[Question]
) -> Corpus:
    """Many generations of one corpus, all their manifests landed in a single commit."""
    corpus = commit_corpus(vault, questions)
    for generation in generations:
        folder = vault / EVAL_RUNS / f"gen-{generation}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "manifest.json").write_text(
            json.dumps(manifest(generation, questions, corpus)), encoding="utf-8"
        )
    _commit(vault, f"record {len(generations)} generations")
    return corpus


def a_commit_the_repository_lacks() -> str:
    return "0123456789abcdef0123456789abcdef01234567"


def _entry(question: Question) -> dict[str, Any]:
    return {
        "id": question.id,
        "question": question.text,
        "pages": list(question.trace),
        "qa_accuracy": question.qa_accuracy,
        "citation_validity": question.citation_validity,
        "quality": quality(question.qa_accuracy, question.citation_validity),
        "total_tokens": 180,
    }


def quality(qa_accuracy: float, citation_validity: float) -> float:
    return W_QA * qa_accuracy + W_CITE * citation_validity


def _per_id(question: Question) -> dict[str, Any]:
    delta = question.delta
    assert delta is not None
    now = quality(question.qa_accuracy, question.citation_validity)
    before = quality(delta.earlier_qa, delta.earlier_cite)
    return {
        "quality_delta": now - before,
        "qa_accuracy_delta": question.qa_accuracy - delta.earlier_qa,
        "citation_validity_delta": question.citation_validity - delta.earlier_cite,
        "pages_added": list(delta.pages_added),
        "pages_removed": list(delta.pages_removed),
    }


def _page_file(page: str) -> str:
    from knotica.core.page import page_path

    return str(page_path(TOPIC, page))


def _commit(vault: Path, message: str) -> None:
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "--allow-empty", "-m", message)


def _head(vault: Path) -> str:
    return run_git(vault, "rev-parse", "HEAD").strip()


# ---------------------------------------------------------------------------
# Entries of any kind: at a page path in the evaluated commit, or in a generation's place
# ---------------------------------------------------------------------------

EntryKind = Literal["file", "link", "folder", "submodule"]


@dataclass(frozen=True)
class TreeEntry:
    """One entry the evaluated commit holds under the topic's folder, at ``path`` exactly.

    A ``link`` points to ``target`` (never resolved here); a ``folder`` holds one file;
    a ``submodule`` is a bare submodule entry naming the commit ``target`` (``HEAD``
    names the repository's head when the entry is staged), built with no clone.
    """

    path: str
    kind: EntryKind
    target: str = ""


def commit_corpus_holding(
    vault: Path,
    questions: Sequence[Question],
    entries: Sequence[TreeEntry],
    *,
    golden_text: str | None = None,
) -> Corpus:
    """Commit the golden set of ``questions`` and ``entries``; no page is written for a cited name.

    ``golden_text`` replaces the golden set's text. Skips the scenario where this
    platform cannot hold an entry's name as written.
    """
    for entry in entries:
        if entry.kind != "submodule":
            _place(vault / TOPIC / entry.path, entry)
    text = golden_text if golden_text is not None else golden_set_text(questions)
    _write_golden_set(vault, text, len(questions))
    run_git(vault, "add", "-A")
    for entry in entries:
        if entry.kind == "submodule":
            commit = _head(vault) if entry.target == "HEAD" else entry.target
            cacheinfo = f"160000,{commit},{TOPIC}/{entry.path}"
            run_git(vault, "update-index", "--add", "--cacheinfo", cacheinfo)
    run_git(vault, "commit", "-q", "-m", "evaluated corpus")
    _require_the_commit_holds(vault, entries)
    return Corpus(_head(vault), hashlib.sha256(text.encode("utf-8")).hexdigest())


def _place(path: Path, entry: TreeEntry) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if entry.kind == "link":
            path.symlink_to(entry.target)
        elif entry.kind == "folder":
            path.mkdir()
            (path / "inside.md").write_text(page_content(TOPIC, "inside"), encoding="utf-8")
        else:
            path.write_text(page_content(TOPIC, "a page"), encoding="utf-8")
    except OSError as error:
        pytest.skip(f"this platform's filesystem cannot hold {entry.path!r} as written: {error}")


def _require_the_commit_holds(vault: Path, entries: Sequence[TreeEntry]) -> None:
    # Read as bytes: a text read would turn a carriage return inside a name into a line feed.
    listing = subprocess.run(
        ["git", "-C", str(vault), "ls-tree", "-r", "-z", "--name-only", "HEAD"],
        capture_output=True,
        check=True,
    ).stdout
    held = {name.decode("utf-8") for name in listing.split(b"\0")}
    missing = [
        entry.path
        for entry in entries
        if f"{TOPIC}/{entry.path}{'/inside.md' if entry.kind == 'folder' else ''}" not in held
    ]
    if missing:
        pytest.skip(f"this platform's git did not commit these names as written: {missing!r}")


def commit_file_at(vault: Path, relative: str) -> None:
    """A plain file at ``relative`` (from the vault's root), in place of whatever stood there."""
    path = vault / relative
    _clear(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not a folder\n", encoding="utf-8")
    _commit(vault, f"a file at {relative}")


def commit_link_at(vault: Path, relative: str, target: str) -> None:
    """A symbolic link at ``relative`` pointing to ``target``, in place of whatever stood there."""
    path = vault / relative
    _clear(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.symlink_to(target)
    except OSError as error:
        pytest.skip(f"this platform cannot make a symbolic link: {error}")
    _commit(vault, f"a link at {relative}")


def commit_moved_behind_a_link(vault: Path, relative: str, destination: Path) -> None:
    """Move the folder at ``relative`` to ``destination`` and leave a link to it in its place.

    The link is relative when ``destination`` lies inside the vault, absolute otherwise.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(vault / relative, destination)
    inside = destination.is_relative_to(vault)
    start = (vault / relative).parent
    target = os.path.relpath(destination, start) if inside else str(destination)
    commit_link_at(vault, relative, target)


def _clear(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Reading the diagnostic over MCP
# ---------------------------------------------------------------------------


def diagnose_over_mcp(
    topic: str = TOPIC, declaration: Declaration | None = None, **arguments: Any
) -> McpResult:
    """``improve action=diagnostics_read`` with ``topic`` and any of its optional arguments."""
    return McpClient().call(
        "improve", {"action": DIAGNOSTICS_ACTION, "topic": topic, **arguments}, declaration
    )


def diagnostics(topic: str = TOPIC, **arguments: Any) -> dict[str, Any]:
    """The answer of a call that must succeed."""
    result = diagnose_over_mcp(topic, **arguments)
    assert not result.is_error, result.payload
    return dict(_data(result.payload))


def generation_detail(generation: int) -> dict[str, Any]:
    """The one generation a call naming it answers."""
    answer = diagnostics(generation=generation)
    assert len(answer["generations"]) == 1, answer
    return dict(answer["generations"][0])


def rows_by_id(generation: int) -> dict[str, dict[str, Any]]:
    """The named generation's ``per_question`` rows, keyed by question id."""
    return {row["id"]: row for row in generation_detail(generation)["per_question"]}


def error_code(result: McpResult) -> str | None:
    if not result.is_error or not isinstance(result.payload, dict):
        return None
    error = result.payload.get("error", {})
    return error.get("code") if isinstance(error, dict) else None


def error_text(result: McpResult) -> str:
    """Everything a refusal says to its caller: its message and its fix."""
    error = result.payload.get("error", {}) if isinstance(result.payload, dict) else {}
    return f"{error.get('message', '')} {error.get('fix', '')}"


def everything_a_call_brings_back(topic: str = TOPIC, **arguments: Any) -> str:
    """The whole reply as text, an answer, a refusal or a bare error alike."""
    from support.dispatch import build_full_server, call_tool

    request = {"action": DIAGNOSTICS_ACTION, "topic": topic, **arguments}
    result = call_tool(build_full_server(), "improve", request)
    texts = [block.text for block in result.content if hasattr(block, "text")]
    return "\n".join([json.dumps(result.structuredContent, ensure_ascii=False), *texts])


# ---------------------------------------------------------------------------
# Over MCP's stdio transport: the server as a child process, one session
# ---------------------------------------------------------------------------

#: Bounds on one stdio session, so a server that stops answering fails the scenario.
STDIO_CALL_SECONDS = 30
STDIO_SESSION_SECONDS = 90


@dataclass(frozen=True)
class StdioReply:
    """What one call over stdio brought back: the answer in its two forms, or why none came."""

    structured: Any
    text: str | None
    is_error: bool
    failure: str | None = None


def diagnostics_request(**arguments: Any) -> tuple[str, dict[str, Any]]:
    """The tool and arguments of ``improve action=diagnostics_read`` on the scenarios' topic."""
    return "improve", {"action": DIAGNOSTICS_ACTION, "topic": TOPIC, **arguments}


def call_over_stdio(
    requests: Sequence[tuple[str, dict[str, Any]]], workdir: Path
) -> list[StdioReply]:
    """Start ``knotica mcp`` as a child speaking stdio and make ``requests`` in one session.

    The child gets the test's home and configuration, and ``workdir`` as its working and
    temporary directory; what it writes to standard error lands in ``workdir``.
    """
    import anyio

    replies: list[StdioReply] = []
    try:
        anyio.run(_stdio_session, requests, workdir, replies)
    except Exception as error:  # the session closed under the client, or ran out of time
        reason = f"the session ended: {error!r}"
        replies += [StdioReply(None, None, True, reason)] * (len(requests) - len(replies))
    return replies


async def _stdio_session(
    requests: Sequence[tuple[str, dict[str, Any]]], workdir: Path, replies: list[StdioReply]
) -> None:
    from datetime import timedelta

    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    command, *arguments = knotica_command()
    server = StdioServerParameters(
        command=command,
        args=[*arguments, "mcp"],
        env=child_environment(workdir),
        cwd=str(workdir),
    )
    timeout = timedelta(seconds=STDIO_CALL_SECONDS)
    with (workdir / "server-stderr.log").open("w", encoding="utf-8") as log:
        with anyio.fail_after(STDIO_SESSION_SECONDS):
            async with stdio_client(server, errlog=log) as (read, write):
                async with ClientSession(read, write, read_timeout_seconds=timeout) as session:
                    await session.initialize()
                    for tool, args in requests:
                        replies.append(await _stdio_reply(session, tool, args))


async def _stdio_reply(session: Any, tool: str, arguments: dict[str, Any]) -> StdioReply:
    try:
        result = await session.call_tool(tool, arguments)
    except Exception as error:  # no reply: the call failed at the transport
        return StdioReply(None, None, True, f"the call got no reply: {error!r}")
    text = next((block.text for block in result.content if hasattr(block, "text")), None)
    return StdioReply(result.structuredContent, text, bool(result.isError))


def stdio_answer(reply: StdioReply) -> dict[str, Any]:
    """The structured form of a reply that must be an answer."""
    assert reply.failure is None and not reply.is_error, reply
    return dict(_data(reply.structured))


def stdio_text_answer(reply: StdioReply) -> dict[str, Any]:
    """The text form of a reply that must be an answer, parsed."""
    assert reply.failure is None and not reply.is_error and reply.text is not None, reply
    return dict(_data(json.loads(reply.text)))


# ---------------------------------------------------------------------------
# Counting the git processes a call starts, from inside the test's process
# ---------------------------------------------------------------------------


@contextmanager
def git_processes_started() -> Iterator[list[Any]]:
    """Yield a list that collects the argument list of every git process started meanwhile."""
    started: list[Any] = []
    original = subprocess.Popen

    class Counting(original):  # type: ignore[misc, valid-type]
        def __init__(self, args: Any, *rest: Any, **options: Any) -> None:
            if _names_git(args):
                started.append(args)
            super().__init__(args, *rest, **options)

    subprocess.Popen = Counting  # type: ignore[misc]
    try:
        yield started
    finally:
        subprocess.Popen = original  # type: ignore[misc]


def _names_git(args: Any) -> bool:
    first = args if isinstance(args, (str, bytes, os.PathLike)) else next(iter(args), "")
    return os.path.basename(os.fsdecode(first)) in {"git", "git.exe"}


# ---------------------------------------------------------------------------
# Reading the diagnostic on the command line
# ---------------------------------------------------------------------------

DIAGNOSE = ("improve", "diagnose")


#: A child Python whose locale encoding is ASCII, on macOS and on Linux alike. Its standard
#: streams are pinned to UTF-8, so a scenario reads what the command computed under that
#: locale: what a stream of another encoding can print is the stream's own limit.
ASCII_LOCALE = {
    "LC_ALL": "C",
    "PYTHONUTF8": "0",
    "PYTHONCOERCECLOCALE": "0",
    "PYTHONIOENCODING": "utf-8",
}


def diagnose_from_cli(
    *flags: str,
    temp_dir: Path | None = None,
    declaration: Declaration | None = None,
    locale: Mapping[str, str] | None = None,
) -> CliRun:
    """``knotica improve diagnose <flags>`` in a child process with the test's home.

    ``temp_dir`` becomes the child's temporary directory; ``locale`` sets the child's
    locale variables. What the command prints is read as UTF-8, which it writes.
    """
    declared: list[str] = []
    if declaration is not None and declaration.kind is not None:
        declared += ["--principal-kind", declaration.kind]
    if declaration is not None and declaration.principal_id is not None:
        declared += ["--principal-id", declaration.principal_id]
    completed = subprocess.run(
        [*knotica_command(), *DIAGNOSE, *flags, *declared],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="backslashreplace",
        env=child_environment(temp_dir, locale),
        timeout=180,
    )
    return CliRun(completed.returncode, completed.stdout, completed.stderr)


def knotica_command() -> list[str]:
    """The installed ``knotica`` entry point, or the interpreter running it."""
    console = Path(sys.executable).with_name("knotica")
    if console.exists():
        return [str(console)]
    return [sys.executable, "-c", "import sys; from knotica.cli import main; sys.exit(main())"]


def child_environment(
    temp_dir: Path | None = None, locale: Mapping[str, str] | None = None
) -> dict[str, str]:
    """The test's environment (its isolated home and configuration) for a child process."""
    env = {**os.environ, "NO_COLOR": "1", **(locale or {})}
    if temp_dir is not None:
        env.update({"TMPDIR": str(temp_dir), "TEMP": str(temp_dir), "TMP": str(temp_dir)})
    return env


@dataclass(frozen=True)
class HelpEntry:
    flag: str
    text: str


def diagnose_help() -> tuple[int, list[HelpEntry]]:
    """The command's help: its exit status and one entry per option, wrapped lines joined."""
    run = diagnose_from_cli("--help")
    entries: list[HelpEntry] = []
    for line in run.stdout.splitlines():
        stripped = line.strip()
        if line.startswith("  -"):
            invocation, _, inline = stripped.partition("  ")
            entries.append(HelpEntry(invocation.split(",")[-1].split()[0], inline.strip()))
        elif entries and line.startswith("    ") and stripped:
            last = entries[-1]
            entries[-1] = HelpEntry(last.flag, f"{last.text} {stripped}".strip())
    return run.exit_code, entries


# ---------------------------------------------------------------------------
# The loop's fault classifier, read against the same vault
# ---------------------------------------------------------------------------


def fault_classes(vault: Path, generation: int, recorded: Mapping[str, Any]) -> dict[str, str]:
    """What the loop's fault classifier gives each question it classifies in ``recorded``.

    The vault's working tree holds the generation's pages and golden set as they
    stand at its commit (only manifests were committed after it), so it reads the
    same data the diagnostic reads at that commit.
    """
    from knotica.core.gap_classifier import classify_regression, regressed_ids_from_manifest
    from knotica.store import LocalFSStore

    regressed = regressed_ids_from_manifest(recorded)
    result = classify_regression(LocalFSStore(vault), TOPIC, vault, generation, recorded, regressed)
    return {verdict.qa_id: verdict.fault_class for verdict in result.verdicts}
