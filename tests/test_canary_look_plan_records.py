"""A measurement's plan counts the source records its commit holds, and a folder is not one.

The listing of a commit's sources names a folder and everything below it, so a folder called
``<key>.md`` would pass for that key's record by its name alone. The case runs on the plan's own
world, a real temporary vault with git and no model client.
"""

from knotica.evals.canary.look_plan import RecordsMissing
from test_canary_look_plan import KEYS, SOURCES, World, commit_all, measure
import test_canary_look_plan as plan_tests

world = plan_tests.world


def test_a_folder_named_like_a_record_is_not_a_source_record(world: World) -> None:
    record = world.root / SOURCES / f"{KEYS[0]}.md"
    record.unlink()
    record.mkdir()
    (record / "inner.md").write_text("Prose under a folder, not a record.\n", encoding="utf-8")
    commit = commit_all(world.root, "a folder takes a record's name")

    assert measure(world, ref=commit) == RecordsMissing(commit=commit, missing=1, size=3)
