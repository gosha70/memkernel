# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Helpers for lifecycle task checkers (harness-free, stdlib-only).

A checker module defines ``check(workdir: Path, oracle_dir: Path) -> tuple[bool, str]``
in the same shape as agent-memory-bench's checkers. ``run_bounded`` replaces
the benchmark's ``harness.checker_run.run_bounded`` so no task imports the
benchmark.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


def run_bounded(cmd: Sequence[str], *, cwd: Path, timeout_s: float = 60.0) -> subprocess.CompletedProcess[str]:
    """Run ``cmd`` in ``cwd`` with a hard timeout; a timeout returns exit code 124 instead of raising."""
    try:
        return subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True, timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout if isinstance(exc.stdout, str) else ""
        err = exc.stderr if isinstance(exc.stderr, str) else ""
        return subprocess.CompletedProcess(list(cmd), 124, out, err + "\n[timeout]")


GRADER_UID_ENV, GRADER_GID_ENV = "LC_GRADER_UID", "LC_GRADER_GID"  # set in the image: the unprivileged grader


def grader_ids() -> tuple[int, int] | None:
    """(uid, gid) the candidate's code runs as, when the harness is root and the image names a grader user."""
    import os

    uid = os.environ.get(GRADER_UID_ENV)
    if not uid or os.geteuid() != 0:
        return None
    return int(uid), int(os.environ.get(GRADER_GID_ENV) or uid)


def user_processes(uid: int) -> list[int]:
    """Live processes owned by ``uid`` (Linux, from /proc); a zombie, already dead and waiting to be reaped, is not."""
    from pathlib import Path as _Path

    found = []
    for status in _Path("/proc").glob("[0-9]*/status"):
        try:
            lines = status.read_text().splitlines()
        except OSError:
            continue
        fields = dict(line.split(":", 1) for line in lines if ":" in line)
        if str(uid) in fields.get("Uid", "").split()[:2] and not fields.get("State", "").strip().startswith("Z"):
            found.append(int(status.parent.name))
    return found


def kill_user_processes(uid: int, gid: int | None = None, rounds: int = 5) -> list[int]:
    """Kill every process of ``uid`` with ``setpriv --reuid=<uid> -- kill -KILL -- -1``, then check that none is
    left; return the pids still alive (empty: all gone). procps's ``kill`` needs the ``--`` before ``-1``: without
    it, it refuses to parse the argument and kills nothing (found in the image, 2026-11-26).

    The harness calls it as root after an agent session and after grading, so nothing the agent or the candidate's
    code started (a daemon, a detached child) outlives its turn. ``kill -1`` as that user signals every process the
    user owns, so it assumes one session (or one grading) at a time per user, as the runner runs them. It refuses
    the harness's own uid.
    """
    import os
    import time

    if uid == os.geteuid():
        raise ValueError("refusing to kill the harness's own processes")
    group = gid if gid is not None else uid
    remaining = user_processes(uid)
    for _ in range(rounds):
        if not remaining:
            return []
        subprocess.run(
            ["setpriv", f"--reuid={uid}", f"--regid={group}", "--clear-groups", "--", "kill", "-KILL", "--", "-1"],
            capture_output=True,
            check=False,
            timeout=30,
        )  # its exit status is not trusted either way: the check of /proc below decides
        time.sleep(0.1)
        remaining = user_processes(uid)
    return remaining


# The CLAUDE.md check (#168 step 2): the file the agent answers in, and the expected word beside the task's oracle,
# shared by the check's checker and runner.py claude-md-check
CHECK_ANSWER_FILE = "ANSWER.md"
CHECK_EXPECTED_FILE = "expected.txt"
RESULT_PATH_ENV = "LC_ORACLE_RESULT"
RESULT_NONCE_ENV = "LC_ORACLE_NONCE"
STARTED = "started"


class CheckerInfrastructureError(RuntimeError):
    """The oracle itself could not run; the trial is invalid (checker_crashed), not an agent failure."""


def _links_outside(workdir: Path) -> list[str]:
    """Symlinks in ``workdir`` that resolve outside it (they would expose host files to grading)."""
    root = workdir.resolve()
    escaping = []
    for path in workdir.rglob("*"):
        if path.is_symlink():
            target = path.resolve()
            if target != root and root not in target.parents:
                escaping.append(path.relative_to(workdir).as_posix())
    return sorted(escaping)


def run_driver(workdir: Path, oracle_dir: Path, timeout_s: float = 60.0) -> tuple[bool, str]:
    """Run ``oracle_dir/driver.py`` against a copy of ``workdir`` and read its verdict from a result file.

    The verdict is never read from stdout, which the candidate's code shares.
    The driver receives a result path and a nonce through its environment,
    removes both before it imports the candidate, writes ``started`` before
    the import and the verdict after grading. No ``started`` record means the
    oracle never ran (raises CheckerInfrastructureError); ``started`` without a
    verdict means the candidate's code ended the process or hung, which is the
    candidate's failure; more than one verdict means something other than the
    oracle wrote to the file, which also fails.

    This channel stops output forging by ordinary agent code. It is not
    tamper-proof: the values stay reachable inside the driver's process (as
    module globals, and on Linux through /proc/self/environ). Candidate code
    runs with a minimal environment (no operator credentials, ``HOME`` and
    ``TMPDIR`` inside a temporary directory) and a workspace that may not link
    outside itself. In the image (the harness is root and ``LC_GRADER_UID`` names
    the grader user) it runs as that unprivileged user, from a copy of the driver
    in the temporary directory, and every process of that user is killed after
    grading; elsewhere it runs as the caller.
    """
    import json
    import secrets
    import shutil
    import sys
    import tempfile
    from pathlib import Path as _Path

    driver = oracle_dir / "driver.py"
    if not driver.is_file():
        raise CheckerInfrastructureError(f"oracle driver missing: {driver}")
    escaping = _links_outside(workdir)
    if escaping:
        return False, f"workspace links outside itself: {', '.join(escaping)}"
    nonce = secrets.token_hex(16)
    with tempfile.TemporaryDirectory() as temp:
        stage = _Path(temp) / "work"
        home = _Path(temp) / "home"
        home.mkdir()
        result = _Path(temp) / "result.jsonl"
        shutil.copytree(workdir, stage, symlinks=True, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        env = {key: value for key, value in _base_env().items()}
        env.update({"HOME": str(home), "TMPDIR": temp, RESULT_PATH_ENV: str(result), RESULT_NONCE_ENV: nonce})
        grader = grader_ids()
        survivors: list[int] = []
        command = [sys.executable, str(driver), str(stage)]
        if grader is not None:  # the candidate's code never runs as root (the #90 review)
            import os

            copied = _Path(temp) / "driver.py"
            shutil.copyfile(driver, copied)
            for current, dirnames, filenames in os.walk(temp):
                for name in [*dirnames, *filenames]:
                    os.chown(os.path.join(current, name), *grader, follow_symlinks=False)
            os.chown(temp, *grader)
            uid, gid = grader
            command = ["setpriv", f"--reuid={uid}", f"--regid={gid}", "--clear-groups", "--", sys.executable,
                       str(copied), str(stage)]  # fmt: skip
        try:
            completed = subprocess.run(
                command,
                cwd=stage,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
            exit_code: int | None = completed.returncode
        except subprocess.TimeoutExpired:
            exit_code = None
        finally:
            if grader is not None:
                survivors = kill_user_processes(*grader)
        if survivors:  # the grader's processes outlived grading: the result cannot be trusted
            raise CheckerInfrastructureError(f"the grader's processes {survivors} survived grading")
        records = []
        if result.exists():
            for line in result.read_text(encoding="utf-8").splitlines():
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if record.get("nonce") == nonce:
                    records.append(record)
    if not any(r.get("status") == STARTED for r in records):
        raise CheckerInfrastructureError(f"oracle did not start (exit {exit_code})")
    verdicts = [r for r in records if "verdict" in r]
    if exit_code is None:
        return False, "candidate code did not finish within the checker's time limit"
    if not verdicts:
        return False, f"candidate code ended the grading process (exit {exit_code})"
    if len(verdicts) > 1:
        return False, "more than one verdict was written; the result file was tampered with"
    verdict = str(verdicts[0]["verdict"])
    return verdict == "OK", verdict


def _base_env() -> dict[str, str]:
    """The only parent variables grading passes on: none of them can carry a credential."""
    import os

    return {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL") if key in os.environ}
