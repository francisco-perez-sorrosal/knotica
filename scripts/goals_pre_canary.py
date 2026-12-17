#!/usr/bin/env python3
"""Print which of a topic's goals are pre-canary, from its source history and a cut commit.

Run from the repo root::

    uv run python scripts/goals_pre_canary.py --vault-path PATH --topic TOPIC --cut SHA \\
        [--goal ID=KEY[,KEY...] ...] [--json]

``--cut`` is the commit the owner names (the commit the canary's generation drew from). With
no ``--goal`` the goals come from the topic's ``goals.json`` on the default branch. The
default output is a readable table; ``--json`` prints one object::

    {"cut": "<sha>", "keys": {"<key>": "<first commit or null>"}, "goals": {"<id>": true|false}}

Nothing is billed and nothing is written: the command reads git history only.
Exit status: 0 on success, 2 when its arguments or the history cannot give an answer.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from knotica.core.goals.pre_canary import NotOnHistory, PreCanaryRows, pre_canary_rows
from knotica.core.goals.record import GoalsRecord, goals_path, parse_goals
from knotica.core.vcs import GitError, VaultVcs

EXIT_REFUSED = 2
_GOAL_SEPARATOR = "="
_KEY_SEPARATOR = ","
_NOT_STORED = "not stored"


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        vcs = VaultVcs(arguments.vault_path)
        goals = dict(arguments.goal) or _recorded_goals(vcs, arguments.topic)
        rows = pre_canary_rows(vcs, arguments.topic, arguments.cut, goals)
    except (NotOnHistory, GitError, NotADirectoryError, ValueError) as error:
        print(f"goals_pre_canary: {error}", file=sys.stderr)
        return EXIT_REFUSED
    print(_json_text(rows) if arguments.json else _table_text(rows, goals))
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--vault-path", type=Path, required=True)
    parser.add_argument("--topic", required=True)
    parser.add_argument("--cut", required=True, help="the commit id the owner names")
    parser.add_argument(
        "--goal",
        action="append",
        default=[],
        type=_goal_argument,
        metavar="ID=KEY[,KEY...]",
        help="a goal and the keys it must cite; repeat for each (default: the topic's record)",
    )
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    return parser


def _goal_argument(text: str) -> tuple[str, list[str]]:
    goal_id, separator, keys = text.partition(_GOAL_SEPARATOR)
    parts = keys.split(_KEY_SEPARATOR)
    if not goal_id or not separator or not all(parts):
        raise argparse.ArgumentTypeError(f"{text!r} is not ID=KEY[,KEY...]")
    return goal_id, parts


def _recorded_goals(vcs: VaultVcs, topic: str) -> dict[str, list[str]]:
    read = parse_goals(vcs.read_file_at(vcs.default_branch(), goals_path(topic)))
    if not isinstance(read, GoalsRecord):
        raise ValueError(
            f"no readable goals record for {topic!r} on the default branch; "
            "name the goals with --goal"
        )
    return {goal.id: list(goal.must_cite) for goal in read.goals}


def _json_text(rows: PreCanaryRows) -> str:
    keys = {key: origin.commit if origin else None for key, origin in rows.origins.items()}
    return json.dumps({"cut": rows.cut, "keys": keys, "goals": dict(rows.pre_canary)}, indent=2)


def _table_text(rows: PreCanaryRows, goals: Mapping[str, Sequence[str]]) -> str:
    lines = [f"cut {rows.cut}", "", "key  first commit  date"]
    for key, origin in rows.origins.items():
        found = f"{origin.commit}  {origin.date}" if origin else _NOT_STORED
        lines.append(f"{key}  {found}")
    lines += ["", "goal  pre-canary  keys"]
    for goal_id, keys in goals.items():
        verdict = "yes" if rows.pre_canary[goal_id] else "no"
        lines.append(f"{goal_id}  {verdict}  {_KEY_SEPARATOR.join(keys)}")
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
