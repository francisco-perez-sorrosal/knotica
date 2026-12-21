"""The vault charter's two answers, as the ``vault`` tool and the command line give them."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args

import pytest
from support.vault import run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.record import SCHEMA_VERSION
from knotica.core.principal import Principal
from knotica.core.vault_charter import CHARTER_PATH, RULES
from knotica.mcp_server import tools_dispatch_vault_catalog as payloads
from knotica.mcp_server.tools_dispatch_vault_catalog import (
    VaultCharterDraft,
    charter_payload,
    charter_read_payload,
)

VAULT = "main"
OWNER = Principal("human", "owner", "mcp")
FRAN = Principal("human", "fran", "mcp")
AN_AGENT = Principal("agent", "an-agent", "mcp")
NOW = datetime(2026, 12, 21, 10, 0, 0, tzinfo=UTC)
NOW_TEXT = "2026-12-21T10:00:00Z"
DRAFT_KEYS = [
    "kind",
    "summary",
    "covers",
    "leaves_out",
    "owner_words",
    "approved_at",
    "approved_by",
]


def a_draft(**changes: Any) -> dict[str, Any]:
    draft: dict[str, Any] = {
        "kind": "subject",
        "summary": "Agent memory systems and how they are evaluated.",
        "covers": ["agent memory", "retrieval benchmarks"],
        "leaves_out": ["model training"],
        "owner_words": "I keep what I read about agents that remember.",
    }
    draft.update(changes)
    return draft


@pytest.fixture(autouse=True)
def the_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(payloads, "_clock", lambda: NOW)


def dry(drafted: dict[str, Any] | None = None, **how: Any) -> dict[str, Any]:
    return charter_payload(how.pop("name", VAULT), "dry-run", drafted, how.pop("principal", OWNER))


def approve(drafted: dict[str, Any] | None, principal: Principal = OWNER) -> dict[str, Any]:
    return charter_payload(VAULT, "apply", drafted, principal)


def commit_by_hand(vault: Path, text: str) -> None:
    (vault / CHARTER_PATH).parent.mkdir(parents=True, exist_ok=True)
    (vault / CHARTER_PATH).write_text(text, encoding="utf-8")
    run_git(vault, "add", "--", CHARTER_PATH)
    run_git(vault, "commit", "-q", "-m", "by hand")


def refusal_of(call: Any) -> KnoticaError:
    with pytest.raises(KnoticaError) as refused:
        call()
    return refused.value


# --- the charter's act ---------------------------------------------------------------------


def test_a_dry_run_answers_its_fields_in_the_order_the_interface_fixes(
    vault_config: Path,
) -> None:
    assert list(dry(a_draft())) == [
        "vault",
        "mode",
        "problems",
        "rules",
        "draft",
        "changes",
        "would_commit",
    ]


def test_an_apply_adds_committed_and_commit_after_would_commit(vault_config: Path) -> None:
    answer = approve(a_draft())

    assert list(answer)[-3:] == ["would_commit", "committed", "commit"]
    assert (answer["mode"], answer["committed"]) == ("apply", True)
    assert len(answer["commit"]) == 40


def test_the_vault_is_named_as_it_is_configured_not_by_its_folder(
    vault_config: Path, template_vault: Path
) -> None:
    assert template_vault.name != VAULT
    assert (dry(a_draft())["vault"], approve(a_draft())["vault"]) == (VAULT, VAULT)


def test_nothing_drafted_answers_the_rules_and_a_problem_for_each_missing_field(
    vault_config: Path,
) -> None:
    answer = dry(None)

    assert answer["rules"] == dict(RULES)
    assert list(answer["rules"]) == ["kind", "summary", "covers", "leaves_out", "owner_words"]
    assert [problem["where"] for problem in answer["problems"]] == [
        "kind",
        "summary",
        "covers",
        "owner_words",
    ]


def test_an_omitted_draft_and_an_empty_one_answer_the_same(vault_config: Path) -> None:
    assert dry(None) == dry({})


def test_a_problem_carries_its_kind_where_message_and_fix_in_that_order(
    vault_config: Path,
) -> None:
    (problem,) = dry(a_draft(covers=[f"area {n}" for n in range(13)]))["problems"]

    assert list(problem) == ["kind", "where", "message", "fix"]
    assert (problem["kind"], problem["where"]) == ("too_many_items", "covers")


def test_the_draft_is_null_while_any_problem_stands_and_nothing_would_commit(
    vault_config: Path,
) -> None:
    answer = dry(a_draft(summary=""))

    assert answer["draft"] is None
    assert (answer["would_commit"], answer["changes"]) == (
        False,
        {"state": "unchanged", "fields": []},
    )


def test_a_valid_draft_is_answered_as_an_apply_would_store_it_with_its_stamp(
    vault_config: Path,
) -> None:
    answer = dry(a_draft(), principal=FRAN)

    assert list(answer["draft"]) == DRAFT_KEYS
    assert answer["draft"] == {
        **a_draft(),
        "approved_at": NOW_TEXT,
        "approved_by": {"kind": "human", "id": "fran"},
    }
    assert answer["problems"] == []


def test_would_commit_is_true_for_a_new_charter_and_a_changed_one_and_false_for_an_equal_one(
    vault_config: Path,
) -> None:
    assert (dry(a_draft())["would_commit"], dry(a_draft())["changes"]["state"]) == (True, "new")
    approve(a_draft())

    equal = dry(a_draft())
    changed = dry(a_draft(covers=["agent memory"]))

    assert (equal["would_commit"], equal["changes"]) == (
        False,
        {"state": "unchanged", "fields": []},
    )
    assert (changed["would_commit"], changed["changes"]) == (
        True,
        {"state": "replaced", "fields": ["covers"]},
    )


def test_a_dry_run_commits_nothing(vault_config: Path, template_vault: Path) -> None:
    before = run_git(template_vault, "rev-parse", "HEAD")

    dry(a_draft())

    assert run_git(template_vault, "rev-parse", "HEAD") == before
    assert not (template_vault / CHARTER_PATH).exists()


def test_the_principal_declared_on_the_call_is_the_one_the_stamp_names(
    vault_config: Path,
) -> None:
    approve(a_draft(), FRAN)

    assert charter_read_payload(VAULT)["approved_by"] == {"kind": "human", "id": "fran"}


def test_an_apply_equal_to_the_stored_charter_answers_committed_false_and_no_commit(
    vault_config: Path,
) -> None:
    approve(a_draft())

    again = approve(a_draft())

    assert (again["committed"], again["commit"], again["would_commit"]) == (False, None, False)


def test_an_apply_by_a_principal_that_is_not_a_person_is_refused_with_the_persons_fix(
    vault_config: Path, template_vault: Path
) -> None:
    refused = refusal_of(lambda: approve(a_draft(), AN_AGENT))

    assert refused.code is ErrorCode.ACCESS_DENIED
    assert "a person's act" in refused.fix
    assert not (template_vault / CHARTER_PATH).exists()


def test_an_apply_with_problems_standing_is_refused_naming_how_many_and_the_first(
    vault_config: Path,
) -> None:
    refused = refusal_of(lambda: approve(a_draft(summary="", covers=[])))

    assert refused.code is ErrorCode.INVALID_ARGUMENT
    assert refused.message.startswith(
        "Approving main's charter failed because the dry run answers 2"
    )
    assert refused.fix.startswith("Fix each problem a dry run lists")


def test_an_apply_over_a_charter_a_newer_knotica_wrote_is_refused_and_a_read_says_newer(
    vault_config: Path, template_vault: Path
) -> None:
    approve(a_draft())
    held = json.loads((template_vault / CHARTER_PATH).read_text(encoding="utf-8"))
    held["schema_version"] = SCHEMA_VERSION + 1
    commit_by_hand(template_vault, json.dumps(held))

    refused = refusal_of(lambda: approve(a_draft(summary="Changed.")))

    assert refused.code is ErrorCode.INVALID_FRONTMATTER
    assert "newer knotica" in refused.message
    assert charter_read_payload(VAULT)["newer"] is True


def test_an_apply_over_an_unreadable_charter_is_refused_with_the_restore_fix(
    vault_config: Path, template_vault: Path
) -> None:
    commit_by_hand(template_vault, "{ not json")

    refused = refusal_of(lambda: approve(a_draft()))

    assert refused.code is ErrorCode.INVALID_FRONTMATTER
    assert "cannot be read (malformed" in refused.message
    assert "restores .knotica/charter.json" in refused.fix


def test_a_secret_in_the_draft_is_redacted_and_the_answer_carries_the_warning(
    vault_config: Path, template_vault: Path
) -> None:
    secret = "sk-ant-api03-" + "A1b2C3d4" * 6
    answer = approve(a_draft(owner_words=f"My key is {secret} and I keep agents."))

    assert [warning["code"] for warning in answer["warnings"]] == ["SECRET_SCRUBBED"]
    assert secret not in (template_vault / CHARTER_PATH).read_text(encoding="utf-8")


def test_a_mode_that_is_neither_dry_run_nor_apply_is_refused_before_anything_is_read(
    vault_config: Path,
) -> None:
    refused = refusal_of(lambda: charter_payload(VAULT, "later", a_draft(), OWNER))

    assert refused.code is ErrorCode.INVALID_ARGUMENT
    assert "dry-run|apply" in refused.message


# --- the charter's read --------------------------------------------------------------------


def test_a_charter_that_is_set_reads_its_fields_in_the_order_the_interface_fixes(
    vault_config: Path,
) -> None:
    approve(a_draft(covers=["zeta", "alpha", "mu"]), FRAN)

    answer = charter_read_payload(VAULT)

    assert list(answer) == ["vault", "state", *DRAFT_KEYS]
    assert answer["state"] == "set"
    assert answer["covers"] == ["zeta", "alpha", "mu"]
    assert (answer["approved_at"], answer["approved_by"]) == (
        NOW_TEXT,
        {"kind": "human", "id": "fran"},
    )


def test_a_charter_of_this_build_has_no_newer_key(vault_config: Path) -> None:
    approve(a_draft())

    assert "newer" not in charter_read_payload(VAULT)


def test_a_charter_of_a_higher_version_reads_set_with_newer_after_the_stamp(
    vault_config: Path, template_vault: Path
) -> None:
    approve(a_draft())
    held = json.loads((template_vault / CHARTER_PATH).read_text(encoding="utf-8"))
    held["schema_version"] = SCHEMA_VERSION + 1
    commit_by_hand(template_vault, json.dumps(held))

    answer = charter_read_payload(VAULT)

    assert list(answer) == ["vault", "state", *DRAFT_KEYS, "newer"]
    assert answer["newer"] is True


def test_a_vault_with_no_charter_reads_absent_and_says_who_approves_one(
    vault_config: Path,
) -> None:
    assert charter_read_payload(VAULT) == {
        "vault": VAULT,
        "state": "absent",
        "note": (
            "main has no charter. Approving one is a person's act: ask the person to run"
            " /knotica:charter --vault main."
        ),
    }


def test_a_malformed_charter_reads_unreadable_with_its_reason_and_note(
    vault_config: Path, template_vault: Path
) -> None:
    commit_by_hand(template_vault, "{ not json")

    assert charter_read_payload(VAULT) == {
        "vault": VAULT,
        "state": "unreadable",
        "reason": "malformed",
        "note": (
            "main's charter cannot be read (malformed). A person approves it again with"
            " /knotica:charter --vault main; an apply over it is refused until the file is"
            " restored or removed by hand."
        ),
    }


def test_a_link_at_the_charters_place_reads_unreadable_read_failed(
    vault_config: Path, template_vault: Path
) -> None:
    (template_vault / CHARTER_PATH).parent.mkdir(parents=True, exist_ok=True)
    (template_vault / CHARTER_PATH).symlink_to(template_vault / "SCHEMA.md")

    answer = charter_read_payload(VAULT)

    assert (answer["state"], answer["reason"]) == ("unreadable", "read_failed")
    assert "(read_failed)" in answer["note"]


# --- the vault argument --------------------------------------------------------------------


@pytest.mark.parametrize("name", ["", "   "])
def test_no_name_is_refused_with_the_interfaces_words_in_both_acts(
    vault_config: Path, name: str
) -> None:
    for action, call in (
        ("charter", lambda: dry(a_draft(), name=name)),
        ("charter_read", lambda: charter_read_payload(name)),
    ):
        refused = refusal_of(call)
        assert refused.code is ErrorCode.INVALID_ARGUMENT
        assert refused.message == f"vault action={action} failed because it names no vault."
        assert refused.fix == "Pass name=<configured vault>; vault action=list names them."


def test_a_name_no_configuration_holds_is_not_configured(vault_config: Path) -> None:
    assert refusal_of(lambda: charter_read_payload("nowhere")).code is ErrorCode.NOT_CONFIGURED
    assert refusal_of(lambda: dry(a_draft(), name="nowhere")).code is ErrorCode.NOT_CONFIGURED


# --- the draft's published description ----------------------------------------------------


def test_the_draft_argument_is_its_own_alias_whose_omission_is_an_empty_draft() -> None:
    description = get_args(VaultCharterDraft)[1].description

    assert "'kind'" in description
    assert "Omitted, nothing is drafted" in description
    assert "keeps the stored" not in description
