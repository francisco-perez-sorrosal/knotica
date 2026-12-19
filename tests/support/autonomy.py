"""Switching a topic's unattended work on, the way a person does, for tests that drive the loop."""

from __future__ import annotations

from pathlib import Path

from support.principal import TEST_PRINCIPAL

from knotica.core.operations.switch_autonomy import switch_autonomy
from knotica.store import LocalFSStore


def switch_topic_on(vault: Path, topic: str) -> None:
    """Switch ``topic`` on in ``vault`` through the production writer, as a person, in one commit.

    A commit made by the loop's own principal on a topic that reads off is refused where it is
    made; a test that simulates unattended work calls this first. A person's own commit needs
    no switch.
    """
    switch_autonomy(LocalFSStore(vault), vault, topic=topic, state="on", principal=TEST_PRINCIPAL)
