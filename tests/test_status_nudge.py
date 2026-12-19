"""The SessionStart ``status --nudge`` renderer leads with the active KB.

Also covers the switch to ``view="attention"``: both ``knotica home`` and
``knotica status --nudge`` must request the cheap cross-topic view rather
than the default ``"summary"`` (asserted at the seam -- the ``view`` kwarg
reaching ``gather_wiki_status`` -- not from prose), and ``render_nudge``
must render correctly from the attention payload's actual shape rather
than ``summary``'s.

Both callers pass ``view="attention"`` now, and ``render_nudge`` carries
no drifted-notes clause at all: the attention payload never computes
``totals.notes.drifted`` (anchor resolution is the cost dec-092's cheap
view refuses), so the clause was dead code documenting a signal the nudge
could not deliver -- its absence is pinned below.
"""

from __future__ import annotations

import argparse
import io
from pathlib import Path
from typing import Any

import pytest

from knotica.cli import home as home_module
from knotica.cli import status as status_module
from knotica.cli.common import EXIT_SUCCESS, Console
from knotica.cli.status import render_nudge
from knotica.core.attention_signals import Signal, SignalKind, render_signals
from knotica.core.config import ConfigDiagnosis, ConfigState, ResolvedVault


def _console() -> tuple[Console, io.StringIO]:
    out = io.StringIO()
    return Console(quiet=False, verbose=False, use_color=False, out=out, err=io.StringIO()), out


def test_nudge_leads_with_the_active_kb_line() -> None:
    console, out = _console()
    payload = {
        "topics": [
            {
                "topic": "agentic-systems",
                "suggestions": {"pending": 0, "refused_awaiting_rework": 0},
                "compile_ready": False,
            }
        ],
        "totals": {"notes": {"total": 0, "drifted": 0}},
    }

    render_nudge(console, payload, ResolvedVault(name="main", path=Path("/data/knotica")))

    lines = out.getvalue().splitlines()
    assert lines[0] == "Active KB: main (/data/knotica)"
    assert "This vault covers topics: agentic-systems" in out.getvalue()


def test_nudge_states_the_active_kb_even_with_no_topics() -> None:
    console, out = _console()

    render_nudge(
        console,
        {"topics": [], "totals": {"notes": {"total": 0, "drifted": 0}}},
        ResolvedVault(name="research", path=Path("/kb/research")),
    )

    assert out.getvalue().strip() == "Active KB: research (/kb/research)"


# ---------------------------------------------------------------------------
# No drifted-notes clause: the nudge renders only signals its view computes
# ---------------------------------------------------------------------------


def _payload_with(*, drifted: int) -> dict[str, object]:
    return {
        "topics": [
            {
                "topic": "agentic-systems",
                "suggestions": {"pending": 0, "refused_awaiting_rework": 0},
                "compile_ready": False,
            }
        ],
        "totals": {"notes": {"total": drifted + 3, "drifted": drifted}},
    }


def test_nudge_never_renders_a_drifted_notes_line() -> None:
    """The clause was deleted, not made conditional -- pin the deletion.

    The attention view never computes ``totals.notes.drifted``, so a clause
    reading it could only fire on a ``summary``-shaped payload no caller sends;
    a stale summary payload carrying the key must render nothing for it.
    """
    console, out = _console()

    render_nudge(
        console, _payload_with(drifted=2), ResolvedVault(name="main", path=Path("/data/knotica"))
    )

    assert "drifted" not in out.getvalue()


def test_nudge_says_nothing_when_there_is_nothing_to_say() -> None:
    """The nudge's contract: it prints nothing when there is nothing to say."""
    console, out = _console()

    render_nudge(
        console, _payload_with(drifted=0), ResolvedVault(name="main", path=Path("/data/knotica"))
    )

    assert "Needs attention" not in out.getvalue(), (
        "with zero pending/refused/compile-ready signals, the attention line must not appear at all"
    )


def _has_line_with(output: str, *substrings: str) -> bool:
    """Whether any single line of ``output`` contains every one of ``substrings``.

    Case-insensitive and line-scoped rather than a whole-blob substring check,
    so a match actually pins one rendered line rather than two unrelated
    fragments landing on different lines by coincidence.
    """
    return any(all(s.lower() in line.lower() for s in substrings) for line in output.splitlines())


def _signals(**counts: int) -> list[dict[str, object]]:
    """A topic's ``signals`` as the server answers them; each kind is named, a zero is no row."""
    return render_signals(
        [Signal(SignalKind(kind), count) for kind, count in counts.items() if count]
    )


def _attention_payload(
    *,
    pending: int = 0,
    refused: int = 0,
    compile_ready: bool = False,
    runner_alive: bool = False,
    last_lint: dict[str, Any] | None = None,
    drift: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A ``view="attention"`` payload shaped like ``core.status._attention_status``'s real return.

    One topic carries every requested count, both in its raw fields and as the
    ``signals`` the server raises for them; ``totals`` is kept consistent with
    it. ``render_nudge`` reads the rows' ``signals`` alone, so the raw fields
    and ``totals`` only keep the fixture shaped like the real payload.
    """
    topic_row = {
        "topic": "agentic-systems",
        "suggestions": {"pending": pending, "refused_awaiting_rework": refused},
        "compile_ready": compile_ready,
        "runner": {"alive": runner_alive},
        "signals": _signals(
            refused_rework=refused,
            pending_suggestions=pending,
            compile_ready=int(compile_ready),
            runner_active=int(runner_alive),
        ),
    }
    return {
        "schema_version": 1,
        "vault_name": "main",
        "topics": [topic_row],
        "totals": {
            "topics": 1,
            "pending": pending,
            "refused_awaiting_rework": refused,
            "compile_ready": 1 if compile_ready else 0,
            "runners_alive": 1 if runner_alive else 0,
        },
        "last_lint": (
            last_lint
            if last_lint is not None
            else {"date": "2026-08-20", "age_days": 0, "stale": False}
        ),
        "drift": drift if drift is not None else {"default_collapsed": True, "count": None},
    }


# ---------------------------------------------------------------------------
# The attention payload's own field set -- pending / refused / compile-ready /
# running, each omitted when zero (the pre-existing omit-if-zero discipline
# above, now against `view="attention"`'s field set rather than `summary`'s)
# ---------------------------------------------------------------------------


def test_nudge_reports_pending_suggestions_from_an_attention_payload() -> None:
    console, out = _console()

    render_nudge(
        console,
        _attention_payload(pending=4),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert "4 pending suggestion(s)" in out.getvalue()


def test_nudge_omits_the_pending_clause_when_no_suggestions_are_pending() -> None:
    console, out = _console()

    render_nudge(
        console,
        _attention_payload(pending=0),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert "pending suggestion" not in out.getvalue()


def test_nudge_reports_refused_awaiting_rework_from_an_attention_payload() -> None:
    console, out = _console()

    render_nudge(
        console,
        _attention_payload(refused=1),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert "1 refused-awaiting-rework" in out.getvalue()


def test_nudge_omits_the_refused_clause_when_nothing_is_refused() -> None:
    console, out = _console()

    render_nudge(
        console,
        _attention_payload(refused=0),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert "refused-awaiting-rework" not in out.getvalue()


def test_nudge_reports_compile_ready_topics_from_an_attention_payload() -> None:
    console, out = _console()

    render_nudge(
        console,
        _attention_payload(compile_ready=True),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert "1 topic(s) compile-ready" in out.getvalue()


def test_nudge_omits_the_compile_ready_clause_when_no_topic_is_compile_ready() -> None:
    console, out = _console()

    render_nudge(
        console,
        _attention_payload(compile_ready=False),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert "compile-ready" not in out.getvalue()


def test_nudge_reports_a_running_line_when_a_runner_is_alive() -> None:
    """The attention view's runner liveness has never surfaced in the CLI nudge before."""
    console, out = _console()

    render_nudge(
        console,
        _attention_payload(runner_alive=True),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert _has_line_with(out.getvalue(), "1", "running")


def test_nudge_omits_the_running_line_when_no_runner_is_alive() -> None:
    console, out = _console()

    render_nudge(
        console,
        _attention_payload(runner_alive=False),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert "running" not in out.getvalue().lower()


# ---------------------------------------------------------------------------
# `last_lint` staleness -- the attention view reports the recorded date and
# whether it has gone stale, never a re-walked count (dec-092)
# ---------------------------------------------------------------------------


def test_nudge_reports_a_staleness_line_when_the_recorded_lint_is_stale() -> None:
    console, out = _console()

    render_nudge(
        console,
        _attention_payload(last_lint={"date": "2026-01-01", "age_days": 30, "stale": True}),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert _has_line_with(out.getvalue(), "lint")


def test_nudge_says_nothing_about_lint_staleness_when_the_recorded_lint_is_fresh() -> None:
    console, out = _console()

    render_nudge(
        console,
        _attention_payload(last_lint={"date": "2026-08-20", "age_days": 0, "stale": False}),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert not _has_line_with(out.getvalue(), "lint")


# ---------------------------------------------------------------------------
# The drift row's marker shape -- one unconditional line, never a count
# (dec-092: resolving a real count means resolving every note's anchor, the
# exact cost the CLI nudge does not pay)
# ---------------------------------------------------------------------------


def test_nudge_reports_a_drift_line_from_the_minimal_marker_shape() -> None:
    """No richer ``drift`` shape is ever produced -- ``count`` is always ``None``."""
    console, out = _console()

    render_nudge(
        console,
        _attention_payload(drift={"default_collapsed": True, "count": None}),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert _has_line_with(out.getvalue(), "drift")


def test_nudge_reports_the_drift_line_even_when_nothing_else_needs_attention() -> None:
    """The drift line is unconditional -- it does not join the "Needs attention" clause list."""
    console, out = _console()

    render_nudge(
        console, _attention_payload(), ResolvedVault(name="main", path=Path("/data/knotica"))
    )

    assert _has_line_with(out.getvalue(), "drift")


def test_nudge_omits_the_needs_attention_clause_when_the_attention_payload_is_fully_quiet() -> None:
    """Pending/refused/compile-ready/running all render nothing when every count is zero."""
    console, out = _console()

    render_nudge(
        console, _attention_payload(), ResolvedVault(name="main", path=Path("/data/knotica"))
    )

    assert "Needs attention" not in out.getvalue()


# ---------------------------------------------------------------------------
# `totals.notes.drifted` is gone from the attention payload -- reading it
# today silently reads whichever value survived from a different view's shape
# ---------------------------------------------------------------------------


def test_nudge_does_not_raise_on_an_attention_payload_with_no_totals_notes_key() -> None:
    """Proves the summary-only field is truly gone, not just unread by luck."""
    console, out = _console()
    payload = _attention_payload()
    assert "notes" not in payload["totals"], "fixture must mirror the real attention shape"

    render_nudge(console, payload, ResolvedVault(name="main", path=Path("/data/knotica")))


# ---------------------------------------------------------------------------
# The seam: both commands must request `view="attention"`, not the implicit
# `"summary"` default -- asserted on the kwarg reaching `gather_wiki_status`,
# not on rendered prose
# ---------------------------------------------------------------------------


def _quiet_attention_payload() -> dict[str, Any]:
    return _attention_payload()


def _spy_gather_wiki_status(payload: dict[str, Any], calls: list[dict[str, Any]]) -> Any:
    """A stand-in for ``gather_wiki_status`` that records the kwargs it was called with.

    Returns ``payload`` unconditionally -- the seam test cares which view was
    *requested*, not how the (real) function would have routed it.
    """

    def _fake(store: Any, vault_path: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return payload

    return _fake


def _ready_diagnosis(vault_path: Path) -> ConfigDiagnosis:
    return ConfigDiagnosis(
        state=ConfigState.READY,
        detail="",
        remediation="",
        vault=ResolvedVault(name="main", path=vault_path),
    )


def test_home_command_requests_the_attention_view_from_gather_wiki_status(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``knotica home`` must read the cheap cross-topic view, not the expensive default."""
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        home_module,
        "gather_wiki_status",
        _spy_gather_wiki_status(_quiet_attention_payload(), calls),
    )
    monkeypatch.setattr(home_module, "diagnose", lambda: _ready_diagnosis(tmp_path))

    exit_code = home_module.run(argparse.Namespace(quiet=True, verbose=False, no_color=True))

    assert exit_code == EXIT_SUCCESS
    assert calls, "gather_wiki_status was never called"
    assert calls[0].get("view", "summary") == "attention"


def test_status_nudge_flag_requests_the_attention_view_from_gather_wiki_status(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``knotica status --nudge`` must read the cheap cross-topic view too."""
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        status_module,
        "gather_wiki_status",
        _spy_gather_wiki_status(_quiet_attention_payload(), calls),
    )
    monkeypatch.setattr(status_module, "diagnose", lambda: _ready_diagnosis(tmp_path))

    exit_code = status_module.run(
        argparse.Namespace(
            topic=None,
            nudge=True,
            json=False,
            wide=False,
            quiet=True,
            verbose=False,
            no_color=True,
        )
    )

    assert exit_code == EXIT_SUCCESS
    assert calls, "gather_wiki_status was never called"
    assert calls[0].get("view", "summary") == "attention"


def test_status_without_the_nudge_flag_still_uses_the_default_summary_view(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The attention switch is scoped to ``--nudge``; the table/`--json` views are unaffected."""
    calls: list[dict[str, Any]] = []
    summary_payload: dict[str, Any] = {
        "schema_version": 1,
        "vault": str(tmp_path),
        "compile_ready_threshold": 3,
        "topics": [],
        "totals": {"topics": 0, "pages": 0, "curated": 0},
        "last_lint": None,
        "unpushed": None,
    }
    monkeypatch.setattr(
        status_module,
        "gather_wiki_status",
        _spy_gather_wiki_status(summary_payload, calls),
    )
    monkeypatch.setattr(status_module, "diagnose", lambda: _ready_diagnosis(tmp_path))

    exit_code = status_module.run(
        argparse.Namespace(
            topic=None,
            nudge=False,
            json=False,
            wide=False,
            quiet=True,
            verbose=False,
            no_color=True,
        )
    )

    assert exit_code == EXIT_SUCCESS
    assert calls, "gather_wiki_status was never called"
    assert calls[0].get("view", "summary") == "summary"


# ---------------------------------------------------------------------------
# CLI/dashboard Home parity -- every kind the server signals, in its own words
# ---------------------------------------------------------------------------


def _signalled_payload(**counts: int) -> dict[str, Any]:
    """An attention payload whose one topic carries the signals named by ``counts``."""
    payload = _attention_payload()
    payload["topics"][0]["signals"] = _signals(**counts)
    return payload


def test_nudge_reports_an_unreachable_gate_baseline() -> None:
    """The dashboard Home shows the jam as a blocked row; a session-start nudge
    reading 'nothing needs you' over the same vault was the parity hole."""
    console, out = _console()

    render_nudge(
        console,
        _signalled_payload(baseline_unreachable=1),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert _has_line_with(out.getvalue(), "baseline unreachable", "rebaseline")


def test_nudge_reports_open_gaps_when_the_server_signals_no_discovery_run() -> None:
    console, out = _console()

    render_nudge(
        console,
        _signalled_payload(gaps_awaiting_discovery=3),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert _has_line_with(out.getvalue(), "3 open gap(s)", "no discovery")


def test_nudge_derives_no_signal_from_a_rows_raw_fields() -> None:
    """The rule is the server's: a row whose fields would raise every signal, and whose
    ``signals`` hold none, says nothing."""
    console, out = _console()
    payload = _signalled_payload()
    payload["topics"][0].update(
        {
            "suggestions": {"pending": 2, "refused_awaiting_rework": 1, "total": 0},
            "gaps": {"open_total": 3, "answered_in_vault": 2},
            "arena": {"stage": "aborted"},
            "gate": {"baseline_unreachable": {"baseline": 0.95, "last_scalar": 0.89}},
            "compile_ready": True,
            "runner": {"alive": True},
        }
    )

    render_nudge(console, payload, ResolvedVault(name="main", path=Path("/data/knotica")))

    assert "Needs attention" not in out.getvalue()


def test_nudge_reports_open_gaps_the_vault_already_answers() -> None:
    """The eighth signal: a drain found every candidate for these gaps already
    stored, so the fault is retrieval or linking. Home renders it as a waiting
    row; the nudge must say the same thing, in the same words."""
    console, out = _console()

    render_nudge(
        console,
        _signalled_payload(gaps_answered_in_vault=2),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert _has_line_with(out.getvalue(), "2 open gap(s) the vault already answers", "dismiss")


def test_nudge_stays_quiet_about_answered_gaps_when_the_server_signals_other_kinds_only() -> None:
    console, out = _console()

    render_nudge(
        console,
        _signalled_payload(gaps_awaiting_discovery=2),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert "already answers" not in out.getvalue()


def test_nudge_reports_an_aborted_arena_race() -> None:
    console, out = _console()

    render_nudge(
        console,
        _signalled_payload(arena_aborted=1),
        ResolvedVault(name="main", path=Path("/data/knotica")),
    )

    assert _has_line_with(out.getvalue(), "arena race(s) aborted")


def test_nudge_sums_each_kinds_count_over_the_topics() -> None:
    console, out = _console()
    payload = _signalled_payload(pending_suggestions=2)
    payload["topics"].append({"topic": "other", "signals": _signals(pending_suggestions=3)})

    render_nudge(console, payload, ResolvedVault(name="main", path=Path("/data")))

    assert _has_line_with(out.getvalue(), "5 pending suggestion(s)")


def test_nudge_survives_a_row_whose_signals_are_null_or_absent() -> None:
    """A row that *nulls* or omits ``signals`` must cost that row's signals, not the whole nudge."""
    console, out = _console()
    payload = _signalled_payload(pending_suggestions=2)
    payload["topics"].append({"topic": "nulled", "signals": None})
    payload["topics"].append({"topic": "absent"})

    render_nudge(console, payload, ResolvedVault(name="main", path=Path("/data")))

    assert _has_line_with(out.getvalue(), "2 pending suggestion(s)")


def test_nudge_renders_a_pre_parity_payload_one_signal_short_not_raising() -> None:
    """A payload with the pending signal and none of the gate/arena/gaps rows still renders."""
    console, out = _console()

    render_nudge(
        console, _attention_payload(pending=2), ResolvedVault(name="main", path=Path("/data"))
    )

    assert _has_line_with(out.getvalue(), "2 pending suggestion(s)")


# ---------------------------------------------------------------------------
# The two unattended-writer kinds, each in its own clause with the repair preview
# ---------------------------------------------------------------------------

_PREVIEW = "knotica tend doctor unattended --vault main"
_MAIN = ResolvedVault(name="main", path=Path("/data/knotica"))


def _nudged(vault: ResolvedVault = _MAIN, **counts: int) -> str:
    console, out = _console()
    render_nudge(console, _signalled_payload(**counts), vault)
    return out.getvalue()


def test_nudge_reports_an_instrument_change_with_the_preview_command() -> None:
    printed = _nudged(instrument_changed=2)

    assert _has_line_with(printed, "2 instrument change(s)", _PREVIEW)


def test_nudge_reports_unattended_commits_with_the_preview_command() -> None:
    printed = _nudged(unattended_commits=3)

    assert _has_line_with(printed, "3 unattended commit(s)", _PREVIEW)


def test_nudge_says_both_unattended_kinds_in_the_order_of_the_kinds_after_the_runner() -> None:
    printed = _nudged(unattended_commits=3, instrument_changed=2, runner_active=1)

    order = [
        printed.index(word) for word in ("runner(s) running", "instrument", "unattended commit")
    ]
    assert order == sorted(order)


def test_nudge_names_the_vault_in_the_preview_command_quoted_for_the_shell() -> None:
    printed = _nudged(ResolvedVault(name="my vault", path=Path("/data")), instrument_changed=1)

    assert "knotica tend doctor unattended --vault 'my vault'" in printed


def test_nudge_stays_quiet_about_the_unattended_kinds_when_the_server_raises_none() -> None:
    printed = _nudged(pending_suggestions=1)

    assert "unattended" not in printed and "instrument" not in printed


@pytest.mark.parametrize("kind", [k for k in SignalKind if k is not SignalKind.CANARY_ALARM])
def test_every_kind_the_server_signals_has_a_clause_in_the_nudge(kind: SignalKind) -> None:
    """A kind added to the closed set without words in the nudge is a silent parity hole.

    The canary's alarm is worded from its row's ``word`` (``test_status_nudge_canary``).
    """
    printed = _nudged(**{kind.value: 1})

    assert "Needs attention:" in printed, f"{kind} has no clause in the nudge"
