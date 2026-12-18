"""The session layer's two read answers live in core and the adapter re-exports them unchanged."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from knotica.core.session import layer_answers
from knotica.mcp_server import tools_dispatch_session

MOVED = ("hot_read_answer", "progress_read_answer")


@pytest.mark.parametrize("name", MOVED)
def test_the_adapter_re_exports_the_core_answer_itself(name: str) -> None:
    assert getattr(tools_dispatch_session, name) is getattr(layer_answers, name)


@pytest.mark.parametrize("name", MOVED)
def test_the_adapter_still_publishes_the_answer_in_its_all(name: str) -> None:
    assert name in tools_dispatch_session.__all__


@pytest.mark.parametrize("name", MOVED)
def test_the_answer_is_defined_in_core_not_in_the_adapter(name: str) -> None:
    assert getattr(layer_answers, name).__module__ == "knotica.core.session.layer_answers"


def test_the_adapter_no_longer_defines_the_two_answers_or_their_helpers() -> None:
    source = Path(tools_dispatch_session.__file__).read_text(encoding="utf-8")
    defined = {
        node.name for node in ast.walk(ast.parse(source)) if isinstance(node, ast.FunctionDef)
    }

    assert defined.isdisjoint({*MOVED, "_entry", "_stamp"})
