"""The principal and the operation every test commit is made under, so no test restates them."""

from __future__ import annotations

from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal

TEST_PRINCIPAL = Principal("human", "owner", "cli")
TEST_OPERATION = TransactionOperation.WRITE_PAGE
