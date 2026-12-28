"""One odd page costs lint one finding, never the whole answer.

A link that leaves the vault, or a list where frontmatter wants a word, used to raise out of
``lint_vault``: no page of the vault was then reported on.
"""

from pathlib import Path

import pytest
from knotica.core.links import outbound_links
from knotica.core.lint import LintCheck, lint_vault
from knotica.store import LocalFSStore

PAGE = "agentic-systems/agent-memory.md"
OTHER_PAGE = "agentic-systems/workflow-induction.md"
LEAVES_THE_VAULT = ("../../x", "../../../etc/hosts", "/x", "/etc/hosts")


def _append(vault: Path, page: str, text: str) -> None:
    path = vault / page
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def _findings(vault: Path) -> list[tuple[LintCheck, str]]:
    return [(found.check, found.path) for found in lint_vault(LocalFSStore(vault))]


@pytest.mark.parametrize("target", LEAVES_THE_VAULT)
def test_a_link_that_leaves_the_vault_is_an_unresolved_link(
    template_vault: Path, target: str
) -> None:
    _append(template_vault, PAGE, f"\nSee [[{target}]].\n")

    link = outbound_links(LocalFSStore(template_vault), PAGE)[-1]

    assert (link.raw_target, link.resolved) == (target, False)


@pytest.mark.parametrize("target", LEAVES_THE_VAULT)
def test_lint_reports_a_link_that_leaves_the_vault_once_on_its_page(
    template_vault: Path, target: str
) -> None:
    before = _findings(template_vault)
    _append(template_vault, PAGE, f"\nSee [[{target}]].\n")

    added = [found for found in _findings(template_vault) if found not in before]

    assert added == [(LintCheck.LINK_UNRESOLVED, PAGE)]


def test_lint_still_reports_other_pages_beside_a_link_that_leaves_the_vault(
    template_vault: Path,
) -> None:
    _append(template_vault, PAGE, "\nSee [[../../x]].\n")
    _append(template_vault, OTHER_PAGE, "\nSee [[never-written]].\n")

    assert (LintCheck.LINK_UNRESOLVED, OTHER_PAGE) in _findings(template_vault)


@pytest.mark.parametrize("field", ["confidence", "status"])
@pytest.mark.parametrize("value", ["[high]", "[]"])
def test_a_frontmatter_value_that_is_no_word_is_a_finding_on_its_page(
    template_vault: Path, field: str, value: str
) -> None:
    path = template_vault / PAGE
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [line for line in lines if not line.startswith(f"{field}:")]
    path.write_text("".join([kept[0], f"{field}: {value}\n", *kept[1:]]), encoding="utf-8")

    messages = [
        found.message for found in lint_vault(LocalFSStore(template_vault)) if found.path == PAGE
    ]

    assert any(field in message and "must be one of" in message for message in messages), messages
