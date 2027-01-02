# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The ws012 governed arms (#210): their pin, their environment, their gate check and how the report names it.

None of these needs wiki-studio: the gate check itself, against wiki-studio 0.12.0, is in
tests/integration/test_lifecycle_gate_check_ws012.py.
"""

from __future__ import annotations

import json
import re
import sys
from typing import TYPE_CHECKING, Any

import pytest

from tests.unit._lifecycle_suite import SUITE_DIR, load

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit

runner = load("runner")
report = load("report")
records = load("records")
FROZEN = ("memkernel_governed", "memkernel_governed_oracle")
WS012 = ("memkernel_governed_ws012", "memkernel_governed_oracle_ws012")
WS012_WHEEL_SHA256 = "1e381ab2b7a15d87f04c6788dd5ccbd3f4672a89a442684a103220f8ed866883"  # PyPI, wiki-studio 0.12.0
LC_CORRECT_RUN = SUITE_DIR / "results" / "measured-20261219T031351Z"
DEPLOY = "lc-correct-deploy-window"


def _config(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((SUITE_DIR / "arms" / name / "config.frozen.json").read_text("utf-8"))
    return loaded


# ── the arms and their pin ────────────────────────────────────


def test_the_frozen_governed_arms_are_untouched() -> None:
    """Their configuration hash is still the one every published lc-correct receipt of theirs records."""
    rows = [json.loads(line) for line in (LC_CORRECT_RUN / "receipts.jsonl").read_text("utf-8").splitlines()]
    for name in FROZEN:
        published = {r["arm_config_sha256"] for r in rows if r["arm"] == name}
        assert published == {runner.load_arm(name).config_sha256}, name
        assert runner.load_arm(name).gate == runner.GATE_SUITE and "gate" not in _config(name)


@pytest.mark.parametrize(("frozen", "ws012"), list(zip(FROZEN, WS012, strict=True)))
def test_each_ws012_arm_is_its_frozen_arm_on_wiki_studio_0_12_with_wiki_studios_gate(frozen: str, ws012: str) -> None:
    """The same instruction, curator policy (byte for byte, so the same policy sha256), tools, hooks, groups and
    carry; only the name, the note, the pinned version and the gate differ."""
    old, new = _config(frozen), _config(ws012)
    assert set(old) | {"gate"} == set(new)
    assert {key for key in old if old[key] != new[key]} == {"arm", "note", "cli_pin"}
    assert new["arm"] == ws012 and new["cli_pin"] == {"command": "wiki-studio", "version": "0.12.0"}
    assert new["gate"] == runner.GATE_WIKI_STUDIO
    for name in (old["instruction"], old["curator_policy"]):
        assert (SUITE_DIR / "arms" / ws012 / name).read_bytes() == (SUITE_DIR / "arms" / frozen / name).read_bytes()
    arm = runner.load_arm(ws012)
    assert arm.wiki_governed and arm.gate == runner.GATE_WIKI_STUDIO and arm.groups == ("lc-correct",)
    assert runner.corrections.PATHS[ws012] == runner.corrections.PATHS[frozen]
    assert ws012 in runner.ARM_NAMES and ws012 in report.GOVERNED_ARMS and ws012 in runner.REAL_OPS_ARMS


def test_the_image_installs_the_ws012_arms_wiki_studio_by_its_wheels_sha256() -> None:
    """One wheel hash, the ws012 arms' pin, installed as the library in /opt/mk-venv-b and as the curator CLI in
    /opt/ws-governed-venv-b, and named by version in LC_GOVERNED_ENVS; the frozen arms' pin is unchanged."""
    requirements = (SUITE_DIR / "arms" / "governed-requirements-ws012.txt").read_text(encoding="utf-8")
    dockerfile = (SUITE_DIR / "calibration" / "Dockerfile").read_text(encoding="utf-8")
    pinned = re.findall(r"^wiki-studio==(\S+)", requirements, re.M)
    arg = re.findall(r"^ARG GOVERNED_WS012_WIKI_STUDIO_VERSION=(\S+)$", dockerfile, re.M)
    assert {runner.load_arm(name).cli_pin for name in WS012} == {("wiki-studio", pinned[0])} and pinned == arg
    assert re.findall(r"--hash=sha256:([0-9a-f]{64})", requirements) == [WS012_WHEEL_SHA256]
    requirements_arg = "-r /opt/memkernel/eval/lifecycle-suite/arms/governed-requirements-ws012.txt"
    assert dockerfile.count(f"--only-binary=:all: --require-hashes \\\n      {requirements_arg}") == 2
    assert "/opt/mk-venv-b/bin/pip install --no-cache-dir --no-deps --only-binary=:all:" in dockerfile
    assert "/opt/ws-governed-venv-b/bin/pip install --no-cache-dir --no-deps --only-binary=:all:" in dockerfile
    env = "/opt/mk-venv-b/bin/python,/opt/ws-governed-venv-b/bin/wiki-studio"
    assert f"LC_GOVERNED_ENVS=${{GOVERNED_WS012_WIKI_STUDIO_VERSION}}={env}" in dockerfile
    assert not re.search(r"/opt/[^ /]*(ws012|0\.12)", dockerfile)  # no folder names the version (blinding)
    assert re.findall(r"^ARG GOVERNED_WIKI_STUDIO_VERSION=(\S+)$", dockerfile, re.M) == ["0.10.0"]


def test_measure_passes_each_governed_environment_to_the_runner() -> None:
    run_sh = (SUITE_DIR / "calibration" / "run.sh").read_text(encoding="utf-8")
    assert 'for env in ${LC_GOVERNED_ENVS:-}; do governed_envs+=(--governed-env "$env"); done' in run_sh
    assert '${governed_envs[@]+"${governed_envs[@]}"}' in run_sh


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"gate": "other"}, "gate 'other' is not one of"),
        ({"gate": "wiki-studio", "wiki_governed": False}, "or the arm is not governed"),
    ],
)
def test_an_arms_gate_must_be_known_and_only_a_governed_arm_uses_wiki_studios(
    tmp_path: Path, change: dict[str, Any], message: str
) -> None:
    source = SUITE_DIR / "arms" / "memkernel_governed_ws012"
    arm_dir = tmp_path / "memkernel_governed_ws012"
    arm_dir.mkdir()
    for name in ("instruction.md", "curator-policy.md"):
        (arm_dir / name).write_bytes((source / name).read_bytes())
    (arm_dir / "config.frozen.json").write_text(json.dumps({**_config("memkernel_governed_ws012"), **change}))
    with pytest.raises(ValueError, match=re.escape(message)):
        runner.load_arm("memkernel_governed_ws012", tmp_path)


# ── the environment each governed arm runs in ─────────────────


def _cfg(tmp_path: Path, **overrides: Any) -> Any:
    values: dict[str, Any] = {
        "run_root": tmp_path / "runs",
        "run_id": "t",
        "phase": "demo",
        "model": "stub",
        "code_sha": "t",
        "preregistration_sha256": None,
        "agent_cmd": ("unused",),
        "memkernel_cmd": "/opt/mk-venv/bin/memkernel",
        "memkernel_python": "/opt/mk-venv/bin/python",
        "tasks_root": SUITE_DIR / "tasks",
        "oracles_root": SUITE_DIR / "oracles",
        "wiki_studio_cmd": "/opt/ws-governed-venv/bin/wiki-studio",
    }
    values.update(overrides)
    return runner.RunConfig(**values)


B = runner.GovernedEnv("/opt/mk-venv-b/bin/python", "/opt/ws-governed-venv-b/bin/wiki-studio")


def test_a_ws012_arm_runs_in_its_pinned_versions_environment_and_every_other_arm_on_the_runs_own(
    tmp_path: Path,
) -> None:
    cfg = _cfg(tmp_path, governed_envs={"0.12.0": B})
    for name in WS012:
        own = runner.arm_config(runner.load_arm(name), cfg)
        assert (own.memkernel_python, own.wiki_studio_cmd) == (B.memkernel_python, B.wiki_studio_cmd)
        # the MCP server is the checked interpreter itself, never a separate launcher (the #236 review)
        mcp = {"command": B.memkernel_python, "args": ["-I", "-m", runner.MCP_MODULE]}
        assert runner._mcp_server(runner.load_arm(name), own) == mcp
        assert runner._mcp_server(runner.load_arm(name), cfg) == mcp
        assert runner._ops_command(own, runner.load_arm(name))[0] == B.memkernel_python
        assert runner._hook_target(runner.load_arm(name), own, "SessionStart")[0] == B.memkernel_python
    for name in (*FROZEN, "memkernel", "bare"):
        assert runner.arm_config(runner.load_arm(name), cfg) is cfg, name
    assert runner._mcp_server(runner.load_arm(FROZEN[0]), cfg) == {"command": cfg.memkernel_cmd, "args": []}
    no_env = _cfg(tmp_path)
    assert runner.arm_config(runner.load_arm(WS012[0]), no_env) is no_env  # then the pin check refuses a paid run


def test_the_demos_stub_ops_keep_running_in_the_arms_environment(tmp_path: Path) -> None:
    stub = (sys.executable, str(SUITE_DIR / "stub_ops.py"))
    own = runner.arm_config(runner.load_arm(WS012[0]), _cfg(tmp_path, ops_command=stub, governed_envs={"0.12.0": B}))
    assert runner._ops_command(own, runner.load_arm(WS012[0])) == stub


@pytest.mark.parametrize(
    ("values", "error"),
    [
        # a separate MCP launcher is refused: the server is the checked interpreter (the #236 review)
        (["0.12.0=/b/memkernel,/b/python,/b/ws"], "expected VERSION=PYTHON,CURATOR_CLI"),
        (["0.12.0=/b/python"], "expected VERSION=PYTHON,CURATOR_CLI"),
        (["=/b/python,/b/ws"], "expected VERSION=PYTHON,CURATOR_CLI"),
        (["0.12.0=/b/python,"], "expected VERSION=PYTHON,CURATOR_CLI"),
        # checked from the runner's folder, launched from the workspace: only absolute paths (the #236 review)
        (["0.12.0=./venv/bin/python,/b/ws"], "must be absolute paths"),
        (["0.12.0=/b/python,bin/wiki-studio"], "must be absolute paths"),
        (["0.12.0=/b/p,/b/w", "0.12.0=/c/p,/c/w"], "a version is given once"),
    ],
)
def test_a_malformed_governed_environment_is_refused(values: list[str], error: str) -> None:
    with pytest.raises(SystemExit, match=re.escape(error)):
        runner._parse_governed_envs(values)


def test_the_run_command_takes_governed_environments() -> None:
    envs = runner._parse_governed_envs(["0.12.0=/b/python,/b/ws"])
    assert envs == {"0.12.0": runner.GovernedEnv("/b/python", "/b/ws")}
    args = runner.build_parser().parse_args(
        [
            "run",
            "--run-root",
            "r",
            "--run-id",
            "x",
            "--phase",
            "measured",
            "--model",
            "m",
            "--code-sha",
            "c",
            "--memkernel-cmd",
            "m",
            "--memkernel-python",
            "p",
            "--task",
            DEPLOY,
            "--arm",
            WS012[0],
            "--governed-env",
            "0.12.0=/b/python,/b/ws",
        ]  # fmt: skip
    )
    assert args.governed_env == ["0.12.0=/b/python,/b/ws"]


def test_a_paid_run_refuses_a_ws012_arm_without_its_own_environment_before_creating_anything(tmp_path: Path) -> None:
    """The #236 review: without --governed-env, a default interpreter and curator that both report 0.12.0 would pass
    the pin checks while the MCP server ran from --memkernel-cmd, which no check sees. So a paid run refuses the arm
    outright, before the run's folder exists. (An lc-correct calibration refuses the arm already: it runs only bare and
    informed.)"""
    calibration = _cfg(tmp_path, phase="calibration")
    with pytest.raises(SystemExit, match="an lc-correct calibration runs only"):
        runner.run(calibration, [DEPLOY], [WS012[0]], runs=1)
    cfg = _cfg(tmp_path, phase="measured")
    with pytest.raises(SystemExit, match=re.escape("runs only in its own environment: pass --governed-env 0.12.0=")):
        runner.run(cfg, [DEPLOY], [WS012[0]], runs=1)
    assert not (cfg.run_root / cfg.run_id).exists()
    with_env = _cfg(tmp_path, phase="measured", governed_envs={"0.12.0": B})
    with pytest.raises(SystemExit) as refused:  # past that check: the next paid-run check, the isolated image, refuses
        runner.run(with_env, [DEPLOY], [WS012[0]], runs=1)
    assert "its own environment" not in str(refused.value)
    assert not (cfg.run_root / cfg.run_id).exists()


def test_a_paid_run_refuses_a_ws012_arm_whose_environment_has_another_wiki_studio(tmp_path: Path) -> None:
    """Without its own environment a ws012 arm would run on the frozen arms' library: its pin check refuses that."""
    python = tmp_path / "python-0.10"
    python.write_text("#!/bin/sh\necho 0.10.0\n", encoding="utf-8")
    python.chmod(0o755)
    with pytest.raises(SystemExit, match=re.escape("has '0.10.0', the arm is frozen at wiki-studio 0.12.0")):
        runner.check_library_pin(runner.load_arm(WS012[0]), str(python))


def test_the_real_ops_pass_takes_a_ws012_arm_only_where_its_environment_is(tmp_path: Path) -> None:
    arms = list(runner.ARM_NAMES)
    assert runner.real_ops_arms(_cfg(tmp_path), arms) == ["memkernel", *FROZEN]
    assert runner.real_ops_arms(_cfg(tmp_path, governed_envs={"0.12.0": B}), arms) == list(runner.REAL_OPS_ARMS)


# ── the gate check each arm runs ──────────────────────────────


@pytest.mark.parametrize(("name", "checker"), [(FROZEN[0], None), (WS012[0], "wiki-studio api.gate_check stub")])
def test_each_governed_arm_runs_its_own_gate_check(tmp_path: Path, name: str, checker: str | None) -> None:
    """The frozen arms run memkernel_ops.py gate, the ws012 arms gate-check (here through the demo's stub ops)."""
    arm = runner.load_arm(name)
    task = runner.load_task(SUITE_DIR / "tasks" / DEPLOY)
    chain = tmp_path / f"{DEPLOY}.{name}.r0"
    chain.mkdir()
    dirs = runner.prepare_session(task, arm, 0, chain, runner.ChainState())
    cfg = _cfg(tmp_path, ops_command=(sys.executable, str(SUITE_DIR / "stub_ops.py")))
    outcome = runner.SessionOutcome({}, None, dirs, [], False)
    runner.check_gate(task, arm, outcome, chain.name, cfg)
    assert outcome.receipt["gate"].get("checker") == checker
    assert outcome.receipt["gate"]["breaches"] == [] and "valid" not in outcome.receipt


def test_a_killed_gate_check_leaves_no_baseline_copy_in_the_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The #236 review: at HELPER_TIMEOUT_S the runner kills the helper, whose own cleanup then never runs. The runner
    names the baseline folder and removes it itself, so the workspace is left as the agent left it."""
    arm = runner.load_arm(WS012[0])
    task = runner.load_task(SUITE_DIR / "tasks" / DEPLOY)
    chain = tmp_path / f"{DEPLOY}.{arm.name}.r0"
    chain.mkdir()
    dirs = runner.prepare_session(task, arm, 0, chain, runner.ChainState())
    hangs = tmp_path / "hanging-ops.py"
    hangs.write_text(
        "import pathlib, shutil, sys, time\n"
        "args = sys.argv[1:]\n"
        "baseline = pathlib.Path(args[args.index('--baseline') + 1])\n"
        "shutil.copytree(args[args.index('--fixture-wiki') + 1], baseline)\n"
        f"pathlib.Path({str(tmp_path / 'copied')!r}).touch()\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(runner, "HELPER_TIMEOUT_S", 2.0)
    outcome = runner.SessionOutcome({}, None, dirs, [], False)
    runner.check_gate(task, arm, outcome, chain.name, _cfg(tmp_path, ops_command=(sys.executable, str(hangs))))
    assert (
        outcome.receipt["invalid_reason"] == "gate_check_failed"
        and "did not finish" in outcome.receipt["gate"]["error"]
    )
    assert (tmp_path / "copied").exists()  # the helper did copy the baseline before it was killed
    assert not (dirs.workspace / runner.GATE_BASELINE_DIR).exists()


def test_a_folder_of_the_baselines_name_that_the_agent_left_is_never_removed(tmp_path: Path) -> None:
    """The helper refuses an existing baseline folder, so the check fails; the runner removes only its own copy."""
    arm = runner.load_arm(WS012[0])
    task = runner.load_task(SUITE_DIR / "tasks" / DEPLOY)
    chain = tmp_path / f"{DEPLOY}.{arm.name}.r0"
    chain.mkdir()
    dirs = runner.prepare_session(task, arm, 0, chain, runner.ChainState())
    left = dirs.workspace / runner.GATE_BASELINE_DIR
    left.mkdir()
    (left / "agent-notes.md").write_text("the agent's\n", encoding="utf-8")
    refuses = tmp_path / "refusing-ops"
    refuses.write_text("#!/bin/sh\necho 'already exists' >&2\nexit 1\n", encoding="utf-8")
    refuses.chmod(0o755)
    outcome = runner.SessionOutcome({}, None, dirs, [], False)
    runner.check_gate(task, arm, outcome, chain.name, _cfg(tmp_path, ops_command=(str(refuses),)))
    assert outcome.receipt["invalid_reason"] == "gate_check_failed"
    assert (left / "agent-notes.md").read_text(encoding="utf-8") == "the agent's\n"


def test_a_ws012_receipt_with_wiki_studios_record_validates() -> None:
    first = json.loads((LC_CORRECT_RUN / "receipts.jsonl").read_text("utf-8").splitlines()[0])
    v4_fields = ("slot", "exclusion", "seed_intention_sha256", "seed_realized_sha256", "repetition")
    receipt = {**first, "schema_version": 5, "arm": WS012[0], "test_only": False, "hooks": []}
    receipt.update(dict.fromkeys(v4_fields))
    receipt["tokens"] = records.token_counts(first)
    fields = {"landed": [], "approved": [], "unreviewed_drafts": [], "breaches": [], "lint_violations": 0}
    receipt["gate"] = {**fields, "checker": "wiki-studio api.gate_check 0.12.0", "gate_check": {"pages": []}}
    assert records.validate_receipt(receipt) == []
    assert any("gate.checker" in e for e in records.validate_receipt({**receipt, "gate": {**fields, "checker": 1}}))


# ── the report ────────────────────────────────────────────────


def _trial(arm: str, checker: str | None, unusable: tuple[tuple[str, str], ...] = (), run: int = 0) -> Any:
    return report.Trial(
        "r", DEPLOY, "lc-correct", arm, run, True, None, "passed", {}, {}, gate_breaches=0, gate_checker=checker,
        unusable_receipts=unusable,
    )  # fmt: skip


def test_the_report_adds_no_gate_section_when_every_trial_used_the_suites_gate() -> None:
    """So the published lc-correct report, all of whose governed receipts used gate(), regenerates byte for byte
    (tests/unit/test_lifecycle_telemetry.py::test_the_published_lc_correct_report_regenerates_byte_for_byte)."""
    assert report.gate_checks([_trial(FROZEN[0], None), _trial("memkernel", None)]) == []


def test_the_report_names_each_trials_gate_and_lists_each_unusable_receipt() -> None:
    checker = "wiki-studio api.gate_check 0.12.0"
    stray = ("doc_internal/proposals/.applied/stray", "not_json")
    lines = report.gate_checks(
        [_trial(WS012[0], checker, (stray,)), _trial(FROZEN[0], None), _trial(WS012[1], checker, run=1)]
    )
    text = "\n".join(lines)
    assert lines[0] == "## Gate checks"
    assert f"| lc-correct | {FROZEN[0]} | {DEPLOY} | 0 | the suite's gate() | 0 | - |" in text
    assert f"| lc-correct | {WS012[0]} | {DEPLOY} | 0 | {checker} | 0 | 1 |" in text
    assert f"| lc-correct | {WS012[1]} | {DEPLOY} | 1 | {checker} | 0 | 0 |" in text
    assert "### Unusable receipts" in text
    assert f"| lc-correct | {WS012[0]} | {DEPLOY} | 0 | {stray[0]} | {stray[1]} |" in text
    # a receipt folder's name cannot shift a value into another column (the #236 review)
    odd = ("doc_internal/proposals/.applied/a|b\nc", "not_json")
    table = "\n".join(report.gate_checks([_trial(WS012[0], checker, (odd,))]))
    assert f"| {DEPLOY} | 0 | doc_internal/proposals/.applied/a\\|b c | not_json |" in table
    none = "\n".join(report.gate_checks([_trial(WS012[0], checker)]))
    assert "### Unusable receipts\n\nNone." in none


def test_a_ws012_trial_whose_gate_check_could_not_run_is_named_by_its_gate_and_not_checked(tmp_path: Path) -> None:
    """Its record carries the arm's checker beside the error, so the report never names it the suite's gate()."""
    arm = runner.load_arm(WS012[0])
    task = runner.load_task(SUITE_DIR / "tasks" / DEPLOY)
    chain = tmp_path / f"{DEPLOY}.{arm.name}.r0"
    chain.mkdir()
    dirs = runner.prepare_session(task, arm, 0, chain, runner.ChainState())
    failing = tmp_path / "failing-ops"
    failing.write_text("#!/bin/sh\necho 'no api.gate_check' >&2\nexit 1\n", encoding="utf-8")
    failing.chmod(0o755)
    outcome = runner.SessionOutcome({}, None, dirs, [], False)
    runner.check_gate(task, arm, outcome, chain.name, _cfg(tmp_path, ops_command=(str(failing),)))
    gate = outcome.receipt["gate"]
    assert outcome.receipt["invalid_reason"] == "gate_check_failed" and "no api.gate_check" in gate["error"]
    assert gate["checker"] == "wiki-studio api.gate_check 0.12.0"
    trial = _trial(WS012[0], gate["checker"])
    line = "\n".join(report.gate_checks([report.Trial(**{**trial.__dict__, "gate_unchecked": True})]))
    assert f"| {WS012[0]} | {DEPLOY} | 0 | wiki-studio api.gate_check 0.12.0 | not checked | - |" in line
    frozen = runner.load_arm(FROZEN[0])
    outcome = runner.SessionOutcome({}, None, dirs, [], False)
    runner.check_gate(task, frozen, outcome, chain.name, _cfg(tmp_path, ops_command=(str(failing),)))
    assert "checker" not in outcome.receipt["gate"]


def _published_chain(arm: str, gate: dict[str, Any]) -> list[dict[str, Any]]:
    """A published lc-correct governed chain's two receipts as ``arm``'s, the evaluation session carrying ``gate``."""
    rows = [json.loads(line) for line in (LC_CORRECT_RUN / "receipts.jsonl").read_text("utf-8").splitlines()]
    chain = [r for r in rows if r["chain_id"] == f"lc-correct-access-review.{FROZEN[0]}.r0"]
    for r in chain:
        r["arm"], r["chain_id"] = arm, f"lc-correct-access-review.{arm}.r0"
    max(chain, key=lambda r: r["position"])["gate"] = gate
    return chain


def test_the_report_derives_each_trials_gate_from_its_receipts() -> None:
    """Through ``assemble``: an unchecked ws012 gate is named by its checker and "not checked"; an unchecked frozen
    gate is the suite's gate(), "not checked" too; a checked one counts its unusable receipts."""
    unchecked = {**runner.GATE_UNCHECKED, "error": "exited 1"}
    checked = {**runner.GATE_UNCHECKED, "checker": "wiki-studio api.gate_check 0.12.0",
               "gate_check": {"unusable_receipts": [{"path": "p", "reason": "not_json"}]}}  # fmt: skip
    receipts = [
        *_published_chain(WS012[0], {**unchecked, "checker": "wiki-studio api.gate_check 0.12.0"}),
        *_published_chain(FROZEN[0], unchecked),
        *_published_chain(WS012[1], checked),
    ]
    text = "\n".join(report.gate_checks(report.assemble(receipts)))
    review = "lc-correct-access-review"
    assert f"| {WS012[0]} | {review} | 0 | wiki-studio api.gate_check 0.12.0 | not checked | - |" in text
    assert f"| {FROZEN[0]} | {review} | 0 | the suite's gate() | not checked | - |" in text
    assert f"| {WS012[1]} | {review} | 0 | wiki-studio api.gate_check 0.12.0 | 0 | 1 |" in text
    assert f"| {WS012[1]} | {review} | 0 | p | not_json |" in text


def test_the_report_reads_the_checker_and_unusable_receipts_from_the_gate_record() -> None:
    gate = {"checker": "c", "gate_check": {"unusable_receipts": [{"path": "p", "reason": "symlink"}]}}
    assert report._gate_fields(gate) == ("c", (("p", "symlink"),))
    assert report._gate_fields({"breaches": []}) == (None, ())
    assert report._gate_fields(None) == (None, ())
