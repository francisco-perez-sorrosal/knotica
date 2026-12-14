"""One look at the canary: the act ``improve eval --canary`` carries out once an amount is confirmed.

The command line plans, previews and refuses (:mod:`knotica.cli.eval_canary`); this function is
what a confirmed plan is handed to. It is a stand-in until the evaluation is built: it makes no
request and writes nothing, and the command reports the act as failed. It takes the model's
client as an argument and never imports it, so a test's stand-in reaches it.
"""

from pathlib import Path

from knotica.core.principal import Principal
from knotica.evals.canary.look_output import LookRecorded
from knotica.evals.canary.look_plan import Confirmed
from knotica.evals.canary.output import Refused
from knotica.evals.config import HarnessConfig
from knotica.evals.llm import LLMClient


def run_evaluation(
    confirmed: Confirmed,
    *,
    source_root: Path,
    client: LLMClient,
    config: HarnessConfig,
    principal: Principal,
) -> LookRecorded | Refused:
    """Score the canary at the planned commit, commit one reading, and return what it recorded."""
    raise NotImplementedError("a canary evaluation is not built yet")
