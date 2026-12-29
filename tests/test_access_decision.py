"""The access decision: who may act on a unit, decided from the unit's class and the kind alone."""

from __future__ import annotations

import ast
import warnings
from collections.abc import Callable
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

import pytest

from knotica.core import access
from knotica.core.access import SHIPPED_POLICY, AccessRequest, Policy, Refusal, decide
from knotica.core.catalog.create import create_catalog
from knotica.core.capabilities import (
    CLASSES,
    CLASSIFICATION,
    INSTRUMENT_OPERATIONS,
    SCHEDULED_PASS,
    CapabilityClass,
    CommandUnit,
    McpUnit,
    Unit,
    census_name,
)
from knotica.core.errors import DEFAULT_FIX, ErrorCode, KnoticaError
from knotica.core.golden_review import save_golden_review
from knotica.core.lock import LOCK_RELATIVE_PATH
from knotica.core.loop import LoopRunner
from knotica.core.loop_state import LoopState, write_loop_state
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations import vault_charter_approve
from knotica.core.operations.goals_record import approve_goals
from knotica.core.operations.switch_autonomy import switch_autonomy
from knotica.core.operations.switch_floors import switch_floors, switch_request
from knotica.core.operations.unattended_repair import revert
from knotica.core.principal import Principal, PrincipalKind
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.vcs import VaultVcs
from knotica.evals.golden import GoldenSetFloorWarning, freeze
from knotica.store import LocalFSStore
from support.autonomy import switch_topic_on
from support.bound import VaultTransaction
from support.vault import git_head_sha, git_status_porcelain, run_git

KINDS: tuple[PrincipalKind, ...] = get_args(PrincipalKind)
NOT_A_PERSON: tuple[PrincipalKind, ...] = ("agent", "gate", "policy")

INSTRUMENT_UNITS = [unit for unit, cls in CLASSIFICATION.items() if cls == "instrument"]
UNCLASSIFIED = McpUnit("a_tool_nobody_classified")

GRANTS_EVERYTHING = Policy({kind: frozenset(CLASSES) for kind in KINDS})


def request(
    unit: Unit, kind: PrincipalKind = "human", principal_id: str = "owner"
) -> AccessRequest:
    return AccessRequest(unit, Principal(kind, principal_id, "mcp"))


def unit_of(cls: CapabilityClass) -> Unit:
    return next(unit for unit, held in CLASSIFICATION.items() if held == cls)


# ---------------------------------------------------------------------------
# Deny by default
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_a_unit_with_no_class_is_refused_to_every_kind_even_under_a_policy_that_grants_everything(
    kind: PrincipalKind,
) -> None:
    refusal = decide(request(UNCLASSIFIED, kind), GRANTS_EVERYTHING)

    assert refusal == Refusal(UNCLASSIFIED, None, kind)


def test_a_kind_the_policy_does_not_name_holds_nothing() -> None:
    policy = Policy({"human": frozenset(CLASSES)})

    refusal = decide(request(unit_of("read"), "agent"), policy)

    assert refusal == Refusal(unit_of("read"), "read", "agent")


@pytest.mark.parametrize("kind", KINDS)
def test_an_empty_policy_grants_every_kind_nothing(kind: PrincipalKind) -> None:
    granted = [unit for unit in CLASSIFICATION if decide(request(unit, kind), Policy({})) is None]

    assert granted == []


# ---------------------------------------------------------------------------
# The instrument belongs to a person whatever the policy holds
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", NOT_A_PERSON)
@pytest.mark.parametrize("unit", INSTRUMENT_UNITS, ids=census_name)
def test_a_policy_that_lists_instrument_for_a_non_person_still_refuses_it(
    unit: Unit, kind: PrincipalKind
) -> None:
    refusal = decide(request(unit, kind), GRANTS_EVERYTHING)

    assert refusal == Refusal(unit, "instrument", kind)


def test_a_policy_that_grants_a_person_nothing_refuses_even_the_instrument_to_a_person() -> None:
    refusal = decide(request(INSTRUMENT_UNITS[0], "human"), Policy({}))

    assert refusal == Refusal(INSTRUMENT_UNITS[0], "instrument", "human")


# ---------------------------------------------------------------------------
# The shipped policy
# ---------------------------------------------------------------------------


def test_the_shipped_policy_grants_a_person_all_five_classes() -> None:
    assert SHIPPED_POLICY.grants["human"] == frozenset(CLASSES)
    assert len(CLASSES) == 5


@pytest.mark.parametrize("kind", NOT_A_PERSON)
def test_the_shipped_policy_grants_every_other_kind_all_but_instrument(kind: PrincipalKind) -> None:
    assert SHIPPED_POLICY.grants[kind] == frozenset(CLASSES) - {"instrument"}


@pytest.mark.parametrize("kind", KINDS)
def test_under_the_shipped_policy_only_an_instrument_unit_by_a_non_person_is_refused(
    kind: PrincipalKind,
) -> None:
    refused = {
        census_name(unit) for unit in CLASSIFICATION if decide(request(unit, kind)) is not None
    }

    expected = {census_name(unit) for unit in INSTRUMENT_UNITS} if kind != "human" else set()
    assert refused == expected


@pytest.mark.parametrize("principal_id", ["alice", "ops@example.org", "owner"])
def test_a_person_is_granted_every_class_whatever_their_id(principal_id: str) -> None:
    refusals = [decide(request(unit, "human", principal_id)) for unit in CLASSIFICATION]

    assert refusals == [None] * len(CLASSIFICATION)


def test_the_scheduled_pass_is_granted_to_the_policy_principal_that_runs_it() -> None:
    assert decide(request(SCHEDULED_PASS, "policy", "loop")) is None


def test_the_request_carries_a_vault_and_topic_that_default_to_empty() -> None:
    plain = request(unit_of("read"))

    assert (plain.vault, plain.topic) == ("", "")
    assert decide(AccessRequest(plain.unit, plain.principal, vault="notes", topic="t")) is None


# ---------------------------------------------------------------------------
# The refusal's text
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("word", ["datasets.freeze", "instrument", "agent"])
def test_a_refusal_names_the_unit_the_class_and_the_kind(word: str) -> None:
    message = Refusal(McpUnit("datasets", "freeze"), "instrument", "agent").message()

    assert word in message, message


def test_a_refusal_names_the_called_tool_when_given_and_not_otherwise() -> None:
    refusal = Refusal(McpUnit("loop", "set_baseline"), "instrument", "gate")

    assert refusal.message("improve").startswith("improve: ")
    assert "improve" not in refusal.message()


def test_a_refusal_of_an_unclassified_unit_says_it_has_no_class_and_names_the_kind() -> None:
    message = Refusal(UNCLASSIFIED, None, "policy").message()

    assert census_name(UNCLASSIFIED) in message
    assert "no capability class" in message
    assert "policy" in message


@pytest.mark.parametrize(
    "refusal",
    [
        Refusal(McpUnit("datasets", "freeze"), "instrument", "agent"),
        Refusal(McpUnit("compile", "run"), "operate", "gate"),
        Refusal(UNCLASSIFIED, None, "policy"),
    ],
    ids=["instrument", "granted-by-policy-only", "unclassified"],
)
def test_the_message_and_the_fix_are_each_one_line(refusal: Refusal) -> None:
    assert "\n" not in refusal.message("improve")
    assert refusal.fix and "\n" not in refusal.fix


@pytest.mark.parametrize(
    ("cls", "unit"),
    [
        ("instrument", McpUnit("datasets", "freeze")),
        ("admin", unit_of("admin")),
        ("operate", McpUnit("compile", "run")),
    ],
)
def test_the_message_reads_as_a_whole_sentence_for_a_class_whose_name_starts_with_a_vowel(
    cls: CapabilityClass, unit: Unit
) -> None:
    message = Refusal(unit, cls, "agent").message("improve")

    assert message == (
        f"improve: {census_name(unit)} is of class {cls},"
        " which a principal of kind agent is not granted."
    )


def test_the_fix_for_an_instrument_refusal_says_it_is_a_person_s_act_and_to_ask_one() -> None:
    fix = Refusal(McpUnit("golden", "save"), "instrument", "agent").fix

    assert "instrument" in fix
    assert "ask the person" in fix


@pytest.mark.parametrize("kind", ["agent", "gate", "policy", "human"])
def test_the_fix_for_an_instrument_refusal_never_tells_a_caller_to_declare_a_person(
    kind: PrincipalKind,
) -> None:
    fix = Refusal(McpUnit("golden", "save"), "instrument", kind).fix

    assert "human" not in fix
    assert "declare a principal of kind" not in fix


def test_a_person_refused_the_instrument_by_a_narrowed_policy_is_told_the_class_to_hold() -> None:
    fix = Refusal(McpUnit("golden", "save"), "instrument", "human").fix

    assert "granted the instrument class" in fix


def test_the_fix_for_a_class_the_policy_withholds_names_that_class() -> None:
    fix = Refusal(McpUnit("compile", "run"), "operate", "gate").fix

    assert "operate" in fix


def test_the_command_line_rendering_is_one_line_with_the_message_and_the_fix() -> None:
    refusal = Refusal(CommandUnit("improve freeze"), "instrument", "agent")

    line = refusal.command_line()

    assert "\n" not in line
    assert refusal.message() in line
    assert refusal.fix in line
    assert line.startswith("knotica: ")


# ---------------------------------------------------------------------------
# Purity and shape
# ---------------------------------------------------------------------------


def test_decide_is_deterministic_and_needs_no_mock() -> None:
    asked = request(INSTRUMENT_UNITS[0], "agent")

    assert decide(asked) == decide(asked) == decide(asked, SHIPPED_POLICY)


@pytest.mark.parametrize(
    "value",
    [request(unit_of("read")), SHIPPED_POLICY, Refusal(UNCLASSIFIED, None, "agent")],
    ids=["request", "policy", "refusal"],
)
def test_the_values_are_frozen(value: object) -> None:
    with pytest.raises(FrozenInstanceError):
        value.unit = UNCLASSIFIED  # type: ignore[attr-defined]


def test_a_policy_does_not_follow_a_later_change_to_the_mapping_it_was_built_from() -> None:
    grants: dict[PrincipalKind, frozenset[CapabilityClass]] = {"human": frozenset(CLASSES)}
    policy = Policy(grants)

    grants["agent"] = frozenset(CLASSES)

    assert "agent" not in policy.grants
    with pytest.raises(TypeError):
        policy.grants["agent"] = frozenset()  # type: ignore[index]


def test_the_module_imports_nothing_that_reads_a_file_a_clock_or_the_environment() -> None:
    tree = ast.parse(Path(access.__file__).read_text(encoding="utf-8"))
    imported = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }

    assert imported <= {
        "__future__",
        "collections.abc",
        "dataclasses",
        "types",
        "knotica.core.capabilities",
        "knotica.core.principal",
    }


# ---------------------------------------------------------------------------
# The backstop at the one writer of vault history
# ---------------------------------------------------------------------------

TOPIC = "agentic-systems"
PAGE = "agentic-systems/the-backstop.md"
HARNESS = "the-backstop"
INSTRUMENT_MEMBERS = sorted(INSTRUMENT_OPERATIONS, key=lambda member: member.trailer)
OWNER = Principal("human", "owner", "cli")


def open_transaction(
    vault: Path, operation: TransactionOperation, principal: Principal
) -> VaultTransaction:
    return VaultTransaction(
        LocalFSStore(vault), vault, operation, TOPIC, "the backstop", principal=principal
    )


@pytest.mark.parametrize("kind", NOT_A_PERSON)
@pytest.mark.parametrize("operation", INSTRUMENT_MEMBERS, ids=lambda member: member.trailer)
def test_an_instrument_commit_by_a_non_person_is_refused_before_anything_is_touched(
    template_vault: Path, operation: TransactionOperation, kind: PrincipalKind
) -> None:
    head = git_head_sha(template_vault)

    with pytest.raises(KnoticaError) as refused:
        open_transaction(template_vault, operation, Principal(kind, "somebody", "mcp"))

    assert refused.value.code is ErrorCode.ACCESS_DENIED
    assert operation.trailer in str(refused.value)
    # "kind policy", not "policy": the baseline-policy operation's own name holds the bare word.
    assert f"kind {kind}" in str(refused.value)
    assert refused.value.fix
    assert git_head_sha(template_vault) == head
    assert git_status_porcelain(template_vault) == ""
    assert not (template_vault / LOCK_RELATIVE_PATH).exists()


@pytest.mark.parametrize(
    "operation", [TransactionOperation.AUTONOMY, TransactionOperation.UNATTENDED_REVERT]
)
def test_the_switch_and_the_revert_are_instrument_commits_a_person_alone_makes(
    operation: TransactionOperation,
) -> None:
    assert operation in INSTRUMENT_OPERATIONS
    assert operation.cls == "decision"


@pytest.mark.parametrize("principal_id", ["alice", "owner"])
@pytest.mark.parametrize("operation", INSTRUMENT_MEMBERS, ids=lambda member: member.trailer)
def test_an_instrument_commit_by_a_person_proceeds_whatever_their_id(
    template_vault: Path, operation: TransactionOperation, principal_id: str
) -> None:
    head = git_head_sha(template_vault)

    with open_transaction(
        template_vault, operation, Principal("human", principal_id, "cli")
    ) as txn:
        txn.write(PAGE, "# The backstop\n")

    assert git_head_sha(template_vault) != head
    assert (template_vault / PAGE).exists()


def test_the_loops_own_bookkeeping_by_a_policy_principal_proceeds(template_vault: Path) -> None:
    scheduled = Principal("policy", "loop", "loop")
    switch_topic_on(template_vault, TOPIC)
    head = git_head_sha(template_vault)

    with open_transaction(template_vault, TransactionOperation.LOOP_STATE, scheduled) as txn:
        txn.write(PAGE, "# The bookkeeping\n")

    assert git_head_sha(template_vault) != head


def _commit_operation(vault: Path) -> str:
    out = run_git(vault, "log", "-1", "--format=%(trailers:key=Knotica-Operation,valueonly)")
    return out.strip()


CANDIDATE = {
    "question": "What does reusable workflow memory record?",
    "reference_answer": "Reusable task strategies persisted across episodes.",
    "citations": ["wang2024awm"],
    "pages_used": ["agent-workflow-memory"],
}


def _freeze_golden(vault: Path) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", GoldenSetFloorWarning)
        freeze(LocalFSStore(vault), vault, TOPIC, [CANDIDATE], principal=OWNER)


def _review_golden(vault: Path) -> None:
    save_golden_review(LocalFSStore(vault), vault, TOPIC, [CANDIDATE], principal=OWNER)


def _runner(vault: Path) -> LoopRunner:
    def evaluate(topic: str, source_root: Path, ref: str | None) -> object:
        raise AssertionError("the unit under test never evaluates")

    return LoopRunner(vault, TOPIC, evaluate=evaluate, principal=OWNER)  # type: ignore[arg-type]


def _set_baseline(vault: Path) -> None:
    _runner(vault).set_baseline(0.5, harness_version=HARNESS)


def _rebaseline(vault: Path) -> None:
    record = MetricsRecord(
        topic=TOPIC,
        timestamp="2026-07-18T00:01:00Z",
        generation=1,
        harness_version=HARNESS,
        scalar=0.7,
        components=MetricsComponents(
            qa_accuracy=0.7, citation_validity=1.0, lint_violations=0.0, token_cost=0.0
        ),
        n_examples=1,
        corpus_ref="git:seeded",
        artifact_ref=None,
    )
    history = vault / TOPIC / ".knotica" / "metrics.jsonl"
    history.parent.mkdir(parents=True, exist_ok=True)
    history.write_text(record.to_json_line() + "\n", encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: seed metrics history")
    _runner(vault).rebaseline("latest")


def _set_baseline_policy(vault: Path) -> None:
    _runner(vault).set_baseline_policy("best")


def _adopt_band(vault: Path) -> None:
    # The act's own writer: the commit it makes is what the class stands for.
    write_loop_state(
        LocalFSStore(vault),
        vault,
        LoopState(topic=TOPIC),
        operation=TransactionOperation.BAND_ADOPT,
        principal=OWNER,
    )


def _switch_autonomy(vault: Path) -> None:
    # The act's own writer: the one commit it makes is what the class stands for.
    switch_autonomy(LocalFSStore(vault), vault, topic=TOPIC, state="on", principal=OWNER)


def _switch_the_floors(vault: Path) -> None:
    # The act's own writer: the one commit it makes is what the class stands for.
    request = switch_request(state="on", mode="apply")
    switch_floors(LocalFSStore(vault), vault, topic=TOPIC, request=request, principal=OWNER)


def _approve_the_goals(vault: Path) -> None:
    # The act's own writer: the one commit it makes is what the class stands for.
    approval = {
        "charter": {
            "summary": "What agents keep between sessions.",
            "covers": ["workflow memory"],
            "leaves_out": [],
            "owner_words": "I want this topic to say what an agent should remember.",
        },
        "goal_list": [
            {
                "question": "What does the workflow memory paper store?",
                "must_cite": ["wang2024awm"],
                "sibling": "Which part of a session does the paper keep?",
            }
        ],
    }
    approve_goals(
        LocalFSStore(vault),
        vault,
        TOPIC,
        approval,
        mode="apply",
        clock=lambda: datetime(2026, 12, 17, tzinfo=UTC),
        principal=OWNER,
    )


def _approve_the_vaults_charter(vault: Path) -> None:
    # The act's own writer: the one commit it makes is what the class stands for.
    draft = {
        "kind": "subject",
        "summary": "What agents keep between sessions.",
        "covers": ["workflow memory"],
        "leaves_out": [],
        "owner_words": "I want this vault to say what an agent should remember.",
    }
    vault_charter_approve.apply(
        LocalFSStore(vault),
        VaultVcs(vault),
        draft,
        OWNER,
        lambda: datetime(2026, 12, 17, tzinfo=UTC),
        vault="main",
    )


def _apply_the_unattended_repair(vault: Path) -> None:
    # The apply's one commit is its revert; the other acts it makes are the band's and the switch's.
    head = git_head_sha(vault)
    revert(LocalFSStore(vault), vault, restore={}, base=head, principal=OWNER)


def _mark_observed(vault: Path) -> None:
    _runner(vault).mark_observed()


INSTRUMENT_DRIVERS: dict[McpUnit, Callable[[Path], None]] = {
    McpUnit("datasets", "freeze"): _freeze_golden,
    McpUnit("floors", "switch"): _switch_the_floors,
    McpUnit("goals", "charter"): _approve_the_goals,
    McpUnit("golden", "save"): _review_golden,
    McpUnit("loop", "set_baseline"): _set_baseline,
    McpUnit("loop", "rebaseline"): _rebaseline,
    McpUnit("loop", "baseline_policy"): _set_baseline_policy,
    McpUnit("loop", "adopt_band"): _adopt_band,
    McpUnit("loop", "autonomy"): _switch_autonomy,
    McpUnit("vault", "charter"): _approve_the_vaults_charter,
    McpUnit("vault_health", "unattended", "apply"): _apply_the_unattended_repair,
}

#: Instrument units whose commit is no instrument operation: creating the catalog commits a
#: build's record, so its own writer refuses a principal that is not a person, where it writes.
WRITER_REFUSES_A_NON_PERSON: frozenset[McpUnit] = frozenset({McpUnit("vault", "catalog_create")})


def test_every_mcp_unit_classed_instrument_has_a_driver_proving_its_commit() -> None:
    undriven = [
        census_name(unit)
        for unit in INSTRUMENT_UNITS
        if isinstance(unit, McpUnit)
        and unit not in INSTRUMENT_DRIVERS
        and unit not in WRITER_REFUSES_A_NON_PERSON
    ]

    assert not undriven, f"no owner-driven proof that its commit is an instrument one: {undriven}"


@pytest.mark.parametrize(
    "driver", list(INSTRUMENT_DRIVERS.values()), ids=[census_name(u) for u in INSTRUMENT_DRIVERS]
)
def test_an_instrument_unit_driven_as_the_owner_commits_an_instrument_operation(
    template_vault: Path, driver: Callable[[Path], None]
) -> None:
    driver(template_vault)

    committed = {member.trailer for member in INSTRUMENT_OPERATIONS}
    assert _commit_operation(template_vault) in committed


def _no_listing(configured: object) -> object:
    raise AssertionError("a refused creation lists no vault")


@pytest.mark.parametrize("kind", NOT_A_PERSON)
def test_creating_the_catalog_is_refused_to_a_non_person_where_it_writes_and_nothing_is_made(
    vault_config: Path, tmp_path: Path, kind: PrincipalKind
) -> None:
    before = vault_config.read_bytes()
    folder = tmp_path / "the-catalog"

    with pytest.raises(KnoticaError) as refused:
        create_catalog(
            vault_config,
            "the-catalog",
            folder,
            Principal(kind, "somebody", "mcp"),
            "apply",
            _no_listing,  # type: ignore[arg-type]
        )

    assert refused.value.code is ErrorCode.ACCESS_DENIED
    assert (folder.exists(), vault_config.read_bytes()) == (False, before)


def test_the_units_whose_writer_refuses_a_non_person_are_instrument_units() -> None:
    assert {CLASSIFICATION[unit] for unit in WRITER_REFUSES_A_NON_PERSON} == {"instrument"}


def test_a_non_instrument_unit_driven_as_the_owner_commits_no_instrument_operation(
    template_vault: Path,
) -> None:
    _mark_observed(template_vault)

    committed = {member.trailer for member in INSTRUMENT_OPERATIONS}
    assert _commit_operation(template_vault) not in committed


# ---------------------------------------------------------------------------
# No fix coaches a refused caller to claim to be someone else
# ---------------------------------------------------------------------------

COACHING_WORDS = ("declare", "become")

#: Every fix a refusal can carry, apart from the backstop's, which needs a vault to be raised.
REFUSAL_FIXES = [
    pytest.param(DEFAULT_FIX[ErrorCode.ACCESS_DENIED], id="default-fix-of-the-code"),
    *(
        pytest.param(Refusal(unit_of(cls), cls, kind).fix, id=f"{cls}-to-{kind}")
        for cls in CLASSES
        for kind in KINDS
    ),
]


def assert_never_coaches(fix: str) -> None:
    assert fix.strip()
    for word in COACHING_WORDS:
        assert word not in fix.lower(), fix


@pytest.mark.parametrize("fix", REFUSAL_FIXES)
def test_a_refusal_fix_asks_and_never_coaches_the_caller_to_claim_another_principal(
    fix: str,
) -> None:
    assert_never_coaches(fix)
    assert "ask" in fix.lower(), fix


def test_the_fix_of_an_unclassified_unit_never_coaches_either() -> None:
    assert_never_coaches(Refusal(UNCLASSIFIED, None, "agent").fix)


@pytest.mark.parametrize("operation", INSTRUMENT_MEMBERS, ids=lambda member: member.trailer)
def test_the_backstop_fix_asks_and_never_coaches(
    template_vault: Path, operation: TransactionOperation
) -> None:
    with pytest.raises(KnoticaError) as refused:
        open_transaction(template_vault, operation, Principal("agent", "somebody", "mcp"))

    assert_never_coaches(refused.value.fix)
    assert "ask" in refused.value.fix.lower(), refused.value.fix


def test_the_fix_for_a_withheld_class_is_pinned_in_full() -> None:
    fix = Refusal(unit_of("write"), "write", "agent").fix

    assert fix == (
        "The call needs a principal that has been granted the write class;"
        " ask a principal that holds it to make the call."
    )
