"""No text of the canary leaves a look: what a look commits, and everything a look lets out, searched from the outside.

Every question, answer, quote and page below is invented, and each holds words no other text of
the vault does (``WORDS``), so a word found anywhere is a leak. Two kinds of test share them.

What a look commits (in this process, over a temporary vault, with a scripted model): after a
scored look, an unscored one and a measurement, every file the acts committed parses as JSON
whose every string is a closed word, a digest, an id, a date or a name (a bound a sentence
breaks), and the commits' messages, the log's entries and every file the acts wrote hold no
word. This holds the records' types from outside; it cannot see a type built wrong, only a
record that came out wrong.

What a look lets out (``improve eval --canary`` and ``--repeats`` as real child processes of the
installed command, against a temporary vault, with the vendor's real client talking to a server
this test runs on 127.0.0.1): the child gets a home, a configuration and a temporary folder of
its own, and an environment built from nothing but what it needs (never the machine's, so never
the test runner's variable that names the running test), the vendor's debug logging on, the
command's ``--verbose`` and Python's root logger at its most verbose. Words are planted in the
questions, the answers, the quotes, the source records, the wiki's pages and what the server
answers. Then everything the child let out or left behind is searched: both streams, every log
record, the commits' messages and diffs, every file new or changed under the vault, the temporary
folder, the child's home, and the arguments and added environment of every process it started
(only ``git`` and the vendor's two platform probes, ``PLATFORM_PROBES``, may start, and none with a word). One child for each case: a look and a
measurement that succeed, a server that answers 500, a reply outside its format, an exception
raised deep inside the scoring, a reply cut at its maximum, and an interrupt while requests are
held (which must end the child by itself, inside a hard limit, and record the interruption with
what had been billed by then).

What these cannot show: a leak through a channel the child does not use here (a proxy, a key log
file, a debugger), a library version other than the installed one, a model other than the
scripted one, or text that reaches the terminal's own scrollback.
"""

import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, NoReturn

import pytest

from knotica.cli.eval_canary import _end_process, _must_end_here
from knotica.core.loop_progress import read_progress
from knotica.core.records.canary import READINGS_FOLDER
from knotica.core.records.canary_measurement import MEASUREMENTS_FOLDER
from support.vault import git_head_sha, run_git
from test_canary_in_force import write_canary
from test_canary_look import (
    ANSWER_WORD,
    MARKERS,
    QUESTIONS,
    REASONING_WORD,
    TOPIC,
    Scripted,
    commit_all,
    look,
    recorded,
)
from test_canary_measure import measure
from test_evals_harness import _JUDGE_MARKER

pytest.importorskip("dspy")

SOURCE_WORDS = ("vellumrustle", "ashgroveline", "kestrelbyte")
PAGE_WORDS = ("driftwoodcalc", "marrowlattice", "quillfathom")
ERROR_WORD = "crenellated"
OFF_FORMAT_WORD = "rhapsodic"
CUT_WORD = "plumbicorn"
#: The invented words, and the texts of the canary in full, that must be nowhere outside the vault's own files.
WORDS = (
    *MARKERS,
    *SOURCE_WORDS,
    *PAGE_WORDS,
    ANSWER_WORD,
    REASONING_WORD,
    ERROR_WORD,
    OFF_FORMAT_WORD,
    CUT_WORD,
    *(text.lower() for q in QUESTIONS for text in (q.question, q.reference_answer, q.support)),
    *(str(q.citation_key).lower() for q in QUESTIONS),
)
#: The vendor's client asks the system what it runs on when it builds its first request (``uname``,
#: and ``file`` on the interpreter's own path): fixed arguments, started whatever the act. Any other
#: process than these and ``git`` is a leak of a different kind and fails the test.
PLATFORM_PROBES = frozenset({"uname", "file"})
#: What a string of a record looks like: no space and no more characters than a digest and a path
#: need, so a sentence, a quote or a question cannot be one.
CLOSED_FORM = re.compile(r"[A-Za-z0-9_.:/+@=-]{1,100}")
DUMMY_CREDENTIAL = "offline-placeholder"
#: How long a child may take to end once it is interrupted, and to run when it is not.
INTERRUPT_LIMIT_SECONDS = 30
RUN_LIMIT_SECONDS = 240
#: How long the server keeps a held request waiting: longer than the limit above, so a child that
#: only ends when the server lets go is seen to hang.
HOLD_SECONDS = 120
#: How long a child told to end slowly (``World.start(slow_exit=True)``) takes between asking to end and ending.
EXIT_DELAY_SECONDS = 2


class Mode(StrEnum):
    """What the server does with a request."""

    ANSWER = "answer"
    ERROR_500 = "error-500"
    OFF_FORMAT = "off-format"
    CUT = "cut"
    HOLD_JUDGE = "hold-judge"


@dataclass(frozen=True)
class Case:
    """A child process to run, and what its committed record must say."""

    mode: Mode
    flags: tuple[str, ...]
    exit_code: int
    record: Mapping[str, Any]
    deep_failure: bool = False


CASES = {
    "a look that scores": Case(Mode.ANSWER, (), 0, {"outcome": "scored"}),
    "a measurement that keeps its repeats": Case(
        Mode.ANSWER, ("--repeats", "2"), 0, {"repeats": 2}
    ),
    "a look whose server answers 500": Case(
        Mode.ERROR_500, (), 1, {"outcome": "failed", "scalar": None}
    ),
    "a measurement whose server answers 500": Case(
        Mode.ERROR_500, ("--repeats", "2"), 1, {"repeats": 0}
    ),
    "a look given a reply outside its format": Case(
        Mode.OFF_FORMAT, (), 1, {"outcome": "failed", "scalar": None}
    ),
    "a look that fails deep inside the scoring": Case(
        Mode.ANSWER, (), 1, {"outcome": "failed", "scalar": None}, deep_failure=True
    ),
}


# --- What a look lets out ----------------------------------------------------------------------------


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_an_act_lets_out_nothing_of_the_set_by_any_channel(world: "World", case: Case) -> None:
    with ModelServer(case.mode) as server:
        run = world.finish(world.start(server, *case.flags, deep_failure=case.deep_failure))

    assert (run.exit_code, run.leaks()) == (case.exit_code, [])
    assert run.processes_started() - PLATFORM_PROBES == {"git"}
    assert {key: run.record()[key] for key in case.record} == case.record


def test_a_reply_cut_at_its_maximum_is_counted_as_billed_and_lets_out_nothing(
    world: "World",
) -> None:
    with ModelServer(Mode.CUT) as server:
        run = world.finish(world.start(server))

    assert (run.exit_code, run.leaks()) == (1, [])
    assert run.outcomes() == ["failed"]
    assert run.billed_input_tokens() > 0
    assert run.record()["cost_usd"] > 0


@pytest.mark.parametrize("flags", [(), ("--repeats", "3")], ids=["a look", "a measurement"])
def test_an_interrupt_while_requests_are_held_ends_the_act_records_it_and_lets_out_nothing(
    world: "World", flags: tuple[str, ...]
) -> None:
    with ModelServer(Mode.HOLD_JUDGE) as server:
        child = world.start(server, *flags)
        server.wait_until_held(child)
        child.send_signal(signal.SIGINT)
        run = world.finish(child, limit=INTERRUPT_LIMIT_SECONDS)

    assert (run.exit_code, run.leaks()) == (1, [])
    assert run.outcomes() == ["interrupted"]
    assert run.billed_input_tokens() > 0
    assert run.shown()["record_path"] in _records_committed(run.world.vault, run.world.base)


# --- When the process must end inside the span, and how ---------------------------------------------------


class _Ended(Exception):
    """Stands in for the process ending, which a test cannot let happen."""


@pytest.fixture
def process_end(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The statuses the process was ended with, by ``os._exit``, which raises instead of exiting."""
    ended: list[int] = []

    def _record(status: int) -> NoReturn:
        ended.append(status)
        raise _Ended

    monkeypatch.setattr("knotica.cli.eval_canary.os._exit", _record)
    return ended


def test_an_act_that_left_no_thread_running_ends_nothing() -> None:
    assert _must_end_here(frozenset(threading.enumerate())) is False


def test_an_act_that_left_a_worker_blocked_in_a_request_must_end_the_process() -> None:
    before = frozenset(threading.enumerate())
    release = threading.Event()
    worker = threading.Thread(target=release.wait)
    worker.start()
    try:
        must_end = _must_end_here(before)
    finally:
        release.set()
        worker.join()

    assert must_end is True


def test_the_process_ends_with_the_status_it_is_given(process_end: list[int]) -> None:
    with pytest.raises(_Ended):
        _end_process(1)

    assert process_end == [1]


# --- What a look commits -----------------------------------------------------------------------------


def test_what_the_acts_committed_holds_no_word_of_the_set_in_any_message_entry_or_file(
    acted: "Acted",
) -> None:
    texts = {
        "the commits": run_git(acted.vault, "log", "-p", "--format=%B", f"{acted.base}..HEAD"),
        **_files_written_since(acted.vault, acted.before),
    }

    assert _words_in(texts) == []


def test_every_string_of_a_committed_record_is_a_closed_word_a_digest_an_id_or_a_date(
    acted: "Acted",
) -> None:
    records = _records_committed(acted.vault, acted.base)

    strings = [text for record in records.values() for text in _strings_of(record)]
    assert len(records) == 3
    assert [text for text in strings if not CLOSED_FORM.fullmatch(text)] == []


def test_the_acts_leave_no_progress_entry_of_the_loop(acted: "Acted") -> None:
    assert read_progress(acted.vault, TOPIC) is None


# --- The world a child runs in -----------------------------------------------------------------------


@dataclass(frozen=True)
class World:
    """A temporary vault holding a frozen canary, and the places a child of its own gets."""

    vault: Path
    home: Path
    config: Path
    scratch: Path
    probe: Path
    base: str
    before: Mapping[str, str]

    def start(
        self,
        server: "ModelServer",
        *flags: str,
        deep_failure: bool = False,
        slow_exit: bool = False,
    ) -> subprocess.Popen[bytes]:
        """``improve eval --canary`` confirmed and verbose, in a child with this world's places only.

        ``slow_exit`` makes the process take ``EXIT_DELAY_SECONDS`` to end once it asks to, as a
        busy machine or a slow terminal does: whatever a thread lets out in that time is seen.
        """
        (self.probe / "sitecustomize.py").write_text(SITECUSTOMIZE, encoding="utf-8")
        args = ["improve", "eval", "--topic", TOPIC, "--canary", "--confirm-usd", "50", "--json"]
        with (
            (self.probe / "stdout.txt").open("wb") as out,
            (self.probe / "stderr.txt").open("wb") as err,
        ):
            return subprocess.Popen(
                [*_knotica_command(), *args, "--verbose", *flags],
                stdout=out,
                stderr=err,
                env=self._environment(server, deep_failure, slow_exit),
            )

    def _environment(
        self, server: "ModelServer", deep_failure: bool, slow_exit: bool
    ) -> dict[str, str]:
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "KNOTICA_CONFIG": str(self.config),
            "TMPDIR": str(self.scratch),
            "TEMP": str(self.scratch),
            "TMP": str(self.scratch),
            "NO_COLOR": "1",
            "PYTHONUTF8": "1",
            "PYTHONPATH": str(self.probe),
            "ANTHROPIC_LOG": "debug",
            "ANTHROPIC_BASE_URL": server.address,
            "CLAUDE_CODE_OAUTH_TOKEN": DUMMY_CREDENTIAL,
            "PROBE_DIR": str(self.probe),
        }
        if deep_failure:
            env.update(PROBE_FAIL_MODULE="knotica.evals.judge", PROBE_FAIL_NAME="grade")
        if slow_exit:
            env["PROBE_EXIT_DELAY"] = str(EXIT_DELAY_SECONDS)
        return env

    def finish(self, child: subprocess.Popen[bytes], *, limit: int = RUN_LIMIT_SECONDS) -> "Run":
        """Wait for the child, failing the test, and killing the child, if it outlives ``limit``."""
        try:
            exit_code = child.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            threads = self._threads_of(child)
            child.kill()
            child.wait()
            pytest.fail(
                f"the act was still running {limit} s after it was started or interrupted:\n{threads}"
            )
        return Run(self, exit_code)

    def _threads_of(self, child: subprocess.Popen[bytes]) -> str:
        """Where each thread of a child that will not end is (frames only: no value of any variable)."""
        child.send_signal(signal.SIGUSR1)
        for _ in range(50):
            time.sleep(0.1)
            if (dumped := _read(self.probe / "threads.txt")).strip():
                return dumped
        return "(the child gave no stack)"


@dataclass(frozen=True)
class Run:
    """A child that has ended, and the places it could have left a word in."""

    world: World
    exit_code: int

    def processes(self) -> list[dict[str, Any]]:
        path = self.world.probe / "processes.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        return [json.loads(line) for line in lines]

    def processes_started(self) -> set[str]:
        return {Path(started["args"][0]).name for started in self.processes()}

    def record(self) -> dict[str, Any]:
        """The one record the child committed, parsed."""
        (committed,) = _records_committed(self.world.vault, self.world.base).values()
        return committed

    def shown(self) -> dict[str, Any]:
        """What the child printed, parsed: the act's own result."""
        return json.loads((self.world.probe / "stdout.txt").read_text(encoding="utf-8"))

    def billed_input_tokens(self) -> int:
        return sum(model["input_tokens"] for model in self.record()["tokens"].values())

    def outcomes(self) -> list[str]:
        """How each look of the one record ended: its own, or each repeat's."""
        record = self.record()
        return [look["outcome"] for look in record.get("runs", [record])]

    def leaks(self) -> list[str]:
        """Where a word of the set is, among everything the child let out or left behind."""
        world = self.world
        probe = world.probe
        texts = {
            "standard output": (probe / "stdout.txt").read_text(encoding="utf-8", errors="replace"),
            "standard error": (probe / "stderr.txt").read_text(encoding="utf-8", errors="replace"),
            "the log records": _read(probe / "log-records.txt"),
            "the processes started": json.dumps(self.processes()),
            "the commits": run_git(world.vault, "log", "-p", "--format=%B", f"{world.base}..HEAD"),
            **_files_written_since(world.vault, world.before),
            **_files_under("the temporary folder", world.scratch),
            **_files_under("the child's home", world.home),
        }
        return _words_in(texts)


@pytest.fixture
def world(
    vault: Path,
    vault_config: Path,
    isolated_home: Path,
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> World:
    """The vault and the places a child gets; no test's id holds a word, since a runner names the test it runs."""
    assert not any(word in request.node.nodeid.lower() for word in WORDS)
    scratch, probe = tmp_path / "scratch", tmp_path / "probe"
    scratch.mkdir()
    probe.mkdir()
    return World(
        vault=vault,
        home=isolated_home,
        config=vault_config,
        scratch=scratch,
        probe=probe,
        base=git_head_sha(vault),
        before=_snapshot(vault),
    )


@pytest.fixture
def vault(template_vault: Path) -> Path:
    """A topic with a frozen canary, the source record each question cites and wiki pages to retrieve."""
    write_canary(template_vault, QUESTIONS, topic=TOPIC)
    for question, source_word, page_word in zip(QUESTIONS, SOURCE_WORDS, PAGE_WORDS, strict=True):
        key = question.citation_key
        _put(
            template_vault / "sources" / TOPIC / f"{key}.md",
            f"# {key}\n\n{question.support}\n\nThe {source_word} record, kept in full.\n",
        )
        _put(
            template_vault / TOPIC / f"probe-page-{key}.md",
            f"---\ntype: concept\ntopic: {TOPIC}\ntitle: Probe {page_word}\n---\n\n"
            f"# Probe {page_word}\n\nThe {page_word} pattern reuses a routine across episodes.\n",
        )
    commit_all(template_vault, "freeze the canary and write its pages")
    return template_vault


# --- The server the child's client talks to ----------------------------------------------------------


class ModelServer:
    """The Messages API on the loopback interface, answering as ``mode`` says."""

    def __init__(self, mode: Mode) -> None:
        self.mode = mode
        self._held = threading.Event()
        self._release = threading.Event()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def __enter__(self) -> "ModelServer":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._release.set()
        self._server.shutdown()
        self._server.server_close()

    def wait_until_held(self, child: subprocess.Popen[bytes]) -> None:
        """Wait until a judge request is held: a worker's reply was then taken in and counted."""
        while not self._held.wait(timeout=0.5):
            assert child.poll() is None, "the act ended before a request was held"

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802 -- the http.server hook's own name
                body = self.rfile.read(int(self.headers.get("content-length", "0")))
                status, headers, payload = outer._reply(json.loads(body or b"{}"))
                data = json.dumps(payload).encode()
                self.send_response(status)
                for name, value in {"content-type": "application/json", **headers}.items():
                    self.send_header(name, value)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        return Handler

    def _reply(self, request: dict[str, Any]) -> tuple[int, dict[str, str], dict[str, Any]]:
        text = json.dumps(request, ensure_ascii=False)
        asked = next((q for q in QUESTIONS if q.question in text), QUESTIONS[0])
        judging = _JUDGE_MARKER in text
        match self.mode:
            case Mode.ERROR_500:
                failure = f"{ERROR_WORD} failure while handling: {asked.question}"
                return 500, {"retry-after-ms": "5"}, _error(failure)
            case Mode.OFF_FORMAT:
                return 200, {}, _message(f"The {OFF_FORMAT_WORD} reply, in prose and no format.")
            case Mode.CUT:
                return 200, {}, _message(f"a {CUT_WORD} start", stop_reason="max_tokens")
            case Mode.HOLD_JUDGE if judging:
                self._held.set()
                self._release.wait(timeout=HOLD_SECONDS)
                return 500, {}, _error("the server was stopped")
        reply = (
            {"reasoning": f"the {REASONING_WORD} answer", "score": 0.7}
            if judging
            else {"answer": f"A {ANSWER_WORD} answer.", "citations": [str(asked.citation_key)]}
        )
        return 200, {}, _message(json.dumps(reply))


def _error(message: str) -> dict[str, Any]:
    return {"type": "error", "error": {"type": "api_error", "message": message}}


def _message(text: str, *, stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_probe",
        "type": "message",
        "role": "assistant",
        "model": "probe",
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 100, "output_tokens": 20},
    }


# --- What the child is started with, and how its leavings are read -----------------------------------

#: Read by the child's interpreter before anything of knotica: root logging at its most verbose to
#: standard error and to a file, the arguments and added environment of every process the child
#: starts (never the environment it inherited), when asked a failure raised deep inside the scoring, and when asked a slow end.
SITECUSTOMIZE = r"""
import faulthandler, importlib.abc, importlib.util, json, logging, os, signal, subprocess, sys
_DIR = os.environ["PROBE_DIR"]
faulthandler.register(signal.SIGUSR1, file=open(os.path.join(_DIR, "threads.txt"), "w"), all_threads=True)


class _Keep(logging.Handler):
    def emit(self, record):
        try:
            text = self.format(record)
        except Exception:
            text = repr(record.msg)
        with open(os.path.join(_DIR, "log-records.txt"), "a", encoding="utf-8") as out:
            out.write(text + "\n")


logging.basicConfig(level=logging.DEBUG)
logging.getLogger().addHandler(_Keep(level=logging.DEBUG))
_AT_START = dict(os.environ)
_init = subprocess.Popen.__init__


def _note(args, env):
    listed = list(args) if isinstance(args, (list, tuple)) else [args]
    env = os.environ if env is None else env
    added = {str(k): str(v) for k, v in env.items() if _AT_START.get(str(k)) != str(v)}
    with open(os.path.join(_DIR, "processes.jsonl"), "a", encoding="utf-8") as out:
        out.write(json.dumps({"args": [str(a) for a in listed], "env": added}) + "\n")


def _recording(self, args, *rest, **options):
    _note(args, options.get("env"))
    _init(self, args, *rest, **options)


subprocess.Popen.__init__ = _recording
_system = os.system
os.system = lambda command: (_note([command], None), _system(command))[1]
for _name in ("posix_spawn", "posix_spawnp"):
    if hasattr(os, _name):
        _spawn = getattr(os, _name)
        setattr(os, _name, lambda path, argv, env, *a, _s=_spawn, **k: (_note(argv, env), _s(path, argv, env, *a, **k))[1])

_EXIT_DELAY = float(os.environ.get("PROBE_EXIT_DELAY", "0"))
if _EXIT_DELAY:
    import time
    _really_exit = os._exit
    os._exit = lambda status: (time.sleep(_EXIT_DELAY), _really_exit(status))[1]

_FAIL_MODULE = os.environ.get("PROBE_FAIL_MODULE")


class _FailAfterImport(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name != _FAIL_MODULE:
            return None
        sys.meta_path.remove(self)
        spec = importlib.util.find_spec(name)
        loader = spec.loader
        execute = loader.exec_module

        def exec_module(module):
            execute(module)

            def failing(*args, **kwargs):
                raise RuntimeError("deep failure holding " + repr(args) + repr(kwargs))

            setattr(module, os.environ["PROBE_FAIL_NAME"], failing)

        loader.exec_module = exec_module
        return spec


if _FAIL_MODULE:
    sys.meta_path.insert(0, _FailAfterImport())
"""


def _knotica_command() -> list[str]:
    """The installed ``knotica`` entry point, or the interpreter running it."""
    console = Path(sys.executable).with_name("knotica")
    if console.exists():
        return [str(console)]
    return [sys.executable, "-c", "import sys; from knotica.cli import main; sys.exit(main())"]


def _put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def _snapshot(root: Path) -> dict[str, str]:
    """Every file under ``root`` by path and digest.

    Git's object store is left out (compressed: the commits are read through ``git``), and so is
    its index, which lists the names of every file the vault holds, the pages' and the records' own.
    """
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
        and not path.is_symlink()
        and not path.relative_to(root).as_posix().startswith((".git/objects", ".git/index"))
    }


def _files_written_since(root: Path, before: Mapping[str, str]) -> dict[str, str]:
    """The text, by name, of each file under ``root`` that is new or changed since ``before``."""
    now = _snapshot(root)
    return {
        f"the file {name}": f"{name}\n{_read(root / name)}"
        for name, digest in now.items()
        if before.get(name) != digest
    }


def _files_under(label: str, folder: Path) -> dict[str, str]:
    """The text, by name, of every file under ``folder``, with its path: a name can leak as well."""
    return {
        f"{label}: {path.relative_to(folder)}": f"{path.relative_to(folder)}\n{_read(path)}"
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def _words_in(texts: Mapping[str, str]) -> list[str]:
    """``<where> holds <word>`` for each place a word of the set is found."""
    return [
        f"{where} holds {word}"
        for where, text in texts.items()
        for word in WORDS
        if word in text.lower()
    ]


# --- What the acts commit, in this process -----------------------------------------------------------


@dataclass(frozen=True)
class Acted:
    """A vault after a scored look, an unscored look and a measurement."""

    vault: Path
    base: str
    before: Mapping[str, str]


@pytest.fixture
def acted(vault: Path) -> Acted:
    base, before = git_head_sha(vault), _snapshot(vault)
    recorded(look(vault, Scripted()))
    recorded(look(vault, Scripted(worker="crash")))
    measure(vault, Scripted(), 2)
    return Acted(vault, base, before)


def _records_committed(vault: Path, base: str) -> dict[str, Any]:
    """Every reading and measurement committed since ``base``, by path, parsed."""
    names = run_git(vault, "diff", "--name-only", base, "HEAD").split()
    folders = (f"{TOPIC}/{READINGS_FOLDER}/", f"{TOPIC}/{MEASUREMENTS_FOLDER}/")
    return {
        name: json.loads(run_git(vault, "show", f"HEAD:{name}"))
        for name in names
        if name.startswith(folders)
    }


def _strings_of(value: Any) -> Iterator[str]:
    match value:
        case str():
            yield value
        case dict():
            for name, item in value.items():
                yield name
                yield from _strings_of(item)
        case list():
            for item in value:
                yield from _strings_of(item)
