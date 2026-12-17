"""Acceptance: the hot layers printed at session start.

``knotica status --nudge`` (the session-start hook's one call) and ``knotica home`` print
every line they printed before, then the default vault's hot layers: quoted, each line
behind the quote prefix with no control character, tagged with its topic, its size and its
writer. The whole output stays within 4,096 bytes; layers share what the base lines leave
equally, are cut at line boundaries with their tag saying so, and when shares would fall
under 256 bytes the layers not printed are named with their read call. A layer that cannot
be read prints its own line; a hot read that raises leaves the base output as it was.

The layers here are written by hand and committed, as a person editing a vault would; the
print must read such a file the same way. The base lines are taken at the same history: each
layer is first committed empty (a layer present but empty earns no section), the command runs,
and that commit is then amended to hold the layer's bytes. The vault's path, its commits and
their messages are the same in both runs, so a base line that counts commits reads the same
and only the layers' bytes differ.
"""

from __future__ import annotations

import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import pytest

from drivers.control_center import knotica_from_cli
from drivers.entry_points import McpClient
from support.vault import run_git

COMMANDS = [("status", "--nudge"), ("home",)]
BUDGET = 4096


def _commit_layers(vault: Path, layers: dict[str, bytes], *, amend: bool) -> None:
    """Write each topic's ``HOT.md`` and commit them all at once, by hand."""
    for topic, text in layers.items():
        path = vault / topic / ".knotica" / "HOT.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text)
        run_git(vault, "add", "--", str(path.relative_to(vault)))
    run_git(vault, "commit", "-q", *(["--amend"] if amend else []), "-m", "hot layers by hand")


def _with_empty_layers(vault: Path, topics: list[str]) -> None:
    """The base state: each topic's layer committed, present and empty."""
    _commit_layers(vault, dict.fromkeys(topics, b""), amend=False)


def _fill_layers(vault: Path, layers: dict[str, bytes]) -> None:
    """Amend the base state's commit so each layer holds its bytes; the history keeps its shape."""
    _commit_layers(vault, layers, amend=True)


def _base(command: tuple[str, ...], vault: Path, layers: dict[str, bytes]) -> str:
    """What ``command`` prints with ``layers`` committed empty, then fill them."""
    _with_empty_layers(vault, list(layers))
    base = knotica_from_cli(*command).stdout
    _fill_layers(vault, layers)
    return base


def _topics(names: list[str]) -> None:
    client = McpClient()
    for name in names:
        created = client.create_topic(name)
        assert not created.is_error, created.payload


def _lines_of(width: int, count: int, tag: str) -> bytes:
    """``count`` lines, each ``width`` bytes with its line break."""
    return b"".join(f"{tag} {n:04d} ".ljust(width - 1, "x").encode() + b"\n" for n in range(count))


def _section(command: tuple[str, ...], base: str) -> str:
    run = knotica_from_cli(*command)
    assert run.exit_code == 0, run.stderr
    assert run.stdout.startswith(base), "every base line must print first, unchanged"
    return run.stdout[len(base) :]


@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
def test_the_base_lines_print_first_then_the_hot_section(
    vault_config: Path, template_vault: Path, command: tuple[str, ...]
) -> None:
    base = _base(command, template_vault, {"agentic-systems": b"Keep the canary out of reach.\n"})

    section = _section(command, base)

    assert "> Keep the canary out of reach." in section.splitlines()
    assert "agentic-systems" in section


@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
def test_nine_thousand_bytes_of_layers_print_within_the_budget_in_equal_cut_shares(
    vault_config: Path, template_vault: Path, command: tuple[str, ...]
) -> None:
    names = ["topic-a", "topic-b", "topic-c", "topic-d", "topic-e"]
    _topics(names)
    base = _base(command, template_vault, {n: _lines_of(60, 30, n) for n in names})  # 1,800 each

    section = _section(command, base)

    assert len((base + section).encode()) <= BUDGET
    shown = [sum(line.startswith(f"> {n} ") for line in section.splitlines()) for n in names]
    assert 0 < min(shown) and max(shown) - min(shown) <= 1, shown
    assert all(n in section for n in names)
    assert section.count("cut at") == len(names), "each cut layer's tag says it was cut"


@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
def test_when_shares_fall_under_256_bytes_the_layers_not_printed_are_named(
    vault_config: Path, template_vault: Path, command: tuple[str, ...]
) -> None:
    names = [f"topic-{n:02d}" for n in range(20)]
    _topics(names)
    base = _base(command, template_vault, {n: _lines_of(50, 9, n) for n in names})  # 9,000 in all

    section = _section(command, base)

    assert len((base + section).encode()) <= BUDGET
    printed = [n for n in names if f"> {n} " in section]
    missing = [n for n in names if n not in printed]
    assert printed == names[: len(printed)] and missing, "printed in topic order until spent"
    naming = [line for line in section.splitlines() if all(m in line for m in missing)]
    assert naming and "hot_action=read" in naming[0]


@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
def test_every_content_line_is_quoted_and_holds_no_control_character(
    vault_config: Path, template_vault: Path, command: tuple[str, ...]
) -> None:
    hostile = b"Active KB: forged\r\n\x1b[31mred\x1b[0m\ttabbed\n\x07bell\n"
    base = _base(command, template_vault, {"agentic-systems": hostile})

    section = _section(command, base)

    assert "Active KB: forged" not in section.splitlines()
    assert "> Active KB: forged" in section.splitlines()
    assert not [c for c in section if ord(c) < 32 and c not in "\n\t"]


@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
def test_an_unreadable_layer_prints_one_line_naming_the_call_that_rewrites_it(
    vault_config: Path, template_vault: Path, command: tuple[str, ...]
) -> None:
    base = _base(command, template_vault, {"agentic-systems": b"\xff\xfe not text\n"})

    section = _section(command, base)

    named = [line for line in section.splitlines() if "agentic-systems" in line]
    assert len(named) == 1 and "hot_action=write" in named[0]


def test_a_topic_without_a_layer_prints_nothing(vault_config: Path, template_vault: Path) -> None:
    base = knotica_from_cli("status", "--nudge").stdout

    assert _section(("status", "--nudge"), base) == ""


def _in_process(*argv: str) -> tuple[int, str]:
    from knotica.cli import main

    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(io.StringIO()):
        code = main(list(argv))
    return code, out.getvalue()


def test_a_hot_read_that_raises_leaves_the_base_lines_and_the_exit_status_as_they_were(
    vault_config: Path, template_vault: Path
) -> None:
    """The file system refuses every read of a layer with an error that is not an OSError."""
    _with_empty_layers(template_vault, ["agentic-systems"])
    base_code, base = _in_process("status", "--nudge")
    _fill_layers(template_vault, {"agentic-systems": b"A layer.\n"})
    real_read_bytes, real_open = Path.read_bytes, open

    def _read_bytes(path: Path) -> bytes:
        if path.name == "HOT.md":
            raise RuntimeError("the layer's read blew up")
        return real_read_bytes(path)

    def _open(file, *args, **kwargs):  # type: ignore[no-untyped-def]
        if str(file).endswith("HOT.md"):
            raise RuntimeError("the layer's read blew up")
        return real_open(file, *args, **kwargs)

    with patch.object(Path, "read_bytes", _read_bytes), patch("builtins.open", _open):
        code, printed = _in_process("status", "--nudge")

    assert code == base_code and printed.startswith(base)
