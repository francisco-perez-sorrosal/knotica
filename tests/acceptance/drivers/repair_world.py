"""Build the states a repair starts from, through surfaces that exist, and read the vault after it.

Bound at the base. A topic gets a prompt of its own, a frozen golden set of ``QUESTIONS``
questions, a noise measurement of nine repeats, and the band and baseline that measurement
gives: a spread of ``SPREAD`` and a baseline of nine runs. Then a commit damages the prompt. All
of it goes through the command line and plain git, over the stand-ins of
``drivers.repair_models``, so nothing bills.

A prompt is known by its mark, one word that stands in its text and nowhere else.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import cast

from drivers.entry_points import TOPIC
from drivers.evaluations import (
    TOPIC_FOLDER,
    CliRun,
    command_text,
    file_at_head,
    golden_questions,
    head,
    loop_state,
    run_knotica,
)
from drivers.repair_models import GOOD, Grade, Readers, Reading
from drivers.scripted_models import ScriptedModels
from support.vault import run_git

PROMPT_FILE = f"{TOPIC_FOLDER}/prompts/query.md"
GOLDEN_FILE = f"{TOPIC_FOLDER}/datasets/golden.jsonl"
SHOWN_PAGE = f"{TOPIC}/agent-workflow-memory.md"

#: Where an ordinary evaluation keeps its answers for the next one, in the temporary folder.
STORED_ANSWERS = "knotica-eval-cache"

QUESTIONS = 5
SPREAD = 0.0012
BASELINE_RUNS = 9

#: The question whose grade moved while the noise was measured; the others never moved.
RESTLESS = QUESTIONS - 1

#: What one grade weighs in a topic's score: the weight of the answers, and of accuracy in one.
_WEIGHT_OF_ONE_GRADE = 0.85 * 0.7 / QUESTIONS
_RESTLESS_STEP = SPREAD / _WEIGHT_OF_ONE_GRADE
RESTLESS_LOWEST = Grade(GOOD.accuracy - _RESTLESS_STEP)

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

HEALTHY, DAMAGED = "zqhealthy", "zqdamaged"

#: Words that stand in every prompt here and in a reference answer as well.
SHARED_WORDS = "answer only from the pages of this wiki and from nothing else"
WEB_ADDRESS = "https://example.org/how-to-cite"
TOOL = "`read_page`"

_STEPS = f"""# How to answer from this wiki

Call `query` with the topic and the question. To look around, `search` and then
{TOOL} each page worth reading. Please {SHARED_WORDS}.
Every claim carries a citation, written as {WEB_ADDRESS} explains.
Say plainly when the wiki has no answer, and ask before you add to it.
Be down-to-earth, well-ordered, clear-cut, first-hand.
"""

#: How many words every prompt has, unless a scenario asks for another length.
PROMPT_WORDS = 100


def words(count: int, stem: str) -> str:
    """``count`` words, no two alike, that stand in no other text."""
    return " ".join(f"{stem}{number}" for number in range(count))


def prompt(mark: str, more: str = "", *, length: int = PROMPT_WORDS) -> str:
    """A whole prompt known by ``mark``: every tool and link of the others, ``length`` words
    long, with ``more`` after them."""
    known = f"{_STEPS}\nThis is the text called {mark}."
    padding = length - len(known.split())
    assert padding >= 0, f"no prompt here is shorter than {length - padding} words"
    return f"{known}\n{words(padding, 'plain')}\n{more}\n".strip() + "\n"


def shortest_and_longest(text: str) -> list[set[int]]:
    """0.8 and 1.5 times the length of ``text`` in words, for words that stand between spaces and
    for words that are runs of letters or digits. The prompts here come to whole numbers."""
    lengths = (len(text.split()), len(re.findall(r"[^\W_]+", text)))
    assert all(length % 10 == 0 for length in lengths), lengths
    return [{length * 8 // 10, length * 15 // 10} for length in lengths]


# ---------------------------------------------------------------------------
# The topic
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Golden:
    """One golden record's own texts, and the pages its reference answer names."""

    reference: str
    corrected: str | None = None
    pages: tuple[str, ...] = ("agent-workflow-memory",)


#: What each question's record is there for.
CORRECTED, PAGE_NEVER_SEEN, NAMES_NO_PAGE = 1, 2, 3


def reference(number: int) -> str:
    return f"zqreference{number} {words(12, f'known{number}x')}"


CORRECTED_ANSWER = f"zqcorrected {words(12, 'mended')}"

GOLDEN = (
    Golden(f"{reference(0)} {SHARED_WORDS}"),
    Golden(reference(CORRECTED), corrected=CORRECTED_ANSWER),
    Golden(reference(PAGE_NEVER_SEEN), pages=("a-page-nobody-wrote",)),
    Golden(reference(NAMES_NO_PAGE), pages=()),
    Golden(reference(RESTLESS)),
)

#: References so long that one reading at its worst costs about 8 dollars.
LONG_GOLDEN = tuple(
    Golden(f"{reference(number)} " + "much " * 50_000) for number in range(QUESTIONS)
)


@dataclass(frozen=True)
class World:
    """A topic with a band and a baseline, and the commit a repair would start from."""

    vault: Path
    questions: list[str]
    baseline: float
    fingerprint: str
    start: str
    system_text: str  # what the worker was given with the healthy prompt in use

    def given_with(self, text: str) -> str:
        """What a worker is given when the prompt in use is exactly ``text``."""
        healthy = prompt(HEALTHY).strip()
        assert healthy in self.system_text, "the worker was not given the prompt in use, whole"
        return self.system_text.replace(healthy, text.strip())


def measured_topic(vault: Path, kept: Path, records: Sequence[Golden] = GOLDEN) -> World:
    """The topic with its healthy prompt in use, its noise measured and its band adopted.

    Measuring takes nine evaluations, so the vault as they left it is kept under ``kept``, one
    folder for each golden set, and copied from there the next time. ``kept`` is the folder the
    whole run uses for its temporary files, so the answers an ordinary evaluation stored there
    are dropped: a scenario starts with none.
    """
    shutil.rmtree(kept / STORED_ANSWERS, ignore_errors=True)
    digest = hashlib.sha256(repr(tuple(records)).encode("utf-8")).hexdigest()[:16]
    done = kept / f"measured-topic-{digest}"
    if not done.is_dir():
        system_text = _measure(vault, records)
        making = kept / f"making-{digest}"
        shutil.copytree(vault, making / "vault")
        (making / "system.txt").write_text(system_text, encoding="utf-8")
        making.rename(done)
    shutil.rmtree(vault)
    shutil.copytree(done / "vault", vault)
    state = loop_state(vault)
    return World(
        vault=vault,
        questions=golden_questions(QUESTIONS),
        baseline=state["baseline_scalar"],
        fingerprint=state["baseline_harness_version"],
        start=head(vault),
        system_text=(done / "system.txt").read_text(encoding="utf-8"),
    )


def fallen_topic(vault: Path, kept: Path, records: Sequence[Golden] = GOLDEN) -> World:
    """The measured topic after one commit put the damaged prompt into use."""
    world = measured_topic(vault, kept, records)
    return replace(world, start=commit_file(vault, PROMPT_FILE, prompt(DAMAGED)))


def _measure(vault: Path, records: Sequence[Golden]) -> str:
    questions = golden_questions(QUESTIONS)
    commit_file(vault, PROMPT_FILE, prompt(HEALTHY))
    _commit_golden_set(vault, questions, records)
    readers = Readers(questions, {HEALTHY: _nine_readings()})
    repeats = ("--repeats", str(BASELINE_RUNS), "--confirm-usd", "100")
    measured = command(readers, "improve", "eval", "--topic", TOPIC, "--json", *repeats)
    adopt = ("--adopt-band", str(measured.json()["measurement_id"]), "--baseline-from", "mean")
    command(readers, "improve", "loop", "--topic", TOPIC, "--vault", str(vault), *adopt)
    state = loop_state(vault)
    assert math.isclose(state["band"]["spread"], SPREAD, rel_tol=1e-6), state["band"]
    assert state["baseline_runs"] == BASELINE_RUNS, state
    return readers.given[HEALTHY]


def _nine_readings() -> list[Reading]:
    steps = [0.0] + [_RESTLESS_STEP, -_RESTLESS_STEP] * 4
    return [{RESTLESS: Grade(GOOD.accuracy + step)} for step in steps]


def command(readers: Readers, *args: str) -> CliRun:
    """One ``knotica`` command over the stand-ins, which must succeed."""
    run = run_knotica(cast(ScriptedModels, readers), *args)
    assert run.exit_code == 0, command_text(run)
    return run


def a_pass_of_the_loop(world: World, readers: Readers) -> None:
    """One pass asked for on the command line, which finds the fall and repairs nothing."""
    flags = ("--vault", str(world.vault), "--once", "--no-arena")
    models = cast(ScriptedModels, readers)
    run = run_knotica(models, "improve", "loop", "--topic", TOPIC, *flags)
    assert "regressed" in run.stdout, command_text(run)


def moved(question: int, by: float) -> Reading:
    """A reading whose score differs from the baseline by ``by``, all of it on one question."""
    return {question: Grade(GOOD.accuracy + by / _WEIGHT_OF_ONE_GRADE)}


def _commit_golden_set(vault: Path, questions: Sequence[str], records: Sequence[Golden]) -> None:
    from knotica.core.records import QARecord

    lines = [
        QARecord(
            id=f"golden-{number:04d}",
            topic=TOPIC,
            created="2026-12-07",
            query=question,
            pages_used=record.pages,
            answer=record.reference,
            citations=("wang2024awm",),
            verdict="good" if record.corrected is None else "corrected",
            corrected_answer=record.corrected,
            source="curate_example",
            model="test-worker-snapshot-00000000",
        ).to_json_line()
        + "\n"
        for number, (question, record) in enumerate(zip(questions, records, strict=True))
    ]
    text = "".join(lines)
    manifest = {
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "version": "2026-12-07",
        "source": "synthetic",
        "split": "held_out",
        "size": len(lines),
    }
    commit_file(vault, GOLDEN_FILE, text)
    commit_file(vault, f"{TOPIC_FOLDER}/datasets/MANIFEST.json", json.dumps(manifest))


def commit_file(vault: Path, path: str, text: str) -> str:
    target = vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    run_git(vault, "add", "--", path)
    run_git(vault, "commit", "-q", "-m", f"write {path}")
    return head(vault)


# ---------------------------------------------------------------------------
# The vault, read from the outside
# ---------------------------------------------------------------------------


def prompt_in_use(vault: Path) -> str | None:
    return file_at_head(vault, PROMPT_FILE)


def what_a_repair_is_judged_by(vault: Path) -> dict[str, object]:
    """The stored baseline and band, and the golden set."""
    state = loop_state(vault)
    kept = {key: value for key, value in state.items() if key.startswith(("baseline", "band"))}
    return kept | {"golden": file_at_head(vault, GOLDEN_FILE)}
