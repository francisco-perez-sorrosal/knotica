"""The per-run spend ceilings, readable without the evaluation package.

A cache-keying bug or an oversized golden set could otherwise run up a surprise API bill with no
ceiling. The harness enforces these two numbers and ``knotica.evals.config`` re-exports them; they
live here because the session protocol reads them on the lean path, where importing the evaluation
package (``dspy`` and the model client behind it) is not allowed.
"""

from __future__ import annotations

#: Per-run total-token hard-abort ceiling. Sized to fit a legitimate reference-topic
#: run with headroom, not to trip a normal one: the first full live eval -- 25 golden
#: questions over a real topic with large pages -- measured ~2.14M tokens cold, so the
#: former 2M default aborted a legitimate reference-topic run. Raised to 5M so such a
#: run fits comfortably while a genuine runaway loop still trips it; the USD ceiling
#: (:data:`MAX_USD_PER_RUN`) remains the tighter, mode-independent guard. Enforced by
#: the harness; a non-positive override is rejected by validation.
MAX_TOTAL_TOKENS_PER_RUN = 5_000_000

#: Per-run USD hard-abort ceiling. Same intent as :data:`MAX_TOTAL_TOKENS_PER_RUN`
#: on the cost axis -- a normal run stays well under it; a runaway trips it and
#: aborts. Enforced by the harness; a non-positive override is rejected.
MAX_USD_PER_RUN = 10.0
