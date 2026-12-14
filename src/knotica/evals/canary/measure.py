"""A measurement of the canary's noise: the act ``improve eval --canary --repeats K`` carries out.

The command line plans, previews and refuses (:mod:`knotica.cli.eval_canary`); this function is
what a confirmed plan is handed to. It is a stand-in until the measurement is built: it makes no
request and writes nothing, and the command reports the act as failed. It takes the model's
client as an argument and never imports it, so a test's stand-in reaches it.
"""

from pathlib import Path

from knotica.core.principal import Principal
from knotica.evals.canary.look_output import MeasurementRecorded
from knotica.evals.canary.look_plan import Confirmed
from knotica.evals.canary.output import Refused
from knotica.evals.config import HarnessConfig
from knotica.evals.llm import LLMClient


def run_measurement(
    confirmed: Confirmed,
    *,
    source_root: Path,
    client: LLMClient,
    config: HarnessConfig,
    principal: Principal,
) -> MeasurementRecorded | Refused:
    """Look up to the confirmed number of times at the planned commit, commit one record, and return it."""
    raise NotImplementedError("a canary measurement is not built yet")
