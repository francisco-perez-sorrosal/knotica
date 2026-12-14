"""The walk's money: the one client, every response it reported, and the amount rule.

A generation is paid for by the owner and bounded by the amount the owner confirmed, so the
walk calls the client only through a :class:`Session`, which keeps the tokens every response
reported and starts no call whose ceiling (its prompt's length in bytes in, its maximum out)
would take the recorded spend past that amount. A response the API billed but the client would
not hand over (cut at its maximum, or refused) is still counted, from the usage its error
carries, and reads as a reply with no text. A response that reports no usage, or null counts,
costs nothing and breaks nothing. Tokens are summed whole and priced once, so the sum is exact.
"""

from knotica.evals.canary.generate import Tokens, usd_of
from knotica.evals.canary.prompts import Request
from knotica.evals.llm import LLMClient, LLMIncompleteResponseError, TokenUsage

__all__ = ["AmountReached", "CallFailed", "Session", "Stopped"]

#: What a reply the client would not hand over reads as: no text, which no parser accepts.
NO_TEXT = ""


class Stopped(Exception):
    """The walk must make no further call. Carries nothing: no text of a call gets this far."""


class CallFailed(Stopped):
    """A call to the client raised."""


class AmountReached(Stopped):
    """The next call's ceiling would take the recorded spend past the confirmed amount."""


class Session:
    """One client, one model, the amount confirmed, and the tokens every response reported.

    The only mutable thing in the walk: the ledger the amount rule reads before each call.
    """

    def __init__(self, client: LLMClient, snapshot: str, confirmed_usd: float) -> None:
        self._client = client
        self._snapshot = snapshot
        self._confirmed_usd = confirmed_usd
        self.tokens = Tokens(0, 0)

    def would_pass(self, ceiling: Tokens) -> bool:
        """Whether the recorded spend and ``ceiling`` on top of it pass the confirmed amount."""
        return usd_of(self._snapshot, self.tokens + ceiling) > self._confirmed_usd

    def reply(self, request: Request) -> str:
        """The text the model answered to ``request``.

        :class:`AmountReached` before the call when its ceiling would pass the amount;
        :class:`CallFailed` when the client raised; no text for a response the client refused to
        hand over, its usage counted.
        """
        if self.would_pass(_ceiling(request)):
            raise AmountReached
        try:
            completion = self._client.complete(
                snapshot=self._snapshot,
                system=request.system,
                messages=[request.message],
                temperature=0.0,
                max_tokens=request.max_tokens,
                json_schema=request.json_schema,
            )
        except LLMIncompleteResponseError as unfinished:
            self.tokens += reported(unfinished.usage)
            return NO_TEXT
        except Exception:
            raise CallFailed from None
        self.tokens += reported(completion.usage)
        return completion.text


def reported(usage: TokenUsage | None) -> Tokens:
    """Tokens in (cached ones too: they are priced, so counting them errs high) and out.

    A response with no usage, or with a count missing, reports zero for what is missing.
    """
    if usage is None:
        return Tokens(0, 0)
    return Tokens(
        _count(usage.input_tokens)
        + _count(usage.cache_read_tokens)
        + _count(usage.cache_creation_tokens),
        _count(usage.output_tokens),
    )


def _count(tokens: int | None) -> int:
    return tokens or 0


def _ceiling(request: Request) -> Tokens:
    """The most the call can cost: a token is never shorter than a byte, so the prompt's bytes bound its input."""
    prompt = len(request.system.encode()) + len(request.message.content.encode())
    return Tokens(prompt, request.max_tokens)
