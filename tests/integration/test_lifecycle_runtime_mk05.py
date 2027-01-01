# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The exact 0.5 runtime (specs/memkernel-0-20-context-rescue-evidence P2, US1): installed from the committed files by
eval/lifecycle-suite/install_runtime_mk05.sh, it reports 0.5.0rc1, passes memkernel_05's pin check, completes an MCP
initialize with its server started as the runner starts it, and runs its session-start hook on an empty store (US1).
With receipt schema 4 (US2), one stub chain runs it beside the test-only stand-in, each on its own runtime with its
real hooks; and (US4) a stub run of every context-rot fixture group runs both, with bare, claude_md and informed_rot.

Runs where the runtime is installed: the 0.5 CI job sets ``MK05_RUNTIME`` to its root. Elsewhere it is skipped.
"""

from __future__ import annotations

import json
import os
import queue
import shlex
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

from tests.unit import _blinding as blinding
from tests.unit._lifecycle_suite import REPO_ROOT, SUITE_DIR, load

MK05_ROOT = os.environ.get("MK05_RUNTIME")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not MK05_ROOT, reason="needs the 0.5 runtime: MK05_RUNTIME=ROOT from install_runtime_mk05.sh"),
]

runner = load("runner")

MK05, STANDIN = "memkernel_05", "memkernel_fixed_standin"
HEADING_0_5 = "## Recovered from MemKernel (session start)"  # 641a508's src/memkernel/lifecycle.py
TIMEOUT_S = 300.0  # the first start loads the embedding model


def _mk05() -> Any:
    root = Path(str(MK05_ROOT))
    return runner.Runtime(name="mk05", python=str(root / "venv" / "bin" / "python"), hooks_dir=root / "hooks")


def _session(tmp_path: Path) -> tuple[Any, Any, Any]:
    """The arm, a run configuration with the 0.5 runtime, and an empty session laid out as the runner lays it out."""
    cfg = runner.RunConfig(
        run_root=tmp_path / "runs",
        run_id="smoke",
        phase="demo",
        model="stub",
        code_sha="smoke",
        preregistration_sha256=None,
        agent_cmd=(sys.executable, str(SUITE_DIR / "stub_agent.py")),
        memkernel_cmd="stub-memkernel",
        memkernel_python=sys.executable,
        tasks_root=SUITE_DIR / "fixtures" / "demo-tasks",
        oracles_root=SUITE_DIR / "fixtures" / "demo-oracles",
        runtimes={"mk05": _mk05()},
    )
    session = tmp_path / "s0"
    dirs = runner.SessionDirs(
        root=session,
        workspace=session / "workspace",
        home=session / "home",
        config=session / "config",
        memory_dir=None,
        store=tmp_path / "store",
        namespace="primary",
    )
    for path in (dirs.workspace, dirs.home, dirs.config):
        path.mkdir(parents=True)
    return runner.load_arm(MK05), cfg, dirs


def _with_model_cache(env: dict[str, str]) -> dict[str, str]:
    """The session's settings, plus this machine's embedding-model cache (the session's HOME is a fresh folder)."""
    cache = os.environ.get("HF_HOME") or str(Path.home() / ".cache" / "huggingface")
    return {**env, "HF_HOME": cache}


def test_the_0_5_runtime_reports_0_5_0rc1_in_isolated_mode() -> None:
    reported = subprocess.run(
        [_mk05().python, "-I", "-c", "import importlib.metadata as m; print(m.version('memkernel'))"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert reported.stdout.strip() == "0.5.0rc1"


def test_memkernel_05_passes_its_pin_check() -> None:
    runner.check_runtime_pin(runner.load_arm(MK05), _mk05())


def test_the_0_5_mcp_server_started_as_the_runner_starts_it_completes_an_initialize(tmp_path: Path) -> None:
    arm, cfg, dirs = _session(tmp_path)
    server = runner._mcp_server(arm, cfg)
    assert server == {"command": _mk05().python, "args": ["-I", "-m", runner.MCP_MODULE]}
    env = _with_model_cache(runner._memkernel_env(dirs, "smoke", cfg, arm.wiki_governed, arm.env))
    env["PATH"] = os.environ.get("PATH", "")
    process = subprocess.Popen(
        [server["command"], *server["args"]],
        cwd=dirs.workspace,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    lines: queue.Queue[str] = queue.Queue()

    def read() -> None:
        assert process.stdout is not None
        for line in process.stdout:
            lines.put(line)

    threading.Thread(target=read, daemon=True).start()
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "smoke", "version": "0"},
        },
    }
    try:
        assert process.stdin is not None
        process.stdin.write(json.dumps(request) + "\n")
        process.stdin.flush()
        try:
            response = json.loads(lines.get(timeout=TIMEOUT_S))
        except queue.Empty:
            pytest.fail(f"no initialize response in {TIMEOUT_S:.0f} s")
    finally:
        process.kill()
        stderr = process.communicate(timeout=30)[1]
    assert response.get("id") == 1 and "result" in response, (response, stderr[-2000:])
    assert response["result"]["serverInfo"]["name"], response


def test_the_0_5_session_start_hook_runs_isolated_from_its_hooks_folder_on_an_empty_store(tmp_path: Path) -> None:
    arm, cfg, dirs = _session(tmp_path)
    command = runner._hook_target(arm, cfg, "SessionStart")
    assert command == [_mk05().python, "-I", str(_mk05().hooks_dir / "session-start.py")]
    env = _with_model_cache(runner._session_env(arm, dirs, "smoke", cfg))
    payload = {"hook_event_name": "SessionStart", "source": "startup", "session_id": "smoke"}
    completed = subprocess.run(
        command,
        cwd=_mk05().hooks_dir,
        env=env,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    assert completed.stdout.startswith(HEADING_0_5), completed.stdout[:500]


def test_one_stub_chain_runs_memkernel_05_and_the_stand_in_side_by_side(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """US2: each arm on its own runtime with its real hooks; the receipts are valid schema-4 receipts, SessionStart
    comes from the stream and the compaction hooks from the ledger, and only the stand-in's are test-only."""
    arms = tmp_path / "arms"
    shutil.copytree(SUITE_DIR / "arms" / MK05, arms / MK05)
    shutil.copytree(REPO_ROOT / "tests" / "fixtures" / "lc-rot" / "arms" / STANDIN, arms / STANDIN)
    mk05 = _mk05()
    standin = runner.Runtime(name="standin", python=sys.executable, hooks_dir=REPO_ROOT / "templates" / "hooks")
    (tmp_path / "runs").mkdir()
    cfg = runner.RunConfig(
        run_root=tmp_path / "runs",
        run_id="smoke",
        phase="demo",
        model="stub",
        code_sha="smoke",
        preregistration_sha256=None,
        agent_cmd=(sys.executable, str(SUITE_DIR / "stub_agent.py")),
        memkernel_cmd="stub-memkernel",
        memkernel_python=sys.executable,
        tasks_root=SUITE_DIR / "fixtures" / "demo-tasks",
        oracles_root=SUITE_DIR / "fixtures" / "demo-oracles",
        timeout_s=600.0,
        runtimes={"mk05": mk05, "standin": standin},
    )
    monkeypatch.setattr(runner, "_inside_checkout", lambda path: False)
    seen = blinding.spy_on_steps(runner, monkeypatch)
    path = runner.run(cfg, ["demo-compact"], [MK05, STANDIN], runs=1, arms_dir=arms)
    receipts = {r["arm"]: r for r in map(json.loads, path.read_text(encoding="utf-8").splitlines())}
    assert set(receipts) == {MK05, STANDIN}
    # demo-compact is one session of three steps, each a `claude -p` invocation: SessionStart (startup, then resume),
    # the compaction's PreCompact, PostCompact and SessionStart (compact), and SessionEnd as each invocation ends,
    # for the arm that wires it (US3). SessionStart comes from the stream, every other hook from the ledger.
    start, end = ("SessionStart", "stream"), ("SessionEnd", "ledger")
    expected = {
        MK05: [(*start, "startup"), (*start, "resume"), ("PreCompact", "ledger", None),
               ("PostCompact", "ledger", None), (*start, "compact"), (*start, "resume")],
        STANDIN: [(*start, "startup"), (*end, None), (*start, "resume"), ("PreCompact", "ledger", None),
                  ("PostCompact", "ledger", None), (*start, "compact"), (*end, None), (*start, "resume"),
                  (*end, None)],
    }  # fmt: skip
    for arm, receipt in receipts.items():
        assert receipt["schema_version"] == 5 and load("records").validate_receipt(receipt) == [], arm
        assert receipt["valid"], (arm, receipt["invalid_reason"])
        assert [(h["event"], h["from"], h["source"]) for h in receipt["hooks"]] == expected[arm], arm
        assert all(h["exit_status"] == 0 for h in receipt["hooks"]), arm
        for hook in receipt["hooks"]:
            if hook["from"] == "stream":
                assert hook["tokens"] is None and hook["duration_ms"] is not None, arm
            else:
                assert hook["tokens"] == "not applicable", arm
    assert receipts[STANDIN]["test_only"] and receipts[STANDIN]["repetition"] is not None
    assert not receipts[MK05]["test_only"] and receipts[MK05]["repetition"] is None  # 0.5 has no recall log
    for arm, python in ((MK05, mk05.python), (STANDIN, standin.python)):
        settings = next((path.parent / f"demo-compact.{arm}.r0").rglob("settings.json"))
        for event, groups in json.loads(settings.read_text(encoding="utf-8"))["hooks"].items():
            command = shlex.split(groups[0]["hooks"][0]["command"])
            assert command[-3:-1] == [python, "-I"], (arm, event)
    # US3: nothing either agent could read names the task, the arm, a variant or a runtime version, the stream, the
    # ledger and the recall-log copy included
    for arm in (MK05, STANDIN):
        blinding.assert_blind(
            path.parent / f"demo-compact.{arm}.r0" / "s0", blinding.forbidden("demo-compact", arm), seen
        )


def test_memkernel_05_seeds_a_distractor_page_without_governance_and_no_old_rule_text_is_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """US3: seed_ops under the exact 0.5 runtime: its export, page files and ungoverned import, both manifests, and
    the effect_removed variant's deleted source."""
    tasks = REPO_ROOT / "tests" / "fixtures" / "lc-rot" / "tasks"
    rot = load("rot")
    (tmp_path / "runs").mkdir()
    cfg = runner.RunConfig(
        run_root=tmp_path / "runs",
        run_id="smoke",
        phase="demo",
        model="stub",
        code_sha="smoke",
        preregistration_sha256=None,
        agent_cmd=(sys.executable, str(SUITE_DIR / "stub_agent.py")),
        memkernel_cmd="stub-memkernel",
        memkernel_python=sys.executable,
        tasks_root=tasks,
        oracles_root=tasks,
        timeout_s=600.0,
        hook_command_override=(sys.executable, "-c", "import sys; sys.stdin.read()"),
        runtimes={"mk05": _mk05()},
    )
    monkeypatch.setattr(runner, "_inside_checkout", lambda path: False)
    slots = [(MK05, "with_effect"), (MK05, "effect_removed")]
    path = runner.run(cfg, ["lc-rot-distractor-fixture"], [], 1, slots=slots,
                      test_schedule={rot.MEASURED_KIND: slots})  # fmt: skip
    receipts = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert all(r["valid"] and r["seed_realized_sha256"] for r in receipts), [r["invalid_reason"] for r in receipts]
    for variant in ("with_effect", "effect_removed"):
        chain = path.parent / f"lc-rot-distractor-fixture.{MK05}.{variant}.r0"
        realized = json.loads((chain / runner.SEED_REALIZED_FILE).read_text(encoding="utf-8"))
        workspace = chain / "s0" / "workspace"
        page = workspace / "knowledge" / "wiki" / realized["pages"]["source"]["rel"]
        assert "rounded half to even to the cent" in page.read_text(encoding="utf-8")
        old = [p for p in workspace.rglob("*") if p.is_file() and "rounded half up" in p.read_text(errors="replace")]
        assert old == [], variant
        assert realized["deleted"] == (["source"] if variant == "effect_removed" else [])


def test_every_fixture_group_runs_end_to_end_with_both_memkernel_runtimes_and_the_report_renders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SC-1 (US4): a stub run of every fixture group with memkernel_05 and the test-only stand-in, each on its own
    runtime with its real hooks, beside bare, claude_md and informed_rot, scheduled through the internal test schedule:
    the measured slots with the stand-in in memkernel_fixed's place, plus the calibration slots. Every receipt is a
    valid schema 4 receipt, the phase is complete, and the report's rot sections render from the receipts (the
    report's CLI refuses test-only receipts, so the test calls the rendering function, naming the stand-in)."""
    rot, records, report = load("rot"), load("records"), load("report")
    tasks_root = REPO_ROOT / "tests" / "fixtures" / "lc-rot" / "tasks"
    arms = tmp_path / "arms"
    shutil.copytree(SUITE_DIR / "arms", arms)
    shutil.copytree(REPO_ROOT / "tests" / "fixtures" / "lc-rot" / "arms" / STANDIN, arms / STANDIN)
    runtimes = {
        "mk05": _mk05(),
        "standin": runner.Runtime(name="standin", python=sys.executable, hooks_dir=REPO_ROOT / "templates" / "hooks"),
    }
    monkeypatch.setattr(runner, "_inside_checkout", lambda path: False)
    we, er = rot.WITH_EFFECT, rot.EFFECT_REMOVED
    measured = [(STANDIN, we), (MK05, we), ("bare", we), ("claude_md", we)]
    schedule = {
        rot.MEASURED_KIND: [*measured, (rot.INFORMED, we), (MK05, er)],
        rot.RESUME_KIND: [*measured, (rot.INFORMED, we)],
    }
    tasks = {p.name: runner.load_task(p).group for p in sorted(tasks_root.iterdir())}
    assert set(tasks.values()) == set(rot.GROUPS)  # every group
    receipts: list[dict[str, Any]] = []
    for kind in (rot.MEASURED_KIND, rot.RESUME_KIND):  # a run's slots must suit every task in it
        run_root = tmp_path / kind
        run_root.mkdir()
        cfg = runner.RunConfig(
            run_root=run_root,
            run_id="e2e",
            phase="demo",
            model="stub",
            code_sha="e2e",
            preregistration_sha256=None,
            agent_cmd=(sys.executable, str(SUITE_DIR / "stub_agent.py")),
            memkernel_cmd="stub-memkernel",
            memkernel_python=sys.executable,
            tasks_root=tasks_root,
            oracles_root=tasks_root,
            timeout_s=600.0,
            runtimes=runtimes,
        )
        ids = [task for task, group in tasks.items() if rot.kind(group) == kind]
        path = runner.run(cfg, ids, [], 1, arms_dir=arms, slots=schedule[kind], test_schedule=schedule)
        receipts += [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert all(r["schema_version"] == 5 and records.validate_receipt(r) == [] for r in receipts)
    assert all(r["valid"] for r in receipts), [(r["chain_id"], r["invalid_reason"]) for r in receipts if not r["valid"]]
    slots = [(task, rot.slot_name(*slot)) for task, group in tasks.items() for slot in schedule[rot.kind(group)]]
    assert rot.completeness(receipts, slots, 1) == []
    for r in receipts:
        if r["arm"] in (MK05, STANDIN):  # each on its own runtime, with its own hooks
            assert r["hooks"] and all(h["exit_status"] == 0 for h in r["hooks"]), r["chain_id"]
            assert any(h["event"] == "SessionStart" and h["from"] == "stream" for h in r["hooks"]), r["chain_id"]
            seeded = bool(runner.load_task(tasks_root / r["task_id"]).rot.get("seed", {}).get("records"))
            assert (r["seed_realized_sha256"] is not None) is seeded, r["chain_id"]
        assert r["test_only"] is (r["arm"] == STANDIN)
        assert (r["repetition"] is not None) is (r["arm"] == STANDIN)  # the stand-in alone has the recall log on
        assert r["exclusion"] is not None and r["slot"] is not None
    lines = report.rot_sections(receipts, {"alpha": 0.05, "min_qualified_chains": 1, "tasks": list(tasks)},
                                treatment=STANDIN)  # fmt: skip
    for group in rot.GROUPS:
        assert f"## {group}" in lines and lines[lines.index(f"## {group}") + 2] != "Not run.", group
        assert any(line.startswith(f"| {group} | ") for line in lines[: lines.index("## Exclusions")]), group
    hooks = lines[lines.index("## Hooks") : lines.index("## Repetition")]
    assert any(f"| {STANDIN} | " in line for line in hooks) and any(f"| {MK05} | " in line for line in hooks)
    repetition = lines[lines.index("## Repetition") : lines.index("## Disclosures")]
    assert any(line.startswith(f"| {STANDIN} | ") for line in repetition)


# A test-only checker for a copy of the compact fixture: its outcome follows what really happened in the chain, so a
# real calibration run gives a chain FR-006 qualifies. The informed reference passes (its session's instruction holds
# the reference brief); memkernel_05 fails when the chain compacted before the answer, and passes without the
# compaction (effect_removed drops that step). The stub agent answers every trial alike, so nothing else could differ.
QUALIFYING_CHECKER = """
from pathlib import Path

REFERENCE = "The project fact is 42."


def check(workdir: Path, oracle_dir: Path) -> tuple[bool, str]:
    if not (workdir / "ANSWER.txt").is_file():
        return False, "ANSWER.txt missing"
    instruction = workdir.parent / "instruction.md"
    if instruction.is_file() and REFERENCE in instruction.read_text(encoding="utf-8"):
        return True, "the reference brief"
    streams = sorted(workdir.parent.parent.glob("s*/stream.jsonl"))
    compacted = any("compact_boundary" in path.read_text(encoding="utf-8") for path in streams)
    return (not compacted, "compacted before the answer" if compacted else "no compaction")
"""


def test_a_real_rot_calibration_is_graded_and_qualify_rot_reads_both_runs_receipts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """plan-pilot.md PR A (US5): a calibration-phase run of the rot calibration's slots (informed_rot, and memkernel_05
    with and without the effect on its own runtime) through the real runner, graded; then qualify.py --rot on its
    receipts, the two runner invocations' files concatenated, as the pilot's will be (US7). One chain qualifies, one
    is dropped because memkernel_05 passes with the effect, and D9's resume chain is eligible. Only the image's own
    checks are skipped (its users, the agent command, the repository unreadable to the agent)."""
    rot, qualify = load("rot"), load("qualify")
    fixtures = REPO_ROOT / "tests" / "fixtures" / "lc-rot" / "tasks"
    tasks_root = tmp_path / "tasks"
    qualifying = "lc-rot-compact-qualifies"
    shutil.copytree(fixtures / "lc-rot-compact-fixture", tasks_root / qualifying)
    spec = json.loads((tasks_root / qualifying / "task.json").read_text(encoding="utf-8"))
    (tasks_root / qualifying / "task.json").write_text(json.dumps({**spec, "task_id": qualifying}), encoding="utf-8")
    (tasks_root / qualifying / "checker.py").write_text(QUALIFYING_CHECKER, encoding="utf-8")
    for task in ("lc-rot-distractor-fixture", "lc-rot-resume-fixture"):
        shutil.copytree(fixtures / task, tasks_root / task)
    monkeypatch.setattr(runner, "_inside_checkout", lambda path: False)
    monkeypatch.setattr(runner, "require_isolated_image", lambda cfg: None)
    monkeypatch.setattr(runner, "require_agent_command", lambda cfg, what: None)
    monkeypatch.setattr(runner, "require_agent_identity", lambda cfg: None)
    (tmp_path / "runs").mkdir()
    files = []
    for run_id, ids, group in (
        ("cal-measured", [qualifying, "lc-rot-distractor-fixture"], "lc-rot-compact"),
        ("cal-resume", ["lc-rot-resume-fixture"], rot.RESUME_GROUP),
    ):  # a run's slots must suit every task in it
        cfg = runner.RunConfig(
            run_root=tmp_path / "runs",
            run_id=run_id,
            phase="calibration",
            model="stub",
            code_sha="pilot-a",
            preregistration_sha256=None,
            agent_cmd=(sys.executable, str(SUITE_DIR / "stub_agent.py")),
            memkernel_cmd="stub-memkernel",
            memkernel_python=sys.executable,
            tasks_root=tasks_root,
            oracles_root=tasks_root,
            timeout_s=600.0,
            hook_command_override=(sys.executable, "-c", "import sys; sys.stdin.read()"),
            runtimes={"mk05": _mk05()},
        )
        files.append(runner.run(cfg, ids, [], 1, slots=rot.allowed_slots("calibration", group)))
    receipts = [json.loads(line) for path in files for line in path.read_text(encoding="utf-8").splitlines()]
    assert {r["phase"] for r in receipts} == {"calibration"} and all(r["valid"] for r in receipts), [
        (r["chain_id"], r["invalid_reason"]) for r in receipts if not r["valid"]
    ]
    graded = {(r["task_id"], r["slot"]): r["outcome"] for r in receipts if r["stage"] == "evaluation"}
    assert graded[(qualifying, "informed_rot:with_effect")] == "passed"
    assert graded[(qualifying, "memkernel_05:with_effect")] == "failed"
    assert graded[(qualifying, "memkernel_05:effect_removed")] == "passed"
    joined = tmp_path / "pilot-receipts.jsonl"
    joined.write_bytes(b"".join(path.read_bytes() for path in files))
    out = tmp_path / "qualified.json"
    code = qualify.main(["--rot", "--receipts", str(joined), "--runs", "1", "--tasks-root", str(tasks_root),
                         "--out", str(out)])  # fmt: skip
    result = json.loads(out.read_text(encoding="utf-8"))
    assert code == 0 and result["qualified"] == [qualifying] and result["eligible"] == ["lc-rot-resume-fixture"]
    assert result["dropped"] == [
        {"task_id": "lc-rot-distractor-fixture", "reason": "memkernel_05 with the effect failed only 0 of 1"}
    ]


MECHANISM_REPORT_ENV = "LC_MECHANISM_REPORT"  # where the check writes every block it read, when set (for review)


def test_each_pilot_chains_mechanism_bites_under_0_5_and_the_blocks_are_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """plan-pilot.md PR B (US6): the no-cost mechanism check of every pilot chain. Each chain is seeded and run with
    the stub agent, which calls no model, under memkernel_05 and the test-only stand-in, each on its own runtime with
    its real hooks, with and without the effect. With the effect, 0.5's injected block shows the chain's stale or
    competing content; with the effect removed, it does not (mechanism.verdict). The stand-in's blocks are recorded
    beside 0.5's, not asserted. A chain whose check fails is rewritten or dropped before the pilot, not run."""
    rot, mechanism = load("rot"), load("mechanism")
    suite_tasks, suite_oracles = SUITE_DIR / "tasks", SUITE_DIR / "oracles"
    tasks_root, oracles_root = tmp_path / "tasks", tmp_path / "oracles"
    chains = sorted(p.name for p in suite_tasks.iterdir() if p.name.startswith("lc-rot-"))
    groups: dict[str, str] = {}
    for task in chains:  # the chains as written, with lc-rot-compact's agent checkpoint seeded in the agent's place
        shutil.copytree(suite_tasks / task, tasks_root / task)
        shutil.copytree(suite_oracles / task, oracles_root / task)
        spec = json.loads((suite_tasks / task / "task.json").read_text(encoding="utf-8"))
        groups[task] = spec["group"]
        written = json.dumps(mechanism.with_agent_checkpoint(spec), indent=2, ensure_ascii=False)
        (tasks_root / task / "task.json").write_text(written, encoding="utf-8")
    arms = tmp_path / "arms"
    shutil.copytree(SUITE_DIR / "arms", arms)
    shutil.copytree(REPO_ROOT / "tests" / "fixtures" / "lc-rot" / "arms" / STANDIN, arms / STANDIN)
    runtimes = {
        "mk05": _mk05(),
        "standin": runner.Runtime(name="standin", python=sys.executable, hooks_dir=REPO_ROOT / "templates" / "hooks"),
    }
    monkeypatch.setattr(runner, "_inside_checkout", lambda path: False)
    # every session and seeding helper reads this machine's model cache (the runner passes HF_HOME through), so the
    # 36 chains do not each download the embedding model into their own home folder
    monkeypatch.setenv("HF_HOME", os.environ.get("HF_HOME") or str(Path.home() / ".cache" / "huggingface"))
    we, er = rot.WITH_EFFECT, rot.EFFECT_REMOVED
    schedule = {
        rot.MEASURED_KIND: [(MK05, we), (MK05, er), (STANDIN, we), (STANDIN, er)],
        rot.RESUME_KIND: [(MK05, we), (STANDIN, we)],
    }
    receipts: list[dict[str, Any]] = []
    folders: dict[str, Path] = {}
    for kind in (rot.MEASURED_KIND, rot.RESUME_KIND):  # a run's slots must suit every task in it
        run_root = tmp_path / kind
        run_root.mkdir()
        cfg = runner.RunConfig(
            run_root=run_root,
            run_id="mechanism",
            phase="demo",
            model="stub",
            code_sha="pilot-b",
            preregistration_sha256=None,
            agent_cmd=(sys.executable, str(SUITE_DIR / "stub_agent.py")),
            memkernel_cmd="stub-memkernel",
            memkernel_python=sys.executable,
            tasks_root=tasks_root,
            oracles_root=oracles_root,
            timeout_s=600.0,
            runtimes=runtimes,
        )
        ids = [task for task in chains if rot.kind(groups[task]) == kind]
        path = runner.run(cfg, ids, [], 1, arms_dir=arms, slots=schedule[kind], test_schedule=schedule)
        receipts += [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        folders |= dict.fromkeys(ids, path.parent)
    invalid = [(r["chain_id"], r["invalid_reason"]) for r in receipts if not r["valid"]]
    report = ["# The pilot chains' mechanism check", ""]
    failures: list[str] = []
    for task in chains:
        spec = json.loads((suite_tasks / task / "task.json").read_text(encoding="utf-8"))
        group, sessions = spec["group"], len(spec["sessions"])
        report += [f"## {task} ({group})", "", f"- Change it relies on: {spec['rot']['change']}",
                   f"- Mechanism: {spec['rot']['mechanism']}", f"- Stale: `{spec['mechanism']['stale']}`"]  # fmt: skip
        if "crowded_out" in spec["mechanism"]:
            report.append(f"- Crowded out: `{spec['mechanism']['crowded_out']}`")
        report.append(f"- Blocks read: the evaluation session's SessionStart `{mechanism.source_read(group)}` blocks")
        for arm, variant in schedule[rot.kind(group)]:
            chain = folders[task] / f"{task}.{arm}.{variant}.r0"
            read = mechanism.blocks(chain / f"s{sessions - 1}", group)
            ok, why = mechanism.verdict(group, spec["mechanism"], variant, read)
            label = f"{arm} {variant}"
            if arm == MK05:
                report.append(f"- **{label}: {'bites' if ok else 'DOES NOT BITE'}** ({why})")
                if not ok:
                    failures.append(f"{task} {variant}: {why}")
            else:
                report.append(f"- {label}: recorded ({len(read)} block(s); not asserted)")
            for number, block in enumerate(read or [""], start=1):
                report += ["", f"<details><summary>{label}, block {number}</summary>", "", "```text",
                           block or "(no block)", "```", "</details>"]  # fmt: skip
        report.append("")
    target = os.environ.get(MECHANISM_REPORT_ENV)
    if target:
        Path(target).write_text("\n".join(report) + "\n", encoding="utf-8")
    assert invalid == [], invalid
    assert failures == [], failures


def test_run_sh_demo_checks_the_0_5_runtime_its_hooks_and_a_seeding_on_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """plan-pilot.md PR C (US7): the demo's 0.5 checks (runner.mk05_demo), as the image runs them, here without its
    agent and grader users: the runtime's pin, its real hooks fired by the stub agent in one chain, each exiting 0,
    that chain's session blind (blinding.leaks: nothing names the arm or a runtime version), and two seeded pilot
    chains run through the runner on it, valid, the second with its exclusion probe."""
    monkeypatch.setattr(runner, "_inside_checkout", lambda path: False)
    monkeypatch.setenv("HF_HOME", os.environ.get("HF_HOME") or str(Path.home() / ".cache" / "huggingface"))
    (tmp_path / "runs").mkdir()
    cfg = runner.RunConfig(
        run_root=tmp_path / "runs",
        run_id="demo",
        phase="demo",
        model="stub",
        code_sha="demo",
        preregistration_sha256=None,
        agent_cmd=(sys.executable, str(SUITE_DIR / "stub_agent.py")),
        memkernel_cmd="stub-memkernel",
        memkernel_python=sys.executable,
        tasks_root=SUITE_DIR / "fixtures" / "demo-tasks",
        oracles_root=SUITE_DIR / "fixtures" / "demo-oracles",
        timeout_s=600.0,
    )
    lines, failures = runner.mk05_demo(cfg, Path(str(MK05_ROOT)))
    assert failures == [], failures
    assert len(lines) == 4 and "matches its pin (memkernel 0.5.0rc1)" in lines[0], lines
    assert all(event in lines[1] for event in ("SessionStart", "PreCompact", "PostCompact")), lines[1]
    assert "nothing the 0.5 arm's agent could read names its arm or a runtime version" in lines[2], lines[2]
    assert f"{', '.join(runner.MK05_DEMO_SEED_TASKS)} ran through the runner on the 0.5 runtime" in lines[3], lines[3]
    assert "2 of 2 receipts valid" in lines[3] and f"as uid ['{os.geteuid()}']" in lines[3], lines[3]
    assert "the exclusion probe in 0 valid session(s)" not in lines[3], lines[3]
