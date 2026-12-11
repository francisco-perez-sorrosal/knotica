"""The principal and the operation every test commit is made under, so no test restates them."""

from __future__ import annotations

from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal

# Not the default of any entry point: a principal that code made up instead of
# forwarding the one it was given cannot read back as this one.
TEST_PRINCIPAL = Principal("human", "test-owner", "cli")
# A record, never a decision, so a commit a test seeds is never a human touch.
TEST_OPERATION = TransactionOperation.REPAIR
