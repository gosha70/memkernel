# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The calibration entry point's exit-status and secret-scan contract (eval/lifecycle-suite/calibration/run.sh).

The real script runs under bash with stub ``curl``, ``claude``, ``wiki-studio``,
runner and scanner, so ``preflight`` is exercised as written and nothing is
bypassed: the stub ``curl`` answers like the Models API with a workspace header.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tests.unit._lifecycle_suite import SUITE_DIR, load

# A paid run's prices must have been read within the last week (estimate.PRICES_MAX_AGE_DAYS, #216), so the blocks
# these tests build carry today's date (UTC, as estimate.py counts it) and the price page they were read from.
PRICES_TODAY = datetime.now(UTC).date().isoformat()
PRICE_PAGE = "https://platform.claude.com/docs/en/about-claude/pricing"

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(shutil.which("bash") is None, reason="run.sh is a bash script"),
]

RUN_SH = SUITE_DIR / "calibration" / "run.sh"
WORKSPACE = "wrkspc_test"
MODEL, REVISION = "all-MiniLM-L6-v2", "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"


def _executable(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def _setup(tmp_path: Path, *, workspace: str = WORKSPACE, cached: str | None = REVISION) -> dict[str, str]:
    bin_dir, suite, runs = tmp_path / "bin", tmp_path / "suite", tmp_path / "runs"
    for directory in (bin_dir, suite / "calibration", runs):
        directory.mkdir(parents=True)
    _executable(bin_dir / "claude", "#!/bin/sh\necho '2.1.288 (Claude Code)'\n")
    _executable(bin_dir / "wiki-studio", "#!/bin/sh\necho 0.4.1\n")
    _executable(bin_dir / "sha256sum", '#!/bin/sh\necho "0000  $1"\n')
    _executable(  # logs to its own file, so a test can tell whether the key was used
        bin_dir / "curl",
        f'#!/bin/sh\necho curl >> "$STUB_CURL_LOG"\n'
        f"printf 'HTTP/2 200\\r\\nanthropic-workspace-id: {workspace}\\r\\n\\r\\n'\n",
    )
    hf_home = tmp_path / "hf"
    model_dir = hf_home / "hub" / f"models--sentence-transformers--{MODEL}"
    if cached is not None:  # the image's cache, as the Dockerfile leaves it
        (model_dir / "refs").mkdir(parents=True)
        (model_dir / "refs" / "main").write_text(cached, encoding="utf-8")
        (model_dir / "snapshots" / cached).mkdir(parents=True)
    (suite / "calibration" / "tasks.txt").write_text("# comment\nlc-retain-rounding\n", encoding="utf-8")
    (suite / "runner.py").write_text(
        "import os, sys\n"
        "open(os.environ['STUB_LOG'], 'a').write('runner\\n')\n"
        "run_id = sys.argv[sys.argv.index('--run-id') + 1]\n"
        "root = sys.argv[sys.argv.index('--run-root') + 1]\n"
        "if os.environ.get('STUB_RUNNER_OUTPUT', '1') == '1':\n"
        "    os.makedirs(os.path.join(root, run_id))\n"
        "    open(os.path.join(root, run_id, 'receipts.jsonl'), 'w').write('{}\\n')\n"
        "sys.exit(int(os.environ['STUB_RUNNER_EXIT']))\n",
        encoding="utf-8",
    )
    (suite / "scan_secrets.py").write_text(
        "import os, sys\n"
        "open(os.environ['STUB_LOG'], 'a').write('scan ' + sys.argv[1] + '\\n')\n"
        "sys.exit(int(os.environ.get('STUB_SCAN_EXIT', '0')))\n",
        encoding="utf-8",
    )
    environment = tmp_path / "environment.txt"
    environment.write_text("# code test\n", encoding="utf-8")
    return {
        "PATH": os.pathsep.join([str(bin_dir), str(Path(sys.executable).parent), "/usr/bin", "/bin"]),
        "CALIBRATION_SUITE_DIR": str(suite),
        "CALIBRATION_RUNS_DIR": str(runs),
        "CALIBRATION_ENVIRONMENT": str(environment),
        "CALIBRATION_HF_HOME": str(hf_home),
        "CALIBRATION_RUN_ID": "probe",
        "EMBEDDING_MODEL": MODEL,
        "EMBEDDING_MODEL_REVISION": REVISION,
        "CODE_SHA": "test",
        "ANTHROPIC_API_KEY": "sk-ant-test-not-a-real-key",
        "CALIBRATION_WORKSPACE_ID": WORKSPACE,
        "STUB_LOG": str(tmp_path / "log.txt"),
        "STUB_CURL_LOG": str(tmp_path / "curl.txt"),
        "STUB_RUNNER_EXIT": "0",
    }


def _run(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(RUN_SH), "calibrate"], env=env, capture_output=True, text=True, timeout=60, check=False
    )


def _calibrate(env: dict[str, str]) -> tuple[int, list[str]]:
    completed = _run(env)
    log = Path(env["STUB_LOG"])
    return completed.returncode, log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _scanned(calls: list[str]) -> bool:
    return any(call.startswith("scan ") for call in calls)


def test_a_clean_run_scans_and_records_the_environment_and_any_override(tmp_path: Path) -> None:
    env = _setup(tmp_path)
    completed = _run(env)
    calls = Path(env["STUB_LOG"]).read_text(encoding="utf-8").splitlines()
    assert completed.returncode == 0 and calls[0] == "runner" and _scanned(calls)
    run_dir = Path(env["CALIBRATION_RUNS_DIR"]) / "probe"
    assert (run_dir / "environment.txt").is_file()
    # the test's own path overrides are evidence too: printed loudly and kept with the run
    assert "WARNING: image paths overridden" in completed.stderr
    recorded = (run_dir / "overrides.txt").read_text(encoding="utf-8")
    assert f"CALIBRATION_ENVIRONMENT={env['CALIBRATION_ENVIRONMENT']}" in recorded
    assert "CALIBRATION_RUNS_DIR=" in recorded and "CALIBRATION_SUITE_DIR=" in recorded


def test_a_failed_environment_copy_still_scans_and_keeps_the_runners_failure(tmp_path: Path) -> None:
    """Review of the calibration container: an unguarded cp under set -e skipped the scan and turned 17 into 1."""
    env = _setup(tmp_path)
    env["STUB_RUNNER_EXIT"] = "17"
    env["CALIBRATION_ENVIRONMENT"] = str(tmp_path / "environment.txt")
    assert _calibrate({**env})[0] == 17  # sanity: copy succeeds, runner failure kept
    Path(env["STUB_LOG"]).unlink()
    shutil.rmtree(Path(env["CALIBRATION_RUNS_DIR"]) / "probe")

    env["CALIBRATION_ENVIRONMENT"] = str(tmp_path / "missing-environment.txt")  # preflight hashes it via the stub
    status, calls = _calibrate(env)
    assert status == 17 and _scanned(calls)


def test_a_failed_copy_after_a_clean_run_is_still_a_failure(tmp_path: Path) -> None:
    env = _setup(tmp_path)
    env["CALIBRATION_ENVIRONMENT"] = str(tmp_path / "missing-environment.txt")
    status, calls = _calibrate(env)
    assert status != 0 and _scanned(calls)


def test_a_scan_hit_fails_a_clean_run_and_stays_loud_when_the_runners_failure_wins(tmp_path: Path) -> None:
    env = _setup(tmp_path)
    env["STUB_SCAN_EXIT"] = "1"
    clean = _run(env)
    assert clean.returncode == 1 and "SECRET SCAN FOUND HITS" in clean.stderr
    shutil.rmtree(Path(env["CALIBRATION_RUNS_DIR"]) / "probe")
    env["STUB_RUNNER_EXIT"] = "17"
    failed = _run(env)
    assert failed.returncode == 17  # the runner's failure is reported first
    assert "SECRET SCAN FOUND HITS" in failed.stderr and "do not commit" in failed.stderr


def test_a_runner_that_wrote_nothing_keeps_its_status_and_has_nothing_to_scan(tmp_path: Path) -> None:
    env = _setup(tmp_path)
    env["STUB_RUNNER_EXIT"] = "17"
    env["STUB_RUNNER_OUTPUT"] = "0"
    status, calls = _calibrate(env)
    assert status == 17 and calls == ["runner"]


def test_a_key_from_another_workspace_never_reaches_the_runner(tmp_path: Path) -> None:
    env = _setup(tmp_path, workspace="wrkspc_other")
    status, calls = _calibrate(env)
    assert status != 0 and calls == []


def test_an_unwritable_runs_directory_never_reaches_the_runner(tmp_path: Path) -> None:
    env = _setup(tmp_path)
    runs = Path(env["CALIBRATION_RUNS_DIR"])
    runs.chmod(0o555)
    try:
        if os.access(runs, os.W_OK):
            pytest.skip("running as a user that ignores directory permissions (root)")
        status, calls = _calibrate(env)
    finally:
        runs.chmod(0o755)
    assert status != 0 and calls == []


def test_preflight_prints_the_pinned_embedding_model_revision(tmp_path: Path) -> None:
    env = _setup(tmp_path)
    completed = _run(env)
    assert completed.returncode == 0, completed.stderr
    assert f"embedding model: sentence-transformers/{MODEL} revision {REVISION} (pinned" in completed.stdout


@pytest.mark.parametrize("cached", [None, "0" * 40])
def test_a_cache_without_the_pinned_revision_is_refused_before_the_key_is_used(
    tmp_path: Path, cached: str | None
) -> None:
    """Review of #37: the server runs offline, so a missing or different cached model must show up in preflight,
    before the key is used, not as a server that cannot start."""
    env = _setup(tmp_path, cached=cached)
    completed = _run(env)
    assert completed.returncode != 0 and "not the pinned" in completed.stderr
    assert not Path(env["STUB_CURL_LOG"]).exists() and not Path(env["STUB_LOG"]).exists()


# The measured run (task 18d): the preregistration fixes the run, and preflight's cost check guards the spend limit.

CALIBRATION_RECEIPTS = "eval/lifecycle-suite/calibration/receipts-20261024T033046Z.jsonl"
ANNOUNCEMENT = "https://github.com/gosha70/memkernel/issues/17#issuecomment-1 2026-11-01T09:00:00Z 2026-11-01T09:00:00Z"


def _measure_setup(tmp_path: Path, *, preregistered_limit: float = 150, runs: int = 5) -> dict[str, str]:
    env = _setup(tmp_path)
    repo = tmp_path / "repo"
    suite = repo / "eval" / "lifecycle-suite"  # as in the image: the repository's layout under /opt/memkernel
    shutil.copytree(env["CALIBRATION_SUITE_DIR"], suite)
    for name in ("estimate.py", "records.py", "rot.py"):
        shutil.copy(SUITE_DIR / name, suite / name)
    for config in (SUITE_DIR / "arms").glob("*/config.frozen.json"):
        (suite / "arms" / config.parent.name).mkdir(parents=True)
        shutil.copy(config, suite / "arms" / config.parent.name / config.name)
    shutil.copy(SUITE_DIR.parent.parent / CALIBRATION_RECEIPTS, repo / CALIBRATION_RECEIPTS)
    (suite / "runner.py").write_text(  # logs its arguments, so the test sees what the preregistration fixed
        "import os, sys\n"
        "open(os.environ['STUB_LOG'], 'a').write('runner ' + ' '.join(sys.argv[1:]) + '\\n')\n"
        "root, run_id = sys.argv[sys.argv.index('--run-root') + 1], sys.argv[sys.argv.index('--run-id') + 1]\n"
        "os.makedirs(os.path.join(root, run_id))\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    # the 0.5 preregistration's task set: its four groups (lc-correct is memkernel-0-16's, preregistered on its own,
    # and the context-rot chains memkernel-0-20's)
    tasks = sorted(
        p.name
        for p in (SUITE_DIR / "tasks").iterdir()
        if p.is_dir() and not p.name.startswith(("lc-correct-", "lc-rot-"))
    )
    parameters = {
        "model": "claude-sonnet-5-5",
        "tasks": tasks,
        "arms": ["bare", "placebo", "protocol", "claude_md", "fs_grep", "memkernel", "wiki_studio"],
        "runs_per_arm_per_task": runs,
        "prices_usd_per_mtok": PILOT_PRICES,
        "prices_as_of": PRICES_TODAY,
        "prices_source": PRICE_PAGE,
        "invalid_allowance": 0.2,
        "calibration_receipts": CALIBRATION_RECEIPTS,
        "spend_limit_usd": preregistered_limit,
    }
    preregistration = tmp_path / "preregistration.md"
    preregistration.write_text(f"# Preregistration\n\n```json\n{json.dumps(parameters)}\n```\n", encoding="utf-8")
    env.update(
        CALIBRATION_SUITE_DIR=str(suite),
        CALIBRATION_RUN_ID="measured-probe",
        MEASURED_PREREGISTRATION=str(preregistration),
        MEASURED_SPEND_LIMIT=str(preregistered_limit),
        MEASURED_ANNOUNCEMENT=ANNOUNCEMENT,
    )
    return env


def _measure(env: dict[str, str]) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    completed = subprocess.run(
        ["bash", str(RUN_SH), "measure"], env=env, capture_output=True, text=True, timeout=60, check=False
    )
    log = Path(env["STUB_LOG"])
    return completed, log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def test_the_measured_run_is_the_one_the_preregistration_fixes(tmp_path: Path) -> None:
    env = _measure_setup(tmp_path)
    completed, calls = _measure(env)
    assert completed.returncode == 0, completed.stderr
    assert "estimate: $80.74" in completed.stdout and "plus 30%, $104.96, is within the spend limit $150.00" in (
        completed.stdout
    )
    assert "model: claude-sonnet-5-5" in completed.stdout and "preregistration: " in completed.stdout
    runner = next(call for call in calls if call.startswith("runner "))
    assert f"--phase measured --preregistration {env['MEASURED_PREREGISTRATION']}" in runner
    assert "--runs 5 --model claude-sonnet-5-5" in runner and runner.count("--task ") == 20
    assert runner.count("--arm ") == 7 and _scanned(calls)
    assert "measured output: " in completed.stdout
    recorded = Path(env["CALIBRATION_RUNS_DIR"]) / "measured-probe" / "announcement.txt"
    assert recorded.read_text(encoding="utf-8") == ANNOUNCEMENT + "\n"  # SC-5: where and when it was announced


def test_the_governed_arms_curator_cli_reaches_the_runner_and_preflight(tmp_path: Path) -> None:
    """#168 step 0: in the image the runner invokes the hash-pinned 0.10.0 CLI, never the 0.4.1 one on PATH."""
    env = _measure_setup(tmp_path)
    _, calls = _measure(env)
    assert "--wiki-studio-cmd" not in next(call for call in calls if call.startswith("runner "))  # outside the image
    cli = tmp_path / "ws-governed" / "wiki-studio"
    cli.parent.mkdir()
    cli.write_text("#!/bin/sh\necho 0.10.0\n", encoding="utf-8")
    cli.chmod(0o755)
    Path(env["STUB_LOG"]).unlink()
    completed, calls = _measure({**env, "LC_GOVERNED_WIKI_STUDIO": str(cli), "CALIBRATION_RUN_ID": "measured-governed"})
    assert completed.returncode == 0, completed.stderr
    assert f"governed wiki-studio: 0.10.0 ({cli})" in completed.stdout
    assert f"--wiki-studio-cmd {cli}" in next(call for call in calls if call.startswith("runner "))


@pytest.mark.parametrize(
    ("preregistered", "entered", "message"),
    [
        (150, "100", "is not the preregistered $150.00"),  # the Console shows another limit than preregistered
        (100, "100", "the estimate plus 30%, $104.96, exceeds the spend limit $100.00"),
    ],
)
def test_the_cost_check_refuses_before_any_paid_session(
    tmp_path: Path, preregistered: float, entered: str, message: str
) -> None:
    env = _measure_setup(tmp_path, preregistered_limit=preregistered)
    env["MEASURED_SPEND_LIMIT"] = entered
    completed, calls = _measure(env)
    assert completed.returncode != 0 and message in completed.stderr
    assert not any(call.startswith("runner") for call in calls)


def test_no_preregistration_no_measured_run(tmp_path: Path) -> None:
    env = _measure_setup(tmp_path)
    env["MEASURED_PREREGISTRATION"] = str(tmp_path / "missing.md")
    completed, calls = _measure(env)
    assert completed.returncode != 0 and "no preregistration" in completed.stderr
    assert calls == [] and not Path(env["STUB_CURL_LOG"]).exists()  # the key was never used


def test_no_announcement_no_measured_run(tmp_path: Path) -> None:
    env = _measure_setup(tmp_path)
    del env["MEASURED_ANNOUNCEMENT"]
    completed, calls = _measure(env)
    assert completed.returncode != 0 and "MEASURED_ANNOUNCEMENT" in completed.stderr
    assert calls == [] and not Path(env["STUB_CURL_LOG"]).exists()  # the key was never used


def test_a_nan_allowance_never_reaches_the_runner(tmp_path: Path) -> None:
    """Review of 18d: NaN made the spend check pass and the stub runner start."""
    env = _measure_setup(tmp_path)
    preregistration = Path(env["MEASURED_PREREGISTRATION"])
    text = preregistration.read_text(encoding="utf-8").replace('"invalid_allowance": 0.2', '"invalid_allowance": NaN')
    preregistration.write_text(text, encoding="utf-8")
    completed, calls = _measure(env)
    assert completed.returncode != 0 and "invalid_allowance" in completed.stderr
    assert not any(call.startswith("runner") for call in calls) and "$nan" not in completed.stdout


@pytest.mark.parametrize("runner_exit", ["0", "17"])
def test_runs_owner_gets_the_run_when_run_sh_finishes_even_after_a_failed_runner(
    tmp_path: Path, runner_exit: str
) -> None:
    """The #166 review: under rootful Docker the run is root's while it runs; RUNS_OWNER takes it back at the end."""
    env = _setup(tmp_path)
    _executable(Path(env["PATH"].split(os.pathsep)[0]) / "chown", '#!/bin/sh\necho "chown $*" >> "$STUB_LOG"\n')
    status, calls = _calibrate({**env, "RUNS_OWNER": "4321:4321", "STUB_RUNNER_EXIT": runner_exit})
    assert status == int(runner_exit)
    assert f"chown -R 4321:4321 {env['CALIBRATION_RUNS_DIR']}/probe" in calls


def test_without_runs_owner_the_run_is_left_as_written(tmp_path: Path) -> None:
    env = _setup(tmp_path)
    _executable(Path(env["PATH"].split(os.pathsep)[0]) / "chown", '#!/bin/sh\necho "chown $*" >> "$STUB_LOG"\n')
    _, calls = _calibrate(env)
    assert not any(call.startswith("chown") for call in calls)


def test_the_claude_md_check_runs_preflight_then_the_check_and_the_scan(tmp_path: Path) -> None:
    """#168 step 2: two short real sessions, behind the same preflight as a paid run, with the run scanned after."""
    env = _setup(tmp_path)
    (Path(env["CALIBRATION_SUITE_DIR"]) / "runner.py").write_text(  # logs its arguments as the check receives them
        "import os, sys\n"
        "open(os.environ['STUB_LOG'], 'a').write('runner ' + ' '.join(sys.argv[1:]) + '\\n')\n"
        "root, run_id = sys.argv[sys.argv.index('--run-root') + 1], sys.argv[sys.argv.index('--run-id') + 1]\n"
        "os.makedirs(os.path.join(root, run_id))\n"
        "sys.exit(int(os.environ['STUB_RUNNER_EXIT']))\n",
        encoding="utf-8",
    )
    del env["CALIBRATION_RUN_ID"]  # the run is named after the check
    completed = subprocess.run(
        ["bash", str(RUN_SH), "claude-md-check"], env=env, capture_output=True, text=True, timeout=60, check=False
    )
    assert completed.returncode == 0, completed.stderr
    calls = Path(env["STUB_LOG"]).read_text(encoding="utf-8").splitlines()
    runner = next(call for call in calls if call.startswith("runner "))
    assert (
        runner.startswith("runner claude-md-check --run-root ")
        and "--model claude-sonnet-5-5 --code-sha test" in runner
    )
    assert re.search(r"--run-id claude-md-check-\d{8}T\d{6}Z", runner) and "--hooks-dir" not in runner
    assert "--stub" not in runner  # run.sh only ever runs the real check
    assert "workspace: wrkspc_test (matches CALIBRATION_WORKSPACE_ID)" in completed.stdout  # preflight ran first
    assert _scanned(calls) and "claude-md-check output: " in completed.stdout
    env.update(STUB_RUNNER_EXIT="1", CALIBRATION_RUN_ID="failed-check")  # a failed check fails the mode, scanned too
    completed = subprocess.run(
        ["bash", str(RUN_SH), "claude-md-check"], env=env, capture_output=True, text=True, timeout=60, check=False
    )
    lines = Path(env["STUB_LOG"]).read_text(encoding="utf-8").splitlines()
    assert completed.returncode == 1 and any(
        line.startswith("scan ") and line.endswith("failed-check") for line in lines
    )


# The lc-correct calibration (#168 step 5): the calibration preregistration fixes the run, and everything it fixes is
# checked before the key is used.

CORRECT_TASKS = sorted(p.name for p in (SUITE_DIR / "tasks").iterdir() if p.name.startswith("lc-correct-"))


def _calibration_setup(tmp_path: Path, *, limit: float = 50, **changes: Any) -> dict[str, str]:
    env = _setup(tmp_path)
    suite = Path(env["CALIBRATION_SUITE_DIR"])
    for name in ("estimate.py", "records.py", "rot.py"):
        shutil.copy(SUITE_DIR / name, suite / name)
    for task in CORRECT_TASKS:  # the chains the preregistration must name, all of them
        (suite / "tasks" / task).mkdir(parents=True)
    (suite / "runner.py").write_text(  # logs its arguments, so the test sees what the preregistration fixed
        "import os, sys\n"
        "open(os.environ['STUB_LOG'], 'a').write('runner ' + ' '.join(sys.argv[1:]) + '\\n')\n"
        "root, run_id = sys.argv[sys.argv.index('--run-root') + 1], sys.argv[sys.argv.index('--run-id') + 1]\n"
        "os.makedirs(os.path.join(root, run_id))\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    parameters: dict[str, Any] = {
        "model": "claude-sonnet-5-5",
        "claude_code_version": "2.1.288",  # what the stub claude reports, as the image's does
        "tasks": CORRECT_TASKS,
        "arms": ["bare", "informed"],
        "runs_per_arm_per_task": 3,
        "spend_limit_usd": limit,
    }
    parameters.update(changes)
    parameters = {key: value for key, value in parameters.items() if value is not None}
    preregistration = tmp_path / "calibration-preregistration.md"
    preregistration.write_text(f"# Calibration\n\n```json\n{json.dumps(parameters)}\n```\n", encoding="utf-8")
    env.update(
        CALIBRATION_RUN_ID="calibration-probe",
        CALIBRATION_PREREGISTRATION=str(preregistration),
        MEASURED_SPEND_LIMIT=str(limit),
    )
    return env


def _calibrate_lc_correct(env: dict[str, str]) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    completed = subprocess.run(
        ["bash", str(RUN_SH), "calibrate-lc-correct"], env=env, capture_output=True, text=True, timeout=60, check=False
    )
    log = Path(env["STUB_LOG"])
    return completed, log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def test_the_lc_correct_calibration_is_the_one_its_preregistration_fixes(tmp_path: Path) -> None:
    env = _calibration_setup(tmp_path)
    completed, calls = _calibrate_lc_correct(env)
    assert completed.returncode == 0, completed.stderr
    assert "calibration preregistration: " in completed.stdout and "model: claude-sonnet-5-5" in completed.stdout
    runner = next(call for call in calls if call.startswith("runner "))
    assert f"--phase calibration --preregistration {env['CALIBRATION_PREREGISTRATION']}" in runner
    assert "--runs 3 --model claude-sonnet-5-5" in runner and runner.count("--task ") == len(CORRECT_TASKS) == 12
    assert runner.count("--arm ") == 2 and "--arm bare" in runner and "--arm informed" in runner
    assert _scanned(calls) and "calibration output: " in completed.stdout


@pytest.mark.parametrize(
    ("changes", "entered", "message"),
    [
        ({"claude_code_version": "2.1.300"}, None, "runs Claude Code 2.1.288, not the preregistered 2.1.300"),
        ({}, "100", "the limit entered, $100.00, is not the preregistered $50.00"),
        ({"tasks": CORRECT_TASKS[1:]}, None, "tasks must name every lc-correct chain once (12 in the suite)"),
        ({"tasks": [*CORRECT_TASKS[1:], CORRECT_TASKS[1]]}, None, "tasks must name every lc-correct chain once"),
        ({"arms": ["bare", "memkernel"]}, None, "arms must be exactly bare, informed"),
        ({"runs_per_arm_per_task": 0}, None, "runs_per_arm_per_task (R_cal) must be a positive integer"),
        ({"claude_code_version": None}, None, "lack: claude_code_version"),
    ],
)
def test_the_lc_correct_calibration_is_refused_before_the_key(
    tmp_path: Path, changes: dict[str, Any], entered: str | None, message: str
) -> None:
    env = _calibration_setup(tmp_path, **changes)
    if entered is not None:
        env["MEASURED_SPEND_LIMIT"] = entered
    completed, calls = _calibrate_lc_correct(env)
    assert completed.returncode != 0 and message in completed.stderr
    assert "refused before any paid session" in completed.stderr
    assert not any(call.startswith("runner") for call in calls)
    assert not Path(env["STUB_CURL_LOG"]).exists()  # the key was never used


def test_no_calibration_preregistration_no_lc_correct_calibration(tmp_path: Path) -> None:
    env = _calibration_setup(tmp_path)
    env["CALIBRATION_PREREGISTRATION"] = str(tmp_path / "missing.md")
    completed, calls = _calibrate_lc_correct(env)
    assert completed.returncode != 0 and "no calibration preregistration" in completed.stderr
    assert calls == [] and not Path(env["STUB_CURL_LOG"]).exists()


@pytest.mark.parametrize(
    ("analysis", "message"),
    [
        ({}, "the preregistration's parameters lack: primary_treatments, descriptive_arms, alpha"),
        (
            {"primary_treatments": ["bare"], "descriptive_arms": [], "alpha": 0.05},
            "primary_treatments may not include the negative control bare",
        ),
    ],
)
def test_a_measured_lc_correct_run_without_its_analysis_is_refused_before_the_key(
    tmp_path: Path, analysis: dict[str, Any], message: str
) -> None:
    """The #186 review: report.py refuses such a block, so the run must not be paid for in the first place."""
    env = _measure_setup(tmp_path)
    preregistration = Path(env["MEASURED_PREREGISTRATION"])
    text = preregistration.read_text(encoding="utf-8")
    block = json.loads(text.split("```json\n")[1].split("```")[0])
    block.update(tasks=CORRECT_TASKS, arms=["bare", "memkernel"], **analysis)
    preregistration.write_text(f"# Preregistration\n\n```json\n{json.dumps(block)}\n```\n", encoding="utf-8")
    completed, calls = _measure(env)
    assert completed.returncode != 0 and message in completed.stderr
    assert calls == [] and not Path(env["STUB_CURL_LOG"]).exists()  # the key was never used


def test_an_lc_correct_measured_run_is_priced_and_run_as_preregistered(tmp_path: Path) -> None:
    """#168 step 8: the lc-correct block passes the analysis check and the cost check (the approved method, from
    0.5's measured lc-wiki receipts), and the runner gets exactly its tasks, arms, runs and model."""
    measured_receipts = "eval/lifecycle-suite/results/measured-20261027T002737Z/receipts.jsonl"
    env = _measure_setup(tmp_path)
    repo = Path(env["CALIBRATION_SUITE_DIR"]).parent.parent
    (repo / measured_receipts).parent.mkdir(parents=True)
    shutil.copy(SUITE_DIR.parent.parent / measured_receipts, repo / measured_receipts)
    preregistration = Path(env["MEASURED_PREREGISTRATION"])
    block = json.loads(preregistration.read_text(encoding="utf-8").split("```json\n")[1].split("```")[0])
    block.update(
        tasks=CORRECT_TASKS[:10],
        arms=["bare", "memkernel", "memkernel_governed", "memkernel_governed_oracle", "fs_grep", "claude_md"],
        runs_per_arm_per_task=3,
        primary_treatments=["memkernel", "memkernel_governed", "fs_grep", "claude_md"],
        descriptive_arms=["memkernel_governed_oracle"],
        alpha=0.05,
        calibration_receipts=measured_receipts,
    )
    preregistration.write_text(f"# Preregistration\n\n```json\n{json.dumps(block)}\n```\n", encoding="utf-8")
    completed, calls = _measure(env)
    assert completed.returncode == 0, completed.stderr
    assert "estimate: lc-correct memkernel_governed (priced as memkernel): 30 chains x $" in completed.stdout
    assert "is within the spend limit $150.00" in completed.stdout
    runner = next(call for call in calls if call.startswith("runner "))
    assert runner.count("--task ") == 10 and runner.count("--arm ") == 6 and "--runs 3 --model" in runner
    assert f"--phase measured --preregistration {preregistration}" in runner


# ── run.sh pilot: the #170 context-rot pilot (plan-pilot.md PR C, US7) ──

PILOT_TASKS = sorted(p.name for p in (SUITE_DIR / "tasks").iterdir() if p.name.startswith("lc-rot-"))
# 0.5's, as a stand-in, with cache writes by duration, as a paid run's block names them (#216, change 4)
PILOT_PRICES = {"input": 2.0, "cache_write_5m": 2.5, "cache_write_1h": 4.0, "cache_read": 0.1, "output": 10.0}
PROXY_RECEIPTS = "eval/lifecycle-suite/results/measured-20261027T002737Z/receipts.jsonl"  # estimate's pilot proxy
MK05_ROOT = "/opt/rt-a"


def _pilot_setup(tmp_path: Path, *, limit: float = 100, **changes: Any) -> dict[str, str]:
    env = _setup(tmp_path)
    suite = Path(env["CALIBRATION_SUITE_DIR"])
    for name in ("estimate.py", "records.py", "rot.py"):
        shutil.copy(SUITE_DIR / name, suite / name)
    repo = suite.parent.parent  # estimate.py's repository, where the pilot proxy's receipts are read
    (repo / PROXY_RECEIPTS).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(SUITE_DIR.parent.parent / PROXY_RECEIPTS, repo / PROXY_RECEIPTS)
    (suite / "runner.py").write_text(  # logs its arguments, so the test sees each invocation; exactly, as JSON
        "import json, os, sys\n"
        "open(os.environ['STUB_LOG'], 'a').write('runner ' + ' '.join(sys.argv[1:]) + '\\n')\n"
        "open(os.environ['STUB_LOG'] + '.argv', 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "root, run_id = sys.argv[sys.argv.index('--run-root') + 1], sys.argv[sys.argv.index('--run-id') + 1]\n"
        "os.makedirs(os.path.join(root, run_id))\n"
        "sys.exit(int(os.environ['STUB_RUNNER_EXIT']))\n",
        encoding="utf-8",
    )
    parameters: dict[str, Any] = {
        "phase": "pilot",
        "model": "claude-sonnet-5-5",
        "claude_code_version": "2.1.288",  # what the stub claude reports, as the image's does
        "tasks": PILOT_TASKS,
        "runs_per_slot_per_task": 2,
        "prices_usd_per_mtok": PILOT_PRICES,
        "prices_as_of": PRICES_TODAY,
        "prices_source": PRICE_PAGE,
        "invalid_allowance": 0.2,
        "spend_limit_usd": limit,
    }
    parameters.update(changes)
    parameters = {key: value for key, value in parameters.items() if value is not None}
    block = tmp_path / "pilot-parameters.md"
    block.write_text(f"# Pilot\n\n```json\n{json.dumps(parameters)}\n```\n", encoding="utf-8")
    env.update(
        CALIBRATION_RUN_ID="pilot-probe",
        PILOT_PARAMETERS=str(block),
        MEASURED_SPEND_LIMIT=str(limit),
        LC_MK05_RUNTIME=MK05_ROOT,
    )
    return env


def _pilot(env: dict[str, str]) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    completed = subprocess.run(
        ["bash", str(RUN_SH), "pilot"], env=env, capture_output=True, text=True, timeout=60, check=False
    )
    log = Path(env["STUB_LOG"])
    return completed, log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def test_the_pilot_runs_the_calibration_slots_in_two_invocations_as_its_block_fixes(tmp_path: Path) -> None:
    env = _pilot_setup(tmp_path)
    completed, calls = _pilot(env)
    assert completed.returncode == 0, completed.stderr
    assert "pilot parameters: " in completed.stdout and "model: claude-sonnet-5-5" in completed.stdout
    assert "estimate: the pilot: $" in completed.stdout and "is within the spend limit $100.00" in completed.stdout
    measured, resume = [call for call in calls if call.startswith("runner ")]
    runtime = f"--runtime mk05={MK05_ROOT}/venv/bin/python,{MK05_ROOT}/hooks"
    for call, run_id in ((measured, "pilot-probe-measured"), (resume, "pilot-probe-resume")):
        assert f"--run-id {run_id} " in call and runtime in call and "--shared-cache /opt/cache" in call
        assert f"--preregistration {env['PILOT_PARAMETERS']}" in call
        assert "--runs 2 --phase calibration --model claude-sonnet-5-5" in call
    resume_tasks = [t for t in PILOT_TASKS if t.startswith("lc-rot-resume-")]
    assert resume_tasks and measured.count("--task ") == len(PILOT_TASKS) - len(resume_tasks)
    assert "lc-rot-resume" not in measured
    assert re.findall(r"--slot (\S+)", measured) == [
        "informed_rot:with_effect", "memkernel_05:with_effect", "memkernel_05:effect_removed"
    ]  # fmt: skip
    assert re.findall(r"--task (\S+)", resume) == resume_tasks
    assert re.findall(r"--slot (\S+)", resume) == ["informed_rot:with_effect", "memkernel_05:with_effect"]
    runs = Path(env["CALIBRATION_RUNS_DIR"])
    assert {call for call in calls if call.startswith("scan ")} == {
        f"scan {runs / 'pilot-probe-measured'}", f"scan {runs / 'pilot-probe-resume'}"
    }  # fmt: skip
    assert all(
        (runs / run_id / "environment.txt").is_file() for run_id in ("pilot-probe-measured", "pilot-probe-resume")
    )


def test_each_pilot_command_line_is_one_the_real_runner_accepts(tmp_path: Path) -> None:
    """Before the paid pilot: each invocation run.sh pilot builds, with the image's agent settings, goes through the
    real runner's parser and the checks its run command makes before anything starts (the runtimes, the slots, each
    task's group allows each slot in the calibration phase), so the first real use of the line is not the paid run."""
    runner, rot = load("runner"), load("rot")
    env = _pilot_setup(tmp_path)
    env.update(LC_AGENT_UID="1001", LC_AGENT_GID="1001", LC_AGENT_TOOLS="/opt/agent-tools",
               LC_GOVERNED_WIKI_STUDIO=str(tmp_path / "bin" / "wiki-studio"))  # fmt: skip
    completed, _calls = _pilot(env)
    assert completed.returncode == 0, completed.stderr
    lines = Path(env["STUB_LOG"] + ".argv").read_text(encoding="utf-8").splitlines()
    invocations = [json.loads(line) for line in lines]
    assert [argv[argv.index("--run-id") + 1] for argv in invocations] == ["pilot-probe-measured", "pilot-probe-resume"]
    seen: set[str] = set()
    for argv in invocations:
        args = runner.build_parser().parse_args(argv)
        assert args.command == "run" and args.phase == "calibration" and args.arm == []
        assert args.run_root == Path(env["CALIBRATION_RUNS_DIR"]) and args.preregistration == Path(
            env["PILOT_PARAMETERS"]
        )
        assert (args.code_sha, args.model, args.runs) == ("test", "claude-sonnet-5-5", 2)
        assert (args.memkernel_cmd, args.memkernel_python) == ("/opt/mk-venv/bin/memkernel", "/opt/mk-venv/bin/python")
        assert args.shared_cache == Path("/opt/cache") and args.wiki_studio_cmd == env["LC_GOVERNED_WIKI_STUDIO"]
        assert args.seed_ops_script == Path("/opt/agent-tools/seed_ops.py")
        assert args.ops_script == Path("/opt/agent-tools/memkernel_ops.py")
        assert args.agent_cmd == runner.shlex.join(runner.agent_command(1001, 1001))
        assert (args.agent_uid, args.agent_gid) == (1001, 1001)
        runtimes = runner._parse_runtimes(args.runtime)
        assert runtimes == {"mk05": runner.Runtime(name="mk05", python=f"{MK05_ROOT}/venv/bin/python",
                                                   hooks_dir=Path(f"{MK05_ROOT}/hooks"))}  # fmt: skip
        assert runner.load_arm(rot.BASELINE).runtime in runtimes
        slots = [rot.parse_slot(value) for value in args.slot]
        for task_id in args.task:
            task = runner.load_task(args.tasks_root / task_id)
            assert task.rot is not None and all(s in rot.allowed_slots(args.phase, task.group) for s in slots), task_id
        seen.update(args.task)
    assert seen == set(PILOT_TASKS)


def test_a_failed_first_pilot_invocation_runs_no_second_and_is_still_scanned(tmp_path: Path) -> None:
    env = _pilot_setup(tmp_path)
    env["STUB_RUNNER_EXIT"] = "17"
    completed, calls = _pilot(env)
    assert completed.returncode == 17
    assert [call.split("--run-id ")[1].split()[0] for call in calls if call.startswith("runner ")] == [
        "pilot-probe-measured"
    ]
    assert [call for call in calls if call.startswith("scan ")] == [
        f"scan {Path(env['CALIBRATION_RUNS_DIR']) / 'pilot-probe-measured'}"
    ]


@pytest.mark.parametrize(
    ("changes", "entered", "message"),
    [
        (
            {"phase": "calibration", "pilot_receipts": ["p.jsonl"]},
            None,
            "the block is the calibration's, not the pilot's",
        ),
        ({"claude_code_version": "2.1.300"}, None, "runs Claude Code 2.1.288, not the block's 2.1.300"),
        ({"claude_code_version": None}, None, "lack: claude_code_version"),
        ({}, "50", "the limit entered, $50.00, is not the preregistered $100.00"),
        ({"spend_limit_usd": 10}, "10", "exceeds the spend limit $10.00"),
        ({"tasks": ["lc-correct-rate-limit"]}, None, "belongs to no context-rot group"),
    ],
)
def test_the_pilot_is_refused_before_the_key(
    tmp_path: Path, changes: dict[str, Any], entered: str | None, message: str
) -> None:
    env = _pilot_setup(tmp_path, **changes)
    if entered is not None:
        env["MEASURED_SPEND_LIMIT"] = entered
    completed, calls = _pilot(env)
    assert completed.returncode != 0 and message in completed.stderr, completed.stderr
    assert "refused before any paid session" in completed.stderr
    assert not any(call.startswith("runner") for call in calls)
    assert not Path(env["STUB_CURL_LOG"]).exists()  # the key was never used


@pytest.mark.parametrize(("variable", "message"), [
    ("PILOT_PARAMETERS", "no parameter block at"),
    ("LC_MK05_RUNTIME", "LC_MK05_RUNTIME, the 0.5 runtime in the image, is not set"),
    ("MEASURED_SPEND_LIMIT", "MEASURED_SPEND_LIMIT, the spend limit of the workspace in USD, is required"),
])  # fmt: skip
def test_no_block_runtime_or_limit_no_pilot(tmp_path: Path, variable: str, message: str) -> None:
    env = _pilot_setup(tmp_path)
    if variable == "PILOT_PARAMETERS":
        env[variable] = str(tmp_path / "missing.md")
    else:
        del env[variable]
    completed, calls = _pilot(env)
    assert completed.returncode != 0 and message in completed.stderr
    assert calls == [] and not Path(env["STUB_CURL_LOG"]).exists()


# ── run.sh calibrate-rot: the #170 context-rot calibration (US11) ──

CALIBRATION_TASKS = sorted(t for t in PILOT_TASKS if t.startswith(("lc-rot-distractor-", "lc-rot-resume-")))
PILOT_RESULTS = "eval/lifecycle-suite/pilot/results"
PILOT_RECEIPTS = [
    f"{PILOT_RESULTS}/receipts-20261227T182426Z-measured.jsonl",
    f"{PILOT_RESULTS}/receipts-20261227T182426Z-resume.jsonl",
]


def _rot_calibration_setup(tmp_path: Path, *, limit: float = 25, **changes: Any) -> dict[str, str]:
    env = _pilot_setup(tmp_path)  # the stub tools, estimate.py and the logging runner, as for the pilot
    suite = Path(env["CALIBRATION_SUITE_DIR"])
    repo = suite.parent.parent
    for rel in PILOT_RECEIPTS:  # the pilot's committed receipts, which the calibration is priced from
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(SUITE_DIR.parent.parent / rel, repo / rel)
    parameters: dict[str, Any] = {
        "phase": "calibration",
        "model": "claude-sonnet-5-5",
        "claude_code_version": "2.1.288",
        "tasks": CALIBRATION_TASKS,
        "runs_per_slot_per_task": 3,
        "prices_usd_per_mtok": PILOT_PRICES,
        "prices_as_of": PRICES_TODAY,
        "prices_source": PRICE_PAGE,
        "invalid_allowance": 0.2,
        "spend_limit_usd": limit,
        "pilot_receipts": PILOT_RECEIPTS,
    }
    parameters.update(changes)
    parameters = {key: value for key, value in parameters.items() if value is not None}
    block = tmp_path / "calibration-parameters.md"
    block.write_text(f"# Calibration\n\n```json\n{json.dumps(parameters)}\n```\n", encoding="utf-8")
    env.update(
        CALIBRATION_RUN_ID="rot-calibration-probe",
        ROT_CALIBRATION_PARAMETERS=str(block),
        MEASURED_SPEND_LIMIT=str(limit),
    )
    del env["PILOT_PARAMETERS"]
    return env


def _calibrate_rot(env: dict[str, str]) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    completed = subprocess.run(
        ["bash", str(RUN_SH), "calibrate-rot"], env=env, capture_output=True, text=True, timeout=60, check=False
    )
    log = Path(env["STUB_LOG"])
    return completed, log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def test_the_rot_calibration_runs_its_slots_in_two_invocations_priced_from_the_pilot(tmp_path: Path) -> None:
    env = _rot_calibration_setup(tmp_path)
    completed, calls = _calibrate_rot(env)
    assert completed.returncode == 0, completed.stderr
    assert "calibration parameters: " in completed.stdout and "estimate: the calibration: $" in completed.stdout
    assert f"priced from {', '.join(PILOT_RECEIPTS)})" in completed.stdout
    assert "is within the spend limit $25.00" in completed.stdout
    measured, resume = [call for call in calls if call.startswith("runner ")]
    for call, run_id in ((measured, "rot-calibration-probe-measured"), (resume, "rot-calibration-probe-resume")):
        assert f"--run-id {run_id} " in call and f"--preregistration {env['ROT_CALIBRATION_PARAMETERS']}" in call
        assert "--runs 3 --phase calibration --model claude-sonnet-5-5" in call
        assert f"--runtime mk05={MK05_ROOT}/venv/bin/python,{MK05_ROOT}/hooks" in call
    resume_tasks = [t for t in CALIBRATION_TASKS if t.startswith("lc-rot-resume-")]
    assert re.findall(r"--task (\S+)", measured) == [t for t in CALIBRATION_TASKS if t not in resume_tasks]
    assert re.findall(r"--task (\S+)", resume) == resume_tasks
    assert re.findall(r"--slot (\S+)", measured) == [
        "informed_rot:with_effect", "memkernel_05:with_effect", "memkernel_05:effect_removed"
    ]  # fmt: skip
    assert re.findall(r"--slot (\S+)", resume) == ["informed_rot:with_effect", "memkernel_05:with_effect"]
    runs = Path(env["CALIBRATION_RUNS_DIR"])
    assert {call for call in calls if call.startswith("scan ")} == {
        f"scan {runs / 'rot-calibration-probe-measured'}", f"scan {runs / 'rot-calibration-probe-resume'}"
    }  # fmt: skip


@pytest.mark.parametrize(
    ("changes", "entered", "message"),
    [
        ({"phase": "pilot", "pilot_receipts": None}, None, "the block is the pilot's, not the calibration's"),
        ({"claude_code_version": "2.1.300"}, None, "runs Claude Code 2.1.288, not the block's 2.1.300"),
        ({}, "50", "the limit entered, $50.00, is not the preregistered $25.00"),
        ({"spend_limit_usd": 5}, "5", "exceeds the spend limit $5.00"),
        ({"pilot_receipts": None}, None, "the parameters lack pilot_receipts"),
        ({"pilot_receipts": PILOT_RECEIPTS[0]}, None, "must be a non-empty list of receipts files"),
        ({"pilot_receipts": [*PILOT_RECEIPTS, f"{PILOT_RESULTS}/missing.jsonl"]}, None, "missing.jsonl"),
    ],
)
def test_the_rot_calibration_is_refused_before_the_key(
    tmp_path: Path, changes: dict[str, Any], entered: str | None, message: str
) -> None:
    env = _rot_calibration_setup(tmp_path, **changes)
    if entered is not None:
        env["MEASURED_SPEND_LIMIT"] = entered
    completed, calls = _calibrate_rot(env)
    assert completed.returncode != 0 and message in completed.stderr, completed.stderr
    assert "calibrate-rot: refused before any paid session" in completed.stderr
    assert not any(call.startswith("runner") for call in calls)
    assert not Path(env["STUB_CURL_LOG"]).exists()  # the key was never used


def test_no_block_no_rot_calibration(tmp_path: Path) -> None:
    env = _rot_calibration_setup(tmp_path)
    env["ROT_CALIBRATION_PARAMETERS"] = str(tmp_path / "missing.md")
    completed, calls = _calibrate_rot(env)
    assert completed.returncode != 0 and "calibrate-rot: no parameter block at" in completed.stderr
    assert calls == [] and not Path(env["STUB_CURL_LOG"]).exists()
