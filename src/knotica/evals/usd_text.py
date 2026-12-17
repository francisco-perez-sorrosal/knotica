"""The text of a dollar amount that a billed act prints, and that a person types back.

Every billed preview and refusal (the canary's acts, the goal check) spells an amount one of three
ways, fixed here once: an estimate rounded up so that typing it back is never refused, an amount as
a person types it, and an amount with at least two decimals.
"""

from __future__ import annotations

import math
from decimal import Decimal

#: Decimals of an amount a preview asks for, rounded up so that it confirms as printed.
_CONFIRMABLE_DECIMALS = 6


def confirmable_usd(estimated_usd: float) -> str:
    """The estimate rounded up to six decimals, so that typing it back is never refused."""
    scale = 10**_CONFIRMABLE_DECIMALS
    units = math.ceil(estimated_usd * scale)
    while float(f"{units / scale:.{_CONFIRMABLE_DECIMALS}f}") < estimated_usd:
        units += 1
    return f"{units / scale:.{_CONFIRMABLE_DECIMALS}f}"


def typed_usd(amount: float) -> str:
    """An amount as a person types it: the shortest spelling that reads back, no ``.0``."""
    return format(Decimal(repr(amount)), "f").removesuffix(".0")


def money(amount: float) -> str:
    """An amount with at least two decimals, and more only when the amount has them."""
    text = typed_usd(amount)
    whole, _, decimals = text.partition(".")
    return f"{whole}.{decimals:0<2}"
