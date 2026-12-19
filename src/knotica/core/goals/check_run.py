"""The command line's capped bulk run of goal checks.

``run_checks`` asks each goal it is given, in the order it is given, as one confirmed check
apiece (``ask_and_record``: one commit each). Every request goes through a client that totals
what the requests cost at the price table and starts none once the total reaches the amount
the owner confirmed, so a run overshoots the amount by at most the one request it was inside
when it got there. A model the price table does not price totals as free: whoever starts a run
refuses an unpriced model first, since an amount cannot cap what is not priced.

The run stops at the first thing that makes going on unsound and says which it was (``Stopped``);
what it had checked by then stays recorded. Whoever runs it owns the confirmation, the client,
the clock and the printing: nothing here reads the wall clock or builds a client.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePath
from typing import Literal

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.check import Failed, CheckResult, ask_and_record, quote_check
from knotica.core.models_config import ModelsConfig, resolve_models_config
from knotica.core.operations.goals_record import Clock, NotRecorded
from knotica.core.principal import Principal
from knotica.core.vcs import VaultVcs
from knotica.evals.harness.accounting import PACKAGED_PRICES, UsageAccountingClient
from knotica.evals.llm import Completion, LLMClient, Message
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


class _MeteredClient:
    """A model client that totals priced usage and refuses to start a request past the amount."""

    def __init__(self, inner: LLMClient, confirm_usd: float) -> None:
        self._accounted = UsageAccountingClient(inner)
        self._confirm_usd = confirm_usd
        self.refused = False

    @property
    def spent_usd(self) -> float:
        return round(self._accounted.cost_usd(PACKAGED_PRICES), _SPENT_DECIMALS)

    @property
    def reached_amount(self) -> bool:
        return self.spent_usd >= self._confirm_usd

    def complete(
        self,
        *,
        snapshot: str,
        system: str,
        messages: list[Message],
        temperature: float = 0.0,
        max_tokens: int,
        json_schema: dict[str, object] | None = None,
    ) -> Completion:
        if self.reached_amount:
            self.refused = True
            raise KnoticaError(
                ErrorCode.INVALID_ARGUMENT,
                f"The amount confirmed for this run (${self._confirm_usd:.2f}) was reached.",
                fix="Run the remaining checks again with a higher --confirm-usd.",
            )
        return self._accounted.complete(
            snapshot=snapshot,
            system=system,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            json_schema=json_schema,
        )


@dataclass(frozen=True)
class _Run:
    """Everything one goal's check needs besides the goal: where, with what, as whom."""

    store: VaultStore
    vault_root: str | PurePath
    topic: str
    models: ModelsConfig
    client: _MeteredClient
    clock: Clock
    principal: Principal

    def check(self, goal_id: str) -> CheckResult:
        """Quote the goal as it stands now, then ask and record it; a refusal is a ``Failed``."""
        try:
            quoted = quote_check(
                self.store, VaultVcs(self.vault_root), self.topic, goal_id, models=self.models
            )
            return ask_and_record(
                self.store,
                self.vault_root,
                self.topic,
                goal_id,
                expected=quoted.state,
                llm_client=self.client,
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
    model the vault's configuration names. The run stops before a goal when the amount is
    already spent, after a goal whose request was refused for it, whose own request or whose
    recording failed, or whose answer found it retired or checked by another call.

    Raises:
        TopicNotFoundError: The vault holds no such topic, before any request.
    """
    client = _MeteredClient(llm_client, confirm_usd)
    run = _Run(store, vault_root, topic, resolve_models_config(), client, clock, principal)
    checks: list[CheckResult] = []
    for goal_id in goal_ids:
        if client.reached_amount:
            return RunOutcome(tuple(checks), client.spent_usd, "amount_reached")
        result = run.check(goal_id)
        checks.append(result)
        stopped = _stopped_by(result, client)
        if stopped is not None:
            return RunOutcome(tuple(checks), client.spent_usd, stopped)
    return RunOutcome(tuple(checks), client.spent_usd, None)


def _stopped_by(result: CheckResult, client: _MeteredClient) -> Stopped | None:
    """Why this goal's check ends the run, if it does; the amount outranks a failure it caused."""
    if client.refused:
        return "amount_reached"
    if isinstance(result, Failed):
        return "request_failed"
    if isinstance(result.result, NotRecorded):
        return "not_recorded"
    return None
