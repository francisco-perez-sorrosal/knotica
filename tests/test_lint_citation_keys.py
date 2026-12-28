"""What lint takes for a citation key in a page's text: a whole word that holds a year, outside code.

A page that named the Python driver ``pg8000`` was reported as citing a source nobody stored. The
word has the letters and the four digits of a key, but no year, and it stood in code. Each such
page lowered its topic's score, and a page that newly named the driver failed the structure floor.

A key is written as the ingest prompt asks: the first author's surname, the year, a short tag, and
a section's suffix where a source is stored in chunks. What a page declares under ``sources`` is a
key whatever its shape, so nothing here touches that half of the check.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from knotica.core.lint import LintCheck, lint_vault
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
PAGE = f"{TOPIC}/a-page-of-prose.md"


def _unresolved(vault: Path, body: str) -> list[str]:
    """The findings on a page that declares no source and holds ``body``."""
    front = (
        "---\ntitle: A page of prose\ntype: concept\ncreated: 2026-12-28\n"
        "updated: 2026-12-28\ntags: []\nsources: []\n---\n\n# A page of prose\n\n"
    )
    (vault / PAGE).write_text(f"{front}{body}\n", encoding="utf-8")
    return [
        violation.message
        for violation in lint_vault(LocalFSStore(vault), TOPIC)
        if violation.check == LintCheck.CITATION_UNRESOLVED and violation.path == PAGE
    ]


@pytest.mark.parametrize(
    "body",
    [
        "The pure-Python driver `pg8000` works where the native wheel does not.",
        "The pure-Python driver pg8000 works where the native wheel does not.",
        "It listens on port8080, and writes its dates as iso8601 asks.",
        "The image was built on ubuntu2204.",
    ],
    ids=["a driver in code", "a driver in prose", "a port and a standard", "a release"],
)
def test_a_word_whose_four_digits_are_no_year_is_no_citation(
    template_vault: Path, body: str
) -> None:
    assert _unresolved(template_vault, body) == []


@pytest.mark.parametrize(
    "body",
    [
        "Set the target to `es2022` in the compiler's options.",
        "```toml\ntarget = es2022\n```",
        "~~~\nbuilt on windows2019 and run on ubuntu2004\n~~~",
    ],
    ids=["a code span", "a fenced block", "a block fenced with tildes"],
)
def test_a_word_inside_code_is_no_citation(template_vault: Path, body: str) -> None:
    assert _unresolved(template_vault, body) == []


@pytest.mark.parametrize(
    "body",
    [
        "Llama2024x is the name of a model.",
        "The snapshot is opus20250101.",
        "The folder is win2019_images.",
        "The build is release2024Final.",
    ],
    ids=["a capital before", "a date of eight digits", "an underscore after", "a capital after"],
)
def test_a_part_of_a_longer_word_is_no_citation(template_vault: Path, body: str) -> None:
    assert _unresolved(template_vault, body) == []


@pytest.mark.parametrize(
    ("body", "key"),
    [
        (
            "Loss looms larger than gain (tversky1979prospect §2).",  # id-citation-discipline:ignore
            "tversky1979prospect",
        ),
        ("The first theory of risk is bernoulli1738risk.", "bernoulli1738risk"),
        ("A survey sorts the forms [hu2025memory-s3-forms].", "hu2025memory-s3-forms"),
        ("In sources/agentic-systems/zhao2031unstored.md it is said.", "zhao2031unstored"),
        ("Run `make` first; then read zhao2031unstored.", "zhao2031unstored"),
        ("```\ncode\n```\nAfter the block, zhao2031unstored.", "zhao2031unstored"),
        ("It is *zhao2031unstored*'s claim, and nobody else's.", "zhao2031unstored"),
    ],
    ids=[
        "in parentheses, with a section",
        "a year of the eighteenth century",
        "a section's chunk, in brackets",
        "in a path",
        "beside a code span",
        "after a fenced block",
        "in emphasis, with a possessive",
    ],
)
def test_a_key_that_names_no_stored_source_is_still_found(
    template_vault: Path, body: str, key: str
) -> None:
    findings = _unresolved(template_vault, body)

    assert len(findings) == 1
    assert f"'{key}'" in findings[0]
