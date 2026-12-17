"""The daemon's environment bootstrap: ``~/.config/knotica/.env`` -> process env.

launchd/systemd start the loop daemon with a near-empty environment while the
eval-LLM credential is process-environment-only by contract. The daemon entry
therefore loads the canonical config-dir ``.env`` into unset environment keys
before supervision starts. These tests pin that contract: setdefault semantics
(a real exported variable always wins), the minimal dotenv grammar, silence on
a missing file, and the entry point actually bootstrapping before it
supervises.

The same entry point makes the daemon not outlive its code: it takes the code's
fingerprint first, and the supervised loop ends the process with the status
the installed unit restarts when the same changed fingerprint is read at the
top of two cycles in a row (never inside a tick).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import pytest

from knotica.core.autonomy import On
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.service import manager
from knotica.service.__main__ import bootstrap_environment, main


def _write(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def test_unset_keys_are_loaded_from_the_config_dotenv(tmp_path: Path) -> None:
    dotenv = _write(tmp_path / ".env", "CLAUDE_CODE_OAUTH_TOKEN=tok-abc\n")
    env: dict[str, str] = {}

    bootstrap_environment(dotenv, environ=env)

    assert env == {"CLAUDE_CODE_OAUTH_TOKEN": "tok-abc"}


def test_an_already_set_variable_is_never_overridden(tmp_path: Path) -> None:
    dotenv = _write(tmp_path / ".env", "KNOTICA_YOUCOM_API_KEY=from-file\n")
    env = {"KNOTICA_YOUCOM_API_KEY": "from-real-environment"}

    bootstrap_environment(dotenv, environ=env)

    assert env["KNOTICA_YOUCOM_API_KEY"] == "from-real-environment", (
        "a genuinely exported variable must always win over the .env fallback"
    )


def test_comments_blanks_export_prefix_and_quotes_follow_the_dotenv_grammar(
    tmp_path: Path,
) -> None:
    dotenv = _write(
        tmp_path / ".env",
        "# comment line\n"
        "\n"
        "export QUOTED='single'\n"
        'DOUBLE="double"\n'
        "not a key-value line\n"
        "EMPTY=\n",
    )
    env: dict[str, str] = {}

    bootstrap_environment(dotenv, environ=env)

    assert env == {"QUOTED": "single", "DOUBLE": "double"}, (
        "comments, blanks, non-assignments, and empty values are skipped; the "
        "export prefix and surrounding quotes are stripped"
    )


def test_a_missing_dotenv_file_is_a_silent_no_op(tmp_path: Path) -> None:
    env: dict[str, str] = {"PRESENT": "untouched"}

    bootstrap_environment(tmp_path / "does-not-exist.env", environ=env)

    assert env == {"PRESENT": "untouched"}


def test_main_bootstraps_the_environment_before_supervising(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        "knotica.service.__main__.bootstrap_environment",
        lambda *a, **k: calls.append("bootstrap"),
    )
    monkeypatch.setattr(
        "knotica.service.__main__.supervise",
        lambda *a, **k: calls.append("supervise"),
    )

    main()

    assert calls == ["bootstrap", "supervise"], (
        "the daemon must load the config-dir .env before supervision starts"
    )


def test_main_takes_the_code_fingerprint_first_and_hands_it_to_supervision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[object] = []
    monkeypatch.setattr(
        "knotica.service.__main__.current_code_fingerprint",
        lambda: calls.append("fingerprint") or "the-start",
    )
    monkeypatch.setattr(
        "knotica.service.__main__._configure_logging", lambda: calls.append("logging")
    )
    monkeypatch.setattr(
        "knotica.service.__main__.bootstrap_environment", lambda *a, **k: calls.append("bootstrap")
    )
    monkeypatch.setattr(
        "knotica.service.__main__.supervise", lambda **k: calls.append(("supervise", k))
    )

    main()

    assert calls == ["fingerprint", "logging", "bootstrap", ("supervise", {"started": "the-start"})]


def test_main_lets_the_end_for_changed_code_reach_the_process_with_its_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def ends_for_changed_code(**_seams: object) -> None:
        raise SystemExit(75)

    monkeypatch.setattr("knotica.service.__main__.bootstrap_environment", lambda *a, **k: None)
    monkeypatch.setattr("knotica.service.__main__.supervise", ends_for_changed_code)

    with pytest.raises(SystemExit) as ended:
        main()

    assert ended.value.code == 75


STARTED = "s" * 64
CHANGED = "c" * 64
CHANGED_AGAIN = "d" * 64
TOPIC_ON = manager.ConfiguredTopic("main", Path("/a/vault"), "a-topic", On())


@pytest.fixture
def one_topic_switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """The daemon sees one topic reading ``on``, so a cycle's tick is the only thing it does."""
    monkeypatch.setattr(manager, "configured_topics", lambda _config_path=None: (TOPIC_ON,))


def _fingerprints(*readings: str | None) -> Callable[[], str | None]:
    """A fingerprint source answering ``readings`` in turn; one past the end fails the test."""
    remaining = list(readings)

    def read() -> str | None:
        assert remaining, f"the code's fingerprint was read more than {len(readings)} times"
        return remaining.pop(0)

    return read


def _run(*, cycles: int, **seams: object) -> tuple[int, object]:
    """The ticks a bounded daemon gave and how it ended (``None``: it ran its cycles out)."""
    ticks: list[str] = []
    try:
        manager.supervise(
            run_topic=lambda _root, topic: ticks.append(topic),
            sleep=lambda _seconds: None,
            max_cycles=cycles,
            **seams,  # type: ignore[arg-type]
        )
    except SystemExit as ended:
        return len(ticks), ended.code
    return len(ticks), None


@pytest.mark.usefixtures("one_topic_switched_on")
@pytest.mark.parametrize(
    "cycle_tops",
    [
        pytest.param([STARTED, STARTED, STARTED, STARTED], id="equal"),
        pytest.param([STARTED, CHANGED, STARTED, STARTED], id="one-differing-cycle"),
        pytest.param([STARTED, CHANGED, CHANGED_AGAIN, STARTED], id="two-different-in-a-row"),
        pytest.param([STARTED, None, None, STARTED], id="unreadable"),
    ],
)
def test_supervise_keeps_running_unless_one_changed_fingerprint_is_seen_twice_in_a_row(
    cycle_tops: list[str | None],
) -> None:
    ticks, ended = _run(cycles=4, fingerprint=_fingerprints(STARTED, *cycle_tops))

    assert ended is None
    assert ticks == 4


@pytest.mark.usefixtures("one_topic_switched_on")
def test_supervise_ends_with_75_and_one_line_naming_both_fingerprints_at_a_cycles_top(
    capsys: pytest.CaptureFixture[str],
) -> None:
    ticks, ended = _run(cycles=5, fingerprint=_fingerprints(STARTED, STARTED, CHANGED, CHANGED))

    assert ended == 75
    assert ticks == 2, "the process ended inside a cycle or one cycle late"
    (line,) = capsys.readouterr().err.strip().splitlines()
    assert "s" * 12 in line and "c" * 12 in line
    assert "s" * 13 not in line and "c" * 13 not in line


@pytest.mark.usefixtures("one_topic_switched_on")
def test_supervise_probes_only_at_the_top_of_a_cycle_and_never_inside_a_tick() -> None:
    events: list[str] = []
    readings = _fingerprints(STARTED, CHANGED, CHANGED)

    def probe() -> str | None:
        events.append("probe")
        return readings()

    with pytest.raises(SystemExit):
        manager.supervise(
            run_topic=lambda _root, _topic: events.append("tick"),
            sleep=lambda _seconds: None,
            max_cycles=5,
            fingerprint=probe,
        )

    # The start's reading, then one per cycle's top; the second top ends it before its tick.
    assert events == ["probe", "probe", "tick", "probe"]


@pytest.mark.usefixtures("one_topic_switched_on")
def test_supervise_given_its_start_takes_no_reading_of_its_own_at_entry() -> None:
    ticks, ended = _run(cycles=5, fingerprint=_fingerprints(CHANGED, CHANGED), started=STARTED)

    assert ended == 75
    assert ticks == 1


@pytest.mark.usefixtures("one_topic_switched_on")
def test_supervise_started_on_an_unreadable_tree_takes_the_first_reading_it_can_as_its_start() -> (
    None
):
    ticks, ended = _run(
        cycles=6, fingerprint=_fingerprints(None, STARTED, STARTED, CHANGED, CHANGED)
    )

    assert ended == 75
    assert ticks == 3


@pytest.mark.parametrize("platform_name", ["launchd", "systemd"])
def test_the_installed_unit_restarts_a_daemon_that_ends_with_75(platform_name: str) -> None:
    spec = manager.ServiceSpec(vault_name="main", vault_path=Path("/vault"))
    unit = manager.detect_platform(platform_name).render_unit(spec, home=Path("/home"))

    if platform_name == "launchd":
        assert re.search(r"<key>KeepAlive</key>\s*<true/>", unit)
    else:
        assert re.search(r"^Restart=(always|on-failure)$", unit, re.M)
        assert "RestartPreventExitStatus" not in unit


# ---------------------------------------------------------------------------
# A refusal in one topic's tick is a line and a skipped topic, never the end of the daemon
# ---------------------------------------------------------------------------

TOPICS_ON = (
    manager.ConfiguredTopic("main", Path("/a/vault"), "refused-topic", On()),
    manager.ConfiguredTopic("other", Path("/b/vault"), "worked-topic", On()),
)


def test_supervise_skips_a_topic_whose_tick_is_refused_says_why_once_and_works_the_next(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(manager, "configured_topics", lambda _config_path=None: TOPICS_ON)
    ticked: list[str] = []

    def tick(_root: Path, topic: str) -> None:
        if topic == "refused-topic":
            raise KnoticaError(ErrorCode.WRITER_FLOOR, "the vault needs a newer build")
        ticked.append(topic)

    manager.supervise(run_topic=tick, sleep=lambda _seconds: None, max_cycles=2)

    assert ticked == ["worked-topic"] * 2, "the cycle goes on to the next topic, every cycle"
    lines = capsys.readouterr().err.strip().splitlines()
    assert len(lines) == 2, "one line per refused tick"
    assert all(
        word in lines[0] for word in ("main", "refused-topic", "WRITER_FLOOR", "newer build")
    ), lines[0]
    assert "worked-topic" not in lines[0]


def test_supervise_does_not_swallow_an_error_that_is_not_knoticas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(manager, "configured_topics", lambda _config_path=None: TOPICS_ON)

    def tick(_root: Path, _topic: str) -> None:
        raise RuntimeError("a defect")

    with pytest.raises(RuntimeError):
        manager.supervise(run_topic=tick, sleep=lambda _seconds: None, max_cycles=1)
