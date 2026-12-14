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
from knotica.evals.canary.output import Refused, RefusalReason, TopicName
from knotica.evals.canary.refusals import SENTENCES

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


@pytest.mark.parametrize("name", ["output.py", "tables.py", "refusals.py"])
def test_no_module_of_the_act_passes_four_hundred_lines(name: str) -> None:
    assert (SRC / name).read_text(encoding="utf-8").count("\n") <= 400
