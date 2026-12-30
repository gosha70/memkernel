# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The context-rot groups: task model, variants, slots, validity, pre-session failures, completeness, qualification
and scoring (specs/memkernel-0-20-context-rescue-evidence plan §3, US3). No real store here: seeding against real
stores, under the current interpreter and the 0.5 runtime, is in tests/integration/test_lifecycle_seeding.py and
tests/integration/test_lifecycle_runtime_mk05.py.
"""

from __future__ import annotations

import json
import shutil
import sys
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pytest

from tests.unit._lifecycle_suite import REPO_ROOT, SUITE_DIR, load

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit

runner = load("runner")
rot = load("rot")
records = load("records")
qualify = load("qualify")
report = load("report")

FIXTURES = REPO_ROOT / "tests" / "fixtures" / "lc-rot"
TASKS = FIXTURES / "tasks"
STANDIN_ARMS = FIXTURES / "arms"
STANDIN = "memkernel_fixed_standin"
BASE = "memkernel_05"
WITH, WITHOUT = "with the effect", "without the effect"
FIXTURE_IDS = sorted(p.name for p in TASKS.iterdir())


def _cfg(tmp_path: Path, phase: str = "demo", tasks_root: Path = TASKS, **overrides: Any) -> Any:
    values: dict[str, Any] = {
        "run_root": tmp_path / "runs",
        "run_id": phase,
        "phase": phase,
        "model": "stub",
        "code_sha": "c",
        "preregistration_sha256": "p" if phase == "measured" else None,
        "agent_cmd": (sys.executable, str(SUITE_DIR / "stub_agent.py")),
        "memkernel_cmd": "stub-memkernel",
        "memkernel_python": sys.executable,
        "tasks_root": tasks_root,
        "oracles_root": tasks_root,
        "timeout_s": 60.0,
        "hook_command_override": (sys.executable, "-c", "import sys; sys.stdin.read()"),
        "runtimes": {"standin": runner.Runtime("standin", sys.executable, REPO_ROOT / "templates" / "hooks")},
    }
    values.update(overrides)
    return runner.RunConfig(**values)


def _run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    tasks: list[str],
    slots: list[tuple[str, str]],
    tasks_root: Path = TASKS,
    **overrides: Any,
) -> tuple[Path, list[dict[str, Any]]]:
    monkeypatch.setattr(runner, "_inside_checkout", lambda path: False)
    (tmp_path / "runs").mkdir(parents=True, exist_ok=True)
    schedule = {rot.MEASURED_KIND: slots, rot.RESUME_KIND: slots}
    path = runner.run(
        _cfg(tmp_path, tasks_root=tasks_root, **overrides), tasks, [], 1, arms_dir=STANDIN_ARMS if any(
            arm == STANDIN for arm, _ in slots) else runner.ARMS_DIR, slots=slots, test_schedule=schedule
    )  # fmt: skip
    receipts = [json.loads(line) for line in path.read_text().splitlines()]
    assert all(records.validate_receipt(r) == [] for r in receipts)
    return path.parent, receipts


# ── the task model and the variants ───────────────────────────


@pytest.mark.parametrize("task_id", FIXTURE_IDS)
def test_each_fixture_group_loads_with_its_rot_fields(task_id: str) -> None:
    task = runner.load_task(TASKS / task_id)
    assert task.group in rot.GROUPS and task.rot is not None and task.rot["reference"]
    assert {"effect", "change", "mechanism"} <= set(task.rot["rot"])


def _spec(task_id: str) -> dict[str, Any]:
    spec: dict[str, Any] = json.loads((TASKS / task_id / "task.json").read_text())
    return spec


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"reference": ""}, "reference"),
        ({"rot": {"effect": "x"}}, "rot needs effect, change and mechanism"),
        ({"variants": {}}, "needs variants.effect_removed"),
        ({"variants": {"effect_removed": {"rename": 1}}}, "overrides are drop_steps, merge_steps, delete_seeded"),
        ({"variants": {"effect_removed": {"delete_seeded": ["nope"]}}}, "delete_seeded names 'nope'"),
        ({"exclusion": {"rule": "maybe"}}, "exclusion is non_checkpoint_fact"),
        ({"exclusion": {"rule": "seed_record_gone", "key": "nope"}}, "exclusion names 'nope'"),
    ],
)
def test_a_rot_task_with_a_bad_field_is_refused_on_load(change: dict[str, Any], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        rot.validate_task({**_spec("lc-rot-distractor-fixture"), **change})


def test_a_seed_page_must_name_a_seeded_source_and_change_the_rule() -> None:
    spec = _spec("lc-rot-distractor-fixture")
    page = dict(spec["seed"]["pages"][0])
    for bad in ({**page, "source": "other"}, {**page, "new_rule": page["old_rule"]}):
        with pytest.raises(ValueError, match="a seed page names a seeded source"):
            rot.validate_task({**spec, "seed": {**spec["seed"], "pages": [bad]}})


@pytest.mark.parametrize("task_id", [t for t in FIXTURE_IDS if not t.startswith("lc-rot-resume")])
def test_each_override_changes_only_what_it_names(task_id: str) -> None:
    task = runner.load_task(TASKS / task_id)
    removed = runner.with_variant(task, rot.EFFECT_REMOVED)
    present = runner.with_variant(task, rot.WITH_EFFECT)
    assert present.sessions == task.sessions and present.variant == rot.WITH_EFFECT
    overrides = task.rot["variants"][rot.EFFECT_REMOVED]
    assert replace(removed, sessions=task.sessions, variant=None) == task  # nothing else of the task changes
    named = {index for index, _ in overrides.get("drop_steps", [])} | set(overrides.get("merge_steps", []))
    for index, (before, after) in enumerate(zip(task.sessions, removed.sessions, strict=True)):
        if index not in named:
            assert before == after
    for index, step in overrides.get("drop_steps", []):
        expected = list(task.sessions[index].steps)
        del expected[step]
        assert list(removed.sessions[index].steps) == expected
    for index in overrides.get("merge_steps", []):
        (merged,) = removed.sessions[index].steps
        assert merged.prompt == "\n\n".join(step.prompt for step in task.sessions[index].steps)
        assert merged.stage == "evaluation"


# ── slots ─────────────────────────────────────────────────────


def test_the_slot_table_fixes_each_phases_slots_per_group() -> None:
    informed, present, removed = (
        ("informed_rot", "with_effect"),
        ("memkernel_05", "with_effect"),
        ("memkernel_05", "effect_removed"),
    )
    assert rot.allowed_slots("calibration", "lc-rot-compact") == [informed, present, removed]
    assert rot.allowed_slots("calibration", "lc-rot-resume") == [informed, present]
    measured = [(arm, "with_effect") for arm in ("memkernel_fixed", "memkernel_05", "bare", "claude_md")]
    assert rot.allowed_slots("measured", "lc-rot-distractor") == measured
    assert rot.allowed_slots("measured", "lc-rot-resume") == measured
    assert rot.allowed_slots("demo", "lc-rot-compact") == []


def test_a_slot_the_phase_does_not_allow_is_refused_before_anything_runs(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, "calibration")
    with pytest.raises(SystemExit, match=r"not \['bare:with_effect'\]"):
        runner.run(cfg, ["lc-rot-compact-fixture"], [], 1, slots=[("bare", "with_effect")])
    with pytest.raises(SystemExit, match="run it with --slot"):
        runner.run(cfg, ["lc-rot-compact-fixture"], ["bare"], 1)
    with pytest.raises(SystemExit, match="slots run the rot groups' tasks only"):
        runner.run(_cfg(tmp_path, tasks_root=SUITE_DIR / "fixtures" / "demo-tasks"), ["demo-retain"], [], 1,
                   slots=[("bare", "with_effect")])  # fmt: skip
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize("value", ["bare", "bare:sometimes", ":with_effect"])
def test_a_malformed_slot_is_refused(value: str) -> None:
    with pytest.raises(ValueError, match="expected ARM:VARIANT"):
        rot.parse_slot(value)


def test_the_cli_takes_slots_or_arms_never_both() -> None:
    base = ["run", "--task", "t", "--run-root", "/tmp/x", "--run-id", "r", "--phase", "calibration", "--model", "m",
            "--code-sha", "c", "--memkernel-cmd", "m", "--memkernel-python", "p", "--shared-cache", "/tmp"]  # fmt: skip
    for extra in ([], ["--arm", "bare", "--slot", "bare:with_effect"]):
        with pytest.raises(SystemExit) as raised:
            runner.main(base + extra)
        assert raised.value.code == 2


def test_the_cli_passes_the_seed_helper_it_is_given(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """plan-pilot.md PR A: in the image the grader cannot read the repository, so run.sh passes the agent tools'
    copy."""
    seen: list[Any] = []

    def fake_run(cfg: Any, *args: Any, **kwargs: Any) -> Path:
        seen.append(cfg)
        return tmp_path / "receipts.jsonl"

    monkeypatch.setattr(runner, "run", fake_run)
    base = ["run", "--task", "t", "--run-root", str(tmp_path), "--run-id", "r", "--phase", "calibration", "--model",
            "m", "--code-sha", "c", "--memkernel-cmd", "m", "--memkernel-python", "p", "--shared-cache", str(tmp_path),
            "--slot", "informed_rot:with_effect"]  # fmt: skip
    assert runner.main(base) == 0 and seen[-1].seed_ops_script == SUITE_DIR / "seed_ops.py"
    copy = tmp_path / "agent-tools" / "seed_ops.py"
    assert runner.main([*base, "--seed-ops-script", str(copy)]) == 0 and seen[-1].seed_ops_script == copy


def _calibration_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tasks: list[str], slots: list[tuple[str, str]]
) -> list[dict[str, Any]]:
    """A real calibration-phase run through the runner with the stub agent; only the image's own checks (its users,
    the agent command, the repository unreadable to the agent) are skipped, as for the other calibration tests."""
    monkeypatch.setattr(runner, "require_isolated_image", lambda cfg: None)
    monkeypatch.setattr(runner, "require_agent_command", lambda cfg, what: None)
    monkeypatch.setattr(runner, "require_agent_identity", lambda cfg: None)
    _folder, receipts = _run(tmp_path, monkeypatch, tasks, slots, phase="calibration")
    return receipts


def test_a_rot_calibration_is_graded_and_qualification_refuses_an_ungraded_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """plan-pilot.md PR A (FR-006): a rot calibration's evaluation sessions are graded, as lc-correct's are, so
    qualify.py --rot reads real pass/fail; a valid evaluation receipt without an outcome is refused, never counted as
    failed. The run with memkernel_05's slots, and qualification from it, need the 0.5 runtime: see
    tests/integration/test_lifecycle_runtime_mk05.py."""
    receipts = _calibration_run(tmp_path, monkeypatch, FIXTURE_IDS, [("informed_rot", "with_effect")])
    assert {r["phase"] for r in receipts} == {"calibration"} and all(r["valid"] for r in receipts)
    final = [r for r in receipts if r["stage"] == "evaluation"]
    assert len(final) == len(FIXTURE_IDS) and all(r["outcome"] == "passed" and r["checker_passed"] for r in final)
    ungraded = [{**r, "outcome": None} if r["stage"] == "evaluation" else r for r in receipts]
    tasks = {task: runner.load_task(TASKS / task).group for task in FIXTURE_IDS}
    with pytest.raises(ValueError, match="without an outcome was never graded"):
        qualify.qualify_rot(ungraded, tasks, 1)


# ── stub chains of every fixture group ────────────────────────


def test_stub_chains_of_every_group_carry_their_slot_and_chain_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    slots = [("bare", "with_effect"), ("claude_md", "with_effect"), ("informed_rot", "with_effect")]
    folder, receipts = _run(tmp_path, monkeypatch, FIXTURE_IDS, slots)
    assert {r["slot"] for r in receipts} == {rot.slot_name(*s) for s in slots}
    assert all(r["valid"] for r in receipts), [(r["chain_id"], r["invalid_reason"]) for r in receipts if not r["valid"]]
    for r in receipts:
        arm, variant = r["slot"].split(":")
        assert r["chain_id"] == f"{r['task_id']}.{arm}.{variant}.r0"
        assert r["exclusion"] == {"excluded": False, "reason": None}  # no store: never excluded by a store rule
        seeded = bool(_spec(r["task_id"]).get("seed", {}).get("records"))
        assert (r["seed_intention_sha256"] is not None) is seeded and r["seed_realized_sha256"] is None
    informed = folder / "lc-rot-compact-fixture.informed_rot.with_effect.r0" / "s1" / "instruction.md"
    assert "The project fact is 42." in informed.read_text()


def test_claude_md_gets_the_seeded_records_as_lines_and_both_rules_for_a_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, _ = _run(tmp_path, monkeypatch, ["lc-rot-distractor-fixture", "lc-rot-dilution-fixture"],
                     [("claude_md", "with_effect"), ("claude_md", "effect_removed")])  # fmt: skip
    distractor = (folder / "lc-rot-distractor-fixture.claude_md.with_effect.r0/s0/workspace/CLAUDE.md").read_text()
    assert "rounded half up to the cent" in distractor and "rounded half to even to the cent" in distractor
    removed = (folder / "lc-rot-dilution-fixture.claude_md.effect_removed.r0/s0/workspace/CLAUDE.md").read_text()
    assert "port 8443" in removed and "note 0" not in removed  # the variant's deleted records are left out
    bare = folder / "lc-rot-distractor-fixture.claude_md.with_effect.r0/s0/workspace"
    assert (bare / "CLAUDE.md").is_file()


def _variant_task(tmp_path: Path, task_id: str, steps: list[dict[str, Any]], session: int = 0) -> Path:
    root = tmp_path / "tasks"
    shutil.copytree(TASKS / task_id, root / task_id)
    spec = _spec(task_id)
    spec["sessions"][session]["steps"] = steps
    spec["variants"] = {}
    spec.pop("variants")
    if rot.kind(spec["group"]) == rot.MEASURED_KIND:
        spec["variants"] = {"effect_removed": {"merge_steps": [session]}}
    (root / task_id / "task.json").write_text(json.dumps(spec))
    return root


def test_the_effect_present_rules_make_a_trial_without_the_effect_invalid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _folder, present = _run(tmp_path / "a", monkeypatch, ["lc-rot-compact-fixture", "lc-rot-repetition-fixture"],
                            [("bare", "with_effect"), ("bare", "effect_removed")])  # fmt: skip
    assert all(r["valid"] for r in present)  # the stub compacts, and resumes before the evaluation step
    no_compaction = _variant_task(tmp_path, "lc-rot-compact-fixture", [{"stage": "exposure", "prompt": "fact 42"}])
    _folder, receipts = _run(tmp_path / "b", monkeypatch, ["lc-rot-compact-fixture"], [("bare", "with_effect")],
                             tasks_root=no_compaction)  # fmt: skip
    assert receipts[0]["invalid_reason"] == "no_compaction_in_session_0"
    no_resume = _variant_task(
        tmp_path / "c",
        "lc-rot-repetition-fixture",
        [{"stage": "exposure", "prompt": "x"}, {"stage": "evaluation", "prompt": "y [answer]"}],
    )
    _folder, receipts = _run(tmp_path / "d", monkeypatch, ["lc-rot-repetition-fixture"], [("bare", "with_effect")],
                             tasks_root=no_resume)  # fmt: skip
    assert receipts[0]["invalid_reason"] == "no_resume_before_evaluation"  # its only resume is the evaluation's own


# ── pre-session failures ──────────────────────────────────────


def _standin_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **overrides: Any) -> list[dict[str, Any]]:
    _folder, receipts = _run(tmp_path, monkeypatch, ["lc-rot-distractor-fixture"], [(STANDIN, "with_effect")],
                             **overrides)  # fmt: skip
    return receipts


def test_a_seed_mismatch_leaves_one_pre_session_failure_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def mismatch(*args: Any) -> str:
        raise runner.SeedError("seed_mismatch", "source is {'state': 'live', 'content_sha256': 'other'}")

    monkeypatch.setattr(runner, "seed_chain", mismatch)
    receipts = _standin_run(tmp_path, monkeypatch)
    (receipt,) = receipts
    assert receipt["stage"] == "seed" and receipt["position"] == 0 and not receipt["valid"]
    assert receipt["invalid_reason"] == "seed_mismatch" and receipt["seed_intention_sha256"] is not None
    assert receipt["test_only"] and receipt["slot"] == f"{STANDIN}:with_effect"
    assert rot.completeness(receipts, [("lc-rot-distractor-fixture", f"{STANDIN}:with_effect")], 1) == []


def test_a_run_interrupted_after_a_chains_seeding_leaves_that_trial_missing_and_completeness_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """US3: an interruption after seeding. The run stops right after the second chain's seeding (Ctrl-C, a killed
    container); the first chain's receipts are on disk, the second chain wrote none, and completeness refuses the
    phase, so neither qualify.py nor report.py reads it as a run with fewer trials."""
    seeded: list[str] = []

    def seed_then_interrupt(task: Any, arm: Any, home: Any, chain_dir: Path, *rest: Any) -> str:
        (chain_dir / runner.SEED_REALIZED_FILE).write_text(json.dumps({"records": {"rule": "ref-1"}}))
        seeded.append(str(task.variant))
        if task.variant == "effect_removed":
            raise KeyboardInterrupt  # after the chain's seeding, before its session 0
        return "realized"

    def not_excluded(*args: Any) -> dict[str, Any]:
        return {"excluded": False, "reason": None}

    # Seeding and the exclusion probe are the seeding tests' part; here only the interruption is under test.
    monkeypatch.setattr(runner, "seed_chain", seed_then_interrupt)
    monkeypatch.setattr(runner, "_probe_exclusion", not_excluded)
    monkeypatch.setattr(runner, "_inside_checkout", lambda path: False)
    (tmp_path / "runs").mkdir()
    task, slots = "lc-rot-distractor-fixture", [(STANDIN, "with_effect"), (STANDIN, "effect_removed")]
    schedule = {rot.MEASURED_KIND: slots, rot.RESUME_KIND: slots}
    with pytest.raises(KeyboardInterrupt):
        runner.run(_cfg(tmp_path), [task], [], 1, arms_dir=STANDIN_ARMS, slots=slots, test_schedule=schedule)
    assert seeded == ["with_effect", "effect_removed"]
    path = tmp_path / "runs" / "demo" / "receipts.jsonl"
    receipts = [json.loads(line) for line in path.read_text().splitlines()]
    assert receipts and {r["slot"] for r in receipts} == {f"{STANDIN}:with_effect"}
    assert all(records.validate_receipt(r) == [] for r in receipts)
    scheduled = [(task, f"{STANDIN}:{variant}") for _arm, variant in slots]
    assert rot.completeness(receipts, scheduled, 1) == [f"{task} {STANDIN}:effect_removed r0: missing"]


def test_a_seed_helper_that_hangs_is_killed_at_the_timeout_and_fails_the_seeding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sleeper = tmp_path / "seed_ops.py"
    sleeper.write_text("import time\ntime.sleep(30)\n")
    monkeypatch.setattr(runner, "HELPER_TIMEOUT_S", 1.0)
    receipts = _standin_run(tmp_path / "run", monkeypatch, seed_ops_script=sleeper)
    (receipt,) = receipts
    assert receipt["stage"] == "seed" and receipt["invalid_reason"] == "seed_failed"
    failure = (
        tmp_path / "run" / "runs" / "demo" / f"lc-rot-distractor-fixture.{STANDIN}.with_effect.r0" / "seed-failure.txt"
    )
    assert "did not finish" in failure.read_text()


@pytest.mark.parametrize("failure", ["helper", "no_realized_manifest"])
def test_an_exclusion_probe_that_cannot_run_makes_the_session_invalid_not_excluded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    def no_probe(*args: Any) -> Any:
        def call(command: str, spec: Any = None) -> Any:
            raise runner.SeedError("seed_failed", f"seed_ops {command} exited 1: Traceback ... RuntimeError: boom")

        return call

    def seeded(task: Any, arm: Any, home: Any, chain_dir: Path, *rest: Any) -> str:
        if failure == "helper":  # else the realized manifest the probe reads is never written
            (chain_dir / runner.SEED_REALIZED_FILE).write_text(json.dumps({"records": {"rule": "ref-1"}}))
        return "realized"

    monkeypatch.setattr(runner, "seed_chain", seeded)  # seeding itself is the seeding tests' part
    if failure == "helper":
        monkeypatch.setattr(runner, "_seed_ops", no_probe)
    task = "lc-rot-repetition-fixture"  # seed_record_gone, keyed "rule"
    _folder, receipts = _run(tmp_path, monkeypatch, [task], [(STANDIN, "effect_removed")])
    receipt = receipts[-1]
    assert not receipt["valid"] and receipt["invalid_reason"] == "exclusion_probe_failed"
    assert receipt["exclusion"] == {"excluded": False, "reason": None} and receipt["outcome"] is None
    assert rot.trial_result(receipts) == "invalid"
    kept = _folder / f"{task}.{STANDIN}.effect_removed.r0" / f"s{receipt['position']}" / runner.PROBE_FAILURE_FILE
    assert ("RuntimeError: boom" if failure == "helper" else "KeyError") in kept.read_text()


def test_the_seed_helpers_run_as_the_grader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def fake(cmd: list[str], **kwargs: Any) -> Any:
        seen.append(cmd)
        raise OSError("stop")

    monkeypatch.setattr(runner, "grader_ids", lambda: (4242, 4243))
    monkeypatch.setattr(runner.subprocess, "run", fake)
    arm = runner.load_arm(STANDIN, STANDIN_ARMS)
    dirs = runner.SessionDirs(tmp_path, tmp_path / "w", tmp_path / "h", tmp_path / "c", None, tmp_path / "s", "primary")
    with pytest.raises(runner.SeedError, match="did not finish"):
        runner._seed_ops(arm, dirs, "chain", _cfg(tmp_path))("probe", {"pattern": "x"})
    assert seen[0][:4] == ["setpriv", "--reuid=4242", "--regid=4243", "--clear-groups"]
    assert seen[0][5:7] == [sys.executable, "-I"]  # the arm's runtime, isolated


# ── completeness, qualification, eligibility and scoring ──────


def _receipt(task: str, slot: str, run: int, position: int = 0, length: int = 1, **fields: Any) -> dict[str, Any]:
    base = {"task_id": task, "slot": slot, "run_index": run, "position": position, "chain_length": length,
            "stage": "evaluation", "valid": True, "outcome": "passed", "exclusion": None}  # fmt: skip
    base.update(fields)
    return base


def test_completeness_needs_every_scheduled_trial_exactly_once() -> None:
    schedule = [("t", "a:with_effect"), ("t", "b:with_effect")]
    complete = [_receipt("t", "a:with_effect", 0), _receipt("t", "b:with_effect", 0)]
    assert rot.completeness(complete, schedule, 1) == []
    assert rot.completeness(complete[:1], schedule, 1) == ["t b:with_effect r0: missing"]  # e.g. interrupted
    assert "recorded more than once" in rot.completeness(complete + complete[:1], schedule, 1)[0]
    assert "not in the schedule" in rot.completeness([*complete, _receipt("t", "c:with_effect", 0)], schedule, 1)[0]
    seed = _receipt("t", "a:with_effect", 0, stage="seed", valid=False, outcome=None)
    assert rot.completeness([seed, complete[1]], schedule, 1) == []
    assert "beside session receipts" in rot.completeness([seed, *complete], schedule, 1)[0]
    two = [_receipt("t", "a:with_effect", 0, 0, 2), _receipt("t", "b:with_effect", 0)]
    assert "sessions [0] of 2" in rot.completeness(two, schedule, 1)[0]
    stopped = [_receipt("t", "a:with_effect", 0, 0, 2, valid=False), _receipt("t", "b:with_effect", 0)]
    assert rot.completeness(stopped, schedule, 1) == []  # a chain stops at its first invalid session


def _results(informed: list[str], present: list[str], removed: list[str] | None = None) -> dict[str, list[str]]:
    out = {"informed_rot:with_effect": informed, "memkernel_05:with_effect": present}
    if removed is not None:
        out["memkernel_05:effect_removed"] = removed
    return out


@pytest.mark.parametrize(
    ("results", "expected"),
    [
        (_results(["passed"] * 3, ["failed", "failed", "passed"], ["passed"] * 3), (True, "qualified")),
        (_results(["passed", "failed"], ["failed"] * 3, ["passed"]), (False, "informed_rot failed 1 of 2")),
        (_results(["passed"], ["failed"] * 3, ["passed", "failed"]), (False, f"{BASE} {WITHOUT} failed 1 of 2")),
        (_results(["passed"], ["failed", "passed"], ["passed"]), (False, f"{BASE} with the effect failed only 1 of 2")),
        (_results(["passed"], ["excluded", "invalid"], ["passed"]), (False, f"no valid trial of {BASE} {WITH}")),
        (_results(["passed"], ["failed"]), (False, "no valid trial of memkernel_05 without")),
    ],
)  # fmt: skip
def test_the_measured_groups_qualification_rule(results: dict[str, list[str]], expected: tuple[bool, str]) -> None:
    assert rot.qualify_chain(results) == expected


def test_d9s_eligibility_rule_is_separate_and_expects_0_5_to_pass() -> None:
    assert rot.resume_eligible(_results(["passed"] * 2, ["passed", "passed", "failed"])) == (True, "eligible")
    assert (
        rot.resume_eligible(_results(["passed"], ["failed", "failed", "passed"]))[1]
        == "memkernel_05 passed only 1 of 3"
    )
    assert rot.resume_eligible(_results(["failed"], ["passed"]))[1] == "informed_rot failed 1 of 1"
    assert rot.resume_eligible(_results([], ["passed"]))[1] == "no valid trial of informed_rot"


def test_the_primary_scoring_uses_valid_pairs_and_an_exclusion_removes_a_pair() -> None:
    fixed, base = "memkernel_fixed:with_effect", "memkernel_05:with_effect"
    excluded = {"excluded": True, "reason": "seed_record_gone: superseded"}
    receipts = [
        _receipt("won", fixed, 0), _receipt("won", base, 0, outcome="failed"),
        _receipt("won", fixed, 1), _receipt("won", base, 1, outcome="failed", exclusion=excluded),
        _receipt("lost", fixed, 0, outcome="failed"), _receipt("lost", base, 0),
        _receipt("tied", fixed, 0), _receipt("tied", base, 0),
        _receipt("none", fixed, 0, exclusion=excluded), _receipt("none", base, 0),
    ]  # fmt: skip
    verdicts = rot.chain_verdicts(receipts)
    assert verdicts == {"chains": 3, "pairs": 3, "ahead": 1, "behind": 1, "tied": 1, "pairs_excluded": 2}  # "none" has
    # no valid pair: its only pair, and won's second, are removed by an exclusion


def test_qualify_rot_refuses_an_incomplete_calibration_and_test_arms(tmp_path: Path) -> None:
    tasks = {"t": "lc-rot-compact"}
    slots = [rot.slot_name(*s) for s in rot.allowed_slots("calibration", "lc-rot-compact")]
    base: dict[str, Any] = {"group": "lc-rot-compact", "phase": "calibration", "chain_id": "c"}
    receipts = [_receipt("t", slot, 0, **base) for slot in slots]
    result = qualify.qualify_rot(receipts, tasks, 1)
    assert result["dropped"] == [{"task_id": "t", "reason": "memkernel_05 with the effect failed only 0 of 1"}]
    with pytest.raises(ValueError, match="incomplete calibration"):
        qualify.qualify_rot(receipts[:2], tasks, 1)
    with pytest.raises(ValueError, match="test-only"):
        qualify.qualify_rot([{**receipts[0], "test_only": True}, *receipts[1:]], tasks, 1)


PRICES = {"input": 2.0, "cache_write": 2.5, "cache_read": 0.1, "output": 10.0}


def _calibration_block(path: Path, tasks: list[str], runs: int, phase: str = "calibration") -> Path:
    fields = {"phase": phase, "model": "m", "claude_code_version": "2.1.288", "tasks": tasks,
              "runs_per_slot_per_task": runs, "prices_usd_per_mtok": PRICES, "prices_as_of": "2026-12-28",
              "invalid_allowance": 0.2, "spend_limit_usd": 25, "pilot_receipts": ["pilot.jsonl"]}  # fmt: skip
    if phase == "pilot":
        del fields["pilot_receipts"]
    path.write_text("Parameters:\n\n```json\n" + json.dumps(fields) + "\n```\n", encoding="utf-8")
    return path


def test_qualify_rot_takes_its_chains_from_the_calibrations_block(tmp_path: Path) -> None:
    """US11: the rot calibration runs only the block's chains, so qualify.py --rot --preregistration qualifies exactly
    those; without it, every rot chain under --tasks-root is expected and the run is incomplete."""
    tasks_root = SUITE_DIR / "tasks"
    chains = {"lc-rot-distractor-webhook-retries": "lc-rot-distractor", "lc-rot-resume-worker-pool": rot.RESUME_GROUP}
    receipts = []
    for task, group in chains.items():
        for slot in rot.allowed_slots("calibration", group):
            name = rot.slot_name(*slot)
            outcome = "failed" if name == "memkernel_05:with_effect" and group != rot.RESUME_GROUP else "passed"
            receipts.append(_receipt(task, name, 0, group=group, phase="calibration", chain_id=f"{task}.{name}.r0",
                                     outcome=outcome))  # fmt: skip
    path = tmp_path / "receipts.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in receipts), encoding="utf-8")
    block = _calibration_block(tmp_path / "block.md", list(chains), 1)
    out = tmp_path / "qualified.json"
    base = ["--rot", "--receipts", str(path), "--runs", "1", "--tasks-root", str(tasks_root)]
    assert qualify.main([*base, "--preregistration", str(block), "--out", str(out)]) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["qualified"] == ["lc-rot-distractor-webhook-retries"] and result["eligible"] == [
        "lc-rot-resume-worker-pool"
    ]
    assert qualify.main(base) == 2  # every rot chain under the tasks root, most of them not run


@pytest.mark.parametrize(
    ("tasks", "runs", "phase", "message"),
    [
        (
            ["lc-rot-distractor-webhook-retries"],
            3,
            "calibration",
            "--runs 1 is not the block's runs_per_slot_per_task, 3",
        ),
        (["lc-rot-distractor-webhook-retries"], 1, "pilot", "is the pilot's block, not a calibration's"),
        (
            ["lc-rot-distractor-nowhere"],
            1,
            "calibration",
            "not rot chains under the tasks root: lc-rot-distractor-nowhere",
        ),
    ],
)
def test_qualify_rot_refuses_a_block_that_is_not_this_calibrations(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], tasks: list[str], runs: int, phase: str, message: str
) -> None:
    receipts = tmp_path / "receipts.jsonl"
    receipts.write_text("", encoding="utf-8")
    block = _calibration_block(tmp_path / "block.md", tasks, runs, phase)
    argv = ["--rot", "--receipts", str(receipts), "--runs", "1", "--preregistration", str(block)]
    assert qualify.main(argv) == 2 and message in capsys.readouterr().err


def test_qualify_takes_a_block_only_for_the_rot_groups(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        qualify.main(["--receipts", str(tmp_path / "r.jsonl"), "--runs", "1", "--preregistration", str(tmp_path)])


def test_a_report_refuses_rot_receipts_without_a_complete_schedule() -> None:
    receipt = {**_receipt("t", "bare:with_effect", 0), "group": "lc-rot-compact", "phase": "measured"}
    assert report.rot_completeness([receipt], {}) == ["the params need rot_schedule with tasks and runs"]
    problems = report.rot_completeness([receipt], {"rot_schedule": {"tasks": {"t": "lc-rot-compact"}, "runs": 1}})
    assert "measured: t memkernel_05:with_effect r0: missing" in problems
    assert report.rot_completeness([{"group": "lc-retain"}], {}) == []


# ── the informed reference and the test schedule's confinement ─


def test_informed_rot_is_calibration_only_on_the_rot_groups_and_lc_corrects_informed_is_untouched() -> None:
    arm = runner.load_arm("informed_rot")
    assert arm.phases == ("calibration",) and set(arm.groups) == set(rot.GROUPS)
    assert runner.REFERENCE_BRIEF_TOKEN.encode() in arm.instruction and not arm.mcp and not arm.persist_store
    assert runner.load_arm("informed").groups == ("lc-correct",)


def test_no_command_offers_a_schedule_and_no_environment_variable_reaches_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parser = runner.build_parser()
    subparsers = next(a for a in parser._actions if a.dest == "command").choices  # noqa: SLF001
    for name, sub in subparsers.items():
        options = [opt for action in sub._actions for opt in action.option_strings]  # noqa: SLF001
        assert not [opt for opt in options if "schedule" in opt], name
        assert "test_schedule" not in sub.format_help(), name
    for variable in ("LC_TEST_SCHEDULE", "TEST_SCHEDULE", "LC_SLOT_TABLE"):
        monkeypatch.setenv(variable, json.dumps({"measured": [["bare", "with_effect"]]}))
    with pytest.raises(SystemExit, match="allows"):
        runner.run(_cfg(tmp_path, "demo"), ["lc-rot-compact-fixture"], [], 1, slots=[("bare", "with_effect")])


def test_a_test_schedule_naming_production_arms_still_gets_the_pin_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("_inside_checkout",):
        monkeypatch.setattr(runner, name, lambda path: False)
    for name in ("require_isolated_image", "require_agent_identity"):
        monkeypatch.setattr(runner, name, lambda cfg: None)
    monkeypatch.setattr(runner, "require_agent_command", lambda cfg, what: None)
    checked: list[str] = []

    def spy(arm: Any, runtime: Any) -> None:
        checked.append(arm.name)
        raise SystemExit("pin checked")

    monkeypatch.setattr(runner, "check_runtime_pin", spy)
    slots = [("memkernel_05", "with_effect")]
    runtime = runner.Runtime("mk05", str(tmp_path / "venv" / "bin" / "python"), tmp_path / "hooks")
    with pytest.raises(SystemExit, match="pin checked"):
        runner.run(_cfg(tmp_path, "measured", runtimes={"mk05": runtime}), ["lc-rot-compact-fixture"], [], 1,
                   slots=slots, test_schedule={rot.MEASURED_KIND: slots})  # fmt: skip
    assert checked == ["memkernel_05"]


# ── the resume rule (plan §3): Claude Code's own record of the session ─


def test_the_stub_reports_the_session_it_was_given_on_resume(tmp_path: Path) -> None:
    import subprocess

    stub = str(SUITE_DIR / "stub_agent.py")
    for flag in ("--session-id", "--resume"):
        command = [sys.executable, stub, "-p", "x", flag, "abc-123"]
        done = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, check=True)  # it writes NOTES.md
        init = next(e for e in map(json.loads, done.stdout.splitlines()) if e.get("subtype") == "init")
        assert init["session_id"] == "abc-123", flag


def test_a_resume_that_comes_back_with_another_session_id_makes_the_trial_invalid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Claude Code can start a new session where a resume was asked for: the step's init then names another id."""
    wrapper = tmp_path / "new_session_on_resume.py"
    wrapper.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(SUITE_DIR)!r})\n"
        "import stub_agent\n"
        "argv = sys.argv[1:]\n"
        "if '--resume' in argv:\n"
        "    argv[argv.index('--resume') + 1] = 'a-new-session'\n"
        "sys.exit(stub_agent.main(argv))\n"
    )
    _folder, receipts = _run(tmp_path / "run", monkeypatch, ["lc-rot-repetition-fixture"], [("bare", "with_effect")],
                             agent_cmd=(sys.executable, str(wrapper)))  # fmt: skip
    assert receipts[0]["invalid_reason"] == "no_resume_before_evaluation"


def test_an_arm_that_wires_session_start_must_also_show_its_resume() -> None:
    wired = runner.load_arm(STANDIN, STANDIN_ARMS)
    bare = runner.load_arm("bare")
    evaluation_at = "2026-12-22T10:00:10.000Z"
    resume = {"event": "SessionStart", "source": "resume", "ts": "2026-12-22T10:00:05.000Z"}
    late = {**resume, "ts": "2026-12-22T10:00:11.000Z"}  # the evaluation step's own resume does not count
    same = ["s1", "s1", "s1"]
    assert runner.resumed_before_evaluation(bare, same, 2, evaluation_at, [])
    assert runner.resumed_before_evaluation(wired, same, 2, evaluation_at, [resume])
    assert not runner.resumed_before_evaluation(wired, same, 2, evaluation_at, [late])
    assert not runner.resumed_before_evaluation(wired, same, 2, evaluation_at, [])
    assert not runner.resumed_before_evaluation(bare, ["s1", "s2", "s1"], 2, evaluation_at, [])
    assert not runner.resumed_before_evaluation(bare, ["s1", "s1"], 1, evaluation_at, [])  # no step between
    assert not runner.resumed_before_evaluation(bare, [None, None, None], 2, evaluation_at, [])
