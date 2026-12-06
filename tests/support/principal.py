"""The principal every test commit is made under, so no test restates it."""

from __future__ import annotations

from knotica.core.principal import Principal

TEST_PRINCIPAL = Principal("human", "owner", "cli")
