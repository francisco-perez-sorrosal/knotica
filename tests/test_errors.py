"""Behavioral contract tests for ``knotica.core.errors``.

The tool-result error contract: the failure discriminator is the **presence of
an ``error`` key** — there is no top-level ``status`` field. Every failure
carries a stable ``code`` from a fixed ten-member enum, a ``message`` and a
``fix`` following the "X failed because Y. To fix: Z." grammar, and a
``retryable`` flag. ``LOCK_BUSY`` is the only retryable code.
``SECRET_SCRUBBED`` is a *warning riding on success*, never an error.

Expected interface:

- an enum of exactly the ten contract codes (probed by name: ``ErrorCode`` or
  any module-defined Enum carrying the members);
- ``KnoticaError(code, message, fix=..., retryable=...)`` exposing
  ``.code`` / ``.message`` / ``.fix`` / ``.retryable``, with per-code
  **default** ``fix`` text and ``retryable`` flag when omitted — the
  code→fix/retryable table lives in this module, not at call sites;
- an envelope render surface producing ``{"error": {code, message, fix,
  retryable}}`` with the code as its wire string (probed: method or module
  function);
- a warning type carrying ``SECRET_SCRUBBED`` that is *not* a ``KnoticaError``.

Production imports are deferred into test bodies so collection succeeds even
while the module under test is still in flight.
"""

import json
from pathlib import Path

import pytest

REFERENCE = Path(__file__).resolve().parents[1] / "docs" / "reference.md"

# ---------------------------------------------------------------------------
# The contract table, mirrored verbatim.
# ---------------------------------------------------------------------------

# code name -> retryable (SECRET_SCRUBBED is absent on purpose: it is a
# warning on success, "retryable" is n/a — see the warning-separation tests).
RETRYABLE_BY_CODE = {
    "NOT_CONFIGURED": False,
    "TOPIC_NOT_FOUND": False,
    "PAGE_NOT_FOUND": False,
    "RESERVED_NAME": False,
    "SOURCE_EXISTS": False,
    "INVALID_FRONTMATTER": False,
    "LOCK_BUSY": True,
    "GIT_ERROR": False,
    "INVALID_CURSOR": False,
    # Plain argument-validation failures (bad mode/status/limit/action/shape) --
    # a dedicated code so they stop masquerading as a cursor problem; the fix is
    # always "correct this argument and call again," never a retry.
    "INVALID_ARGUMENT": False,
    # Eval-harness LLM transport failures (rate limit / server error / network):
    # transient by default -- raisers pass retryable=False explicitly for
    # non-transient statuses such as auth rejections.
    "LLM_API_ERROR": True,
    # Discovery-layer (gapfill P2) search-provider transport failures: same
    # transient-by-default posture as LLM_API_ERROR -- rate limits and 5xx
    # clear on their own; a raiser passes retryable=False for non-transient
    # statuses (e.g. auth rejections).
    "SEARCH_API_ERROR": True,
    # Gap-fill suggestion queue (P3): a review targeted a suggestion_id that is
    # not in the topic's queue -- final, the caller must list current ids.
    "SUGGESTION_NOT_FOUND": False,
    # Source-candidate gate (P4): a client tried to open or submit an ingest
    # session for a suggestion that isn't approved yet -- final, the caller
    # must get it approved first; nothing here clears on its own.
    "SUGGESTION_NOT_APPROVED": False,
    # Notes overlay: a read targeted a note_id the topic does not hold --
    # final, the caller must list the topic's notes to find a real id.
    "NOTE_NOT_FOUND": False,
    # Capability seam: the call's principal lacks the class the operation needs --
    # final, retrying the same call as the same principal can never succeed.
    "ACCESS_DENIED": False,
    # Writer floor: this build's format level is below the vault's recorded floor
    # (or the floor record cannot be read) -- final, only a newer build clears it.
    "WRITER_FLOOR": False,
    # A machine record stored in the vault cannot be read by this build, so a rewrite
    # is refused rather than built fresh over it -- final, a person repairs the record.
    "RECORD_UNREADABLE": False,
    # Goals: a call named a goal id the topic does not hold, or the topic has no goals --
    # final, the caller must read the topic's goals to find a real id.
    "GOAL_NOT_FOUND": False,
    # Session protocol: a claim named a work item that already has an open claim -- final,
    # the caller chooses another item or continues the open claim.
    "CLAIM_HELD": False,
    # Session protocol: an apply of end met an unclean exit -- final until the caller fixes
    # each condition the message names.
    "UNCLEAN_EXIT": False,
}

ERROR_CODE_NAMES = frozenset(RETRYABLE_BY_CODE)

# Codes that only ever ride on a *success* envelope. ANCHOR_DEGRADED joins
# SECRET_SCRUBBED here: a note whose anchor could not be pinned as claimed is
# still captured, and "retryable" is as meaningless for it as for a scrub.
WARNING_ONLY_CODE_NAMES = frozenset({"SECRET_SCRUBBED", "ANCHOR_DEGRADED"})
ALL_CODE_NAMES = ERROR_CODE_NAMES | WARNING_ONLY_CODE_NAMES

# Message-uniformity markers: every surface's unconfigured remediation must
# name BOTH setup paths (plugin command and CLI). test_config.py imports this
# helper so the expectation has one source; migrate it into the shared
# conftest once the test spine lands.
UNCONFIGURED_REMEDIATION_MARKERS = ("/knotica:setup", "knotica init")


def assert_names_both_setup_paths(text: str) -> None:
    """The uniform unconfigured remediation names the plugin AND CLI paths."""
    for marker in UNCONFIGURED_REMEDIATION_MARKERS:
        assert marker in text, (
            f"unconfigured remediation must mention {marker!r} — all surfaces "
            f"share one remediation contract; got: {text!r}"
        )


# ---------------------------------------------------------------------------
# Interface probes (tolerant of naming, diagnostic on mismatch)
# ---------------------------------------------------------------------------


def _errors_module():
    import knotica.core.errors as errors

    return errors


def _code_enum(errors):
    """Locate the error-code enum: named ``ErrorCode``, else any module-defined
    Enum whose member names overlap the contract set."""
    import enum

    candidate = getattr(errors, "ErrorCode", None)
    if candidate is not None:
        return candidate
    for obj in vars(errors).values():
        if (
            isinstance(obj, type)
            and issubclass(obj, enum.Enum)
            and set(obj.__members__) & ALL_CODE_NAMES
        ):
            return obj
    raise AssertionError(
        "knotica.core.errors must expose the ten-code contract enum "
        "(looked for 'ErrorCode', then for any Enum carrying members from "
        f"{sorted(ALL_CODE_NAMES)})"
    )


def _code(errors, name: str):
    return _code_enum(errors)[name]


def _make_error(errors, code_name: str, message: str, **kwargs):
    return errors.KnoticaError(_code(errors, code_name), message, **kwargs)


def _render_envelope(errors, err) -> dict:
    """Render an error into the wire envelope, probing the render surface."""
    attempts = []
    for attr in ("to_envelope", "as_envelope", "envelope", "render"):
        member = getattr(err, attr, None)
        if callable(member):
            return member()
        if isinstance(member, dict):
            return member
        attempts.append(f"KnoticaError.{attr}")
    for attr in ("render_envelope", "error_envelope", "to_envelope", "envelope"):
        fn = getattr(errors, attr, None)
        if callable(fn):
            return fn(err)
        attempts.append(f"errors.{attr}")
    raise AssertionError(
        "no envelope render surface found on knotica.core.errors; tried: " + ", ".join(attempts)
    )


# ---------------------------------------------------------------------------
# Enum completeness
# ---------------------------------------------------------------------------


def test_the_code_enum_matches_the_contract_code_set_exactly():
    errors = _errors_module()
    members = set(_code_enum(errors).__members__)
    assert members == ALL_CODE_NAMES, (
        "the code enum must match the interface contract exactly — "
        f"missing: {sorted(ALL_CODE_NAMES - members)}, "
        f"unexpected: {sorted(members - ALL_CODE_NAMES)}"
    )


# ---------------------------------------------------------------------------
# Constructor round-trip + envelope shape
# ---------------------------------------------------------------------------


def test_constructed_error_round_trips_all_four_contract_fields():
    errors = _errors_module()
    err = _make_error(
        errors,
        "TOPIC_NOT_FOUND",
        "read_page failed because no topic named 'agent-memory' exists.",
        fix="Call list_topics to see valid topics.",
        retryable=False,
    )
    assert err.code == _code(errors, "TOPIC_NOT_FOUND")
    assert err.message == ("read_page failed because no topic named 'agent-memory' exists.")
    assert err.fix == "Call list_topics to see valid topics."
    assert err.retryable is False


def test_error_envelope_shape_matches_the_wire_contract():
    errors = _errors_module()
    err = _make_error(
        errors,
        "TOPIC_NOT_FOUND",
        "read_page failed because no topic named 'agent-memory' exists.",
        fix="Call list_topics to see valid topics.",
        retryable=False,
    )
    envelope = _render_envelope(errors, err)

    assert "error" in envelope, "failure discriminator is the 'error' key"
    assert "status" not in envelope, (
        "no top-level status field — presence of 'error' is the ONLY "
        "failure discriminator in the tool-result contract"
    )
    body = envelope["error"]
    assert set(body) == {"code", "message", "fix", "retryable"}
    assert body["code"] == "TOPIC_NOT_FOUND", (
        "the wire code is the plain enum-name string the model branches on"
    )
    assert body["message"] == err.message
    assert body["fix"] == err.fix
    assert body["retryable"] is False
    # The envelope goes into MCP tool-result content: it must be plain JSON.
    json.dumps(envelope)


# ---------------------------------------------------------------------------
# The cause a NOT_CONFIGURED refusal may name
# ---------------------------------------------------------------------------


def test_the_not_configured_causes_are_the_four_wire_values():
    from knotica.core.errors import NotConfiguredCause

    assert [cause.value for cause in NotConfiguredCause] == [
        "no_file",
        "unreadable_file",
        "invalid_file",
        "no_vault",
    ]


def test_a_not_configured_error_with_a_cause_carries_it_as_its_wire_value():
    from knotica.core.errors import ErrorCode, KnoticaError, NotConfiguredCause

    error = KnoticaError(
        ErrorCode.NOT_CONFIGURED, "No config file.", cause=NotConfiguredCause.NO_FILE
    )

    body = error.envelope()["error"]
    assert error.not_configured_cause is NotConfiguredCause.NO_FILE
    assert set(body) == {"code", "message", "fix", "retryable", "cause"}
    assert body["cause"] == "no_file"
    assert json.loads(json.dumps(body))["cause"] == "no_file"


def test_an_error_built_without_a_cause_has_none_and_no_cause_key():
    from knotica.core.errors import ErrorCode, KnoticaError, err

    error = KnoticaError(ErrorCode.NOT_CONFIGURED, "No config file.")

    assert error.not_configured_cause is None
    assert "cause" not in error.envelope()["error"]
    assert "cause" not in err(ErrorCode.NOT_CONFIGURED, "No config file.")["error"]


def test_the_base_error_leaves_a_subclasss_own_cause_attribute_alone():
    """A subclass names its own closed cause ``cause``, and a reader takes it from any error."""
    from knotica.core.errors import ErrorCode, KnoticaError

    class BranchSwitched(KnoticaError):
        cause = "branch-switched"

    assert BranchSwitched(ErrorCode.INVALID_ARGUMENT, "No.").cause == "branch-switched"


@pytest.mark.parametrize("code_name", sorted(ERROR_CODE_NAMES - {"NOT_CONFIGURED"}))
def test_a_cause_on_any_code_but_not_configured_is_refused(code_name: str):
    from knotica.core.errors import ErrorCode, KnoticaError, NotConfiguredCause, err

    with pytest.raises(ValueError, match="NOT_CONFIGURED"):
        KnoticaError(ErrorCode[code_name], "No.", cause=NotConfiguredCause.NO_VAULT)
    with pytest.raises(ValueError, match="NOT_CONFIGURED"):
        err(ErrorCode[code_name], "No.", cause=NotConfiguredCause.NO_VAULT)


# ---------------------------------------------------------------------------
# Retryable flags + default fix texts — table-driven mirror of the contract
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code_name", "expected_retryable"),
    sorted(RETRYABLE_BY_CODE.items()),
)
def test_default_retryable_flag_mirrors_the_contract_table(
    code_name: str, expected_retryable: bool
):
    """LOCK_BUSY is the single retryable code; every other code is final.

    The table is encoded once, in the errors module: constructing an error
    from just (code, message) must yield the correct flag without every call
    site restating it.
    """
    errors = _errors_module()
    err = _make_error(errors, code_name, f"op failed because of {code_name}.")
    assert err.retryable is expected_retryable
    assert _render_envelope(errors, err)["error"]["retryable"] is expected_retryable


@pytest.mark.parametrize("code_name", sorted(ERROR_CODE_NAMES))
def test_every_error_code_carries_a_default_fix_text(code_name: str):
    """Every code ships a default fix — the 'To fix: Z' leg of the grammar
    must never be empty on the wire."""
    errors = _errors_module()
    err = _make_error(errors, code_name, f"op failed because of {code_name}.")
    assert isinstance(err.fix, str) and err.fix.strip(), (
        f"{code_name} must carry a default fix text"
    )


def test_not_configured_default_fix_names_both_setup_paths():
    errors = _errors_module()
    err = _make_error(errors, "NOT_CONFIGURED", "tool failed because knotica is not set up.")
    assert_names_both_setup_paths(err.fix)


def test_lock_busy_fix_tells_the_model_to_retry():
    errors = _errors_module()
    err = _make_error(errors, "LOCK_BUSY", "write_page failed because the vault lock is held.")
    assert "retry" in err.fix.lower()


def test_access_denied_fix_names_the_principal_and_the_class_and_no_tool():
    """The fix is a recovery instruction that holds on every surface, so it speaks of
    the principal and the capability class and names no tool or command."""
    errors = _errors_module()
    err = _make_error(errors, "ACCESS_DENIED", "tend failed because the caller is a stranger.")
    fix = err.fix.lower()
    assert "principal" in fix and "capability class" in fix
    assert err.retryable is False
    assert "`" not in err.fix, f"the fix must name no tool or command: {err.fix!r}"


def test_access_denied_fix_is_pinned_in_full_and_asks_rather_than_coaches():
    """A fix says what the call needs and whose act it is. It never tells a refused
    caller to declare, become or name another principal; it says to ask one."""
    errors = _errors_module()
    err = _make_error(errors, "ACCESS_DENIED", "tend failed because the caller is a stranger.")
    assert err.fix == (
        "The call needs a principal that has been granted this capability class;"
        " ask a principal that holds it to make the call."
    )


def test_the_documented_access_denied_fix_cell_is_the_default_fix_of_the_code():
    """The error table in the reference and the code's default fix are one text."""
    errors = _errors_module()
    documented = ""
    for line in REFERENCE.read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if cells[0] == "`ACCESS_DENIED`" and len(cells) >= 3:
            documented = cells[2]
    assert documented == errors.DEFAULT_FIX[_code(errors, "ACCESS_DENIED")]


def test_the_writer_floor_fix_says_to_run_a_build_at_or_above_the_floor():
    errors = _errors_module()
    err = _make_error(errors, "WRITER_FLOOR", "write_page failed because the build is below.")
    assert "build" in err.fix
    assert "floor" in err.fix
    assert err.retryable is False


def test_the_record_unreadable_fix_says_to_restore_the_record_or_remove_it_by_hand():
    errors = _errors_module()
    err = _make_error(errors, "RECORD_UNREADABLE", "loop state failed because it is not JSON.")
    assert "history" in err.fix
    assert "remove" in err.fix
    assert err.retryable is False


def test_the_goal_not_found_fix_names_the_call_that_lists_the_goal_ids():
    errors = _errors_module()
    err = _make_error(errors, "GOAL_NOT_FOUND", "memory-core has no goal g-009.")
    assert err.fix == (
        "Call `improve action=goals goals_action=read` for this topic to see current goal ids."
    )
    assert err.retryable is False


def test_the_claim_held_fix_says_to_choose_another_item_or_continue_the_open_claim():
    errors = _errors_module()
    err = _make_error(errors, "CLAIM_HELD", "claim of g-002 failed because it has an open claim.")
    assert err.fix == "Choose another work item, or continue the open claim on its candidate."
    assert err.retryable is False


def test_the_unclean_exit_fix_says_to_fix_each_condition_then_call_end_again():
    errors = _errors_module()
    err = _make_error(errors, "UNCLEAN_EXIT", "end failed because 2 conditions hold.")
    assert err.fix == (
        "Fix each condition the message names, then call end again; a dry run lists them."
    )
    assert err.retryable is False


@pytest.mark.parametrize("code_name", ["CLAIM_HELD", "UNCLEAN_EXIT"])
def test_the_documented_fix_cell_of_each_session_code_is_its_default_fix(code_name):
    """The reference's error table and the code's default fix are one text, row by row."""
    errors = _errors_module()
    cells_by_code = {}
    for line in REFERENCE.read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and cells[0] == f"`{code_name}`":
            cells_by_code[code_name] = cells[2]
    assert cells_by_code.get(code_name) == errors.DEFAULT_FIX[_code(errors, code_name)]


# ---------------------------------------------------------------------------
# INVALID_ARGUMENT vs INVALID_CURSOR -- one code per recovery class
# ---------------------------------------------------------------------------


def test_invalid_argument_fix_tells_the_model_to_correct_the_argument_not_restart_a_cursor():
    """The whole point of the split: a bad-argument fix must never repeat the
    cursor-restart instruction, which is actively wrong for this recovery class."""
    errors = _errors_module()
    err = _make_error(errors, "INVALID_ARGUMENT", "mode must be 'dry-run' or 'apply', got 'aply'.")
    fix = err.fix.lower()
    assert "argument" in fix
    assert "cursor" not in fix
    assert "restart" not in fix


def test_invalid_argument_and_invalid_cursor_carry_distinct_default_fix_text():
    """The two codes must not be aliases of each other -- each maps to exactly
    one recovery class, per the one-code-one-recovery-class contract."""
    errors = _errors_module()
    argument_err = _make_error(errors, "INVALID_ARGUMENT", "limit must be in 1..50, got 0.")
    cursor_err = _make_error(errors, "INVALID_CURSOR", "cursor is stale.")
    assert argument_err.fix != cursor_err.fix
    assert argument_err.retryable is False
    assert cursor_err.retryable is False


# ---------------------------------------------------------------------------
# Warning-vs-error separation (SECRET_SCRUBBED)
# ---------------------------------------------------------------------------


def test_secret_scrubbed_cannot_be_constructed_as_an_error():
    """SECRET_SCRUBBED rides on a *successful* write as a warning — the type
    layer must refuse the category error of raising it as a failure."""
    errors = _errors_module()
    with pytest.raises((ValueError, TypeError)):
        errors.KnoticaError(
            _code(errors, "SECRET_SCRUBBED"),
            "write_page scrubbed a secret.",
        )


def _warning_type(errors):
    """Locate the module's warning type (any module-defined class with
    'Warning' in its name that is not the error type)."""
    candidates = [
        obj
        for name, obj in vars(errors).items()
        if isinstance(obj, type)
        and "warning" in name.lower()
        and getattr(obj, "__module__", "") == errors.__name__
    ]
    if not candidates:
        raise AssertionError(
            "knotica.core.errors must ship a warning type for SECRET_SCRUBBED; "
            "no module-defined class with 'Warning' in its name was found"
        )
    return candidates[0]


def _instantiate_warning(errors, cls, message: str):
    secret_scrubbed = _code(errors, "SECRET_SCRUBBED")
    fix = "Review the redacted spans in the response before relying on the page."
    for args, kwargs in (
        ((message,), {}),
        ((secret_scrubbed, message), {}),
        ((secret_scrubbed, message, fix), {}),
        ((), {"message": message}),
        ((), {"code": secret_scrubbed, "message": message}),
        ((), {"code": secret_scrubbed, "message": message, "fix": fix}),
    ):
        try:
            return cls(*args, **kwargs)
        except TypeError:
            continue
    raise AssertionError(
        f"could not instantiate warning type {cls.__name__} with a message "
        "(tried message-only, code+message, and code+message+fix forms)"
    )


def test_the_warning_type_carries_the_secret_scrubbed_code():
    errors = _errors_module()
    cls = _warning_type(errors)
    assert not issubclass(cls, errors.KnoticaError), (
        "the warning type must be disjoint from the error type — warnings "
        "ride on success results, errors are failures"
    )
    warning = _instantiate_warning(
        errors,
        cls,
        "write_page scrubbed 2 secret spans; review before relying on the page.",
    )
    code = getattr(warning, "code", None) or getattr(cls, "code", None)
    code_name = getattr(code, "name", code)
    assert code_name == "SECRET_SCRUBBED", (
        f"warning must identify itself as SECRET_SCRUBBED, got {code!r}"
    )


# ---------------------------------------------------------------------------
# Text a transport can carry
# ---------------------------------------------------------------------------

LONE_SURROGATE = "\udcff"
#: The six characters a lone surrogate is written out as.
WRITTEN_OUT = "\\udcff"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(f"a{LONE_SURROGATE}b", f"a{WRITTEN_OUT}b", id="text"),
        pytest.param({"k": LONE_SURROGATE}, {"k": WRITTEN_OUT}, id="value-of-a-mapping"),
        pytest.param({LONE_SURROGATE: 1}, {WRITTEN_OUT: 1}, id="key-of-a-mapping"),
        pytest.param(
            {"rows": [{"id": ["x", LONE_SURROGATE]}]},
            {"rows": [{"id": ["x", WRITTEN_OUT]}]},
            id="nested-list",
        ),
        pytest.param(("x", LONE_SURROGATE), ("x", WRITTEN_OUT), id="tuple"),
        pytest.param(1.5, 1.5, id="number"),
        pytest.param(None, None, id="none"),
    ],
)
def test_transport_safe_writes_every_text_that_does_not_encode_as_its_escape(
    value: object, expected: object
) -> None:
    from knotica.core.errors import transport_safe

    safe = transport_safe(value)

    assert (safe, type(safe)) == (expected, type(expected))


def test_transport_safe_leaves_the_result_encodable_as_utf8_json() -> None:
    from knotica.core.errors import transport_safe

    safe = transport_safe({"q": [LONE_SURROGATE, ("\ud800",)]})

    assert json.dumps(safe, ensure_ascii=False).encode("utf-8")


def test_transport_safe_returns_a_text_that_encodes_as_the_same_object() -> None:
    from knotica.core.errors import transport_safe

    clean = "".join(["café", "-page"])

    assert transport_safe(clean) is clean


def test_transport_safe_leaves_a_pair_of_surrogates_written_as_two_escapes_alone() -> None:
    from knotica.core.errors import transport_safe

    parsed = json.loads('"\\ud83d\\ude00"')

    assert transport_safe(parsed) == parsed == "\U0001f600"


def test_transport_safe_applied_twice_changes_nothing_more() -> None:
    from knotica.core.errors import transport_safe

    once = transport_safe({LONE_SURROGATE: [LONE_SURROGATE]})

    assert transport_safe(once) == once
