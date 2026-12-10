"""The shipped pins fingerprint to a recorded digest: a tripwire on the instrument.

A diagnostic that reads manifests must not move the instrument it reads. This test
pins ``current_harness_version()`` -- the function the loop itself uses -- over the
packaged pins to a literal digest, so a change to any folded input (a snapshot id,
the judge prompt, the scalar formula version, the failure score, or the installed
``dspy`` version) shows up here before it reaches a stored baseline.

When this test fails, every stored baseline reads ``unknown`` until it is re-frozen.
Confirm that the change which moved the digest is intended, then replace
``RECORDED_HARNESS_VERSION`` with the value printed by:

    uv run --extra evals python -c "from knotica.core.gate_inputs import current_harness_version; print(current_harness_version())"

The digest depends on the ``dspy`` version that ``uv.lock`` pins, so it is recorded
under ``--extra evals``. Without that extra the function returns ``None`` and this
test fails by design.
"""

from __future__ import annotations

from knotica.core.gate_inputs import current_harness_version

RECORDED_HARNESS_VERSION = "6d9a19b55b55b897f9f95edda5445282ff9b80ed536b13851beb704f8443362d"


def test_the_shipped_pins_fingerprint_to_the_recorded_digest() -> None:
    assert current_harness_version() == RECORDED_HARNESS_VERSION, (
        "the shipped pins no longer fingerprint to the recorded digest; see the module "
        "docstring for how to confirm the change and refresh the digest"
    )
