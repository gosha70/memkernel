# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Hook telemetry, receipt schema 4, token counting and repetition (specs/memkernel-0-20-context-rescue-evidence,
plan §2, US2).

The stub chain with the exact 0.5 runtime beside the stand-in is in tests/integration/test_lifecycle_runtime_mk05.py.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
from typing import TYPE_CHECKING, Any

import pytest

from tests.unit import _blinding as blinding
from tests.unit._lifecycle_suite import REPO_ROOT, SUITE_DIR, load

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit

runner = load("runner")
records = load("records")
repetition = load("repetition")
count_tokens = load("count_tokens")

STANDIN = "memkernel_fixed_standin"
STANDIN_ARMS = REPO_ROOT / "tests" / "fixtures" / "lc-rot" / "arms"
MK05_COMMIT = "641a508a2289b2d20775e6d149a0bb47678d1621"
FROZEN_SCHEMAS = {  # memkernel-0-20 US2: versions 2 and 3 never change; nor 4 (#216, change 4), as it was at 864f893
    "receipt.schema.v2.json": "0975a340643a20fd2018be65c1d1f6714c25f9a2a8b4817f55be191eca6dbeca",
    "receipt.schema.v3.json": "3940307572d940308869554072465c825948d4140f43c0efa2d63456f1547bc3",
    "receipt.schema.v4.json": "b0e6b10dd40c54c4f60a9086956a111f0caae269193214128fcf21cb723bb762",
}
LC_CORRECT_RUN = SUITE_DIR / "results" / "measured-20261219T031351Z"
V05_RUN = SUITE_DIR / "results" / "measured-20261027T002737Z"


def _cfg(tmp_path: Path, **overrides: Any) -> Any:
    values: dict[str, Any] = {
        "run_root": tmp_path / "runs",
        "run_id": "demo",
        "phase": "demo",
        "model": "stub",
        "code_sha": "c",
        "preregistration_sha256": None,
        "agent_cmd": (sys.executable, str(SUITE_DIR / "stub_agent.py")),
        "memkernel_cmd": "stub-memkernel",
        "memkernel_python": sys.executable,
        "tasks_root": SUITE_DIR / "fixtures" / "demo-tasks",
        "oracles_root": SUITE_DIR / "fixtures" / "demo-oracles",
        "timeout_s": 60.0,
        "hook_command_override": (sys.executable, "-c", "import sys; sys.stdin.read()"),
    }
    values.update(overrides)
    return runner.RunConfig(**values)


# ── the ledger and the hook entries (FR-004) ──────────────────


def test_the_ledger_records_each_hook_runs_time_and_output_size(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.jsonl"
    command = [sys.executable, "-c", "import sys, time; sys.stdin.read(); time.sleep(0.05); print('abcd')"]
    done = subprocess.run(
        [
            sys.executable,
            str(SUITE_DIR / "hook_ledger.py"),
            "--ledger",
            str(ledger),
            "--event",
            "PreCompact",
            "--",
            *command,
        ],  # fmt: skip
        input="{}",
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout == "abcd\n"  # passed through unchanged
    entry = json.loads(ledger.read_text())
    assert entry["event"] == "PreCompact" and entry["exit_status"] == 0
    assert entry["stdout_chars"] == 5 and entry["duration_ms"] >= 50


def _line(ts: str, **event: Any) -> dict[str, Any]:
    return {"ts": ts, "event": {"type": "system", **event}}


def test_session_start_comes_from_the_stream_and_the_other_hooks_from_the_ledger(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    (cfg.run_root / cfg.run_id).mkdir(parents=True)
    block = "## Recovered from MemKernel (session start)\n- a memory"
    lines = [
        _line(
            "2026-12-22T10:00:00.000Z",
            subtype="hook_started",
            hook_id="h1",
            hook_name="SessionStart:startup",
            hook_event="SessionStart",
        ),  # fmt: skip
        _line(
            "2026-12-22T10:00:01.250Z",
            subtype="hook_response",
            hook_id="h1",
            hook_name="SessionStart:startup",
            hook_event="SessionStart",
            stdout=block,
            exit_code=0,
        ),  # fmt: skip
        {"ts": "2026-12-22T10:00:02.000Z", "event": {"type": "assistant"}},
    ]
    ledger = [
        {
            "event": "SessionStart",
            "exit_status": 0,
            "ts": "2026-12-22T10:00:01.200Z",
            "duration_ms": 1,
            "stdout_chars": 9,
        },
        {
            "event": "PreCompact",
            "exit_status": 0,
            "ts": "2026-12-22T10:00:05.000Z",
            "duration_ms": 30,
            "stdout_chars": 0,
        },
    ]
    entries = runner.hook_entries(ledger, lines, cfg)
    assert [(e["event"], e["from"]) for e in entries] == [("SessionStart", "stream"), ("PreCompact", "ledger")]
    start, compact = entries
    digest = hashlib.sha256(block.encode()).hexdigest()
    assert start == {
        "event": "SessionStart",
        "exit_status": 0,
        "ts": "2026-12-22T10:00:01.250Z",
        "duration_ms": 1250,
        "stdout_chars": len(block),
        "from": "stream",
        "source": "startup",
        "block_sha256": digest,
        "tokens": None,
    }
    assert (cfg.run_root / cfg.run_id / runner.HOOK_BLOCKS_DIR / f"{digest}.txt").read_text() == block
    assert compact["tokens"] == runner.TOKENS_NOT_APPLICABLE and compact["duration_ms"] == 30
    # a stream without SessionStart keeps the ledger's, so a run is never left without them
    kept = runner.hook_entries(ledger, [], cfg)
    assert [(e["event"], e["from"]) for e in kept] == [("SessionStart", "ledger"), ("PreCompact", "ledger")]


# ── schemas 4 and 5, the frozen versions and the stand-in rule ───────


def _v4(**overrides: Any) -> dict[str, Any]:
    receipt: dict[str, Any] = json.loads((LC_CORRECT_RUN / "receipts.jsonl").read_text().splitlines()[0])
    receipt.update(
        schema_version=4,
        test_only=False,
        slot=None,
        exclusion=None,
        seed_intention_sha256=None,
        seed_realized_sha256=None,
        repetition=None,
        hooks=[],
    )
    receipt.update(overrides)
    return receipt


def _v5(**overrides: Any) -> dict[str, Any]:
    """A version-5 receipt: _v4's, with cache writes by duration (#216, change 4)."""
    receipt = _v4(schema_version=5)
    receipt["tokens"] = records.token_counts(receipt)
    receipt.update(overrides)
    return receipt


@pytest.mark.parametrize(("name", "digest"), sorted(FROZEN_SCHEMAS.items()))
def test_schema_versions_2_3_and_4_are_frozen(name: str, digest: str) -> None:
    assert hashlib.sha256((SUITE_DIR / name).read_bytes()).hexdigest() == digest


def test_every_committed_receipts_file_is_accepted_at_its_own_version() -> None:
    files = sorted(p for p in SUITE_DIR.rglob("receipts*.jsonl") if "fixtures" not in p.parts)
    # the 0.5 calibration and measured run, lc-correct's two, the #170 pilot's four and its calibration's two
    assert len(files) == 10
    versions = set()
    for path in files:
        for receipt in records.read_receipts(path):
            versions.add(receipt["schema_version"])
            assert records.validate_report_receipt(receipt) == [], (path.name, receipt["chain_id"])
    assert versions == {2, 3, 4}


def test_the_reader_accepts_each_version_only_for_its_phases_and_groups() -> None:
    v2 = json.loads((SUITE_DIR / "calibration" / "receipts-20261024T033046Z.jsonl").read_text().splitlines()[0])
    v3 = json.loads((LC_CORRECT_RUN / "receipts.jsonl").read_text().splitlines()[0])
    assert records.validate_report_receipt(v2) == []
    assert "calibration only" in records.validate_report_receipt({**v2, "phase": "measured"})[0]
    assert any("not in" in e for e in records.validate_report_receipt({**v2, "group": "lc-correct"}))
    assert records.validate_report_receipt(v3) == []
    assert any("not in" in e for e in records.validate_report_receipt({**v3, "group": "lc-rot-compact"}))
    assert records.validate_report_receipt(_v4(group="lc-rot-compact")) == []
    assert records.validate_report_receipt(_v5(group="lc-rot-compact")) == []
    assert any("cache_write" in e for e in records.validate_report_receipt(_v4(tokens=_v5()["tokens"])))
    assert any("cache_write" in e for e in records.validate_report_receipt(_v5(tokens=_v4()["tokens"])))
    assert "not one of [2, 3, 4, 5]" in records.validate_report_receipt({**v3, "schema_version": 6})[0]


def test_the_runner_writes_version_5_only() -> None:
    assert records.SCHEMA_VERSION == 5
    assert records.validate_receipt(_v5()) == []
    v3 = json.loads((LC_CORRECT_RUN / "receipts.jsonl").read_text().splitlines()[0])
    assert any("not in [5]" in e for e in records.validate_receipt(v3))
    assert any("not in [5]" in e for e in records.validate_receipt(_v4()))


def test_every_committed_receipt_reads_its_one_cache_write_as_5_minute_writes() -> None:
    """#216, change 4: a committed receipt before version 5 has its one cache_write count read as 5-minute writes, and
    a version-5 receipt is read as it is; no token is gained or lost."""
    files = sorted(p for p in SUITE_DIR.rglob("receipts*.jsonl") if "fixtures" not in p.parts)
    for path in files:
        for receipt in records.read_receipts(path):
            counts, tokens = records.token_counts(receipt), receipt["tokens"]
            if receipt["schema_version"] < 5:
                assert counts["cache_write_5m"] == tokens["cache_write"] and counts["cache_write_1h"] == 0
            else:
                assert counts == tokens
            assert sum(counts.values()) == sum(tokens.values()), (path.name, receipt["chain_id"])


def test_a_test_only_receipt_validates_only_as_a_demo_receipt_and_no_report_accepts_it() -> None:
    standin = _v5(arm=STANDIN, test_only=True, phase="demo")
    assert records.validate_receipt(standin) == []
    assert any("not in ['demo']" in e for e in records.validate_receipt({**standin, "phase": "measured"}))
    assert any("not in ['demo']" in e for e in records.validate_receipt({**standin, "phase": "calibration"}))
    assert any("not in" in e for e in records.validate_receipt({**standin, "arm": "memkernel"}))
    assert any("not in" in e for e in records.validate_receipt({**standin, "test_only": False}))  # arm not listed
    assert any(STANDIN in e for e in records.validate_receipt(_v5(test_only=True, arm="memkernel", phase="demo")))
    assert "no report accepts" in records.validate_report_receipt(standin)[0]


# ── reproduction of the published results ─────────────────────


def _run(*args: str, cwd: Path = SUITE_DIR) -> str:
    done = subprocess.run([sys.executable, *args], cwd=cwd, capture_output=True, text=True, check=True)
    return done.stdout


def test_the_published_lc_correct_report_regenerates_byte_for_byte() -> None:
    generated = _run(
        "report.py",
        "--receipts", str(LC_CORRECT_RUN / "receipts.jsonl"),
        "--params", str(LC_CORRECT_RUN / "report-params.json"),
        "--preregistration", str(SUITE_DIR / "lc-correct" / "preregistration.md"),
    )  # fmt: skip
    assert generated == (LC_CORRECT_RUN / "report.md").read_text(encoding="utf-8")


def test_the_lc_correct_calibration_qualifies_to_its_committed_calibrated_json(tmp_path: Path) -> None:
    calibration = SUITE_DIR / "lc-correct" / "calibration"
    out = tmp_path / "calibrated.json"
    _run("qualify.py", "--receipts", str(calibration / "receipts-20261217T215137Z.jsonl"), "--runs", "3",
         "--out", str(out))  # fmt: skip
    assert out.read_bytes() == (calibration / "calibrated.json").read_bytes()


def test_the_published_0_5_report_regenerates_byte_for_byte_with_its_frozen_report_py(tmp_path: Path) -> None:
    """The procedure report-0.5.0.md gives: report.py as frozen at 641a508 (CI checks out the full history)."""
    archive = subprocess.run(
        ["git", "archive", f"{MK05_COMMIT}:eval/lifecycle-suite"], cwd=REPO_ROOT, capture_output=True, check=True
    ).stdout
    frozen = tmp_path / "frozen"
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(frozen, filter="data")
    generated = _run(
        str(frozen / "report.py"),
        "--receipts", str(V05_RUN / "receipts.jsonl"),
        "--receipts", str(SUITE_DIR / "calibration" / "receipts-20261024T033046Z.jsonl"),
        "--params", str(V05_RUN / "report-params.json"),
        "--preregistration", str(SUITE_DIR / "preregistration.md"),
    )  # fmt: skip
    expected = (SUITE_DIR / "report-0.5.0.md").read_text(encoding="utf-8")
    assert generated + "\n" + (V05_RUN / "disclosures.md").read_text(encoding="utf-8") == expected


# ── repetition (FR-005) ───────────────────────────────────────


def _log(time: str, origin: str, refs: list[str], session: str = "", run: str = "", block: str = "") -> dict[str, Any]:
    record: dict[str, Any] = {"time": time, "origin": origin, "session_id": session, "run_id": run, "ref_ids": refs}
    if block:
        record["block"] = block
    return record


def test_repetition_counts_one_sessions_repeats_before_and_after_its_compaction() -> None:
    log = [
        _log("2026-12-22T10:00:01+00:00", "hook", ["a", "b"], session="S", block="session_start"),
        _log("2026-12-22T10:00:02+00:00", "tool", ["a", "c"], run="R"),
        _log("2026-12-22T10:00:03+00:00", "tool", ["a"], run="OTHER"),  # another session's server
        _log("2026-12-22T10:00:04+00:00", "hook", ["a"], session="OTHER-SESSION", block="session_start"),
        _log("2026-12-22T10:00:05+00:00", "tool", ["z"]),  # no session, no run id: cannot be placed
        _log("2026-12-22T10:00:20+00:00", "hook", ["b", "b"], session="S", block="compact_recovery"),
        _log("2026-12-22T10:00:21+00:00", "tool", ["b"], run="R"),
    ]
    counts = repetition.count(log, "S", "R", ["2026-12-22T10:00:10.000Z"])
    assert counts["log_lines"] == 4 and counts["unmatched_lines"] == 1
    assert counts["before_compaction"] == {
        "shown": 4,
        "distinct": 3,
        "repeated": 1,  # a: by the hook block and by a recall
        "by_block": {"hook:session_start": {"shown": 2, "repeated": 0}, "mcp:recall": {"shown": 2, "repeated": 0}},
    }
    assert counts["after_compaction"] == {
        "shown": 3,
        "distinct": 1,
        "repeated": 1,
        "by_block": {"hook:compact_recovery": {"shown": 2, "repeated": 1}, "mcp:recall": {"shown": 1, "repeated": 0}},
    }
    without = repetition.count(log, "S", "R", [])
    assert without["after_compaction"] is None and without["before_compaction"]["shown"] == 7


def test_no_recall_log_is_ever_under_the_committed_results() -> None:
    assert not list((SUITE_DIR / "results").rglob("recall.jsonl"))


# ── token counting (FR-004, D10 (d)) ──────────────────────────


def test_count_tokens_counts_each_block_once_per_model_with_the_documented_request(tmp_path: Path) -> None:
    blocks = tmp_path / count_tokens.BLOCKS_DIR
    blocks.mkdir()
    for text in ("first block", "second"):
        (blocks / f"{hashlib.sha256(text.encode()).hexdigest()}.txt").write_text(text)
    calls: list[tuple[str, dict[str, str], dict[str, Any]]] = []

    def fake(url: str, headers: dict[str, str], body: bytes) -> dict[str, Any]:
        sent = json.loads(body)
        calls.append((url, headers, sent))
        return {"input_tokens": len(sent["messages"][0]["content"])}

    assert count_tokens.count_run(tmp_path, "claude-sonnet-5-5", "k", fake) == 2
    url, headers, sent = calls[0]
    assert url == "https://api.anthropic.com/v1/messages/count_tokens"
    assert headers == {"x-api-key": "k", "anthropic-version": "2026-10-21", "content-type": "application/json"}
    assert sent["model"] == "claude-sonnet-5-5" and sent["messages"][0]["role"] == "user"
    counted = [json.loads(line) for line in (tmp_path / count_tokens.TOKENS_FILE).read_text().splitlines()]
    assert {c["input_tokens"] for c in counted} == {len("first block"), len("second")}
    assert count_tokens.count_run(tmp_path, "claude-sonnet-5-5", "k", fake) == 0  # already counted
    assert len(calls) == 2
    with pytest.raises(ValueError, match="no input_tokens"):
        count_tokens.count_run(tmp_path, "another-model", "k", lambda url, headers, body: {"error": "x"})


def test_count_tokens_needs_the_api_key_and_a_run_with_blocks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert count_tokens.main(["--run", str(tmp_path), "--model", "m"]) == 2
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert count_tokens.main(["--run", str(tmp_path), "--model", "m"]) == 2  # no hook-blocks/


# ── the opaque run id and blinding (FR-005) ───────────────────


def test_the_run_id_is_opaque_its_mapping_is_the_chains_and_nothing_the_agent_reads_names_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = blinding.spy_on_steps(runner, monkeypatch)
    monkeypatch.setattr(runner, "_inside_checkout", lambda path: False)
    standin = runner.Runtime("standin", sys.executable, REPO_ROOT / "templates" / "hooks")
    cfg = _cfg(tmp_path, runtimes={"standin": standin})
    (tmp_path / "runs").mkdir()
    receipts_path = runner.run(cfg, ["demo-retain"], [STANDIN], runs=1, arms_dir=STANDIN_ARMS)
    receipts = [json.loads(line) for line in receipts_path.read_text().splitlines()]
    assert receipts and all(r["test_only"] and records.validate_receipt(r) == [] for r in receipts)
    assert all(r["repetition"] is not None for r in receipts)  # the stand-in has the recall log on
    chain = receipts_path.parent / f"demo-retain.{STANDIN}.r0"
    mapping = [json.loads(line) for line in (chain / runner.RUN_IDS_FILE).read_text().splitlines()]
    assert [m["position"] for m in mapping] == [0, 1]
    for position, entry in enumerate(mapping):
        session = chain / f"s{position}"
        server = json.loads((session / "mcp.json").read_text())["mcpServers"]["memkernel"]
        assert re.fullmatch(r"[0-9a-f]{32}", server["env"]["MEMKERNEL_RUN_ID"])
        assert server["env"]["MEMKERNEL_RUN_ID"] == entry["run_id"]
        assert (session / runner.STREAM_FILE).is_file() and (session / runner.LEDGER_FILE).is_file()
        blinding.assert_blind(session, blinding.forbidden("demo-retain", STANDIN), seen)


@pytest.mark.parametrize(
    ("root", "blind"),
    [("/opt/mk05", False), ("/opt/rt-a", True), ("/opt/memkernel_05-runtime", False), ("/opt/rt-0.10.0", False)],
)
def test_the_blinding_check_catches_a_runtime_folder_named_for_its_version_or_arm(
    tmp_path: Path, root: str, blind: bool
) -> None:
    """plan.md §1 (the #170 pilot's /opt/mk05): the settings name each hook with its runtime's paths and /compact
    prints them, so a runtime folder named for its version or arm is a leak; run.sh demo runs this check on the image's
    wiring (runner.mk05_demo)."""
    check = load("blinding")
    hook = f"{root}/venv/bin/python -I {root}/hooks/pre-compact.py"
    settings = {"hooks": {"PreCompact": [{"hooks": [{"type": "command", "command": hook}]}]}}
    (tmp_path / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    found = check.leaks(tmp_path, check.forbidden("demo-compact", "memkernel_05"))
    assert (found == []) is blind, found
    assert all(where.split(" in ")[1].startswith("settings.json") for where in found)


def test_the_blinding_words_include_every_pinned_arms_version_and_commits(tmp_path: Path) -> None:
    """An arm added later (memkernel_fixed, with 0.10.0's wheel and the v0.10.0 hooks) is covered from its pin."""
    check = load("blinding")
    words = check.forbidden("demo-compact", "memkernel_05")
    assert {"0.5.0rc1", "641a508a2289b2d20775e6d149a0bb47678d1621", "641a508"} <= set(words)
    arm = tmp_path / "memkernel_later"
    arm.mkdir()
    pin = {"version": "9.9.9", "source": {"kind": "wheel"}, "hooks": {"ref": "abcdef1234567890"}}
    (arm / "config.frozen.json").write_text(json.dumps({"pin": pin}), encoding="utf-8")
    assert check.pin_words(tmp_path) == ["9.9.9", "abcdef1234567890", "abcdef1"]
    assert {"9.9.9", "abcdef1"} <= set(check.forbidden("t", "a", tmp_path))
    with pytest.raises(ValueError, match="no pinned arm"):
        check.forbidden("t", "a", tmp_path / "empty")


def test_the_blinding_check_reports_a_session_with_no_wiring(tmp_path: Path) -> None:
    check = load("blinding")
    assert check.leaks(tmp_path, ["anything"]) == [f"{tmp_path}: no mcp.json or settings.json, so no wiring to check"]


def test_the_blinding_check_reads_a_links_target_and_reports_an_unreadable_file(tmp_path: Path) -> None:
    check = load("blinding")
    (tmp_path / "mcp.json").write_text("{}", encoding="utf-8")
    (tmp_path / "runtime").symlink_to("/opt/mk05/venv")  # dangling here: only its target text is read
    found = check.leaks(tmp_path, check.forbidden("demo-compact", "memkernel_05"))
    assert len(found) == 1 and found[0].startswith("'mk05' in runtime: …/opt/mk05/venv…"), found
    (tmp_path / "runtime").unlink()
    if os.geteuid() != 0:  # root reads a file whatever its mode
        locked = tmp_path / "locked.txt"
        locked.write_text("x", encoding="utf-8")
        locked.chmod(0)
        assert check.leaks(tmp_path, ["anything"]) == ["locked.txt: not read (Permission denied)"]
