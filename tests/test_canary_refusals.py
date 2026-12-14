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
from knotica.evals.canary.output import LocalPath, Refused, RefusalReason, TopicName
from knotica.evals.canary.refusals import SENTENCES, unreadable_notice
from knotica.evals.canary.seal import UnloadableReason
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
    assert "\nTo fix: drop the candidates the summary counts as scrubbed" in printed
    assert printed.count("\n") == 1


def test_nothing_is_said_of_a_canary_that_was_read_and_one_line_of_one_that_was_not() -> None:
    assert unreadable_notice(None) == ""
    for reason in UnloadableReason:
        said = unreadable_notice(reason)
        assert said.count("\n") == 0 and f"({reason.value})" in said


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


#: The value module holds the one path function and the unreadable-canary line a generation's
#: run needs, a few lines past the four hundred the other two keep to.
LINE_LIMITS = {"output.py": 410, "tables.py": 400, "refusals.py": 400}


@pytest.mark.parametrize("name", LINE_LIMITS)
def test_no_module_of_the_act_passes_its_line_limit(name: str) -> None:
    assert (SRC / name).read_text(encoding="utf-8").count("\n") <= LINE_LIMITS[name]
