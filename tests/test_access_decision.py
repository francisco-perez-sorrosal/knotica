"""The access decision: who may act on a unit, decided from the unit's class and the kind alone."""

from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import get_args

import pytest

from knotica.core import access
from knotica.core.access import SHIPPED_POLICY, AccessRequest, Policy, Refusal, decide
from knotica.core.capabilities import (
    CLASSES,
    CLASSIFICATION,
    SCHEDULED_PASS,
    CapabilityClass,
    CommandUnit,
    McpUnit,
    Unit,
    census_name,
)
from knotica.core.principal import Principal, PrincipalKind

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
