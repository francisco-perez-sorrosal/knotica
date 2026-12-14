"""The refusal sentences of the canary acts (``evals.canary.refusals``): where they live and what they hold.

Every closed reason has its sentence and its fix in one module, so that no layout or value
module grows a refusal of its own and none can be added without its words. What each
sentence prints is asserted word for word in the generation and freeze test files; here is
the structure that holds them together.
"""

import ast
from pathlib import Path

import pytest

from knotica.evals.canary import output, refusals
from knotica.evals.canary.output import (
    Act,
    LocalPath,
    Refused,
    RefusalReason,
    TopicName,
    VaultName,
    VaultRef,
    refusal_for_failure,
)
from knotica.evals.canary.refusals import CanaryChanged
from knotica.evals.canary.seal import CandidateId, Digest, DocumentKey
from knotica.evals.canary.refusals import SENTENCES, unreadable_notice
from knotica.evals.canary.seal import UnloadableReason
from knotica.evals.canary.summary import ModelName
from knotica.evals.llm import API_KEY_ENV_VAR, OAUTH_TOKEN_ENV_VAR

SRC = Path(__file__).resolve().parent.parent / "src" / "knotica" / "evals" / "canary"
TOPIC = TopicName("memory-core")


def test_the_closed_reasons_are_defined_where_their_words_are() -> None:
    assert RefusalReason.__module__ == "knotica.evals.canary.refusals"
    assert output.RefusalReason is refusals.RefusalReason


def test_every_closed_reason_has_a_sentence_and_no_sentence_has_a_reason_outside_the_set() -> None:
    assert set(SENTENCES) == set(RefusalReason)


@pytest.mark.parametrize("name", ["output", "tables"])
def test_neither_the_values_nor_the_layouts_hold_a_refusal_sentence(name: str) -> None:
    text = (SRC / f"{name}.py").read_text(encoding="utf-8")

    assert "To fix" not in text and "nothing was called" not in text


def test_a_refusal_is_the_what_then_the_fix_on_two_lines() -> None:
    printed = refusals.refusal(Refused(reason=RefusalReason.FAILED))

    assert printed.count("\n") == 1
    assert printed.startswith("knotica: ") and "\nTo fix: " in printed


def test_a_refusal_whose_sentence_names_the_topic_cannot_be_built_without_it() -> None:
    with pytest.raises(ValueError, match="names the topic"):
        Refused(reason=RefusalReason.NO_STAGING_FILE)

    Refused(reason=RefusalReason.NO_STAGING_FILE, topic=TOPIC)


def test_a_refusal_that_is_not_built_from_a_closed_reason_is_a_type_error() -> None:
    with pytest.raises(TypeError, match="closed reason"):
        Refused(reason="no-staging-file", topic=TOPIC)  # type: ignore[arg-type]


def test_a_ref_that_names_no_commit_is_refused_naming_the_flag_and_nothing_given() -> None:
    printed = refusals.refusal(Refused(reason=RefusalReason.UNKNOWN_REF))

    assert printed.startswith("knotica: --ref names no single commit of the vault")
    assert "\nTo fix: " in printed


def test_a_missing_credential_names_both_variables_the_client_reads() -> None:
    printed = refusals.refusal(Refused(reason=RefusalReason.NO_CREDENTIAL))

    assert OAUTH_TOKEN_ENV_VAR in printed and API_KEY_ENV_VAR in printed
    assert "nothing was called" in printed


def test_a_vault_that_would_not_ignore_the_files_names_the_two_lines_to_add() -> None:
    lines = (LocalPath("first/pattern"), LocalPath("second/pattern"))

    printed = refusals.refusal(Refused(reason=RefusalReason.IGNORE_RULE, paths=lines))

    assert "first/pattern" in printed and "second/pattern" in printed
    with pytest.raises(ValueError, match="two"):
        Refused(reason=RefusalReason.IGNORE_RULE)


def test_a_set_that_cannot_be_stored_as_signed_says_so_and_names_no_count_text_or_id() -> None:
    refused = Refused(reason=RefusalReason.UNSTORABLE_SET)

    printed = refusals.refusal(refused)

    assert printed.startswith("knotica: the set cannot be stored as signed")
    assert "\nTo fix: read the review sheet for a candidate that holds a token" in printed
    assert printed.count("\n") == 1


def test_nothing_is_said_of_a_canary_that_was_read_and_one_line_of_one_that_was_not() -> None:
    assert unreadable_notice(None) == ""
    for reason in UnloadableReason:
        said = unreadable_notice(reason)
        assert said.count("\n") == 0 and f"({reason.value})" in said


# --- What a person is told: the vault, the shapes, the act ----------------------------------

VAULT = VaultRef(name=VaultName("work"), path=LocalPath("/home/me/vaults/work"))
FREE_TEXT = "which ferry sails at dawn"


def test_a_refusal_names_the_vault_it_acted_on_and_says_there_is_no_flag_for_another() -> None:
    printed = refusals.refusal(Refused(reason=RefusalReason.UNKNOWN_REF, vault=VAULT))

    assert printed.splitlines()[-1] == (
        "Vault: work (/home/me/vaults/work), the configuration's default; "
        "these commands take no flag to name another."
    )


def test_a_refusal_with_no_vault_said_nothing_of_one() -> None:
    assert "Vault:" not in refusals.refusal(Refused(reason=RefusalReason.UNKNOWN_REF))


def test_a_drop_that_is_not_an_id_is_counted_and_never_echoed() -> None:
    values = (CandidateId("canary-0123456789abcdef"), CandidateId(FREE_TEXT))

    printed = refusals.refusal(Refused(reason=RefusalReason.UNKNOWN_DROP_ID, ids=values))

    assert "canary-0123456789abcdef and 1 value of another shape (not shown)" in printed
    assert FREE_TEXT not in printed


def test_a_malformed_drop_is_refused_by_its_count_and_nothing_typed_is_shown() -> None:
    printed = refusals.refusal(Refused(reason=RefusalReason.MALFORMED_DROP_ID, counts=(2,)))

    assert printed.startswith("knotica: 2 of the values given with --drop are not a candidate id")
    assert "copy each id in full" in printed


def test_an_excluded_document_key_is_echoed_only_when_it_has_the_shape_of_one() -> None:
    sha = "6791b9e3" + "a1" * 16
    refused = Refused(
        reason=RefusalReason.UNKNOWN_DOCUMENT,
        topic=TOPIC,
        ids=(sha, DocumentKey("roadmapp"), DocumentKey(FREE_TEXT)),  # type: ignore[arg-type]
    )

    printed = refusals.refusal(refused)

    assert "roadmapp and 1 value of another shape (not shown)." in printed
    assert FREE_TEXT not in printed


def test_a_staging_file_that_is_gone_after_a_freeze_says_the_canary_is_in_force() -> None:
    held = Digest("ab" * 32)

    printed = refusals.refusal(
        Refused(reason=RefusalReason.NO_STAGING_FILE, topic=TOPIC, ids=(held,))
    )

    assert f"the canary in force is sha256 {held}." in printed
    assert "generate candidates only to replace this canary" in printed


@pytest.mark.parametrize(
    ("act", "words"),
    [
        (Act.GENERATION, "so a generation cannot be priced; nothing was called."),
        (Act.LOOK, "so a look cannot be priced; nothing was called."),
        (Act.MEASUREMENT, "so a measurement cannot be priced; nothing was called."),
    ],
)
def test_a_model_without_a_price_names_the_act_it_refuses(act: Act, words: str) -> None:
    refused = Refused(reason=RefusalReason.UNPRICED_MODEL, ids=(ModelName("claude-x"),), act=act)

    printed = refusals.refusal(refused)

    assert words in printed and "[models] judge" in printed and "accounting.py" in printed


def test_a_generation_that_cannot_store_its_set_says_what_generation_can_do_about_it() -> None:
    printed = refusals.refusal(Refused(reason=RefusalReason.UNSTORABLE_SET, act=Act.GENERATION))

    assert "billed, and nothing was written" in printed
    assert "different --seed" in printed and "no --drop" in printed


def test_an_act_is_only_taken_by_the_reasons_whose_sentence_depends_on_it() -> None:
    with pytest.raises(ValueError, match="the same for every act"):
        Refused(reason=RefusalReason.UNKNOWN_REF, act=Act.LOOK)


def test_an_ignore_rule_that_a_rule_elsewhere_undoes_says_to_look_for_that_rule() -> None:
    lines = (LocalPath("first/pattern"), LocalPath("second/pattern"))

    printed = refusals.refusal(Refused(reason=RefusalReason.IGNORE_RULE, paths=lines))

    assert "or a rule elsewhere un-ignores them" in printed
    assert "git check-ignore -v" in printed and "beats info/exclude" in printed


def test_a_canary_that_changed_after_the_preview_says_so_and_to_preview_again() -> None:
    refused = refusal_for_failure(CanaryChanged())

    printed = refusals.refusal(refused)

    assert refused.reason is RefusalReason.CANARY_CHANGED
    assert "a freeze replaced it after the preview" in printed
    assert "without --confirm-usd to preview against the canary now in force" in printed


def test_a_failure_says_that_requests_may_have_been_billed_and_a_failed_freeze_that_it_may_have_committed() -> (
    None
):
    generic = refusals.refusal(refusal_for_failure(RuntimeError(FREE_TEXT)))
    freeze = refusals.refusal(refusal_for_failure(RuntimeError(FREE_TEXT), Act.FREEZE))

    assert "some may have been billed" in generic and FREE_TEXT not in generic
    assert "may have committed before it failed" in freeze and FREE_TEXT not in freeze


@pytest.mark.parametrize(
    ("name", "has_the_shape"),
    [
        ("is_candidate_id", "canary-0123456789abcdef"),
        ("is_document_key", "roadmap"),
        ("is_model_name", "claude-sonnet-5"),
        ("is_seed", "5be0d1c49a7f4e0d"),
        ("is_principal_id", "improver-7"),
    ],
)
def test_a_shape_accepts_what_its_maker_makes_and_refuses_free_text(
    name: str, has_the_shape: str
) -> None:
    check = getattr(refusals, name)

    assert check(has_the_shape) and not check(FREE_TEXT)


# --- The modules ---------------------------------------------------------------------


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def _runtime_imports(path: Path) -> set[str]:
    """What a module imports at run time: its top-level statements, not a ``TYPE_CHECKING`` block."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {node.module for node in tree.body if isinstance(node, ast.ImportFrom) and node.module}


def test_the_refusals_are_built_on_the_seal_and_the_layouts_alone_at_run_time() -> None:
    imported = {
        name for name in _runtime_imports(SRC / "refusals.py") if name.startswith("knotica")
    }

    assert imported == {"knotica.evals.canary.seal", "knotica.evals.canary.tables"}


def test_the_layouts_import_no_refusal() -> None:
    assert not any(name.endswith("refusals") for name in _imports(SRC / "tables.py"))


def test_the_refusals_load_no_heavy_library() -> None:
    roots = {name.split(".")[0] for name in _imports(SRC / "refusals.py")}

    assert not roots & {"anthropic", "dspy", "litellm", "httpx", "httpcore", "openai"}


#: The value module holds the closed values of the freeze's preview (the vault, the reasons it
#: is blocked for) and of every refusal; the layouts, the freeze's blocked preview and the
#: closing lines of a short run; the words, the shapes a typed value must have before a
#: sentence may name it and a sentence for every reason of every act.
LINE_LIMITS = {"output.py": 450, "tables.py": 455, "refusals.py": 630}


@pytest.mark.parametrize("name", LINE_LIMITS)
def test_no_module_of_the_act_passes_its_line_limit(name: str) -> None:
    assert (SRC / name).read_text(encoding="utf-8").count("\n") <= LINE_LIMITS[name]
