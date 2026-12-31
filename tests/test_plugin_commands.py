"""The plugin's slash commands work from the plugin alone, on whatever the user typed.

A command's body is text Claude Code fills in and, on a ``!`` line, runs before the model reads
anything. Three ways to lose the whole command there, each of which shipped:

- **A numbered argument.** Claude Code counts from zero, so ``$1`` is the second argument, and a
  shell line whose number has no argument is refused. A named argument that was left out is empty.
- **A bare ``knotica``.** A plugin install puts none on the user's path; where the terminal has
  one, it is another build than the server the same command talks to.
- **A shell line its own permissions do not cover**, which stops for an approval nobody is asked.
"""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

import pytest
import yaml

from knotica.cli import build_parser

REPO_ROOT = Path(__file__).resolve().parents[1]
COMMANDS = {
    path.stem: path.read_text(encoding="utf-8")
    for path in sorted((REPO_ROOT / "commands").glob("*.md"))
    if path.name != "CLAUDE.md"
}

#: How a command starts the plugin's own build, lean or with the headless extra.
OWN_BUILD = re.compile(r'uvx --from "\$\{CLAUDE_PLUGIN_ROOT\}(?:\[evals\])?" knotica ')

_NUMBERED = re.compile(r"\$\d|\$ARGUMENTS\[")
_NAMED = re.compile(r"\$([a-z_]+)")
_BASH_PERMISSION = re.compile(r"Bash\((.*?)(?::\*)?\)")
_KEEPS_A_FAILURE = " 2>&1 || true"


def _frontmatter(text: str) -> dict:
    return yaml.safe_load(text.split("---\n")[1])


def _shell_lines(text: str) -> list[str]:
    return re.findall(r"!`([^`]+)`", text)


SHELL_LINES = [
    pytest.param(name, line, id=f"{name}-{index}")
    for name, text in COMMANDS.items()
    for index, line in enumerate(_shell_lines(text))
]


@pytest.mark.parametrize("name", COMMANDS)
def test_a_command_names_its_arguments_and_never_numbers_them(name: str) -> None:
    assert _NUMBERED.findall(COMMANDS[name]) == []


@pytest.mark.parametrize("name", COMMANDS)
def test_every_argument_a_command_uses_is_declared(name: str) -> None:
    declared = set(_frontmatter(COMMANDS[name]).get("arguments", []))

    assert set(_NAMED.findall(COMMANDS[name])) == declared


@pytest.mark.parametrize(("name", "line"), SHELL_LINES)
def test_a_shell_line_runs_the_plugins_own_build(name: str, line: str) -> None:
    assert OWN_BUILD.match(line), f"{name} runs `{line}`, which a plugin-only install may not have"


@pytest.mark.parametrize(("name", "line"), SHELL_LINES)
def test_a_shell_line_is_covered_by_its_commands_own_permissions(name: str, line: str) -> None:
    allowed = [
        match.group(1)
        for tool in _frontmatter(COMMANDS[name])["allowed-tools"]
        for match in [_BASH_PERMISSION.fullmatch(tool)]
        if match
    ]

    assert any(line.startswith(prefix) for prefix in allowed), (name, line, allowed)


@pytest.mark.parametrize(("name", "line"), SHELL_LINES)
def test_no_free_text_enters_a_shell_line(name: str, line: str) -> None:
    # A quote mark in a question or a claim would end the line's own quoting.
    assert "$ARGUMENTS" not in line, name


@pytest.mark.parametrize(
    "name", ["curate", "doctor", "ingest", "lint", "loop", "migrate", "status"]
)
def test_a_shell_line_is_one_the_cli_accepts_with_every_argument_left_out(name: str) -> None:
    (line,) = _shell_lines(COMMANDS[name])
    typed = _NAMED.sub("", OWN_BUILD.sub("", line).removesuffix(_KEEPS_A_FAILURE))

    parser, _ = build_parser()

    assert parser.parse_args(shlex.split(typed)).command


@pytest.mark.parametrize("name", ["doctor", "loop"])
def test_a_failing_check_still_reaches_the_reader(name: str) -> None:
    # Claude Code drops the whole command when its shell line exits with an error.
    (line,) = _shell_lines(COMMANDS[name])

    assert line.endswith(_KEEPS_A_FAILURE)


def test_the_plugin_ships_no_executables_folder() -> None:
    # The terminal's own `knotica` would win over one in there, and claude.ai refuses the plugin.
    assert not (REPO_ROOT / "bin").exists()


def test_the_session_hook_runs_from_a_folder_with_a_space_in_its_name() -> None:
    hooks = json.loads((REPO_ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    (entry,) = hooks["hooks"]["SessionStart"]
    command = entry["hooks"][0]["command"].replace("${CLAUDE_PLUGIN_ROOT}", "/a folder/knotica")

    assert shlex.split(command) == ["sh", "/a folder/knotica/hooks/session_start.sh"]
