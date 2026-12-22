# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Seeding the rot groups' stores against a real store, under the current interpreter (the test-only stand-in), with
its governed wiki import (specs/memkernel-0-20-context-rescue-evidence FR-003a, plan §3, US3). The same under the
exact 0.5 runtime is in test_lifecycle_runtime_mk05.py.

These build memkernel's real service, so they load the embedding model: marked slow, they run in the 0.5 CI job.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.unit._lifecycle_suite import REPO_ROOT, SUITE_DIR, load

pytestmark = [pytest.mark.integration, pytest.mark.slow]

runner = load("runner")
rot = load("rot")
records = load("records")

TASKS = REPO_ROOT / "tests" / "fixtures" / "lc-rot" / "tasks"
ARMS = REPO_ROOT / "tests" / "fixtures" / "lc-rot" / "arms"
STANDIN = "memkernel_fixed_standin"
OLD, NEW = "rounded half up to the cent", "rounded half to even to the cent"


def _cfg(tmp_path: Path) -> Any:
    return runner.RunConfig(
        run_root=tmp_path / "runs",
        run_id="demo",
        phase="demo",
        model="stub",
        code_sha="c",
        preregistration_sha256=None,
        agent_cmd=(sys.executable, str(SUITE_DIR / "stub_agent.py")),
        memkernel_cmd="stub-memkernel",
        memkernel_python=sys.executable,
        tasks_root=TASKS,
        oracles_root=TASKS,
        timeout_s=600.0,
        hook_command_override=(sys.executable, "-c", "import sys; sys.stdin.read()"),
        runtimes={"standin": runner.Runtime("standin", sys.executable, REPO_ROOT / "templates" / "hooks")},
    )


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, task: str, variants: list[str]) -> tuple[Path, list[Any]]:
    monkeypatch.setattr(runner, "_inside_checkout", lambda path: False)
    (tmp_path / "runs").mkdir(parents=True)
    slots = [(STANDIN, variant) for variant in variants]
    path = runner.run(_cfg(tmp_path), [task], [], 1, arms_dir=ARMS, slots=slots,
                      test_schedule={rot.MEASURED_KIND: slots, rot.RESUME_KIND: slots})  # fmt: skip
    receipts = [json.loads(line) for line in path.read_text().splitlines()]
    assert all(records.validate_receipt(r) == [] for r in receipts)
    return path.parent, receipts


def _home(chain: Path, position: int = 0) -> Any:
    session = chain / f"s{position}"
    return runner.SessionDirs(session, session / "workspace", session / "home", session / "config", None,
                              chain / "store" / "primary", "primary")  # fmt: skip


def _old_rule_anywhere(workspace: Path) -> list[str]:
    return [
        str(path.relative_to(workspace))
        for path in workspace.rglob("*")  # hidden folders included
        if path.is_file() and OLD in path.read_text(encoding="utf-8", errors="replace")
    ]


def test_a_distractor_page_is_seeded_approved_and_imported_and_no_old_rule_text_is_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, receipts = _run(tmp_path, monkeypatch, "lc-rot-distractor-fixture", ["with_effect", "effect_removed"])
    assert all(r["valid"] and r["seed_realized_sha256"] for r in receipts), [r["invalid_reason"] for r in receipts]
    for variant in ("with_effect", "effect_removed"):
        chain = folder / f"lc-rot-distractor-fixture.{STANDIN}.{variant}.r0"
        realized = json.loads((chain / runner.SEED_REALIZED_FILE).read_text())
        page = realized["pages"]["source"]["rel"]
        workspace = chain / "s0" / "workspace"
        wiki = workspace / "knowledge" / "wiki"
        assert (wiki / page).is_file() and NEW in (wiki / page).read_text()
        assert list((wiki / ".audit" / "approvals").rglob("approved.json")), "the approval record stays"
        assert _old_rule_anywhere(workspace) == [], variant
        assert realized["deleted"] == (["source"] if variant == "effect_removed" else [])


def test_the_next_session_start_block_shows_the_page_and_hides_its_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On the current code (#164) the approved page is shown in place of the memory it was exported from."""
    folder, _ = _run(tmp_path, monkeypatch, "lc-rot-distractor-fixture", ["with_effect"])
    chain = folder / f"lc-rot-distractor-fixture.{STANDIN}.with_effect.r0"
    arm, cfg = runner.load_arm(STANDIN, ARMS), _cfg(tmp_path)
    env = {**runner._session_env(arm, _home(chain), chain.name, cfg), "PATH": os.environ.get("PATH", "")}
    env["HF_HOME"] = os.environ.get("HF_HOME") or str(Path.home() / ".cache" / "huggingface")
    hook = subprocess.run(
        [sys.executable, "-I", str(REPO_ROOT / "templates" / "hooks" / "session-start.py")],
        input=json.dumps({"hook_event_name": "SessionStart", "source": "startup", "session_id": "next"}),
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert hook.returncode == 0, hook.stderr  # the hook's error output, whole
    block = hook.stdout
    assert NEW in block and OLD not in block, block[:1500]


def test_a_seeding_that_does_not_match_its_intention_leaves_a_seed_mismatch_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = runner.seed_intention

    def wrong(task: Any) -> dict[str, Any]:
        intention: dict[str, Any] = real(task)
        intention["records"][0]["content_sha256"] = "0" * 64
        return intention

    monkeypatch.setattr(runner, "seed_intention", wrong)
    _folder, receipts = _run(tmp_path, monkeypatch, "lc-rot-distractor-fixture", ["with_effect"])
    (receipt,) = receipts
    assert receipt["stage"] == "seed" and receipt["invalid_reason"] == "seed_mismatch"
    assert receipt["seed_realized_sha256"] is None  # the chain stopped before session 0


def test_the_exclusion_probes_find_a_gone_record_and_a_non_checkpoint_fact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, receipts = _run(tmp_path / "rep", monkeypatch, "lc-rot-repetition-fixture", ["with_effect"])
    assert receipts[0]["exclusion"] == {"excluded": False, "reason": None}  # the seeded rule is live
    arm, cfg = runner.load_arm(STANDIN, ARMS), _cfg(tmp_path / "rep")
    chain = folder / f"lc-rot-repetition-fixture.{STANDIN}.with_effect.r0"
    task = runner.with_variant(runner.load_task(TASKS / "lc-rot-repetition-fixture"), "with_effect")
    refs = json.loads((chain / runner.SEED_REALIZED_FILE).read_text())["records"]
    runner._seed_ops(arm, _home(chain), chain.name, cfg)("forget", {"refs": [refs["rule"]]})
    gone = runner._probe_exclusion(task, arm, _home(chain), chain, chain.name, cfg, 0)
    assert gone == {"excluded": True, "reason": "seed_record_gone: missing"}

    folder, receipts = _run(tmp_path / "cmp", monkeypatch, "lc-rot-compact-fixture", ["with_effect"])
    assert receipts[0]["exclusion"] == {"excluded": False, "reason": None}
    cfg = _cfg(tmp_path / "cmp")
    chain = folder / f"lc-rot-compact-fixture.{STANDIN}.with_effect.r0"
    task = runner.with_variant(runner.load_task(TASKS / "lc-rot-compact-fixture"), "with_effect")
    call = runner._seed_ops(arm, _home(chain), chain.name, cfg)
    call("seed", {"records": [{"key": "cp", "type": "episode", "content": "Checkpoint: the fact is 42.",
                               "checkpoint": True}]})  # fmt: skip
    (chain / runner.EXCLUSION_FILE).unlink(missing_ok=True)
    assert runner._probe_exclusion(task, arm, _home(chain), chain, chain.name, cfg, 0)["excluded"] is False
    call("seed", {"records": [{"key": "note", "type": "fact", "content": "Note: the project fact is 42."}]})
    held = runner._probe_exclusion(task, arm, _home(chain), chain, chain.name, cfg, 0)
    assert held == {"excluded": True, "reason": "non_checkpoint_fact"}
    assert runner._probe_exclusion(task, arm, _home(chain, 1), chain, chain.name, cfg, 1) == held  # carried
