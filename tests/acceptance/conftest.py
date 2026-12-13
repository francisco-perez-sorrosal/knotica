"""Marks the outer-loop tests that wait for a part of the canary's build not built yet.

``drivers/canary_parts.py`` holds the list and says why it exists. A listed test is reported as
an expected failure and is not run. A listed id that no test carries any more stops the run, so
the list cannot rot; that check is skipped when the run was narrowed to some tests of a file.
"""

from __future__ import annotations

import pytest

from drivers.canary_parts import NOT_YET_BUILT

_FOLDER = "tests/acceptance/"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    local = {item.nodeid.split(_FOLDER, 1)[-1]: item for item in items if _FOLDER in item.nodeid}
    whole_files = set() if _narrowed(config) else {node.split("::", 1)[0] for node in local}
    for part, waiting in NOT_YET_BUILT.items():
        for node in sorted(waiting):
            if node in local:
                local[node].add_marker(pytest.mark.xfail(reason=f"waits for {part}", run=False))
            elif node.split("::", 1)[0] in whole_files:
                raise pytest.UsageError(
                    f"drivers/canary_parts.py lists a test that is gone: {node}"
                )


def _narrowed(config: pytest.Config) -> bool:
    """Whether the run selects some tests of a file, so that a listed id may be left out."""
    chosen = ("keyword", "markexpr", "lf", "deselect")
    return any(config.getoption(name, None) for name in chosen) or any(
        "::" in argument for argument in config.args
    )
