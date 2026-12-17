"""The repair's preview and its apply, on scratch vaults with a local bare upstream.

``preview`` reads a vault and answers the plan without writing or locking; ``apply`` is a
person's: it refuses anyone else first, takes the vault's lock, computes the plan again and
makes its actions only when the plan is the one that was shown. These tests drive both against
real git repositories: the scenario each history gives, what a preview leaves untouched, the
actions an apply makes (each its own commit, recorded as the person's) and what stops it.
"""

from __future__ import annotations

import ast
import json
import statistics
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_head_sha, run_git

from knotica.core.autonomy import Acting
from knotica.core.band import Band
from knotica.core.errors import ErrorCode, KnoticaError, err
from knotica.core.loop_heartbeat import write_heartbeat
from knotica.core.loop_state import LoopState, loop_state_path
from knotica.core.noise_stats import IndependenceCheck
from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.operations import unattended_repair
from knotica.core.operations.record_noise import record_noise
from knotica.core.operations.switch_autonomy import switch_autonomy
from knotica.core.principal import Principal
from knotica.core.repair_plan import MoveBranch
from knotica.core.records import NoiseMeasurement, NoiseQuestion, NoiseRun, NoiseScore
from knotica.core.transaction import vault_mutation_span
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
OTHER = "build-journal"
PERSON = Principal("human", "owner", "cli")
NOT_PEOPLE = [
    pytest.param(Principal("agent", "an-agent", "mcp"), id="agent"),
    pytest.param(Principal("gate", "a-gate", "loop"), id="gate"),
    pytest.param(Principal("policy", "a-policy", "loop"), id="policy"),
]
HARNESS = "fake-repair"
GOLDEN = "a" * 64
CORPUS = "git:" + "1" * 40
MEASUREMENT_ID = "20261208T100000Z-aaaa0001"
SCALARS = (0.70, 0.72, 0.68, 0.71, 0.69)
QUALITIES = (
    (0.8, 0.9, 0.7, 0.85, 0.75),
    (0.6, 0.6, 0.7, 0.65, 0.6),
    (0.9, 0.8, 0.9, 0.85, 0.9),
)
POOLED_MEAN = statistics.fmean(SCALARS)
BASELINE = 0.62
SOURCE = Path(unattended_repair.__file__)


# --- a vault with an attributed history, a band in use and a bare upstream ---------------------


@dataclass
class World:
    vault: Path
    origin: Path

    @property
    def store(self) -> LocalFSStore:
        return LocalFSStore(self.vault)

    def commit(
        self,
        files: Mapping[str, str],
        *,
        by: Principal | None = None,
        operation: TransactionOperation = TransactionOperation.REPAIR,
    ) -> str:
        """One commit; ``by=None`` leaves it with no trailer block, as an older build's."""
        for name, content in files.items():
            path = self.vault / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            run_git(self.vault, "add", "--", name)
        messages = ["-m", "work"]
        if by is not None:
            messages += ["-m", render_trailer_block(by, operation)]
        run_git(self.vault, "commit", "-q", "--allow-empty", *messages)
        return git_head_sha(self.vault)

    def push(self) -> None:
        run_git(self.vault, "push", "-q", "-u", "origin", "HEAD")

    def loop_state(self, over: LoopState | None = None, **fields: Any) -> str:
        """Write the topic's loop state (the reference's, or ``over``) with ``fields`` changed.

        The commit has no trailer block, and is pushed: an unattended change no one can flag.
        """
        state = (over or _reference_state()).model_copy(update=fields)
        sha = self.commit({loop_state_path(TOPIC): state.model_dump_json(indent=2)})
        self.push()
        return sha

    def preview(self) -> dict[str, Any]:
        return unattended_repair.preview(self.store, self.vault)

    def apply(self, plan_id: str, principal: Principal = PERSON, **kwargs: Any) -> dict[str, Any]:
        return unattended_repair.apply(
            self.store, self.vault, plan_id=plan_id, principal=principal, **kwargs
        )

    def footprint(self) -> tuple[str, str, str]:
        refs = run_git(self.vault, "for-each-ref", "--format=%(refname) %(objectname)")
        return git_head_sha(self.vault), run_git(self.vault, "status", "--porcelain"), refs

    def operations_since(self, base: str) -> list[str]:
        """The trailer operations of the commits after ``base``, oldest first."""
        log = run_git(self.vault, "log", "--reverse", "--format=%B", f"{base}..HEAD")
        return [line.split(": ", 1)[1] for line in log.splitlines() if "Operation: " in line]


def _band(**overrides: Any) -> Band:
    return Band(
        **{
            "spread": 0.012,
            "repeats": len(SCALARS),
            "questions": len(QUALITIES),
            "measurement_ids": (MEASUREMENT_ID,),
            "harness_version": HARNESS,
            "golden_manifest_sha": GOLDEN,
            "adopted_at": "2026-12-08T00:00:00Z",
            "multiples": {"better": 1.5, "worse": 2.5, "alarm": 4.0},
            **overrides,
        }
    )


def _reference_state() -> LoopState:
    return LoopState(
        topic=TOPIC,
        baseline_scalar=BASELINE,
        baseline_harness_version=HARNESS,
        baseline_corpus_ref=CORPUS,
        baseline_golden_manifest_sha=GOLDEN,
        band=_band(),
    )


def _measurement() -> NoiseMeasurement:
    questions = tuple(
        NoiseQuestion(
            id=f"golden-{index:04d}",
            scores=tuple(
                NoiseScore(qa_accuracy=q, citation_validity=1.0, quality=q, answer="a") for q in row
            ),
            flip_rate=0.0,
            accuracy_flip_rate=0.0,
            citation_flip_rate=0.0,
            answer_change_rate=0.0,
            regrade_flip_rate=0.0,
            variance_share=None,
        )
        for index, row in enumerate(QUALITIES)
    )
    return NoiseMeasurement(
        measurement_id=MEASUREMENT_ID,
        topic=TOPIC,
        questions=len(questions),
        repeats_asked=len(SCALARS),
        repeats=len(SCALARS),
        stopped_reason=None,
        runs=tuple(NoiseRun(scalar=s, cost_usd=1.0) for s in SCALARS),
        per_question=questions,
        mean_scalar=0.999,
        pooled_spread=0.999,
        spread_of_runs=0.999,
        independence_check=IndependenceCheck.PASSED,
        spread=0.999,
        flip_rate=0.0,
        cost_usd=float(len(SCALARS)),
        corpus_ref=CORPUS,
        harness_version=HARNESS,
        golden_manifest_sha=GOLDEN,
    )


@pytest.fixture
def world(template_vault: Path, tmp_path: Path) -> World:
    """Attributed history, pushed: the golden set, one measurement, the topic's band in use."""
    origin = tmp_path / "origin.git"
    run_git(tmp_path, "init", "-q", "--bare", str(origin))
    run_git(template_vault, "remote", "add", "origin", str(origin))
    made = World(template_vault, origin)
    made.commit({f"{TOPIC}/.knotica/datasets/MANIFEST.json": json.dumps({"sha256": GOLDEN})})
    made.commit({f"{OTHER}/page.md": "a page\n"}, by=PERSON)
    result = record_noise(made.store, made.vault, _measurement(), principal=PERSON)
    assert "error" not in result, result
    made.commit(
        {loop_state_path(TOPIC): _reference_state().model_dump_json(indent=2)},
        by=PERSON,
        operation=TransactionOperation.BAND_ADOPT,
    )
    made.push()
    return made


def _unattended_commits(world: World, count: int = 2) -> list[str]:
    return [world.commit({f"{TOPIC}/loop-{n}.md": f"loop {n}\n"}) for n in range(count)]


def _plan_id(answer: dict[str, Any]) -> str:
    return str(answer["plan_id"])


def _kinds(answer: dict[str, Any]) -> list[str]:
    return [action["kind"] for action in answer["actions"]]


# --- the preview ------------------------------------------------------------------------------


class TestThePreview:
    def test_a_vault_with_nothing_unattended_gets_the_plan_nothing(self, world: World) -> None:
        answer = world.preview()

        assert (answer["scenario"], answer["actions"], answer["commits"]) == ("nothing", [], [])
        assert "bundle" not in answer

    def test_unattended_commits_at_the_tip_give_an_undo_that_names_each_as_flagged(
        self, world: World
    ) -> None:
        made = _unattended_commits(world, 3)

        answer = world.preview()

        assert answer["scenario"] == "undo"
        assert _kinds(answer) == ["bundle", "move_branch"]
        assert [(c["sha"], c["flagged"]) for c in answer["commits"]] == [
            (sha, True) for sha in reversed(made)
        ]
        assert answer["commits"][0]["author"] == {"kind": "unattributed"}
        assert answer["commits"][0]["topics"] == [TOPIC]

    def test_an_undo_names_the_place_of_the_bundle_inside_the_vaults_git_directory(
        self, world: World
    ) -> None:
        _unattended_commits(world)

        place = Path(world.preview()["bundle"])

        assert not place.is_absolute()
        assert place.parent == Path(".git") / "knotica" / "bundles"
        assert place.suffix == ".bundle"

    def test_the_plan_id_changes_when_the_vault_moves(self, world: World) -> None:
        _unattended_commits(world)
        before = world.preview()
        world.commit({f"{TOPIC}/another.md": "x\n"})

        assert _plan_id(world.preview()) != _plan_id(before)
        assert _plan_id(before) == _plan_id(before | {})

    def test_it_writes_nothing_and_takes_no_lock_and_opens_no_transaction(
        self, world: World, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _unattended_commits(world)
        before = world.footprint()

        def refused(*_: object, **__: object) -> None:
            raise AssertionError("a preview must not take the lock")

        monkeypatch.setattr(unattended_repair, "vault_mutation_span", refused)

        assert world.preview()["scenario"] == "undo"
        assert world.footprint() == before


# --- the apply: who, which plan, what it makes -----------------------------------------------------


class TestWhoMayApply:
    @pytest.mark.parametrize("principal", NOT_PEOPLE)
    def test_anyone_but_a_person_is_refused_before_anything_is_read(
        self, principal: Principal, world: World, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world.loop_state(band=None)
        plan_id = _plan_id(world.preview())
        before = world.footprint()

        def unread(*_: object, **__: object) -> None:
            raise AssertionError("a refused apply must read nothing")

        monkeypatch.setattr(unattended_repair, "read_facts", unread)
        with pytest.raises(KnoticaError) as refused:
            world.apply(plan_id, principal)

        assert refused.value.code is ErrorCode.ACCESS_DENIED
        assert world.footprint() == before

    def test_a_plan_the_vault_no_longer_gives_is_refused_and_nothing_changes(
        self, world: World
    ) -> None:
        world.loop_state(band=None)
        shown = _plan_id(world.preview())
        world.commit({f"{OTHER}/made-after.md": "later\n"}, by=PERSON)
        before = world.footprint()

        with pytest.raises(KnoticaError) as refused:
            world.apply(shown)

        assert refused.value.code is ErrorCode.INVALID_ARGUMENT
        assert world.footprint() == before


class TestWhatItMakes:
    def test_a_restore_puts_the_band_back_from_the_references_measurements(
        self, world: World
    ) -> None:
        world.loop_state(band=None)
        marker = git_head_sha(world.vault)

        answer = world.apply(_plan_id(world.preview()))

        stored = json.loads((world.vault / loop_state_path(TOPIC)).read_text(encoding="utf-8"))
        assert stored["band"]["measurement_ids"] == [MEASUREMENT_ID]
        assert stored["band"]["multiples"] == {"better": 1.5, "worse": 2.5, "alarm": 4.0}
        assert stored["baseline_scalar"] == BASELINE  # the references baseline was one run: kept
        assert [action["kind"] for action in answer["done"]] == ["restore_band"]
        assert world.operations_since(marker) == ["band-adopt"]

    def test_a_baseline_the_reference_averaged_returns_as_the_mean_of_its_measurements(
        self, world: World
    ) -> None:
        averaged = _reference_state().model_copy(
            update={
                "baseline_scalar": POOLED_MEAN,
                "baseline_runs": len(SCALARS),
                "baseline_measurements": (MEASUREMENT_ID,),
            }
        )
        world.commit(
            {loop_state_path(TOPIC): averaged.model_dump_json(indent=2)},
            by=PERSON,
            operation=TransactionOperation.BAND_ADOPT,
        )
        world.push()
        world.loop_state(
            averaged, band=None, baseline_scalar=0.5, baseline_runs=1, baseline_measurements=()
        )
        assert _kinds(world.preview()) == ["restore_band"]

        world.apply(_plan_id(world.preview()))

        stored = LoopState.model_validate_json(
            (world.vault / loop_state_path(TOPIC)).read_text(encoding="utf-8")
        )
        assert stored.baseline_runs == len(SCALARS)
        assert stored.baseline_measurements == (MEASUREMENT_ID,)
        assert stored.baseline_scalar == pytest.approx(POOLED_MEAN)

    def test_a_policy_returns_only_by_the_baseline_policy_operation(self, world: World) -> None:
        world.loop_state(baseline_policy="best")
        marker = git_head_sha(world.vault)

        world.apply(_plan_id(world.preview()))

        stored = json.loads((world.vault / loop_state_path(TOPIC)).read_text(encoding="utf-8"))
        assert stored["baseline_policy"] == "latest"
        assert world.operations_since(marker) == ["baseline-policy"]

    def test_each_action_is_its_own_commit_recorded_as_the_person_in_the_plans_order(
        self, world: World
    ) -> None:
        switch_autonomy(world.store, world.vault, topic=TOPIC, state="on", principal=PERSON)
        world.push()
        world.loop_state(band=None, baseline_policy="best")
        marker = git_head_sha(world.vault)

        answer = world.apply(_plan_id(world.preview()))

        assert [a["kind"] for a in answer["done"]] == [
            "switch_off",
            "restore_band",
            "restore_policy",
        ]
        assert world.operations_since(marker) == ["autonomy", "band-adopt", "baseline-policy"]
        kinds = run_git(world.vault, "log", f"{marker}..HEAD", "--format=%B").count(
            "Knotica-Principal-Kind: human"
        )
        assert kinds == 3
        assert world.preview()["scenario"] == "nothing"

    @pytest.mark.parametrize("scenario", ["nothing", "blocked_dirty", "blocked_runner"])
    def test_a_plan_with_no_action_makes_no_commit_and_moves_nothing(
        self, scenario: str, world: World
    ) -> None:
        match scenario:
            case "blocked_dirty":
                (world.vault / "log.md").write_text("changed by hand\n", encoding="utf-8")
            case "blocked_runner":
                _unattended_commits(world)
                write_heartbeat(world.vault, TOPIC, interval_seconds=3600)
        answer = world.preview()
        assert answer["scenario"] == scenario
        before = world.footprint()

        done = world.apply(_plan_id(answer))

        assert done["done"] == []
        assert world.footprint() == before

    def test_a_second_apply_with_the_same_plan_changes_nothing(self, world: World) -> None:
        world.loop_state(band=None)
        plan_id = _plan_id(world.preview())
        world.apply(plan_id)
        before = world.footprint()

        with pytest.raises(KnoticaError) as refused:
            world.apply(plan_id)

        assert refused.value.code is ErrorCode.INVALID_ARGUMENT
        assert world.footprint() == before


class TestWhatStopsIt:
    def test_a_failure_at_the_band_restore_keeps_what_was_made_and_a_new_preview_answers_restore(
        self, world: World, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        switch_autonomy(world.store, world.vault, topic=TOPIC, state="on", principal=PERSON)
        world.push()
        world.loop_state(band=None, baseline_policy="best")
        marker = git_head_sha(world.vault)
        failure = KnoticaError(ErrorCode.GIT_ERROR, "the band could not be restored (injected)")
        monkeypatch.setattr(
            unattended_repair, "adopt_band", lambda *_, **__: (_ for _ in ()).throw(failure)
        )

        answer = world.apply(_plan_id(world.preview()))

        assert [a["kind"] for a in answer["done"]] == ["switch_off"]
        assert answer["error"]["code"] == "GIT_ERROR"
        assert world.operations_since(marker) == ["autonomy"]
        after = world.preview()
        assert after["scenario"] == "restore"
        assert _kinds(after) == ["restore_band", "restore_policy"]

    def test_a_refusal_the_band_operation_answers_as_an_envelope_stops_the_apply_the_same_way(
        self, world: World, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world.loop_state(band=None)
        refusal = err(ErrorCode.INVALID_ARGUMENT, "adopt_band failed because it was refused")
        monkeypatch.setattr(unattended_repair, "adopt_band", lambda *_, **__: refusal)
        before = world.footprint()

        answer = world.apply(_plan_id(world.preview()))

        assert answer["done"] == []
        assert answer["error"]["code"] == "INVALID_ARGUMENT"
        assert world.footprint() == before


# --- what the module is not allowed to be ----------------------------------------------------------


def test_the_module_opens_a_transaction_only_for_the_revert() -> None:
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    operations = [
        ast.unparse(call.args[2])
        for call in ast.walk(tree)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "VaultTransaction"
    ]

    assert operations == ["TransactionOperation.UNATTENDED_REVERT"]


# --- the undo: a bundle that verifies, then the branch back to where the upstream is --------------


def _origin_refs(world: World) -> str:
    return run_git(world.origin, "for-each-ref", "--format=%(refname) %(objectname)")


def _reachable(world: World) -> set[str]:
    return set(run_git(world.vault, "rev-list", "--all").split())


class TestTheUndo:
    def test_the_branch_returns_to_the_upstreams_commit_and_makes_no_commit(
        self, world: World
    ) -> None:
        pushed = git_head_sha(world.vault)
        _unattended_commits(world, 3)
        before, refs = _reachable(world), _origin_refs(world)

        answer = world.apply(_plan_id(world.preview()))

        assert [a["kind"] for a in answer["done"]] == ["bundle", "move_branch"]
        assert git_head_sha(world.vault) == pushed
        assert run_git(world.vault, "status", "--porcelain", "--untracked-files=no") == ""
        assert not (world.vault / TOPIC / "loop-0.md").exists()
        assert run_git(world.vault, "rev-parse", "HEAD^{tree}") == run_git(
            world.origin, "rev-parse", f"{pushed}^{{tree}}"
        )
        assert _reachable(world) <= before
        assert _origin_refs(world) == refs

    def test_the_bundle_verifies_and_fetching_its_ref_restores_the_old_head(
        self, world: World
    ) -> None:
        pushed = git_head_sha(world.vault)
        old_head = _unattended_commits(world, 3)[-1]

        shown = Path(world.apply(_plan_id(world.preview()))["bundle"])

        assert not shown.is_absolute()
        bundle = world.vault / shown
        assert shown.parent == Path(".git") / "knotica" / "bundles" and bundle.is_file()
        assert bundle.name.endswith(f"-{old_head}-{pushed}.bundle")
        run_git(world.vault, "bundle", "verify", "-q", str(bundle))
        run_git(world.vault, "fetch", "-q", str(bundle), f"{old_head}:refs/heads/recovered")
        assert run_git(world.vault, "rev-list", "--count", f"{pushed}..recovered").strip() == "3"

    def test_a_bundle_that_does_not_verify_moves_nothing(
        self, world: World, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _unattended_commits(world, 3)
        written = VaultVcs.create_bundle

        def written_then_cut(vcs: VaultVcs, dest: Path, *args: Any, **kwargs: Any) -> None:
            written(vcs, dest, *args, **kwargs)
            kept = Path(dest).read_bytes()
            Path(dest).write_bytes(kept[: len(kept) // 2])

        monkeypatch.setattr(VaultVcs, "create_bundle", written_then_cut)
        plan_id = _plan_id(world.preview())
        before = world.footprint()

        answer = world.apply(plan_id)

        assert answer["done"] == [] and answer["error"]["code"] == "GIT_ERROR"
        assert world.footprint() == before

    def test_a_move_whose_range_holds_a_commit_no_plan_called_unattended_moves_nothing(
        self, world: World
    ) -> None:
        pushed = git_head_sha(world.vault)
        loop_commit = _unattended_commits(world, 1)[0]
        world.commit({f"{OTHER}/by-a-person.md": "x\n"}, by=PERSON)
        move = MoveBranch(git_head_sha(world.vault), pushed)
        plan_said = unattended_repair._Apply(
            world.store, world.vault, PERSON, datetime.now(UTC), frozenset({loop_commit})
        )
        before = world.footprint()

        with vault_mutation_span(world.vault, acting=Acting(PERSON, "")):
            with pytest.raises(KnoticaError) as refused:
                unattended_repair._branch_to_move(move, plan_said)

        assert refused.value.code is ErrorCode.INVALID_ARGUMENT
        assert world.footprint() == before


# --- the revert: content restored forward, in one commit, over what a person kept -----------------


def _unattended_edits_under_a_persons_page(world: World) -> str:
    """Two commits no trailer block names (one edits a page, one adds one), a person's above."""
    world.commit({f"{OTHER}/page.md": "edited by the loop\n"})
    world.commit({f"{TOPIC}/loop.md": "the loop's page\n"})
    return world.commit({f"{TOPIC}/persons-page.md": "a person's page\n"}, by=PERSON)


class TestTheRevert:
    def test_it_restores_content_in_one_commit_recorded_as_the_person_and_rewrites_none(
        self, world: World
    ) -> None:
        tip = _unattended_edits_under_a_persons_page(world)
        before = _reachable(world)
        answer = world.preview()
        assert (answer["scenario"], _kinds(answer)) == ("revert", ["revert"])

        done = world.apply(_plan_id(answer))

        assert [a["kind"] for a in done["done"]] == ["revert"]
        assert (world.vault / OTHER / "page.md").read_text(encoding="utf-8") == "a page\n"
        assert not (world.vault / TOPIC / "loop.md").exists()
        assert (world.vault / TOPIC / "persons-page.md").exists()
        assert world.operations_since(tip) == ["unattended-revert"]
        assert "Knotica-Principal-Kind: human" in run_git(world.vault, "log", "-1", "--format=%B")
        assert before <= _reachable(world) and git_head_sha(world.vault) != tip
        assert world.preview()["scenario"] == "nothing"

    def test_a_path_a_person_changed_afterwards_is_kept_and_left_under_paths(
        self, world: World
    ) -> None:
        world.commit({f"{TOPIC}/loop.md": "the loop's page\n"})
        world.commit({f"{OTHER}/page.md": "edited by the loop\n"})
        world.commit({f"{TOPIC}/loop.md": "a person's rewrite\n"}, by=PERSON)
        answer = world.preview()
        assert answer["scenario"] == "revert"
        assert (TOPIC, "paths") in [(row["topic"], row["kind"]) for row in answer["left"]]

        world.apply(_plan_id(answer))

        assert (world.vault / TOPIC / "loop.md").read_text(encoding="utf-8") == (
            "a person's rewrite\n"
        )
        assert (world.vault / OTHER / "page.md").read_text(encoding="utf-8") == "a page\n"

    def test_the_instrument_the_log_and_the_records_only_a_person_sets_are_left_as_they_are(
        self, world: World
    ) -> None:
        moved = {
            loop_state_path(TOPIC): _reference_state()
            .model_copy(update={"baseline_scalar": 0.1})
            .model_dump_json(indent=2),
            f"{TOPIC}/.knotica/datasets/golden.jsonl": "a changed golden set\n",
            f"{TOPIC}/.knotica/canary/canary.jsonl": "a changed canary set\n",
            f"{OTHER}/page.md": "edited by the loop\n",
        }
        world.commit(moved)
        world.commit({f"{TOPIC}/persons-page.md": "a person's page\n"}, by=PERSON)
        answer = world.preview()
        assert answer["scenario"] == "revert"

        world.apply(_plan_id(answer))

        touched = run_git(world.vault, "show", "--name-only", "--format=", "HEAD").split()
        assert sorted(touched) == sorted(["log.md", f"{OTHER}/page.md"])
        for path, text in moved.items():
            if path != f"{OTHER}/page.md":
                assert (world.vault / path).read_text(encoding="utf-8") == text


class TestTheRevertsWriter:
    @pytest.mark.parametrize("principal", NOT_PEOPLE)
    def test_anyone_but_a_person_is_refused_and_nothing_is_written(
        self, principal: Principal, world: World
    ) -> None:
        before = world.footprint()

        with pytest.raises(KnoticaError) as refused:
            unattended_repair.revert(
                world.store,
                world.vault,
                restore={f"{OTHER}/page.md": None},
                base=git_head_sha(world.vault),
                principal=principal,
            )

        assert refused.value.code is ErrorCode.ACCESS_DENIED
        assert world.footprint() == before

    @pytest.mark.parametrize(
        "path",
        [
            "log.md",
            ".knotica/format.json",
            f"{TOPIC}/.knotica/autonomy.json",
            f"{TOPIC}/.knotica/loop-state.json",
            f"{TOPIC}/.knotica/datasets/golden.jsonl",
            f"{TOPIC}/.knotica/canary/state.json",
        ],
    )
    def test_a_path_only_a_persons_own_act_writes_is_refused_and_nothing_is_written(
        self, path: str, world: World
    ) -> None:
        before = world.footprint()

        with pytest.raises(KnoticaError) as refused:
            unattended_repair.revert(
                world.store,
                world.vault,
                restore={path: "restored\n"},
                base=git_head_sha(world.vault),
                principal=PERSON,
            )

        assert refused.value.code is ErrorCode.INVALID_ARGUMENT
        assert world.footprint() == before


def _text(world: World, path: str) -> str:
    return (world.vault / path).read_text(encoding="utf-8")


# --- the order of what an apply makes, and what an apply does when git or the disk refuses ----------


class TestTheOrderOfWhatItMakes:
    def test_a_revert_switches_off_then_reverts_then_restores_the_band_and_keeps_the_persons_page(
        self, world: World
    ) -> None:
        switch_autonomy(world.store, world.vault, topic=TOPIC, state="on", principal=PERSON)
        world.push()
        world.commit({f"{TOPIC}/loop.md": "the loop's page\n"})
        world.commit(
            {
                loop_state_path(TOPIC): _reference_state()
                .model_copy(update={"band": None})
                .model_dump_json(indent=2)
            }
        )
        tip = world.commit({f"{TOPIC}/persons-page.md": "a person's page\n"}, by=PERSON)
        answer = world.preview()
        assert (answer["scenario"], _kinds(answer)) == (
            "revert",
            ["switch_off", "revert", "restore_band"],
        )

        world.apply(_plan_id(answer))

        assert world.operations_since(tip) == ["autonomy", "unattended-revert", "band-adopt"]
        assert _text(world, f"{TOPIC}/persons-page.md") == "a person's page\n"
        assert not (world.vault / TOPIC / "loop.md").exists()

    def test_an_undo_switches_the_topic_off_after_the_branch_has_moved(self, world: World) -> None:
        switch_autonomy(world.store, world.vault, topic=TOPIC, state="on", principal=PERSON)
        world.push()
        pushed = git_head_sha(world.vault)
        _unattended_commits(world, 3)

        answer = world.apply(_plan_id(world.preview()))

        assert [a["kind"] for a in answer["done"]] == ["bundle", "move_branch", "switch_off"]
        assert world.operations_since(pushed) == ["autonomy"]
        assert run_git(world.vault, "rev-parse", "HEAD~1").strip() == pushed


class TestWhenGitOrTheDiskRefuses:
    def test_a_move_git_refuses_ends_the_apply_with_its_error_and_the_bundle_it_kept(
        self, world: World
    ) -> None:
        kept = f"{TOPIC}/keep.md"
        world.commit({kept: "kept\n"}, by=PERSON)
        world.push()
        run_git(world.vault, "rm", "-q", kept)
        run_git(world.vault, "commit", "-q", "-m", "the loop removes it")
        (world.vault / kept).write_text("a person's untracked draft\n", encoding="utf-8")
        answer = world.preview()
        assert answer["scenario"] == "undo"
        before = world.footprint()

        done = world.apply(_plan_id(answer))

        assert [a["kind"] for a in done["done"]] == ["bundle"]
        assert done["error"]["code"] == "GIT_ERROR"
        assert (world.vault / done["bundle"]).is_file()
        assert world.footprint() == before
        assert _text(world, kept) == "a person's untracked draft\n"

    def test_a_bundle_folder_the_disk_refuses_ends_the_apply_with_the_error_and_moves_nothing(
        self, world: World, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _unattended_commits(world, 2)
        plan_id = _plan_id(world.preview())
        before = world.footprint()

        def full(*_: object, **__: object) -> None:
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(VaultVcs, "create_bundle", full)

        done = world.apply(plan_id)

        assert done["done"] == [] and "bundle" not in done
        assert done["error"]["code"] == "GIT_ERROR"
        assert world.footprint() == before
