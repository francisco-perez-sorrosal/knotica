"""The ``vault`` dispatcher's ``overview`` action: its refusals, its description, its answer.

The dispatcher is registered alone on a bare server, so what these cases read is the action's
own adapter; the answer's content is the reader's (``tests/test_overview_read.py``) and the
surfaces' behaviour is pinned by the acceptance suite over the real transport.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from support.dispatch import build_dispatch_server, call_tool, list_tools, payload_of

from knotica.core.errors import DEFAULT_FIX, ErrorCode
from knotica.core.overview import Overview, render_overview
from knotica.core.overview_read import read_overview
from knotica.mcp_server.tools_dispatch_vault import register_dispatch_vault_tools


def _call(arguments: dict[str, Any]) -> Any:
    server = build_dispatch_server(register_dispatch_vault_tools)
    return call_tool(server, "vault", arguments)


def _vault_tool() -> Any:
    (tool,) = list_tools(build_dispatch_server(register_dispatch_vault_tools))
    return tool


def _configure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str | None) -> Path:
    config = tmp_path / "config.toml"
    if text is not None:
        config.write_text(text, encoding="utf-8")
    monkeypatch.setenv("KNOTICA_CONFIG", str(config))
    return config


@pytest.mark.parametrize(
    "config_text",
    [
        pytest.param(None, id="no-configuration-file"),
        pytest.param("schema_version = 1\ndefault_vault = [unclosed\n", id="not-valid-toml"),
        pytest.param('schema_version = 1\ndefault_vault = "main"\n', id="names-no-vault"),
    ],
)
def test_no_vault_configured_is_refused_not_configured_with_the_house_fix(
    config_text: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(monkeypatch, tmp_path, config_text)

    result = _call({"action": "overview"})

    assert result.isError is True
    error = payload_of(result)["error"]
    assert error["code"] == ErrorCode.NOT_CONFIGURED.value
    assert error["fix"] == DEFAULT_FIX[ErrorCode.NOT_CONFIGURED]
    assert error["message"]


@pytest.mark.parametrize(
    ("config_text", "cause"),
    [
        pytest.param(None, "no_file", id="no-configuration-file"),
        pytest.param(
            "schema_version = 1\ndefault_vault = [unclosed\n", "invalid_file", id="not-valid-toml"
        ),
        pytest.param(
            'schema_version = 1\ndefault_vault = "main"\n', "no_vault", id="names-no-vault"
        ),
    ],
)
def test_the_refusal_names_its_cause(
    config_text: str | None, cause: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(monkeypatch, tmp_path, config_text)

    error = payload_of(_call({"action": "overview"}))["error"]

    assert error["cause"] == cause


def test_a_configuration_path_that_cannot_be_read_is_refused_as_an_unreadable_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(monkeypatch, tmp_path, None).mkdir()

    error = payload_of(_call({"action": "overview"}))["error"]

    assert (error["code"], error["cause"]) == ("NOT_CONFIGURED", "unreadable_file")


def test_the_refusal_names_the_configurations_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _configure(monkeypatch, tmp_path, "schema_version = 1\ndefault_vault = [unclosed\n")

    message = payload_of(_call({"action": "overview"}))["error"]["message"]

    assert str(config) in message


def test_the_answer_is_the_overview_the_reader_gives(
    vault_config: Path, template_vault: Path
) -> None:
    del template_vault
    overview = read_overview(vault_config)
    assert isinstance(overview, Overview)

    payload = payload_of(_call({"action": "overview"}))

    assert payload == render_overview(overview)


def test_the_only_top_level_field_besides_the_envelopes_is_vaults(vault_config: Path) -> None:
    del vault_config

    payload = payload_of(_call({"action": "overview"}))

    assert "error" not in payload
    assert [name for name in payload if name != "schema_version"] == ["vaults"]


def test_the_other_arguments_are_ignored_as_list_ignores_them(
    vault_config: Path, template_vault: Path
) -> None:
    del vault_config, template_vault
    bare = payload_of(_call({"action": "overview"}))

    noisy = payload_of(
        _call({"action": "overview", "name": "nope", "path": "/nowhere", "topic": "ghost"})
    )

    assert noisy == bare


def test_the_action_is_case_insensitive_like_every_action_of_the_dispatcher(
    vault_config: Path,
) -> None:
    del vault_config

    assert payload_of(_call({"action": " Overview "})) == payload_of(_call({"action": "overview"}))


def test_a_folder_name_no_utf8_stream_carries_is_answered_as_its_escape(
    vault_config: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del vault_config, template_vault
    answer = {"vaults": [{"name": "caf\udce9"}]}
    monkeypatch.setattr(
        "knotica.mcp_server.tools_dispatch_vault.render_overview", lambda _overview: answer
    )

    result = _call({"action": "overview"})

    assert result.isError is False
    text = result.content[0].text
    assert "\udce9" not in text
    assert json.loads(text)["vaults"][0]["name"] != answer["vaults"][0]["name"]


def test_the_description_states_the_overview_after_the_list_action() -> None:
    description = _vault_tool().description

    listing = description.index("action=list")
    overview = description.index("action=overview")
    assert listing < overview < description.index("action=use")
    assert "never compare, rank or total two" in description
    assert "pass vault=<name> to the lane tools" in description


def test_the_name_parameter_says_it_is_ignored_by_list_and_overview() -> None:
    help_text = _vault_tool().inputSchema["properties"]["name"]["description"]

    assert "ignored by 'list' and 'overview'" in help_text


def test_the_action_parameter_publishes_overview_among_its_actions() -> None:
    schema = _vault_tool().inputSchema["properties"]["action"]

    assert "overview" in json.dumps(schema)


def test_use_on_a_root_the_process_may_not_search_makes_it_the_default_and_says_not_ready(
    vault_config: Path, template_vault: Path
) -> None:
    del vault_config
    template_vault.chmod(0o000)
    try:
        result = _call({"action": "use", "name": "main"})
    finally:
        template_vault.chmod(0o700)

    payload = payload_of(result)
    assert (result.isError, payload["active_vault"], payload["ready"], payload["path"]) == (
        False,
        "main",
        False,
        "",
    )
