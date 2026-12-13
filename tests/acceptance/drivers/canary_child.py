"""Run a canary act in a process of its own, with the model SDK's real client and debug logging.

The child is the installed ``knotica`` command with the test's isolated home and
configuration. Before the child starts (so before the SDK is imported), its environment
sets ``ANTHROPIC_LOG=debug`` and points the SDK's base address at a server in this process
that answers on the loopback interface in the shape of the Messages API, so the SDK's own
client, ``httpx`` and ``httpcore`` carry every request. A ``sitecustomize`` module on the
child's path adds one handler at the root logger that keeps every record it is handed, and
records, for every process the child starts, its arguments and the environment variables
whose value differs from the child's own environment as it started (never the inherited
rest, which may hold real credentials). Nothing leaves the machine and nothing bills.

Modes of the server: ``answer`` answers every request (one judge sample of one question is
unusable text); ``fail`` refuses every request with an error message holding the question it
was asked; ``hold`` keeps the first request waiting until ``release`` is called.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from drivers.diagnostics import child_environment, knotica_command
from drivers.entry_points import TOPIC

SITECUSTOMIZE = """
import json, logging, os, subprocess
_DIR = os.environ["KNOTICA_ACCEPTANCE_PROBE_DIR"]

class _Keep(logging.Handler):
    def emit(self, record):
        try:
            text = self.format(record)
        except Exception:
            text = repr(record.msg)
        with open(os.path.join(_DIR, "log-records.txt"), "a", encoding="utf-8") as out:
            out.write(text + "\\n")

logging.getLogger().addHandler(_Keep(level=logging.DEBUG))
_init = subprocess.Popen.__init__
# The environment the child started with. It may hold real credentials of whoever runs the
# suite, so it is never written: a started process's environment is recorded only where it
# differs from this, which is all an act could have put there.
_AT_START = dict(os.environ)

def _recording(self, args, *rest, **options):
    listed = list(args) if isinstance(args, (list, tuple)) else [args]
    env = options.get("env")
    env = os.environ if env is None else env
    added = {str(k): str(v) for k, v in env.items() if _AT_START.get(str(k)) != str(v)}
    with open(os.path.join(_DIR, "processes.jsonl"), "a", encoding="utf-8") as out:
        out.write(json.dumps({"args": [str(a) for a in listed], "env": added}) + "\\n")
    _init(self, args, *rest, **options)

subprocess.Popen.__init__ = _recording
"""


@dataclass
class ChildRun:
    exit_code: int
    stdout: str
    stderr: str
    log_records: str
    processes: list[dict[str, Any]]

    def everything(self) -> str:
        return "\n".join([self.stdout, self.stderr, self.log_records])


class ModelServer:
    """A loopback server answering the Messages API for scripted canary questions."""

    def __init__(self, questions: Sequence[str], mode: str) -> None:
        self.questions = list(questions)
        self.mode = mode
        self.first_request = threading.Event()
        self._release = threading.Event()
        self._unusable_given = False
        self._lock = threading.Lock()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def __enter__(self) -> ModelServer:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._release.set()
        self._server.shutdown()
        self._server.server_close()

    def release(self) -> None:
        self._release.set()

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802 - the http.server hook's own name
                body = self.rfile.read(int(self.headers.get("content-length", "0")))
                status, payload = outer._reply(json.loads(body or b"{}"))
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        return Handler

    def _reply(self, request: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        text = json.dumps(request, ensure_ascii=False)
        asked = next((q for q in self.questions if q in text), "an unknown question")
        self.first_request.set()
        if self.mode == "hold":
            self._release.wait(timeout=60)
            return 500, _error("the server was stopped")
        if self.mode == "fail":
            return 400, _error(f"cannot handle the question: {asked}")
        index = self.questions.index(asked) if asked in self.questions else 0
        if "impartial grader" in text:
            with self._lock:
                unusable = index == 0 and not self._unusable_given
                self._unusable_given = self._unusable_given or unusable
            reply = "no grade here" if unusable else json.dumps({"reasoning": "ok", "score": 0.7})
        else:
            reply = json.dumps(
                {"answer": f"zqreply{index} is the answer.", "citations": ["wang2024awm"]}
            )
        return 200, _message(str(request.get("model", "")), reply)


def _error(message: str) -> dict[str, Any]:
    return {"type": "error", "error": {"type": "invalid_request_error", "message": message}}


def _message(model: str, text: str) -> dict[str, Any]:
    return {
        "id": "msg_acceptance",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 100, "output_tokens": 20},
    }


def start_canary_evaluation(
    server: ModelServer, workdir: Path, *flags: str
) -> subprocess.Popen[str]:
    """Start ``improve eval --canary`` confirmed, with ``--verbose``, as a child process."""
    probe = workdir / "probe"
    probe.mkdir(parents=True, exist_ok=True)
    (probe / "sitecustomize.py").write_text(SITECUSTOMIZE, encoding="utf-8")
    env = child_environment(workdir)
    env.pop("ANTHROPIC_API_KEY", None)
    env.update(
        {
            "ANTHROPIC_LOG": "debug",
            "ANTHROPIC_BASE_URL": server.address,
            "CLAUDE_CODE_OAUTH_TOKEN": "offline-placeholder",
            "KNOTICA_ACCEPTANCE_PROBE_DIR": str(probe),
            "PYTHONPATH": os.pathsep.join([str(probe), env.get("PYTHONPATH", "")]),
        }
    )
    args = ["improve", "eval", "--topic", TOPIC, "--canary", "--confirm-usd", "50", "--json"]
    return subprocess.Popen(
        [*knotica_command(), *args, "--verbose", *flags],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="backslashreplace",
        env=env,
    )


def finish(child: subprocess.Popen[str], workdir: Path) -> ChildRun:
    stdout, stderr = child.communicate(timeout=300)
    probe = workdir / "probe"
    records = probe / "log-records.txt"
    processes = probe / "processes.jsonl"
    return ChildRun(
        child.returncode,
        stdout,
        stderr,
        records.read_text(encoding="utf-8") if records.exists() else "",
        [json.loads(line) for line in processes.read_text(encoding="utf-8").splitlines()]
        if processes.exists()
        else [],
    )
