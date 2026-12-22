# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The exact 0.5 runtime (specs/memkernel-0-20-context-rescue-evidence P2, US1): installed from the committed files by
eval/lifecycle-suite/install_runtime_mk05.sh, it reports 0.5.0rc1, passes memkernel_05's pin check, completes an MCP
initialize with its server started as the runner starts it, and runs its session-start hook on an empty store (US1).
With receipt schema 4 (US2), one stub chain runs it beside the test-only stand-in, each on its own runtime with its
real hooks.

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
        assert receipt["schema_version"] == 4 and load("records").validate_receipt(receipt) == [], arm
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
