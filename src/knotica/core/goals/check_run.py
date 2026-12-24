"""The command line's capped bulk run of goal checks.

``run_checks`` asks each goal it is given, in the order it is given, as one confirmed check
apiece (``ask_and_record``: one commit each). Every request goes through a client that totals
what the requests cost at the price table. The amount the owner confirmed gates the start of a
check and never a request inside one: a goal is quoted when its turn comes, and its check
starts only while what is left of the amount covers the quote (two queries for a goal that has
never closed, one otherwise). A check that started is finished, so a first close never loses
its sibling to the amount: that close is the one moment the sibling is asked. A run therefore
passes the amount only by what its last check cost above its quote. A model the price table
does not price quotes and totals as free: whoever starts a run refuses an unpriced model
first, since an amount cannot cap what is not priced.

The run stops at the first thing that makes going on unsound and says which it was (``Stopped``);
what it had checked by then stays recorded. Whoever runs it owns the confirmation, the client,
the clock and the printing: nothing here reads the wall clock or builds a client.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePath
from typing import Literal

from knotica.core.errors import KnoticaError
from knotica.core.goals.check import CheckResult, Failed, ask_and_record, quote_check
from knotica.core.models_config import ModelsConfig, resolve_models_config
from knotica.core.operations.goals_record import Clock, NotRecorded
from knotica.core.principal import Principal
from knotica.core.vcs import VaultVcs
from knotica.evals.harness.accounting import PACKAGED_PRICES, UsageAccountingClient
from knotica.evals.llm import LLMClient
from knotica.store import VaultStore

__all__ = ["RunOutcome", "Stopped", "run_checks"]

_SPENT_DECIMALS = 6

Stopped = Literal["amount_reached", "request_failed", "not_recorded"]


@dataclass(frozen=True)
class RunOutcome:
    """What a run did: the checks in the order they were made, what they cost, why it stopped.

    ``checks`` holds every goal the run reached; a ``Failed`` is only ever the last of them,
    and ``stopped`` is ``None`` only when every goal given was checked and recorded.
    """

    checks: tuple[CheckResult, ...]
    spent_usd: float
    stopped: Stopped | None


class _Budget:
    """The amount confirmed for a run and what its requests have cost so far.

    ``client`` is the client every request of the run goes through: it totals their priced
    usage and refuses none. The amount speaks only between checks, through ``covers``.
    """

    def __init__(self, inner: LLMClient, confirm_usd: float) -> None:
        self.client = UsageAccountingClient(inner)
        self._confirm_usd = confirm_usd

    @property
    def spent_usd(self) -> float:
        return round(self.client.cost_usd(PACKAGED_PRICES), _SPENT_DECIMALS)

    def covers(self, estimated_usd: float | None) -> bool:
        """Whether what is left of the amount covers a check quoted at ``estimated_usd``."""
        needed = round(self.spent_usd + (estimated_usd or 0.0), _SPENT_DECIMALS)
        return needed <= round(self._confirm_usd, _SPENT_DECIMALS)


@dataclass(frozen=True)
class _Run:
    """Everything one goal's check needs besides the goal: where, with what, as whom."""

    store: VaultStore
    vault_root: str | PurePath
    topic: str
    models: ModelsConfig
    budget: _Budget
    clock: Clock
    principal: Principal

    def check(self, goal_id: str) -> CheckResult | None:
        """Quote the goal as it stands now and, while the amount left covers it, ask and record it.

        ``None`` when the amount left does not cover the quote: nothing was asked. A refusal,
        of the quote or of the check, is a ``Failed``.
        """
        try:
            quoted = quote_check(
                self.store, VaultVcs(self.vault_root), self.topic, goal_id, models=self.models
            )
            if not self.budget.covers(quoted.estimated_usd):
                return None
            return ask_and_record(
                self.store,
                self.vault_root,
                self.topic,
                goal_id,
                expected=quoted.state,
                llm_client=self.budget.client,
                clock=self.clock,
                principal=self.principal,
            )
        except KnoticaError as refusal:
            return Failed(refusal, f"{refusal.fix} Nothing was recorded for {goal_id}.")


def run_checks(  # noqa: PLR0913 -- the run's whole input: where, which, how much, how, who
    store: VaultStore,
    vault_root: str | PurePath,
    topic: str,
    goal_ids: Sequence[str],
    *,
    confirm_usd: float,
    llm_client: LLMClient,
    clock: Clock,
    principal: Principal,
) -> RunOutcome:
    """Check ``goal_ids`` in order, one commit each, until done or something stops the run.

    Each goal is quoted as it stands when its turn comes and asked at the ``[models].query``
    model the vault's configuration names. The run stops before a goal whose quote the amount
    left does not cover, and after a goal whose own request or whose recording failed, or whose
    answer found it retired or checked by another call.

    Raises:
        TopicNotFoundError: The vault holds no such topic, before any request.
    """
    budget = _Budget(llm_client, confirm_usd)
    run = _Run(store, vault_root, topic, resolve_models_config(), budget, clock, principal)
    checks: list[CheckResult] = []
    for goal_id in goal_ids:
        result = run.check(goal_id)
        if result is None:
            return RunOutcome(tuple(checks), budget.spent_usd, "amount_reached")
        checks.append(result)
        stopped = _stopped_by(result)
        if stopped is not None:
            return RunOutcome(tuple(checks), budget.spent_usd, stopped)
    return RunOutcome(tuple(checks), budget.spent_usd, None)


def _stopped_by(result: CheckResult) -> Stopped | None:
    """Why this goal's check ends the run, if it does."""
    if isinstance(result, Failed):
        return "request_failed"
    if isinstance(result.result, NotRecorded):
        return "not_recorded"
    return None
