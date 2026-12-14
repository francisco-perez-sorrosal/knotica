"""Planning a canary generation (``knotica.evals.canary.generate.plan_generation``).

The plan decides, before one request is made, what a generation would draw from, in what
order, what it would cost at its ceilings and whether it is refused. Every case here runs
against a real temporary vault with git; no model is reachable from a plan, so none is
built. Every record and question is invented.
"""

import ast
import hashlib
import inspect
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from knotica.core.records import QARecord
from knotica.core.records.qa import question_digest
from knotica.core.vault_layout import CANARY_DIR
from knotica.core.vcs import VaultVcs
from knotica.evals.canary import generate
from knotica.evals.canary.generate import (
    Plan,
    UnknownRefError,
    plan_generation,
)
from knotica.evals.canary.output import (
    Ceilings,
    Estimate,
    GenerationPreview,
    Refused,
)
from knotica.evals.canary.prompts import (
    CRITERIA_REVIEW_MAX_TOKENS,
    GENERATOR_MAX_TOKENS,
    OVERLAP_REVIEW_MAX_TOKENS,
    Candidate,
    Request,
    criteria_review_request,
    generator_request,
    overlap_review_request,
)
from knotica.evals.canary.refusals import RefusalReason
from knotica.evals.canary.seal import (
    Seed,
    UnloadableReason,
    canary_body,
    canary_id,
    parse_canary_line,
)
from knotica.evals.canary.select import select_order, source_record
from knotica.evals.config import JUDGE_SNAPSHOT, WORKER_SNAPSHOT
from knotica.evals.golden.contract import golden_dataset_path
from knotica.evals.harness.accounting import price_of
from knotica.store import LocalFSStore
from support.vault import git_head_sha, run_git

TOPIC = "memory-core"
SEED = Seed("0123456789abcdef0123456789abcdef")
OTHER_SEED = Seed("fedcba9876543210fedcba9876543210")
UNPRICED = "a-model-the-price-table-lacks"
SOURCES = f"sources/{TOPIC}"

#: Each stored record's key and how many words of prose it holds; the sizes differ so that
#: a record's bytes tell which ones an estimate priced.
STORED_AT_FIRST = {
    "ledger": 90,
    "ledger-s01-opening": 60,
    "ledger-s02-accounts": 110,
    "guide-s01-birds": 75,
    "guide-s02-trees": 95,
    "guide-s03-stub": 20,
    "memo": 120,
}
ELIGIBLE_AT_FIRST = [
    key for key, words in STORED_AT_FIRST.items() if words >= 50 and key != "ledger"
]
STORED_LATER = {"late-s01-news": 80}


def prose(key: str, words: int) -> str:
    return f"# {key}\n\n" + " ".join(f"{key.replace('-', '')}w{n}" for n in range(words)) + "\n"


@dataclass(frozen=True)
class World:
    """A vault with its records stored in two commits, a merged branch and an unmerged one."""

    root: Path
    vcs: VaultVcs
    store: LocalFSStore
    first: str
    merged_side: str
    unmerged_side: str
    head: str


def commit_files(root: Path, files: dict[str, str], message: str) -> str:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    run_git(root, "add", "-A")
    run_git(root, "commit", "-q", "-m", message)
    return git_head_sha(root)


def records(words_by_key: dict[str, int]) -> dict[str, str]:
    return {f"{SOURCES}/{key}.md": prose(key, words) for key, words in words_by_key.items()}


@pytest.fixture
def world(tmp_path: Path) -> World:
    root = tmp_path / "vault"
    root.mkdir()
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "config", "user.name", "Tester")
    run_git(root, "config", "user.email", "tester@example.invalid")
    first = commit_files(root, records(STORED_AT_FIRST), "store the records")
    run_git(root, "checkout", "-q", "-b", "unmerged")
    unmerged = commit_files(root, records({"unmerged-s01-x": 80}), "an unmerged branch")
    run_git(root, "checkout", "-q", "main")
    run_git(root, "checkout", "-q", "-b", "merged")
    merged = commit_files(root, records({"merged-s01-x": 80}), "a merged branch")
    run_git(root, "checkout", "-q", "main")
    run_git(root, "merge", "-q", "--no-ff", "-m", "merge the branch", "merged")
    head = commit_files(root, records(STORED_LATER), "store a later record")
    return World(root, VaultVcs(root), LocalFSStore(root), first, merged, unmerged, head)


def plan(
    world: World,
    *,
    ref: str | None = None,
    seed: Seed | None = SEED,
    size: int = 1,
    excluded: tuple[str, ...] = (),
    confirmed_usd: float | None = None,
    judge: str = JUDGE_SNAPSHOT,
) -> Plan | Refused:
    return plan_generation(
        world.vcs,
        world.store,
        topic=TOPIC,
        ref=ref,
        seed=seed,
        size=size,
        excluded_documents=excluded,
        confirmed_usd=confirmed_usd,
        judge_snapshot=judge,
    )


def planned(world: World, **kwargs: Any) -> Plan:
    result = plan(world, **kwargs)
    assert isinstance(result, Plan), result
    return result


def refused(world: World, **kwargs: Any) -> Refused:
    result = plan(world, **kwargs)
    assert isinstance(result, Refused), result
    return result


def order_at(world: World, commit: str, seed: Seed = SEED, **exclusions: Any) -> tuple[str, ...]:
    """The order the selection rule gives the records of ``commit``, read straight from git."""
    names = run_git(world.root, "ls-tree", "--name-only", commit, f"{SOURCES}/").split()
    stored = [
        source_record(Path(name).stem, run_git(world.root, "show", f"{commit}:{name}"))
        for name in names
    ]
    return select_order(stored, seed, **exclusions)


# --- The target -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("size", "target"), [(1, 2), (2, 3), (3, 4), (4, 5), (5, 7), (40, 50), (42, 53)]
)
def test_the_target_is_the_size_and_a_quarter_of_it_rounded_up(
    world: World, size: int, target: int
) -> None:
    result = planned(world, size=size)

    assert (result.size, result.target) == (size, target)


def test_a_size_below_one_is_not_a_plan(world: World) -> None:
    with pytest.raises(ValueError, match="size"):
        plan(world, size=0)


# --- The sources as they stood at a commit ----------------------------------------------


def test_without_a_ref_the_sources_are_drawn_as_they_stand_at_the_vaults_head(world: World) -> None:
    result = planned(world)

    assert result.selection.corpus_ref == world.head
    assert result.ref_named is False
    assert "late-s01-news" in result.selection.order
    assert result.selection.order == order_at(world, world.head)


def test_a_record_stored_after_the_named_commit_is_absent_from_the_draw(world: World) -> None:
    result = planned(world, ref=world.first)

    assert result.selection.corpus_ref == world.first
    assert result.ref_named is True
    assert "late-s01-news" not in result.selection.order
    assert sorted(result.selection.order) == sorted(ELIGIBLE_AT_FIRST)
    assert result.selection.order == order_at(world, world.first)


def test_the_text_the_walk_will_show_is_each_records_text_at_the_commit(world: World) -> None:
    result = planned(world, ref=world.first)

    assert dict(result.texts) == {
        key: prose(key, STORED_AT_FIRST[key]) for key in result.selection.order
    }


def test_a_ref_may_be_a_branch_name_or_an_annotated_tag_and_means_its_commit(
    world: World,
) -> None:
    run_git(world.root, "tag", "-a", "-m", "the first", "first-tag", world.first)

    assert planned(world, ref="first-tag").selection.corpus_ref == world.first
    assert planned(world, ref="main").selection.corpus_ref == world.head


@pytest.mark.parametrize("seed", [SEED, OTHER_SEED])
def test_the_order_is_the_selection_rule_over_the_seed_and_the_keys_at_the_commit(
    world: World, seed: Seed
) -> None:
    assert planned(world, seed=seed).selection.order == order_at(world, world.head, seed)


def test_the_same_seed_draws_the_same_order_and_another_seed_another(world: World) -> None:
    again = planned(world, seed=SEED).selection

    assert planned(world, seed=SEED).selection == again
    assert planned(world, seed=OTHER_SEED).selection.order != again.order


def test_a_passed_seed_is_kept_and_a_drawn_one_differs_every_time(world: World) -> None:
    passed = planned(world, seed=SEED).selection
    drawn = [planned(world, seed=None).selection for _ in range(3)]

    assert (passed.seed, passed.seed_drawn) == (SEED, False)
    assert all(each.seed_drawn for each in drawn)
    assert len({each.seed for each in drawn}) == 3
    assert SEED not in {each.seed for each in drawn}


# --- Documents left out and the canary in force -----------------------------------------


def test_an_excluded_documents_records_are_left_out_of_the_draw(world: World) -> None:
    result = planned(world, ref=world.first, excluded=("guide", "ledger"))

    assert result.selection.order == ("memo",)
    assert result.selection.excluded_documents == ("guide", "ledger")
    assert result.preview.excluded_documents == ("guide", "ledger")


def test_the_documents_left_out_are_kept_once_each_and_in_sorted_order(world: World) -> None:
    result = planned(world, excluded=("memo", "guide", "memo"))

    assert result.selection.excluded_documents == ("guide", "memo")


def test_a_key_that_names_no_document_at_the_commit_is_refused_naming_the_commit_and_it(
    world: World,
) -> None:
    result = refused(world, ref=world.first, excluded=("guide", "nowhere", "late"))

    assert result.reason is RefusalReason.UNKNOWN_DOCUMENT
    assert (result.topic, result.ids) == (TOPIC, (world.first, "late", "nowhere"))


def test_a_document_stored_later_is_known_at_the_head_and_unknown_before_it(world: World) -> None:
    assert isinstance(plan(world, excluded=("late",)), Plan)
    assert refused(world, ref=world.first, excluded=("late",)).ids == (world.first, "late")


def freeze_canary(world: World, *citation_keys: str, manifest: str | None = None) -> str:
    """Write a canary of one invented question per key; return its manifest's digest."""
    questions = tuple(
        parse_canary_line(
            json.dumps(
                {
                    "id": canary_id(f"What does item {number} hold?", f"Item {number} holds it."),
                    "question": f"What does item {number} hold?",
                    "reference_answer": f"Item {number} holds it.",
                    "citation_key": key,
                    "support": f"item {number}",
                }
            ),
            number,
        )
        for number, key in enumerate(citation_keys, start=1)
    )
    body = canary_body(questions)
    sha256 = hashlib.sha256(body.encode()).hexdigest()
    folder = world.root / TOPIC / ".knotica" / CANARY_DIR
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "canary.jsonl").write_text(body, encoding="utf-8")
    (folder / "MANIFEST.json").write_text(
        manifest
        if manifest is not None
        else json.dumps(
            {
                "sha256": sha256,
                "version": "2026-12-14",
                "source": "canary-generation",
                "split": "canary",
                "size": len(questions),
                "question_digests": sorted(question_digest(q.question) for q in questions),
                "generated": {},
            }
        ),
        encoding="utf-8",
    )
    return sha256


def test_the_records_the_canary_in_force_asks_about_are_left_out_of_the_draw(
    world: World,
) -> None:
    sha256 = freeze_canary(world, "guide-s01-birds", "memo", "not-stored-at-the-commit")

    result = planned(world, ref=world.first)

    held = result.selection.excluded_in_force
    assert held is not None
    assert (held.sha256, held.records) == (sha256, 2)
    assert result.unreadable_canary is None
    assert not {"guide-s01-birds", "memo"} & set(result.selection.order)
    assert result.selection.order == order_at(
        world, world.first, in_force_keys=("guide-s01-birds", "memo")
    )


def test_with_no_canary_nothing_is_left_out_and_nothing_is_said(world: World) -> None:
    result = planned(world)

    assert result.selection.excluded_in_force is None
    assert result.unreadable_canary is None


def test_a_canary_that_cannot_be_read_leaves_nothing_out_and_says_why(world: World) -> None:
    freeze_canary(world, "guide-s01-birds", manifest="not json at all")

    result = planned(world, ref=world.first)

    assert result.selection.excluded_in_force is None
    assert result.unreadable_canary is UnloadableReason.MANIFEST
    assert result.selection.order == order_at(world, world.first)


def test_a_canary_whose_set_was_edited_leaves_nothing_out_and_says_so(world: World) -> None:
    freeze_canary(world, "guide-s01-birds")
    canary = world.root / TOPIC / ".knotica" / "canary" / "canary.jsonl"
    canary.write_text(canary.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    result = planned(world, ref=world.first)

    assert result.selection.excluded_in_force is None
    assert result.unreadable_canary is UnloadableReason.SEAL


# --- The refusals -----------------------------------------------------------------------


def test_a_branch_that_is_not_the_default_is_refused_naming_both(world: World) -> None:
    run_git(world.root, "checkout", "-q", "unmerged")

    result = refused(world)

    assert result.reason is RefusalReason.BRANCH_NOT_DEFAULT
    assert result.ids == ("unmerged", "main")


def test_a_detached_head_is_a_branch_that_is_not_the_default(world: World) -> None:
    run_git(world.root, "checkout", "-q", "--detach", world.first)

    result = refused(world)

    assert result.reason is RefusalReason.BRANCH_NOT_DEFAULT
    assert result.ids == ("HEAD", "main")


@pytest.mark.parametrize("which", ["unmerged_side", "merged_side"])
def test_a_commit_off_the_default_branchs_line_is_refused_naming_it(
    world: World, which: str
) -> None:
    commit = getattr(world, which)

    result = refused(world, ref=commit)

    assert result.reason is RefusalReason.COMMIT_OFF_LINE
    assert result.ids == (commit, "main")


def test_a_model_the_price_table_lacks_is_refused_naming_it(world: World) -> None:
    result = refused(world, judge=UNPRICED)

    assert result.reason is RefusalReason.UNPRICED_MODEL
    assert result.ids == (UNPRICED,)


def test_a_confirmed_amount_below_the_estimate_is_refused_naming_both(world: World) -> None:
    estimate = planned(world).estimate.usd

    result = refused(world, confirmed_usd=estimate / 2)

    assert result.reason is RefusalReason.BELOW_ESTIMATE
    assert result.usd == (estimate / 2, estimate)


def test_an_amount_that_covers_the_estimate_is_a_plan_and_one_hair_below_is_not(
    world: World,
) -> None:
    estimate = planned(world).estimate.usd

    assert planned(world, confirmed_usd=estimate).confirmed_usd == estimate
    assert planned(world, confirmed_usd=estimate * 3).confirmed_usd == estimate * 3
    assert isinstance(plan(world, confirmed_usd=estimate * (1 - 1e-9)), Refused)


@dataclass(frozen=True)
class Conditions:
    """Which refusals apply at once; the first one a person sees is the one named."""

    checkout: str = "main"
    ref: str = "head"  # an attribute of the world
    excluded: tuple[str, ...] = ()
    judge: str = JUDGE_SNAPSHOT
    confirmed_usd: float | None = None


EVERYTHING = {
    "ref": "unmerged_side",
    "excluded": ("nowhere",),
    "judge": UNPRICED,
    "confirmed_usd": 0.0,
}
ON_THE_LINE = {**EVERYTHING, "ref": "first"}
WITHOUT_UNKNOWN = {**ON_THE_LINE, "excluded": ()}
WITHOUT_UNPRICED = {**WITHOUT_UNKNOWN, "judge": JUDGE_SNAPSHOT}
ORDER = [
    pytest.param(
        Conditions(checkout="unmerged", **EVERYTHING), RefusalReason.BRANCH_NOT_DEFAULT, id="branch"
    ),
    pytest.param(Conditions(**EVERYTHING), RefusalReason.COMMIT_OFF_LINE, id="off-line"),
    pytest.param(Conditions(**ON_THE_LINE), RefusalReason.UNKNOWN_DOCUMENT, id="unknown-document"),
    pytest.param(Conditions(**WITHOUT_UNKNOWN), RefusalReason.UNPRICED_MODEL, id="unpriced-model"),
    pytest.param(Conditions(**WITHOUT_UNPRICED), RefusalReason.BELOW_ESTIMATE, id="below-estimate"),
]


@pytest.mark.parametrize(("conditions", "first"), ORDER)
def test_when_several_refusals_apply_the_person_sees_them_in_one_fixed_order(
    world: World, conditions: Conditions, first: RefusalReason
) -> None:
    run_git(world.root, "checkout", "-q", conditions.checkout)

    result = refused(
        world,
        ref=getattr(world, conditions.ref),
        excluded=conditions.excluded,
        judge=conditions.judge,
        confirmed_usd=conditions.confirmed_usd,
    )

    assert result.reason is first


# --- A ref is only ever read as a ref ---------------------------------------------------


@pytest.mark.parametrize("ref", ["--all", "--git-dir", "-h", "--"])
def test_a_ref_that_looks_like_an_option_never_reaches_git(
    world: World, monkeypatch: pytest.MonkeyPatch, ref: str
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(VaultVcs, "ref_sha", lambda self, name: calls.append(name) or "")

    with pytest.raises(UnknownRefError):
        plan(world, ref=ref)

    assert calls == []


@pytest.mark.parametrize(
    "ref", ["^main", "main..unmerged", "main^{tree}", "main:", "no-such-branch", "HEAD@{1000}"]
)
def test_a_ref_that_is_not_one_commit_is_not_a_plan_and_its_text_is_not_repeated(
    world: World, ref: str
) -> None:
    with pytest.raises(UnknownRefError) as raised:
        plan(world, ref=ref)

    assert ref not in str(raised.value)


# --- The clone is removed on every exit -------------------------------------------------


@pytest.fixture
def scratch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, list[Path]]:
    """Where clones are made, and every clone's path: the clone is real while the plan runs."""
    folder = tmp_path / "scratch"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    made: list[Path] = []
    real = VaultVcs.clone_to

    def spy(self: VaultVcs, dest_root: Any, ref: str | None = None) -> VaultVcs:
        clone = real(self, dest_root, ref)
        assert (Path(dest_root) / ".git").exists()
        made.append(Path(dest_root))
        return clone

    monkeypatch.setattr(VaultVcs, "clone_to", spy)
    return folder, made


@pytest.mark.parametrize(
    "kwargs",
    [
        pytest.param({}, id="a-plan"),
        pytest.param({"excluded": ("nowhere",)}, id="unknown-document"),
        pytest.param({"judge": UNPRICED}, id="unpriced-model"),
        pytest.param({"confirmed_usd": 0.0}, id="below-estimate"),
    ],
)
def test_the_clone_is_removed_whether_the_plan_is_made_or_refused(
    world: World, scratch: tuple[Path, list[Path]], kwargs: dict[str, Any]
) -> None:
    folder, made = scratch

    plan(world, **kwargs)

    assert len(made) == 1
    assert not made[0].exists()
    assert list(folder.iterdir()) == []


def test_the_clone_is_removed_when_reading_it_raises(
    world: World, scratch: tuple[Path, list[Path]], monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, made = scratch

    def broken(self: LocalFSStore, path: Any = "") -> list[str]:
        raise OSError("the disk went away")

    monkeypatch.setattr(LocalFSStore, "list_dir", broken)

    with pytest.raises(OSError, match="disk"):
        plan(world)

    assert len(made) == 1
    assert not made[0].exists()
    assert list(folder.iterdir()) == []


@pytest.mark.parametrize("ref", ["--all", "no-such-branch"], ids=["an-option", "no-commit"])
def test_no_clone_is_made_for_a_ref_that_names_no_commit_or_a_refusal_before_it(
    world: World, scratch: tuple[Path, list[Path]], ref: str
) -> None:
    _, made = scratch

    with pytest.raises(UnknownRefError):
        plan(world, ref=ref)
    run_git(world.root, "checkout", "-q", "unmerged")
    refused(world)

    assert made == []


# --- Nothing is written, nothing is requested -------------------------------------------


def vault_state(world: World) -> tuple[str, str, str]:
    return (
        git_head_sha(world.root),
        run_git(world.root, "status", "--porcelain", "--ignored", "--untracked-files=all"),
        run_git(world.root, "for-each-ref"),
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        pytest.param({}, id="a-preview"),
        pytest.param({"seed": None, "size": 42}, id="a-drawn-seed"),
        pytest.param({"confirmed_usd": 1000.0}, id="a-confirmed-plan"),
        pytest.param({"confirmed_usd": 0.0}, id="a-refusal"),
        pytest.param({"excluded": ("nowhere",)}, id="an-unknown-document"),
    ],
)
def test_planning_leaves_the_vaults_head_status_and_refs_as_they_were(
    world: World, kwargs: dict[str, Any]
) -> None:
    freeze_canary(world, "guide-s01-birds")
    before = vault_state(world)
    on_disk = sorted(path for path in world.root.rglob("*") if ".git" not in path.parts)

    plan(world, **kwargs)

    assert vault_state(world) == before
    assert sorted(path for path in world.root.rglob("*") if ".git" not in path.parts) == on_disk


def test_a_plan_is_built_with_no_model_client_and_the_module_reaches_none() -> None:
    parameters = inspect.signature(plan_generation).parameters
    imported = _imported_modules(generate.__file__)

    assert not [name for name in parameters if "client" in name]
    assert not {
        name for name in imported if name.split(".")[0] in {"anthropic", "dspy", "litellm", "httpx"}
    }
    assert "knotica.evals.llm" not in imported


def _imported_modules(path: str) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(Path(path).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


# --- What it would cost -----------------------------------------------------------------

#: What a stand-in candidate's three fields take in a review prompt: one byte each, before
#: the bound on what a real candidate adds.
STAND_IN = "x"


def prompt_bytes(request: Request) -> int:
    return len(request.system.encode()) + len(request.message.content.encode())


def put_golden(world: World, *questions: str) -> None:
    path = world.root / golden_dataset_path(TOPIC)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(
            QARecord(
                id=f"qa-{number}",
                topic=TOPIC,
                created="2026-07-16",
                query=question,
                pages_used=("a-page",),
                answer="An answer.",
                citations=("key",),
                verdict="good",
                corrected_answer=None,
                source="curate_example",
                model="test-worker-snapshot-00000000",
            ).to_json_line()
            + "\n"
            for number, question in enumerate(questions, start=1)
        ),
        encoding="utf-8",
    )


def hand_estimate(
    texts: list[str], held: tuple[str, ...], rates: tuple[float, float]
) -> tuple[int, int, float]:
    """Tokens in, tokens out and dollars for the candidates written from ``texts``, by hand.

    Each candidate is three calls. The generator's input is its prompt's bytes and its output
    the generator's maximum; each review's input is its prompt's bytes (a stand-in candidate)
    plus the generator's maximum, as the candidate it will be shown came out of one reply of
    that size, and its output the review's maximum.
    """
    tokens_in = tokens_out = 0
    for text in texts:
        candidate = Candidate(STAND_IN, STAND_IN, STAND_IN)
        tokens_in += prompt_bytes(generator_request(text))
        tokens_in += prompt_bytes(criteria_review_request(candidate, text)) + GENERATOR_MAX_TOKENS
        tokens_in += prompt_bytes(overlap_review_request(STAND_IN, STAND_IN, held))
        tokens_in += GENERATOR_MAX_TOKENS
        tokens_out += GENERATOR_MAX_TOKENS + CRITERIA_REVIEW_MAX_TOKENS + OVERLAP_REVIEW_MAX_TOKENS
    rate_in, rate_out = rates
    return tokens_in, tokens_out, (tokens_in * rate_in + tokens_out * rate_out) / 1_000_000


def costliest(texts: list[str], held: tuple[str, ...], count: int) -> list[str]:
    """The ``count`` texts whose candidates cost most, by the hand estimate of each alone."""
    rates = price_of(JUDGE_SNAPSHOT)
    return sorted(texts, key=lambda text: hand_estimate([text], held, rates)[2], reverse=True)[
        :count
    ]


def test_the_estimate_prices_the_costliest_candidates_twice_the_target_three_calls_each_at_their_ceilings(
    world: World,
) -> None:
    held = ("Which ferry crossed the strait first?", "How wide is the strait at its mouth?")
    put_golden(world, *held)
    result = planned(world, ref=world.first, size=1)
    eligible = [prose(key, STORED_AT_FIRST[key]) for key in ELIGIBLE_AT_FIRST]
    priced_texts = costliest(eligible, held, 4)

    tokens_in, tokens_out, usd = hand_estimate(priced_texts, held, price_of(JUDGE_SNAPSHOT))

    assert result.target == 2
    assert tokens_out == 4 * (1024 + 2048 + 256)
    assert result.estimate.candidates_priced == 4
    assert result.estimate.basis == "ceiling"
    assert result.estimate.usd == pytest.approx(usd, rel=1e-12)
    assert tokens_in > 0


def test_the_estimate_is_the_same_whatever_seed_is_drawn_so_a_previewed_amount_covers_any_run(
    world: World,
) -> None:
    previewed = planned(world, ref=world.first, seed=SEED)
    another = planned(world, ref=world.first, seed=OTHER_SEED)
    assert set(previewed.selection.order[:4]) != set(another.selection.order[:4]), (
        "the two seeds must put different records first, or the test proves nothing"
    )

    assert another.estimate.usd == previewed.estimate.usd
    confirmed = planned(
        world, ref=world.first, seed=OTHER_SEED, confirmed_usd=previewed.estimate.usd
    )
    assert confirmed.confirmed_usd == previewed.estimate.usd


def test_the_questions_the_other_sets_hold_are_part_of_what_the_overlap_review_reads(
    world: World,
) -> None:
    without = planned(world, ref=world.first, size=1).estimate.usd
    put_golden(world, "Which ferry crossed the strait first?" * 40)

    with_golden = planned(world, ref=world.first, size=1)

    assert with_golden.estimate.usd > without
    assert with_golden.held_questions == ("Which ferry crossed the strait first?" * 40,)


def test_with_fewer_eligible_records_than_candidates_to_price_it_prices_the_records_there_are(
    world: World,
) -> None:
    result = planned(world, ref=world.first, size=42)

    assert result.target == 53
    assert result.estimate.candidates_priced == len(ELIGIBLE_AT_FIRST) == 5


def test_a_model_is_priced_at_its_own_rates(world: World) -> None:
    cheaper = planned(world, judge=WORKER_SNAPSHOT).estimate.usd
    dearer = planned(world, judge=JUDGE_SNAPSHOT).estimate.usd

    assert 0 < cheaper < dearer


# --- The preview ------------------------------------------------------------------------


def test_the_preview_is_built_from_the_plan_and_holds_no_seed(world: World) -> None:
    result = planned(world, ref=world.first, seed=None, size=1, excluded=("guide",))

    assert result.preview == GenerationPreview(
        topic=TOPIC,
        corpus_ref=world.first,
        ref_named=True,
        size=1,
        target=2,
        seed_drawn=True,
        excluded_documents=("guide",),
        eligible_records=3,
        eligible_documents=2,
        models=result.models,
        ceilings=Ceilings(generator=1024, criteria_review=2048, overlap_review=256),
        estimate=Estimate(candidates_priced=3, usd=result.estimate.usd, basis="ceiling"),
    )
    assert (result.models.generator, result.models.reviewer) == (JUDGE_SNAPSHOT, JUDGE_SNAPSHOT)
    assert result.selection.seed not in repr(result.preview)


def test_a_plans_text_stays_out_of_its_representation(world: World) -> None:
    put_golden(world, "Which ferry crossed the strait first?")

    shown = repr(planned(world))

    assert "ferry" not in shown
    assert "memo" in shown  # the order, which holds keys
