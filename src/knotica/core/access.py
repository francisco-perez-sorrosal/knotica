"""The access decision: may this principal act on this unit, from the unit's class and the principal's kind.

``decide`` is a pure function of its arguments. It reads no file, clock or environment, and
it builds no error: a caller turns the ``Refusal`` it returns into what its surface speaks
(an error result over MCP, a line and an exit status on the command line). Nothing here
knows which surface asked.

The order of the three refusals is the contract. A unit with no class is refused first, so
a gap in the classification can only refuse too much. A unit of class ``instrument`` is
refused to every kind but ``human`` *before the policy is read*, so no policy value, the
shipped one or one a test builds, can hand the instrument to a principal that is not a
person. Only then does the policy decide, and a kind it does not name holds nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from knotica.core.capabilities import (
    AUTONOMY_UNITS,
    CANARY_UNITS,
    CLASSES,
    CLASSIFICATION,
    FLOORS_SWITCH_UNITS,
    CapabilityClass,
    Unit,
    census_name,
)
from knotica.core.principal import Principal, PrincipalKind


@dataclass(frozen=True)
class AccessRequest:
    """One call to decide: the unit, who asks, and where. The vault and topic are context only."""

    unit: Unit
    principal: Principal
    vault: str = ""
    topic: str = ""


@dataclass(frozen=True)
class Policy:
    """The classes each kind of principal is granted; a kind that is absent holds nothing."""

    grants: Mapping[PrincipalKind, frozenset[CapabilityClass]]

    def __post_init__(self) -> None:
        # A copy behind a read-only view: the policy never follows the mapping it came from.
        object.__setattr__(self, "grants", MappingProxyType(dict(self.grants)))

    def holds(self, kind: PrincipalKind, cls: CapabilityClass) -> bool:
        return cls in self.grants.get(kind, frozenset())


_ALL_BUT_INSTRUMENT: frozenset[CapabilityClass] = frozenset(CLASSES) - {"instrument"}

SHIPPED_POLICY = Policy(
    {
        "human": frozenset(CLASSES),
        "agent": _ALL_BUT_INSTRUMENT,
        "gate": _ALL_BUT_INSTRUMENT,
        "policy": _ALL_BUT_INSTRUMENT,
    }
)

#: The one kind of principal that may act on the instrument.
_INSTRUMENT_KIND: PrincipalKind = "human"

# Says whose act it is, never how to claim to be that person: an agent reads this text as an
# instruction, and the instrument is meant to stay out of the improver's reach.
_INSTRUMENT_FIX = (
    "The instrument is what knowledge is measured against, and setting it is a person's to do;"
    " ask the person to make this call."
)
_CANARY_FIX = (
    "Every act on the canary (generating, freezing, evaluating or measuring it) is a person's"
    " to do; ask the person to make this call."
)
_AUTONOMY_FIX = (
    "Switching a topic's autonomy is a person's to make: it lets the loop act on the topic"
    " unattended, and its passes may bill; ask the person to make this call."
)
_FLOORS_SWITCH_FIX = (
    "The floors' switch is a person's to turn: on, it lets a failed floor refuse a candidate;"
    " ask the person to make this call."
)
_UNCLASSIFIED_FIX = (
    "A unit with no capability class is refused to every principal;"
    " give it a class in knotica.core.capabilities."
)


@dataclass(frozen=True)
class Refusal:
    """A call that was not allowed: the unit, its class (``None`` when it has none) and the kind."""

    unit: Unit
    cls: CapabilityClass | None
    kind: PrincipalKind

    def message(self, tool: str = "") -> str:
        """What was refused and why; ``tool`` is the tool the caller named, for a lane call."""
        called = f"{tool}: " if tool else ""
        name = census_name(self.unit)
        if self.cls is None:
            return f"{called}{name} has no capability class, so it is refused to a principal of kind {self.kind}."
        return f"{called}{name} is of class {self.cls}, which a principal of kind {self.kind} is not granted."

    @property
    def fix(self) -> str:
        """What the caller can do about it."""
        if self.cls is None:
            return _UNCLASSIFIED_FIX
        if self.cls == "instrument" and self.kind != _INSTRUMENT_KIND:
            return _instrument_fix(census_name(self.unit))
        return (
            f"The call needs a principal that has been granted the {self.cls} class;"
            " ask a principal that holds it to make the call."
        )

    def command_line(self) -> str:
        """The refusal as the one line the command line prints to its error stream."""
        return f"knotica: {self.message()} {self.fix}"


def _instrument_fix(name: str) -> str:
    """The sentence for a refused instrument unit: its own where it has one."""
    if name in CANARY_UNITS:
        return _CANARY_FIX
    if name in AUTONOMY_UNITS:
        return _AUTONOMY_FIX
    if name in FLOORS_SWITCH_UNITS:
        return _FLOORS_SWITCH_FIX
    return _INSTRUMENT_FIX


def decide(request: AccessRequest, policy: Policy = SHIPPED_POLICY) -> Refusal | None:
    """``None`` when the call may proceed; otherwise the ``Refusal`` that says why not."""
    kind = request.principal.kind
    cls = CLASSIFICATION.get(request.unit)
    refusal = Refusal(request.unit, cls, kind)
    if cls is None:
        return refusal
    if cls == "instrument" and kind != _INSTRUMENT_KIND:
        return refusal
    if not policy.holds(kind, cls):
        return refusal
    return None
