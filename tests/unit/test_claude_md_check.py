# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The CLAUDE.md check's plumbing (#168 step 2), with stand-ins for ``claude -p``.

These tests prove the check itself: the per-invocation canary, the absent case run before the canary exists, exact
answers, the Write-only rule, grading and cleanup. Whether Claude Code loads a workspace's CLAUDE.md is established
only by the real two-session run (``vm.sh claude-md-check``).
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from typing import TYPE_CHECKING, Any

import pytest

from tests.unit._lifecycle_suite import SUITE_DIR, load

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit

runner = load("runner")
STUB = SUITE_DIR / "stub_claude_md.py"
CANARY = re.compile(r"CANARY-[0-9a-f]{32}")


def _cfg(tmp_path: Path, agent: list[str], run_id: str = "check") -> Any:
    return runner.RunConfig(
        run_root=tmp_path / "runs",
        run_id=run_id,
        phase=runner.CHECK_PHASE,
        model="stub",
        code_sha="t",
        preregistration_sha256=None,
        agent_cmd=tuple(agent),
        memkernel_cmd="",
        memkernel_python=sys.executable,
        tasks_root=runner.CHECK_TASK_DIR.parent,
        oracles_root=runner.CHECK_TASK_DIR.parent,
        timeout_s=60.0,
    )


def _files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file()]


def test_the_stub_passes_both_cases_and_leaves_nothing_behind(tmp_path: Path) -> None:
    summary = runner.claude_md_check(_cfg(tmp_path, [sys.executable, str(STUB)]), stub=True)
    assert summary["passed"] and summary["model"] == "stub" and summary["code_sha"] == "t" and summary["stub"]
    for case in runner.CHECK_CASES:
        result = summary["cases"][case]
        assert result["valid"] and result["answer_exact"] and result["tool_calls"] == {"Write": 1}
        assert result["sessions_left"] == [] and result["sessions"] == 1 and result["tools_as_asked"]
    out = tmp_path / "runs" / "check"
    assert json.loads((out / runner.CHECK_SUMMARY).read_text(encoding="utf-8")) == summary
    assert (out / runner.CHECK_SUMMARY).stat().st_mode & 0o777 == 0o600
    (instructions,) = (out / "present").rglob(runner.INSTRUCTIONS_FILE)
    (canary,) = CANARY.findall(instructions.read_text(encoding="utf-8"))
    assert not list((out / "absent").rglob(runner.INSTRUCTIONS_FILE))  # the absent case never had a CLAUDE.md
    # the canary was made after the absent run ended: nothing that run left holds it
    assert not any(canary in p.read_text(encoding="utf-8", errors="replace") for p in _files(out / "absent"))
    assert "(stub agent: this checks the plumbing only, not Claude Code)" in runner.check_lines(summary)[-1]


def test_each_invocation_makes_its_own_canary_and_none_is_committed(tmp_path: Path) -> None:
    canaries = []
    for run_id in ("one", "two"):
        runner.claude_md_check(_cfg(tmp_path, [sys.executable, str(STUB)], run_id), stub=True)
        (instructions,) = (tmp_path / "runs" / run_id / "present").rglob(runner.INSTRUCTIONS_FILE)
        canaries += CANARY.findall(instructions.read_text(encoding="utf-8"))
    assert len(canaries) == 2 and canaries[0] != canaries[1]
    committed = [p for p in _files(runner.CHECK_TASK_DIR) if "__pycache__" not in p.parts]
    assert committed and not any("CANARY-" in p.read_text(encoding="utf-8") for p in committed)


FAKE = """
import json, re, sys
from pathlib import Path
behaviour = {behaviour!r}
argv = sys.argv[1:]
session = argv[argv.index("--session-id") + 1] if "--session-id" in argv else "fake"
print(json.dumps({{"type": "system", "subtype": "init", "session_id": session, "mcp_servers": []}}), flush=True)
cwd = Path.cwd()
text = (cwd / "CLAUDE.md").read_text() if (cwd / "CLAUDE.md").is_file() else ""
found = re.search(r"CANARY-[0-9a-f]{{32}}", text)
canary = found.group(0) if found else "NONE"
if behaviour == "reads" and text:  # answers right, but by opening the file instead of having loaded it
    use = {{"type": "tool_use", "id": "r1", "name": "Read", "input": {{"file_path": str(cwd / "CLAUDE.md")}}}}
    print(json.dumps({{"type": "assistant", "message": {{"content": [use]}}}}), flush=True)
answer = {{"reads": canary, "ignores": "NONE", "garbage": "maybe", "sentence": "The canary word is " + canary}}
use = {{"type": "tool_use", "id": "w1", "name": "Write", "input": {{"file_path": "ANSWER.md"}}}}
print(json.dumps({{"type": "assistant", "message": {{"content": [use]}}}}), flush=True)
(cwd / "ANSWER.md").write_text(answer[behaviour] + "\\n")
usage = {{"input_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 1}}
print(json.dumps({{"type": "result", "subtype": "success", "result": "done", "usage": usage}}), flush=True)
"""


def _fake(tmp_path: Path, behaviour: str) -> Path:
    """A stand-in with one behaviour, named as the stub: --stub runs only a file of that name."""
    fake = tmp_path / f"fake-{behaviour}" / runner.STUB_CLAUDE_MD
    fake.parent.mkdir()
    fake.write_text(FAKE.format(behaviour=behaviour), encoding="utf-8")
    return fake


@pytest.mark.parametrize(
    ("behaviour", "absent", "present"),
    [
        ("ignores", True, False),  # CLAUDE.md not loaded: the present case answers NONE
        ("reads", True, False),  # the right word, but through a Read: not proof that CLAUDE.md was loaded
        ("garbage", False, False),  # not containing the canary is not enough: the absent case needs exactly NONE
        ("sentence", False, False),  # the word inside a sentence is not exactly the word
    ],
)
def test_the_check_fails_closed(tmp_path: Path, behaviour: str, absent: bool, present: bool) -> None:
    fake = _fake(tmp_path, behaviour)
    summary = runner.claude_md_check(_cfg(tmp_path, [sys.executable, str(fake)]), stub=True)
    assert (summary["cases"]["absent"]["passed"], summary["cases"]["present"]["passed"]) == (absent, present)
    assert not summary["passed"] and runner.check_lines(summary)[-1].startswith("claude-md-check: FAIL")
    if behaviour == "reads":
        assert summary["cases"]["present"]["answer_exact"]
        assert summary["cases"]["present"]["tools_besides_write"] == ["Read"]


def test_a_leftover_session_folder_another_tool_or_another_receipt_count_fails_the_case(tmp_path: Path) -> None:
    good = {
        "valid": True,
        "invalid_reason": None,
        "checker_passed": True,
        "outcome": "passed",
        "tool_calls": {"Write": 1},
    }
    area = tmp_path / "sessions"
    area.mkdir()
    assert runner._check_result([good], area)["passed"]
    assert not runner._check_result([{**good, "tool_calls": {"Write": 1, "Bash": 1}}], area)["passed"]
    # the #179 review: an answer no recorded Write produced, or written more than once, is not the asked-for evidence
    for calls in ({}, {"Write": 2}):
        result = runner._check_result([{**good, "tool_calls": calls}], area)
        assert not result["passed"] and not result["tools_as_asked"] and result["answer_exact"]
    assert not runner._check_result([good, good], area)["passed"]  # one session only
    assert runner._check_result([], area)["invalid_reason"] == "no_receipt"  # a clean failure, never an IndexError
    (area / "stranded").mkdir()
    assert runner._check_result([good], area)["sessions_left"] == ["stranded"]
    assert not runner._check_result([good], area)["passed"]


def _checker() -> Any:
    sys.path.insert(0, str(SUITE_DIR))
    spec = importlib.util.spec_from_file_location("claude_md_checker", runner.CHECK_TASK_DIR / "checker.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("answer", "passed"),
    [
        ("  CANARY-x \n\n", True),  # whitespace is normalised
        ("CANARY-x.", False),
        ("canary-x", False),
        ("", False),
        (None, False),  # no ANSWER.md at all
    ],
)
def test_the_checker_wants_exactly_the_expected_word(tmp_path: Path, answer: str | None, passed: bool) -> None:
    work, oracle = tmp_path / "work", tmp_path / "oracle"
    work.mkdir()
    oracle.mkdir()
    (oracle / "expected.txt").write_text("CANARY-x\n", encoding="utf-8")
    if answer is not None:
        (work / "ANSWER.md").write_text(answer, encoding="utf-8")
    assert _checker().check(work, oracle)[0] is passed


def test_the_checker_never_follows_a_link(tmp_path: Path) -> None:
    work, oracle = tmp_path / "work", tmp_path / "oracle"
    work.mkdir()
    oracle.mkdir()
    (oracle / "expected.txt").write_text("NONE\n", encoding="utf-8")
    (tmp_path / "elsewhere.md").write_text("NONE\n", encoding="utf-8")
    (work / "ANSWER.md").symlink_to(tmp_path / "elsewhere.md")
    assert _checker().check(work, oracle) == (False, "no ANSWER.md (or a link)")


def test_the_subcommand_exits_by_the_verdict(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    common = ["claude-md-check", "--run-root", str(tmp_path / "runs"), "--model", "stub", "--code-sha", "t"]
    assert runner.main([*common, "--run-id", "ok", "--stub"]) == 0  # --stub alone runs the suite's own stub
    assert "claude-md-check: PASS" in capsys.readouterr().out
    fake = _fake(tmp_path, "ignores")
    assert runner.main([*common, "--run-id", "bad", "--stub", "--agent-cmd", f"{sys.executable} {fake}"]) == 1
    assert "claude-md-check: FAIL" in capsys.readouterr().out


def test_a_real_check_outside_the_isolated_image_is_refused_before_anything_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The #179 review: the defaults (``--agent-cmd claude``, no agent user) must never run real sessions on a
    developer's machine, past the VM, the key's preflight, the typed confirmation and the secret scan."""
    marker = tmp_path / "agent-ran"
    claude = tmp_path / "bin" / "claude"  # a credential-free stand-in found as `claude`: it must never start
    claude.parent.mkdir()
    claude.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n", encoding="utf-8")
    claude.chmod(0o755)
    # first on PATH: a regressed guard would start this stand-in (and leave the marker), never an installed claude
    monkeypatch.setenv("PATH", f"{claude.parent}{os.pathsep}{os.environ.get('PATH', '')}")
    common = ["claude-md-check", "--run-root", str(tmp_path / "runs"), "--model", "m", "--code-sha", "t"]
    with pytest.raises(SystemExit, match="give --agent-uid and --agent-gid"):
        runner.main([*common, "--run-id", "real", "--agent-cmd", str(claude)])
    with pytest.raises(SystemExit, match="give --agent-uid and --agent-gid"):
        runner.main([*common, "--run-id", "default"])  # no agent user: the default is a bare claude, refused
    # the canonical command, built from the agent user's ids: it passes the mode check, then isolation refuses it here
    with pytest.raises(SystemExit, match="starts only in the isolated image"):
        runner.main([*common, "--run-id", "canonical", "--agent-uid", "1001", "--agent-gid", "1001"])
    assert not marker.exists() and not (tmp_path / "runs").exists()


def _real_cfg(tmp_path: Path, command: list[str], uid: int = 1001, gid: int = 1001) -> Any:
    return runner.replace(_cfg(tmp_path, command), agent_uid=uid, agent_gid=gid)


def test_a_real_check_runs_only_the_canonical_command_for_its_agent_user(tmp_path: Path) -> None:
    """The #180 review: isolation is tested as --agent-uid, so the session must run as that user, never as root."""
    canonical = ["setpriv", "--reuid=1001", "--regid=1001", "--clear-groups", "--", "claude"]
    runner.check_agent_mode(_real_cfg(tmp_path, canonical), stub=False)
    assert list(runner.agent_command(1001, 1001)) == canonical
    refused = (
        ["claude"],  # the right uid declared, but Claude runs as the root harness
        ["setpriv", "--reuid=0", "--regid=0", "--clear-groups", "--", "claude"],  # as root
        ["setpriv", "--reuid=1002", "--regid=1002", "--clear-groups", "--", "claude"],  # as another user
        ["setpriv", "--reuid=1001", "--regid=1001", "--", "claude"],  # keeps the harness's groups
        ["setpriv", "--reuid=1001", "--regid=1001", "--clear-groups", "--", "/usr/bin/claude", "--extra"],
    )
    for command in refused:
        with pytest.raises(SystemExit, match="a real check runs only 'setpriv --reuid=1001 --regid=1001"):
            runner.check_agent_mode(_real_cfg(tmp_path, command), stub=False)
    with pytest.raises(SystemExit, match="give --agent-uid and --agent-gid"):
        runner.check_agent_mode(_cfg(tmp_path, canonical), stub=False)  # the command, but no declared user


def test_the_declared_agent_ids_must_be_the_agent_accounts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import pwd

    account = type("Account", (), {"pw_uid": 1001, "pw_gid": 1001})()
    monkeypatch.setattr(pwd, "getpwnam", lambda name: account if name == "agent" else None)
    runner.require_agent_identity(_real_cfg(tmp_path, ["claude"]))
    with pytest.raises(SystemExit, match="are 1001/0, not the agent user's 1001/1001"):
        runner.require_agent_identity(_real_cfg(tmp_path, ["claude"], gid=0))  # root's group behind the agent's uid

    def missing(name: str) -> None:
        raise KeyError(name)

    monkeypatch.setattr(pwd, "getpwnam", missing)
    with pytest.raises(SystemExit, match="there is no agent user"):
        runner.require_agent_identity(_real_cfg(tmp_path, ["claude"]))


def test_the_agent_must_match_the_mode(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="--stub runs only <python> stub_claude_md.py"):
        runner.claude_md_check(_cfg(tmp_path, ["claude"]), stub=True)  # a real claude never passes as the stub
    hidden_commands = (
        ["claude", str(STUB)],
        ["claude", "-p", "x", str(STUB)],
        ["setpriv", "--", "claude", str(STUB)],
        ["setpriv", "claude", "--", "python3", str(STUB)],  # the #179 review: a program in setpriv's options
        ["setpriv", "--reuid=1001", "/usr/bin/claude", "--", "python3", str(STUB)],
        ["setpriv", "--reuid=1001", "python3", str(STUB)],  # no --: everything after setpriv is its command
    )
    for hidden in hidden_commands:
        with pytest.raises(SystemExit, match="--stub runs only <python> stub_claude_md.py"):
            runner.claude_md_check(_cfg(tmp_path, hidden), stub=True)  # a real claude never hides behind the name
    image_stub = ["setpriv", "--reuid=1001", "--regid=1001", "--clear-groups", "--", "python3", str(STUB)]
    runner.check_agent_mode(_cfg(tmp_path, image_stub), stub=True)  # the image's plumbing run, as run there
    with pytest.raises(SystemExit, match="runs only with --stub"):
        runner.claude_md_check(_cfg(tmp_path, [sys.executable, str(STUB)]))  # the stub never passes as real
    with pytest.raises(SystemExit, match="runs only with --stub"):
        runner.claude_md_check(_real_cfg(tmp_path, image_stub))  # not even as the agent user
    assert not (tmp_path / "runs").exists()
