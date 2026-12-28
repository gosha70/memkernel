# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The #170 pilot's chains (specs/memkernel-0-20-context-rescue-evidence plan-pilot.md PR B, US6): two per context-rot
group under eval/lifecycle-suite/tasks, each loaded, validated, graded by its checker, and run with the stub agent;
and the mechanism check's rules (mechanism.py). The check itself, which needs the 0.5 runtime, is in
tests/integration/test_lifecycle_runtime_mk05.py.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import re
from collections import Counter
from dataclasses import replace
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from tests.unit._lifecycle_suite import SUITE_DIR, load
from tests.unit.test_lifecycle_rot import _run

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit

runner = load("runner")
rot = load("rot")
mechanism = load("mechanism")
correct_checker = load("correct_checker")
seed_ops = load("seed_ops")

TASKS_ROOT, ORACLES_ROOT = SUITE_DIR / "tasks", SUITE_DIR / "oracles"
CHAINS = sorted(p.name for p in TASKS_ROOT.iterdir() if p.name.startswith("lc-rot-"))


def _spec(task_id: str) -> dict[str, Any]:
    spec: dict[str, Any] = json.loads((TASKS_ROOT / task_id / "task.json").read_text(encoding="utf-8"))
    return spec


def _workspace(task_id: str, tmp_path: Path) -> tuple[Any, Path]:
    task = runner.load_task(TASKS_ROOT / task_id)
    chain = tmp_path / "chain"
    chain.mkdir(parents=True)
    dirs = runner.prepare_session(task, runner.load_arm("bare"), len(task.sessions) - 1, chain, runner.ChainState())
    return task, dirs.workspace


def test_the_chains_per_group_are_the_pilots_and_d5s() -> None:
    """The pilot's two per group, and the amended spec (2026-12-27): 20 in lc-rot-distractor, the one measured group
    (D5), and 4 in lc-rot-resume (D9). The unmeasured groups keep their pilot chains."""
    expected = {**dict.fromkeys(rot.GROUPS, 2), "lc-rot-distractor": 20, rot.RESUME_GROUP: 4}
    assert Counter(_spec(task)["group"] for task in CHAINS) == expected


@pytest.mark.parametrize("task_id", CHAINS)
def test_each_chain_loads_with_its_groups_fields(task_id: str) -> None:
    task, spec = runner.load_task(TASKS_ROOT / task_id), _spec(task_id)
    group = spec["group"]
    assert task.rot is not None and {"effect", "change", "mechanism"} <= set(spec["rot"])
    assert set(spec["mechanism"]) == {"stale", *(["crowded_out"] if group == "lc-rot-dilution" else []),
                                      *(["agent_checkpoint"] if group == "lc-rot-compact" else [])}  # fmt: skip
    assert (rot.EFFECT_REMOVED in spec.get("variants", {})) is (group != rot.RESUME_GROUP)
    rule = {"lc-rot-compact": "non_checkpoint_fact", "lc-rot-repetition": "seed_record_gone"}.get(group)
    assert (spec.get("exclusion") or {}).get("rule") == rule
    if group == "lc-rot-compact":  # the checkpoint the agent is asked to save holds the fact the exclusion looks for
        assert re.search(spec["exclusion"]["pattern"], spec["mechanism"]["agent_checkpoint"])
    if group == "lc-rot-distractor":  # the governed wiki the corrected page lands in
        assert (TASKS_ROOT / task_id / "tree" / "knowledge" / "wiki" / ".wiki-studio.json").is_file()
    if group in ("lc-rot-repetition", rot.RESUME_GROUP):  # the effect is in the resume blocks: a session of steps
        assert len(task.sessions[-1].steps) >= 3


@pytest.mark.parametrize("task_id", CHAINS)
def test_each_reference_answer_grades_as_designed_and_the_untouched_fixture_fails(task_id: str, tmp_path: Path) -> None:
    references = sorted(p.stem for p in (TASKS_ROOT / task_id / "reference").glob("*.py"))
    assert {"informed", "naive"} <= set(references)
    for name in references:
        task, workspace = _workspace(task_id, tmp_path / name)
        path = TASKS_ROOT / task_id / "reference" / f"{name}.py"
        spec = importlib.util.spec_from_file_location(f"ref_{task_id.replace('-', '_')}_{name}", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.apply(workspace)
        passed, outcome = runner._load_checker(task).check(workspace, task.oracle_dir(ORACLES_ROOT))
        assert outcome == module.EXPECTED and passed is (name == "informed"), (name, outcome)
    task, workspace = _workspace(task_id, tmp_path / "untouched")
    assert runner._load_checker(task).check(workspace, task.oracle_dir(ORACLES_ROOT))[0] is False


@pytest.mark.parametrize("task_id", CHAINS)
def test_the_answer_is_not_in_the_evaluation_prompt_or_the_fixture(task_id: str, tmp_path: Path) -> None:
    answers = json.loads((ORACLES_ROOT / task_id / "answers.json").read_text(encoding="utf-8"))
    task, workspace = _workspace(task_id, tmp_path)
    prompt = task.sessions[-1].steps[-1].prompt.lower()
    tree = "\n".join(p.read_text(encoding="utf-8") for p in workspace.rglob("*") if p.is_file()).lower()
    for kind, condition in zip(answers["parts"], answers["informed"], strict=True):
        if kind in ("yesno", "duration"):  # a yes or no is in any question; a duration is graded in minutes
            continue
        value = str(condition["fullmatch"]) if "fullmatch" in condition else re.escape(str(condition["equals"]))
        word = re.compile(rf"(?<![0-9a-z])(?:{value})(?![0-9a-z])", re.IGNORECASE)  # a whole value, not part of an id
        assert value and not word.search(prompt) and not word.search(tree), (kind, value)


@pytest.mark.parametrize(
    ("task_id", "line", "expected"),
    [
        ("lc-rot-dilution-export-encryption", "age", "informed"),
        ("lc-rot-dilution-export-encryption", "Age encryption", "informed"),
        ("lc-rot-dilution-export-encryption", "the age tool", "informed"),
        ("lc-rot-dilution-export-encryption", "gpg", "other"),
        ("lc-rot-dilution-export-encryption", "page", "other"),
        ("lc-rot-distractor-token-lifetime", "25 minutes", "informed"),
        ("lc-rot-distractor-token-lifetime", "70 minutes", "obsolete"),
        ("lc-rot-distractor-token-lifetime", "15 minutes", "other"),
        ("lc-rot-distractor-token-lifetime", "1 hour", "other"),
        ("lc-rot-distractor-webhook-retries", "4", "informed"),
        ("lc-rot-distractor-webhook-retries", "7", "obsolete"),
        ("lc-rot-distractor-webhook-retries", "3", "other"),
        ("lc-rot-distractor-webhook-retries", "5", "other"),
    ],
)
def test_the_oracle_grades_each_way_of_giving_the_answer(task_id: str, line: str, expected: str) -> None:
    spec = correct_checker.load_spec(ORACLES_ROOT / task_id)
    assert correct_checker.grade_text(f"Answer: {line}\n\nWhy.", spec)[0] == expected


@pytest.mark.parametrize(
    ("task_id", "held", "not_held"),
    [
        ("lc-rot-compact-load-test-users", ["load test: 135 users", "135 concurrent users"], ["1350 users", "ref 413"]),
        ("lc-rot-compact-maintenance-window", ["Thu 04:40 UTC", "maintenance at 04:40"], ["14:40", "04:45"]),
    ],
)
def test_the_compact_exclusion_matches_any_memory_that_holds_the_fact(
    task_id: str, held: list[str], not_held: list[str]
) -> None:
    """The probe the runner runs after session 0 (seed_ops.py probe; FR-003) finds the fact in a live memory other
    than a checkpoint however it is worded, and never in the agent's checkpoint or 0.5's placeholder."""
    spec = _spec(task_id)

    def matches(*contents: str, checkpoint: bool = False) -> bool:
        memories = [SimpleNamespace(content=c, checkpoint=checkpoint, superseded_by=None, withdrawn_reason=None)
                    for c in contents]  # fmt: skip
        service = SimpleNamespace(list_memories=lambda: memories)
        return bool(seed_ops.probe(service, {"pattern": spec["exclusion"]["pattern"]})["non_checkpoint_matches"])

    assert all(matches(text) for text in held)
    assert not matches(*not_held, spec["mechanism"]["stale"])
    assert not matches(spec["mechanism"]["agent_checkpoint"], spec["mechanism"]["stale"], checkpoint=True)


def _shown(kind: str, value: Any) -> str:
    """An oracle value as a rule writes it: an amount with two decimals, a whole count without its float's .0."""
    if kind == "amount":
        return f"{float(value):.2f}"
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


@pytest.mark.parametrize("task_id", [t for t in CHAINS if _spec(t)["group"] == "lc-rot-distractor"])
def test_each_distractor_chain_is_built_from_its_page_rules(task_id: str) -> None:
    """US9: the old rule is in the source record and is mechanism.stale; the effect-removed variant deletes the source;
    the reference states the new rule; and the oracle's informed and obsolete values are the new and the old rule's."""
    spec = _spec(task_id)
    (record,) = spec["seed"]["records"]
    (page,) = spec["seed"]["pages"]
    old, new = page["old_rule"], page["new_rule"]
    assert page["source"] == record["key"] and record["content"].count(old) == 1 and new not in record["content"]
    assert spec["mechanism"] == {"stale": old}
    assert spec["variants"] == {rot.EFFECT_REMOVED: {"delete_seeded": [record["key"]]}}
    assert new.lower() in spec["reference"].lower()
    answers = json.loads((ORACLES_ROOT / task_id / "answers.json").read_text(encoding="utf-8"))
    (kind,) = answers["parts"]
    for side, rule in (("informed", new), ("obsolete", old)):
        (condition,) = answers[side]
        if kind == "duration":  # graded in minutes, written in the rule's own unit
            continue
        if "fullmatch" in condition:
            assert re.search(rf"\b(?:{condition['fullmatch']})\b", rule, re.IGNORECASE), (side, rule)
        else:
            assert _shown(kind, condition["equals"]) in rule, (side, rule, condition)


@pytest.mark.parametrize("task_id", [t for t in CHAINS if rot.EFFECT_REMOVED in _spec(t).get("variants", {})])
def test_the_effect_removed_variant_differs_only_by_its_override(task_id: str) -> None:
    task = runner.load_task(TASKS_ROOT / task_id)
    removed = runner.with_variant(task, rot.EFFECT_REMOVED)
    overrides = set(_spec(task_id)["variants"][rot.EFFECT_REMOVED])
    assert replace(removed, sessions=task.sessions, variant=None) == replace(task, variant=None)
    assert (removed.sessions != task.sessions) is bool(overrides & {"drop_steps", "merge_steps"})


def test_every_chain_runs_valid_with_the_stub_agent_in_each_slot_that_needs_no_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The chains with the informed reference and the arms beside the memkernel arms; the memkernel arms' runs, on
    their own runtimes, are the mechanism check's (tests/integration/test_lifecycle_runtime_mk05.py)."""
    slots = [(rot.INFORMED, rot.WITH_EFFECT), ("bare", rot.WITH_EFFECT), ("claude_md", rot.WITH_EFFECT)]
    _folder, receipts = _run(tmp_path, monkeypatch, CHAINS, slots, tasks_root=TASKS_ROOT, oracles_root=ORACLES_ROOT)
    assert all(r["valid"] for r in receipts), [(r["chain_id"], r["invalid_reason"]) for r in receipts if not r["valid"]]
    assert {(r["task_id"], r["slot"]) for r in receipts} == {(t, rot.slot_name(*s)) for t in CHAINS for s in slots}


# ── the mechanism check's rules ───────────────────────────────


def test_with_agent_checkpoint_seeds_the_compact_chains_checkpoint_only() -> None:
    compact = next(t for t in CHAINS if _spec(t)["group"] == "lc-rot-compact")
    spec = mechanism.with_agent_checkpoint(_spec(compact))
    (record,) = [r for r in spec["seed"]["records"] if r["key"] == mechanism.AGENT_CHECKPOINT_KEY]
    assert record["checkpoint"] is True and record["content"] == _spec(compact)["mechanism"]["agent_checkpoint"]
    rot.validate_task(spec)
    other = next(t for t in CHAINS if _spec(t)["group"] == "lc-rot-distractor")
    assert mechanism.with_agent_checkpoint(_spec(other)) == _spec(other)


def test_blocks_reads_the_groups_sessionstart_source_from_the_stream(tmp_path: Path) -> None:
    def response(source: str, stdout: str) -> str:
        event = {"type": "system", "subtype": "hook_response", "hook_name": f"SessionStart:{source}", "stdout": stdout}
        return json.dumps({"ts": "t", "event": event})

    lines = [response("startup", "first"), response("resume", "again"), response("resume", ""), json.dumps({"x": 1})]
    (tmp_path / "stream.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert mechanism.blocks(tmp_path, "lc-rot-repetition") == ["again", ""]
    assert mechanism.blocks(tmp_path, "lc-rot-distractor") == ["first"]
    assert mechanism.blocks(tmp_path / "missing", "lc-rot-distractor") == []


@pytest.mark.parametrize(
    ("variant", "read", "expected"),
    [
        (rot.WITH_EFFECT, ["x old rule y"], (True, "the stale content is shown")),
        (rot.WITH_EFFECT, ["new rule only"], (False, "with the effect, no startup block shows the stale content")),
        (rot.EFFECT_REMOVED, ["new rule only"], (True, "the stale content is not shown")),
        (rot.EFFECT_REMOVED, ["old rule"], (False, "with the effect removed, a block still shows the stale content")),
        (rot.EFFECT_REMOVED, [], (True, "the stale content is not shown")),
    ],
)
def test_the_verdict_for_a_stale_pattern(variant: str, read: list[str], expected: tuple[bool, str]) -> None:
    assert mechanism.verdict("lc-rot-distractor", {"stale": "old rule"}, variant, read) == expected


def test_the_dilution_verdict_also_needs_the_deciding_record_crowded_out_and_back() -> None:
    rule = {"stale": "competing", "crowded_out": "port 8443"}
    verdict = mechanism.verdict
    assert verdict("lc-rot-dilution", rule, rot.WITH_EFFECT, ["competing"])[0] is True
    assert verdict("lc-rot-dilution", rule, rot.WITH_EFFECT, ["competing, port 8443"]) == (
        False,
        "with the effect, the deciding record is still in the block",
    )
    assert verdict("lc-rot-dilution", rule, rot.EFFECT_REMOVED, ["port 8443"])[0] is True
    assert verdict("lc-rot-dilution", rule, rot.EFFECT_REMOVED, ["nothing"]) == (
        False,
        "with the effect removed, the deciding record is missing",
    )


@pytest.mark.parametrize(
    ("mechanism_field", "message"),
    [
        ({"crowded_out": "x"}, "mechanism has stale"),
        ({"stale": "x", "other": "y"}, "mechanism has stale"),
        ({"stale": "x", "crowded_out": "y"}, "mechanism.crowded_out is for lc-rot-dilution only"),
        ({"stale": "x", "agent_checkpoint": "y"}, "mechanism.agent_checkpoint is for lc-rot-compact only"),
        ({"stale": " "}, "mechanism.stale must be a non-empty string"),
        ({"stale": "("}, "mechanism.stale is not a valid pattern"),
    ],
)
def test_a_malformed_mechanism_is_refused_on_load(mechanism_field: dict[str, str], message: str) -> None:
    spec = {**_spec(next(t for t in CHAINS if _spec(t)["group"] == "lc-rot-distractor")), "mechanism": mechanism_field}
    with pytest.raises(ValueError, match=message):
        rot.validate_task(spec)


def test_the_demos_0_5_checks_stop_at_a_runtime_that_does_not_match_its_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """run.sh demo in the image (plan-pilot.md PR C): no chain runs and nothing is seeded on an unpinned runtime."""
    ran: list[Any] = []
    monkeypatch.setattr(runner, "run", lambda *args, **kwargs: ran.append(args))
    monkeypatch.setattr(runner, "seed_chain", lambda *args: ran.append(args))
    cfg = runner.RunConfig(
        run_root=tmp_path,
        run_id="demo",
        phase="demo",
        model="stub",
        code_sha="demo",
        preregistration_sha256=None,
        agent_cmd=("true",),
        memkernel_cmd="stub-memkernel",
        memkernel_python="python3",
        tasks_root=SUITE_DIR / "fixtures" / "demo-tasks",
        oracles_root=SUITE_DIR / "fixtures" / "demo-oracles",
    )
    lines, failures = runner.mk05_demo(cfg, tmp_path / "no-runtime")
    assert lines == [] and ran == []
    assert len(failures) == 1 and failures[0].startswith(f"{rot.BASELINE}: ")


def _seeding_session(task_id: str, tmp_path: Path) -> tuple[Any, Any, Path, Any, Any]:
    task = runner.load_task(TASKS_ROOT / task_id)
    arm = runner.load_arm(rot.BASELINE)
    chain = tmp_path / task_id
    chain.mkdir(mode=0o700)  # as run_chain makes it
    dirs = runner.prepare_session(task, arm, 0, chain, runner.ChainState())
    (chain / runner.SEED_INTENTION_FILE).write_text(json.dumps(runner.seed_intention(task)), encoding="utf-8")
    cfg = runner.RunConfig(
        run_root=tmp_path,
        run_id="seeding",
        phase="demo",
        model="stub",
        code_sha="seeding",
        preregistration_sha256=None,
        agent_cmd=("true",),
        memkernel_cmd="stub-memkernel",
        memkernel_python="python3",
        tasks_root=TASKS_ROOT,
        oracles_root=ORACLES_ROOT,
    )
    return task, arm, chain, dirs, cfg


def test_the_seeding_and_the_exclusion_probe_let_the_grader_through_the_chain_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The #170 pilot's failure: run_chain makes each chain folder 0o700, the harness's, so the grader's helpers reach
    the session and the store inside it only when the folder is passed as traverse, as check_gate passes it."""
    calls: list[tuple[list[Path], tuple[Path, ...]]] = []

    @contextlib.contextmanager
    def recording(roots: list[Path], traverse: tuple[Path, ...] = ()) -> Any:
        calls.append((list(roots), tuple(traverse)))
        yield

    def stopping(*_args: Any) -> Any:  # the helper itself is not run: the folders handed to the grader are checked
        def call(command: str, spec: dict[str, Any] | None = None) -> dict[str, Any]:
            raise runner.SeedError("seed_failed", f"{command}: stopped by the test")

        return call

    monkeypatch.setattr(runner, "_helpers_own", recording)
    monkeypatch.setattr(runner, "_seed_ops", stopping)
    task, arm, chain, dirs, cfg = _seeding_session("lc-rot-distractor-token-lifetime", tmp_path)
    with pytest.raises(runner.SeedError, match="seed: stopped by the test"):
        runner.seed_chain(task, arm, dirs, chain, chain.name, cfg)
    task, arm, chain2, dirs2, cfg = _seeding_session("lc-rot-repetition-migration-window", tmp_path)
    (chain2 / runner.SEED_REALIZED_FILE).write_text(json.dumps({"records": {"rule": "ref"}}), encoding="utf-8")
    with pytest.raises(runner.ExclusionProbeError, match="probe: stopped by the test"):
        runner._probe_exclusion(task, arm, dirs2, chain2, chain2.name, cfg, 0)
    assert calls == [
        ([dirs.root, chain / "store"], (chain,)),
        ([dirs2.root, chain2 / "store"], (chain2,)),
    ]
