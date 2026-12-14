"""A replacement's preview counts what generation counted.

When a canary is in force, generation leaves its source records out of the draw. The freeze draws
again from the staging file to learn who stored each record, so the staging file's header names
the records left out, and the summary a person signs for the replacement (and the ``generated``
summary the manifest stores) has the coverage generation printed. Only source-record keys are
kept: nothing of a question, an answer or a quote. The scripted client and the vault are the walk's
own test file's; every record, question and answer is invented.
"""

import json
from dataclasses import replace

import pytest

import test_canary_generate_walk as walk_tests
from knotica.evals.canary import freeze
from knotica.evals.canary.seal import CitationKey
from knotica.evals.canary.signing import generated
from knotica.evals.canary.staging import parse_staging, render_staging
from knotica.evals.canary.walk import GenerationRun, staged_provenance
from test_canary_generate_walk import (
    TOPIC,
    ScriptedClient,
    World,
    freeze_canary,
    generated as generate,
    staged,
)

#: The fixture world's canary question is drawn from this record (``freeze_canary`` names it).
CANARY_RECORD = CitationKey("guide-s01-birds")
SIZE = 2
#: The digest of the set generated with no canary in force, size ``SIZE``, as it was before the
#: header named the records left out: the header is not what the digest is taken over.
DIGEST_WITH_NO_CANARY = "ac81f00c1b45b4b211532f8cebe84150c807b625a9e245335c0f1e2d08ed4844"

#: The fixtures these tests run against: a vault and no ambient git settings.
world = walk_tests.world
_blind_git = walk_tests._blind_git


def replacement_preview(world: World) -> freeze.FreezePreview:
    """What the freeze would print for the staged set, with the canary still in force."""
    staging = staged(world)
    provenance = staged_provenance(world.vcs, TOPIC, staging)
    previewed = freeze.preview(world.store, TOPIC, (), provenance)
    assert isinstance(previewed, freeze.FreezePreview), previewed
    return previewed


def generation_with_a_canary(world: World) -> GenerationRun:
    freeze_canary(world, "What did the canary ask about?")
    return generate(world, ScriptedClient(), size=SIZE)


def test_the_preview_of_a_replacement_has_the_coverage_generation_printed(world: World) -> None:
    run = generation_with_a_canary(world)

    previewed = replacement_preview(world)

    assert previewed.summary.coverage == run.summary.coverage
    assert previewed.summary == run.summary
    assert previewed.summary.coverage["guide"].eligible == 1


def test_the_stored_summary_of_a_replacement_is_the_one_generation_printed(world: World) -> None:
    run = generation_with_a_canary(world)

    assert generated(replacement_preview(world).summary) == generated(run.summary)


def test_the_header_names_the_records_left_out_and_nothing_of_a_question(world: World) -> None:
    generation_with_a_canary(world)

    staging = staged(world)
    header = json.loads(render_staging(staging).split("\n", 1)[0])

    assert staging.left_out_keys == (CANARY_RECORD,)
    assert staging.excluded_in_force is not None
    assert len(staging.left_out_keys) == staging.excluded_in_force.records
    assert header["excluded_in_force_keys"] == [CANARY_RECORD]
    assert "canary ask" not in render_staging(staging).split("\n", 1)[0]


def test_a_generation_with_no_canary_leaves_none_out(world: World) -> None:
    generate(world, ScriptedClient(), size=SIZE)

    assert staged(world).left_out_keys == ()


def test_a_header_written_before_the_keys_were_kept_reads_as_none_left_out(world: World) -> None:
    generation_with_a_canary(world)
    first, rest = render_staging(staged(world)).split("\n", 1)
    old_shape = {k: v for k, v in json.loads(first).items() if k != "excluded_in_force_keys"}

    reread = parse_staging(f"{json.dumps(old_shape)}\n{rest}")

    assert reread.left_out_keys == ()
    assert reread.excluded_in_force is not None


def test_the_header_refuses_keys_left_out_for_a_canary_that_is_not_in_force(world: World) -> None:
    generate(world, ScriptedClient(), size=SIZE)
    first, rest = render_staging(staged(world)).split("\n", 1)
    header = {**json.loads(first), "excluded_in_force_keys": [CANARY_RECORD]}

    with pytest.raises(ValueError):
        replace(staged(world), left_out_keys=(CANARY_RECORD,))
    with pytest.raises(ValueError, match="line 1"):
        parse_staging(f"{json.dumps(header)}\n{rest}")


def test_the_digest_of_a_set_generated_with_no_canary_is_what_it_was(world: World) -> None:
    run = generate(world, ScriptedClient(), size=SIZE)

    assert run.summary.digest == DIGEST_WITH_NO_CANARY
    assert replacement_preview(world).summary.digest == DIGEST_WITH_NO_CANARY


def test_the_digest_of_a_replacement_is_the_one_generation_printed(world: World) -> None:
    run = generation_with_a_canary(world)

    assert replacement_preview(world).summary.digest == run.summary.digest
