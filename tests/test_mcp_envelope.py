"""Every tool result is built where its text is made safe for MCP's transports.

A vault's JSON record can hold a lone surrogate as an escape; parsed, it is text no
UTF-8 stream can carry, and a result holding it cannot be serialized (over stdio the
session closes instead of answering). The two builders in ``mcp_server/envelope.py``
write such text out as its escape before the structured and the text forms are made,
and a scan of ``src/knotica`` holds that no third builder exists to skip it.
"""

import ast
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from mcp.types import CallToolResult

from knotica.core.errors import ErrorCode, KnoticaError, NotConfiguredCause
from knotica.core.page import TopicNotFoundError
from knotica.mcp_server import envelope

SRC_ROOT = Path(__file__).resolve().parent.parent / "src" / "knotica"
CONSTRUCTOR = "CallToolResult"
#: The only places a tool result is constructed: (module, enclosing function).
BUILDERS = {
    ("mcp_server/envelope.py", "success_result"),
    ("mcp_server/envelope.py", "_error_result"),
}

LONE_SURROGATE = "\udcff"
WRITTEN_OUT = "\\udcff"
ODD = f"what is {LONE_SURROGATE}?"


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda: envelope.success_result({ODD: [ODD]}), id="success"),
        pytest.param(
            lambda: envelope.error_envelope(KnoticaError(ErrorCode.INVALID_ARGUMENT, ODD)),
            id="raised-error",
        ),
        pytest.param(
            lambda: envelope.map_read_exception(TopicNotFoundError(ODD)), id="mapped-error"
        ),
    ],
)
def test_a_result_holding_text_utf8_cannot_carry_serializes_with_its_escape_in_both_forms(
    build: Callable[[], CallToolResult],
) -> None:
    result = build()

    wire = result.model_dump_json()
    text = result.content[0]

    assert WRITTEN_OUT in wire
    assert text.type == "text"
    assert result.structuredContent == json.loads(text.text)


def test_a_clean_success_result_carries_its_payload_unchanged() -> None:
    payload = {"topic": "café", "generations": [{"generation": 1}], "has_more": False}

    result = envelope.success_result(payload)

    assert result.structuredContent == payload


@pytest.mark.parametrize(
    "cause", [None, NotConfiguredCause.NO_VAULT], ids=["no-cause", "with-a-cause"]
)
def test_a_returned_failure_envelope_is_raised_again_with_every_field_it_carries(
    cause: NotConfiguredCause | None,
) -> None:
    sent = KnoticaError(ErrorCode.NOT_CONFIGURED, "Names no vault.", cause=cause)

    with pytest.raises(KnoticaError) as raised:
        envelope.raise_if_error(sent.envelope())

    assert raised.value.envelope() == sent.envelope()
    assert raised.value.not_configured_cause is cause


@pytest.mark.parametrize(
    ("code", "cause"),
    [("NOT_CONFIGURED", "a_cause_from_a_later_build"), ("TOPIC_NOT_FOUND", "no_file")],
    ids=["a-cause-this-build-does-not-know", "a-cause-on-another-code"],
)
def test_a_returned_failure_with_a_cause_it_cannot_carry_is_raised_as_one_that_names_none(
    code: str, cause: str
) -> None:
    returned = {
        "error": {
            "code": code,
            "message": "Refused.",
            "fix": "Do the next thing.",
            "retryable": False,
            "cause": cause,
        }
    }

    with pytest.raises(KnoticaError) as raised:
        envelope.raise_if_error(returned)

    assert (raised.value.code.value, raised.value.not_configured_cause) == (code, None)


def test_a_failure_carrying_named_fields_is_an_error_result_with_every_field_in_both_forms() -> (
    None
):
    failure = {
        **KnoticaError(ErrorCode.GIT_ERROR, "stopped").envelope(),
        "done": [{"kind": "bundle"}],
        "bundle": "a.bundle",
    }

    result = envelope.error_with_fields(failure)

    assert result.isError
    assert result.structuredContent == failure
    assert json.loads(result.content[0].text) == failure


def test_a_payload_with_no_error_is_not_rendered_as_a_failure_with_fields() -> None:
    with pytest.raises(ValueError, match="error"):
        envelope.error_with_fields({"done": []})


def test_the_envelope_builders_are_the_only_places_a_tool_result_is_constructed() -> None:
    sites = sorted(
        site for path in sorted(SRC_ROOT.rglob("*.py")) for site in _constructor_sites(path)
    )

    assert {site[:2] for site in sites} == BUILDERS, sites
    assert len(sites) == len(BUILDERS), sites


def _constructor_sites(path: Path) -> list[tuple[str, str, int]]:
    """Each call of the result's constructor, under any name the module binds it to."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    finder = _ConstructorCalls(_names_bound_to_constructor(tree))
    finder.visit(tree)
    label = path.relative_to(SRC_ROOT).as_posix()
    return [(label, function, line) for function, line in finder.found]


class _ConstructorCalls(ast.NodeVisitor):
    """Collects (innermost enclosing function, line) for each call of the constructor."""

    def __init__(self, names: set[str]) -> None:
        self.names = names
        self.enclosing = ["<module>"]
        self.found: list[tuple[str, int]] = []

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.enclosing.append(node.name)
        self.generic_visit(node)
        self.enclosing.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node: ast.Call) -> None:
        if _callee(node.func) in self.names:
            self.found.append((self.enclosing[-1], node.lineno))
        self.generic_visit(node)


def _names_bound_to_constructor(tree: ast.Module) -> set[str]:
    """The constructor's own name, its import aliases, and names assigned from it."""
    names = {CONSTRUCTOR}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names |= {
                alias.asname or alias.name for alias in node.names if alias.name == CONSTRUCTOR
            }
        if isinstance(node, ast.Assign) and _callee(node.value) in names:
            names |= {target.id for target in node.targets if isinstance(target, ast.Name)}
    return names


def _callee(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None
