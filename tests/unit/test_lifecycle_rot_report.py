# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The context-rot groups' estimate and report (specs/memkernel-0-20-context-rescue-evidence plan §4, US4): G1's
pricing method with its refusals, and the report's primary table, group tables, exclusions, hook table and repetition
table. The end-to-end stub run with both memkernel runtimes is in tests/integration/test_lifecycle_runtime_mk05.py.
"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from typing import TYPE_CHECKING, Any

import pytest

from tests.unit._lifecycle_suite import REPO_ROOT, load
from tests.unit.test_lifecycle_rot import FIXTURE_IDS, _run

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit

estimate = load("estimate")
report = load("report")
records = load("records")
rot = load("rot")

FIXED, BASE, INFORMED = "memkernel_fixed", "memkernel_05", "informed_rot"
WE, ER = "with_effect", "effect_removed"
PRICES_2026_10_26 = {"input": 2.0, "cache_write": 2.5, "cache_read": 0.1, "output": 10.0}  # 0.5's preregistration
UNIT_PRICES = {"input": 1.0, "cache_write_5m": 1.0, "cache_write_1h": 1.0, "cache_read": 1.0, "output": 1.0}


def _block(**fields: Any) -> str:
    return "Parameters:\n\n```json\n" + json.dumps(fields) + "\n```\n"


def _rot_params(phase: str, tasks: list[str], **overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "phase": phase,
        "model": "claude-sonnet-5-5",
        "claude_code_version": "2.1.288",
        "tasks": tasks,
        "runs_per_slot_per_task": 3,
        "prices_usd_per_mtok": UNIT_PRICES,
        "prices_as_of": "2026-12-22",
        "prices_source": "https://platform.claude.com/docs/en/about-claude/pricing",
        "invalid_allowance": 0.2,
        "spend_limit_usd": 100,
    }
    if phase != "pilot":
        values["pilot_receipts"] = ["pilot.jsonl"]
    values.update(overrides)
    return values


# ── the estimate: G1's method ─────────────────────────────────


def test_the_pilot_proxy_is_g1s_largest_arm_mean_of_0_5s_150_lc_compact_chains() -> None:
    receipts = records.read_receipts(REPO_ROOT / estimate.PILOT_PROXY_RECEIPTS)
    chains = [c for c in estimate._priced_chains(receipts, PRICES_2026_10_26).values() if c[0] == "lc-compact"]
    assert len(chains) == 150
    arm, mean = estimate.pilot_proxy(receipts, PRICES_2026_10_26)
    assert (arm, round(mean, 6)) == ("placebo", 0.237997)  # G1, unrounded in use
    means = {a: sum(c for _, b, c in chains if b == a) / 25 for a in {c[1] for c in chains}}
    assert (round(min(means.values()), 6), round(max(means.values()), 6)) == (0.227163, 0.237997)
    doubled, _ = estimate.pilot_proxy(receipts, {k: 2 * v for k, v in PRICES_2026_10_26.items()})[::-1]
    assert doubled == pytest.approx(2 * mean)  # repriced by the phase's price vector


def test_the_pilot_prices_every_chain_of_the_calibration_slots_at_the_proxy() -> None:
    receipts = records.read_receipts(REPO_ROOT / estimate.PILOT_PROXY_RECEIPTS)
    params = _rot_params("pilot", ["lc-rot-compact-a", "lc-rot-compact-b", "lc-rot-resume-a"])
    params["prices_usd_per_mtok"] = PRICES_2026_10_26
    result = estimate.rot_estimate(params, receipts)
    assert set(result["per_group"]) == {
        "lc-rot-compact informed_rot:with_effect", "lc-rot-compact memkernel_05:with_effect",
        "lc-rot-compact memkernel_05:effect_removed", "lc-rot-resume informed_rot:with_effect",
        "lc-rot-resume memkernel_05:with_effect",
    }  # fmt: skip
    proxy = estimate.pilot_proxy(receipts, PRICES_2026_10_26)[1]
    for slot, entry in result["per_group"].items():
        assert entry["chains"] == (6 if slot.startswith("lc-rot-compact") else 3)
        assert entry["mean_chain_usd"] == proxy and entry["basis"] == "the pilot proxy: 0.5 lc-compact placebo"
    assert result["subtotal_usd"] == pytest.approx(proxy * (3 * 6 + 2 * 3))
    assert result["total_usd"] == pytest.approx(result["subtotal_usd"] * 1.2)


def _pilot(task: str, slot: str, run: int, tokens: list[int], length: int | None = None, **fields: Any) -> list[Any]:
    """A pilot chain of len(tokens) sessions out of ``length``, each with that many input tokens."""
    group = estimate.rot_group(task)
    return [
        {"run_id": "pilot", "chain_id": f"{task}.{slot}.r{run}", "group": group, "arm": slot.split(":")[0],
         "slot": slot, "position": i, "chain_length": length or len(tokens), "stage": "evaluation",
         "tokens": {"input": n, "cache_write": 0, "cache_read": 0, "output": 0}, "compaction_tokens_estimate": 0,
         **fields}
        for i, n in enumerate(tokens)
    ]  # fmt: skip


def _complete_pilot() -> list[Any]:
    c = "lc-rot-compact-a"
    return [
        *_pilot(c, f"{INFORMED}:{WE}", 0, [100_000, 200_000]),  # $0.30
        *_pilot(c, f"{BASE}:{WE}", 0, [100_000, 100_000]),  # $0.20
        *_pilot(c, f"{BASE}:{WE}", 1, [900_000], length=2),  # cut short: left out
        *_pilot(c, f"{BASE}:{ER}", 0, [50_000, 50_000]),  # $0.10
        *_pilot(c, f"{BASE}:{ER}", 1, [0], stage="seed"),  # a pre-session failure: left out
    ]


def test_complete_pilot_means_count_full_length_chains_only() -> None:
    means = estimate.pilot_means(_complete_pilot(), UNIT_PRICES)
    assert means == {
        ("lc-rot-compact", f"{BASE}:{ER}"): pytest.approx(0.1),
        ("lc-rot-compact", f"{BASE}:{WE}"): pytest.approx(0.2),
        ("lc-rot-compact", f"{INFORMED}:{WE}"): pytest.approx(0.3),
    }


def test_the_calibration_is_priced_at_each_complete_pilot_mean_and_refuses_a_condition_without_one() -> None:
    params = _rot_params("calibration", ["lc-rot-compact-a", "lc-rot-compact-b"], runs_per_slot_per_task=2)
    result = estimate.rot_estimate(params, _complete_pilot())
    assert {k: (v["chains"], round(v["mean_chain_usd"], 6)) for k, v in result["per_group"].items()} == {
        f"lc-rot-compact {INFORMED}:{WE}": (4, 0.3), f"lc-rot-compact {BASE}:{WE}": (4, 0.2),
        f"lc-rot-compact {BASE}:{ER}": (4, 0.1),
    }  # fmt: skip
    assert result["total_usd"] == pytest.approx(4 * 0.6 * 1.2)
    without = [r for r in _complete_pilot() if not (r["slot"] == f"{BASE}:{ER}" and r["stage"] != "seed")]
    with pytest.raises(ValueError, match=f"no full-length lc-rot-compact {BASE}:{ER} chain"):
        estimate.rot_estimate(params, without)


def test_the_measured_run_prices_absent_arms_by_the_groups_largest_then_the_largest_across_groups() -> None:
    params = _rot_params("measured", ["lc-rot-compact-a", "lc-rot-distractor-a"], runs_per_slot_per_task=1)
    result = estimate.rot_estimate(params, _complete_pilot())
    priced = {k: (round(v["mean_chain_usd"], 6), v["basis"]) for k, v in result["per_group"].items()}
    largest = (0.3, f"the group's largest pilot mean, {INFORMED}:{WE}")
    across = (0.3, f"the largest pilot mean, lc-rot-compact {INFORMED}:{WE}")
    assert priced == {
        f"lc-rot-compact {FIXED}:{WE}": largest, f"lc-rot-compact {BASE}:{WE}": (0.2, "its pilot mean"),
        "lc-rot-compact bare:with_effect": largest, "lc-rot-compact claude_md:with_effect": largest,
        f"lc-rot-distractor {FIXED}:{WE}": across, f"lc-rot-distractor {BASE}:{WE}": across,
        "lc-rot-distractor bare:with_effect": across, "lc-rot-distractor claude_md:with_effect": across,
    }  # fmt: skip
    with pytest.raises(ValueError, match="no full-length chain to price lc-rot-compact"):
        estimate.rot_estimate(params, [r for r in _complete_pilot() if r["stage"] == "seed"])


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"phase": "dress-rehearsal"}, "phase must be one of pilot, calibration, measured"),
        ({"pilot_receipts": None}, "lack pilot_receipts"),
        ({"pilot_receipts": "pilot.jsonl"}, "must be a non-empty list of receipts files"),
        ({"pilot_receipts": []}, "must be a non-empty list of receipts files"),
        ({"pilot_receipts": ["a.jsonl", ""]}, "must be a non-empty list of receipts files"),
        ({"tasks": ["lc-compact-a"]}, "belongs to no context-rot group"),
        ({"tasks": ["lc-rot-compact-a", "lc-rot-compact-a"]}, "distinct task IDs"),
        ({"runs_per_slot_per_task": 0}, "runs_per_slot_per_task"),
        ({"invalid_allowance": float("nan")}, "invalid_allowance"),
        ({"claude_code_version": None}, "lack: claude_code_version"),
    ],
)
def test_a_rot_parameter_block_is_refused_with_its_reason(change: dict[str, Any], message: str) -> None:
    params = _rot_params("calibration", ["lc-rot-compact-a"])
    params.update(change)
    params = {k: v for k, v in params.items() if v is not None}
    with pytest.raises(ValueError, match=message):
        estimate.load_rot_parameters(_block(**params).replace("NaN", "1e999"))


def test_the_rot_cli_prices_the_phase_and_applies_the_preflight_margin(tmp_path: Path) -> None:
    (tmp_path / "pilot.jsonl").write_text("".join(json.dumps(r) + "\n" for r in _complete_pilot()))
    params = _rot_params("calibration", ["lc-rot-compact-a"], runs_per_slot_per_task=1, spend_limit_usd=1)
    block = tmp_path / "block.md"
    block.write_text(_block(**params))

    def cli(*extra: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = estimate.main(
                ["--rot", "--preregistration", str(block), "--repo", str(tmp_path), "--as-of", "2026-12-23", *extra]
            )
        return code, out.getvalue(), err.getvalue()

    code, out, _ = cli()
    assert code == 0 and f"lc-rot-compact {BASE}:{WE}: 1 chains x $0.2000 (its pilot mean) = $0.20" in out
    assert "the calibration: $0.72 ($0.60 plus 20% for invalid trials" in out
    code, out, _ = cli("--limit", "1")
    assert code == 0 and "plus 30%, $0.94, is within the spend limit $1.00" in out
    block.write_text(_block(**{**params, "spend_limit_usd": 0.5}))
    code, _, err = cli("--limit", "0.5")
    assert code == 1 and "the estimate plus 30%, $0.94, exceeds the spend limit $0.50; refusing" in err
    code, _, err = cli("--limit", "2")
    assert code == 1 and "is not the preregistered $0.50" in err


@pytest.mark.parametrize(
    ("changes", "as_of", "passes", "message"),
    [
        ({}, "2026-12-22", True, "prices of 2026-12-22, 0 day(s) old"),
        ({}, "2026-12-29", True, "prices of 2026-12-22, 7 day(s) old"),
        ({}, "2026-12-30", False, "are 8 days old, more than 7"),
        ({}, "2026-12-21", False, "is after today, 2026-12-21"),
        ({"prices_source": None}, "2026-12-22", False, "names no prices_source"),
        ({"prices_source": "http://platform.claude.com/pricing"}, "2026-12-22", False, "names no prices_source"),
        ({"prices_as_of": "last week"}, "2026-12-22", False, "is not a date"),
        ({"prices_as_of": "20261222"}, "2026-12-22", False, "is not a date"),
    ],
)
def test_a_paid_runs_prices_must_be_a_week_old_at_most_with_their_source(
    changes: dict[str, Any], as_of: str, passes: bool, message: str
) -> None:
    """#216 (1): before the key, the block's prices were read within the last week from an https price page."""
    params = {k: v for k, v in {**_rot_params("pilot", ["lc-rot-compact-a"]), **changes}.items() if v is not None}
    passed, line = estimate.check_prices_fresh(params, date.fromisoformat(as_of))
    assert passed is passes and message in line, line


def test_stale_prices_refuse_the_preflight_before_the_limit_is_checked(tmp_path: Path) -> None:
    """#216 (1), through the CLI: a block whose prices are over a week old is refused with --limit, and the message
    says where to re-read them; without --limit (re-pricing a past run) the estimate still prints."""
    (tmp_path / "pilot.jsonl").write_text("".join(json.dumps(r) + "\n" for r in _complete_pilot()))
    params = _rot_params("calibration", ["lc-rot-compact-a"], runs_per_slot_per_task=1, spend_limit_usd=1)
    block = tmp_path / "block.md"
    block.write_text(_block(**params))

    def cli(*extra: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = estimate.main(["--rot", "--preregistration", str(block), "--repo", str(tmp_path), *extra])
        return code, out.getvalue(), err.getvalue()

    code, out, _ = cli("--as-of", "2027-01-15")
    assert code == 0 and "the calibration: $0.72" in out
    code, _, err = cli("--as-of", "2027-01-15", "--limit", "1")
    assert code == 1
    assert "the prices of 2026-12-22 are 24 days old, more than 7; re-read them from https://" in err
    assert "spend limit" not in err


def test_a_paid_runs_block_must_price_both_cache_write_durations(tmp_path: Path) -> None:
    """#216, change 4, through the CLI: a block with one cache_write price, as every block before change 4 has, is
    priced as before without --limit, and refused with it, before the limit is checked; a block naming one duration
    only is refused when it loads."""
    (tmp_path / "pilot.jsonl").write_text("".join(json.dumps(r) + "\n" for r in _complete_pilot()))
    one_rate = {"input": 1.0, "cache_write": 1.0, "cache_read": 1.0, "output": 1.0}
    params = _rot_params("calibration", ["lc-rot-compact-a"], runs_per_slot_per_task=1, spend_limit_usd=1)
    block = tmp_path / "block.md"

    def cli(*extra: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = estimate.main(["--rot", "--preregistration", str(block), "--repo", str(tmp_path), *extra])
        return code, out.getvalue(), err.getvalue()

    block.write_text(_block(**params))
    code, out, _ = cli("--as-of", "2026-12-22", "--limit", "1")
    assert code == 0 and "the calibration: $0.72" in out  # both durations named: the preflight passes
    block.write_text(_block(**{**params, "prices_usd_per_mtok": one_rate}))
    code, out, _ = cli("--as-of", "2026-12-22")
    assert code == 0 and "the calibration: $0.72" in out  # the same estimate: one rate is the 5-minute rate
    code, _, err = cli("--as-of", "2026-12-22", "--limit", "1")
    assert code == 1
    assert (
        "estimate: the block names one cache_write price; a paid run's block names cache_write_5m and cache_write_1h, "
        "each from the price page; refusing"
    ) in err
    assert "spend limit" not in err
    block.write_text(_block(**{**params, "prices_usd_per_mtok": {**UNIT_PRICES, "cache_write_1h": None}}))
    code, _, err = cli("--as-of", "2026-12-22")
    assert code != 0 and "prices_usd_per_mtok.cache_write_1h" in err


def test_the_rot_cli_reads_the_pilot_receipts_files_in_their_listed_order(tmp_path: Path) -> None:
    """US11: pilot_receipts names the pilot's committed files (measured, then resume), read in order, never a file
    joined at run time; the estimate is the one the joined receipts give."""
    pilot = _complete_pilot()
    first, second = pilot[: len(pilot) // 2], pilot[len(pilot) // 2 :]
    (tmp_path / "first.jsonl").write_text("".join(json.dumps(r) + "\n" for r in first))
    (tmp_path / "second.jsonl").write_text("".join(json.dumps(r) + "\n" for r in second))
    (tmp_path / "joined.jsonl").write_text("".join(json.dumps(r) + "\n" for r in pilot))
    outputs = []
    block = tmp_path / "block.md"
    for files in (["first.jsonl", "second.jsonl"], ["joined.jsonl"]):
        params = _rot_params("calibration", ["lc-rot-compact-a"], runs_per_slot_per_task=1, pilot_receipts=files)
        block.write_text(_block(**params))
        code, out, err = _rot_cli(block, "--repo", str(tmp_path))
        assert code == 0, err
        outputs.append(out)
    assert "priced from first.jsonl, second.jsonl)" in outputs[0] and "priced from joined.jsonl)" in outputs[1]
    assert outputs[0].split("priced from ")[0] == outputs[1].split("priced from ")[0]
    params = _rot_params("calibration", ["lc-rot-compact-a"], pilot_receipts=["first.jsonl", "missing.jsonl"])
    block.write_text(_block(**params))
    code, _, err = _rot_cli(block, "--repo", str(tmp_path))
    assert code == 1 and "missing.jsonl" in err


def _rot_cli(block: Path, *extra: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = estimate.main(["--rot", "--preregistration", str(block), *extra])
    return code, out.getvalue(), err.getvalue()


def test_the_rot_cli_refuses_a_block_of_another_phase_or_claude_code_version(tmp_path: Path) -> None:
    """run.sh pilot (plan-pilot.md PR C): before the key, the block must be the pilot's and name the image's Claude
    Code version, whatever else is asked of the CLI."""
    block = tmp_path / "block.md"
    block.write_text(_block(**_rot_params("calibration", ["lc-rot-compact-a"])))
    for extra in ((), ("--runner-args", "--invocation", "measured")):
        code, out, err = _rot_cli(block, "--phase", "pilot", *extra)
        assert code == 1 and out == "" and "the block is the calibration's, not the pilot's; refusing" in err
        code, out, err = _rot_cli(block, "--claude-code-version", "2.1.300", *extra)
        assert code == 1 and out == "" and "runs Claude Code 2.1.300, not the block's 2.1.288; refusing" in err
    code, _, err = _rot_cli(block, "--runner-args")
    assert code == 1 and "needs --invocation measured or resume" in err


def test_the_rot_cli_prints_each_runner_invocations_tasks_and_slots(tmp_path: Path) -> None:
    """The pilot runs the calibration's slots in two runner invocations: a run's slots must suit every task in it."""
    tasks = ["lc-rot-compact-a", "lc-rot-resume-a", "lc-rot-dilution-a", "lc-rot-resume-b"]
    block = tmp_path / "block.md"
    block.write_text(_block(**_rot_params("pilot", tasks, runs_per_slot_per_task=2)))
    code, out, _ = _rot_cli(block, "--phase", "pilot", "--claude-code-version", "2.1.288", "--runner-args",
                            "--invocation", "measured")  # fmt: skip
    assert code == 0 and out.split() == [
        "--task", "lc-rot-compact-a", "--task", "lc-rot-dilution-a",
        "--slot", f"{INFORMED}:{WE}", "--slot", f"{BASE}:{WE}", "--slot", f"{BASE}:{ER}",
        "--runs", "2", "--phase", "calibration", "--model", "claude-sonnet-5-5",
    ]  # fmt: skip
    code, out, _ = _rot_cli(block, "--runner-args", "--invocation", "resume")
    assert code == 0 and out.split() == [
        "--task", "lc-rot-resume-a", "--task", "lc-rot-resume-b", "--slot", f"{INFORMED}:{WE}",
        "--slot", f"{BASE}:{WE}", "--runs", "2", "--phase", "calibration", "--model", "claude-sonnet-5-5",
    ]  # fmt: skip
    block.write_text(_block(**_rot_params("pilot", ["lc-rot-compact-a"])))
    code, out, _ = _rot_cli(block, "--runner-args", "--invocation", "resume")
    assert code == 0 and out.strip() == ""


# ── the report ────────────────────────────────────────────────


def _r(task: str, slot: str, run: int = 0, outcome: str | None = "passed", **fields: Any) -> dict[str, Any]:
    group = next(g for g in rot.GROUPS if task.startswith(g + "-"))
    base = {"task_id": task, "slot": slot, "arm": slot.split(":")[0], "group": group, "run_index": run,
            "position": 0, "chain_length": 1, "stage": "evaluation", "valid": True, "outcome": outcome,
            "exclusion": {"excluded": False, "reason": None}, "hooks": [], "repetition": None}  # fmt: skip
    return {**base, **fields}


EXCLUDED = {"excluded": True, "reason": "seed_record_gone: superseded"}
KEPT = {"excluded": False, "reason": None}


def _verdict_receipts() -> list[dict[str, Any]]:
    out = []
    for i in range(10):  # lc-rot-compact: memkernel_fixed ahead on 8, one tie, one pair removed by an exclusion
        task = f"lc-rot-compact-{i}"
        fixed, base = "passed", "failed" if i < 8 else "passed"
        out += [_r(task, f"{FIXED}:{WE}", outcome=fixed, exclusion=EXCLUDED if i == 9 else KEPT),
                _r(task, f"{BASE}:{WE}", outcome=base)]  # fmt: skip
    for i, (fixed, base) in enumerate([("passed", "failed")] * 2 + [("failed", "passed")]):  # 2 ahead, 1 behind
        out += [_r(f"lc-rot-repetition-{i}", f"{FIXED}:{WE}", outcome=fixed),
                _r(f"lc-rot-repetition-{i}", f"{BASE}:{WE}", outcome=base)]  # fmt: skip
    out += [_r("lc-rot-resume-0", f"{FIXED}:{WE}", outcome="failed"), _r("lc-rot-resume-0", f"{BASE}:{WE}")]
    return out


def _report_params() -> dict[str, Any]:
    tasks = [f"lc-rot-compact-{i}" for i in range(10)] + [f"lc-rot-repetition-{i}" for i in range(10)]
    return {"alpha": 0.05, "min_qualified_chains": 10, "tasks": [*tasks, "lc-rot-distractor-0", "lc-rot-resume-0"]}


def test_the_primary_table_scores_measured_groups_with_holm_and_says_which_could_not_be_measured() -> None:
    lines = report.rot_sections(_verdict_receipts(), _report_params())
    primary = lines[: lines.index("## lc-rot-compact")]
    rows = {line.split(" | ")[0].strip("| "): line for line in primary if line.startswith("| lc-rot-")}
    # compact 8-0: p = 2/256 = 0.0078; repetition 2-1: p = 1.0; Holm over the two measured groups
    assert rows["lc-rot-compact"] == (
        "| lc-rot-compact | measured | 10 | 9 | 9 | 1 | 8 | 0 | 1 | 0.0078 | 0.0156 | memkernel_fixed ahead |"
    )
    assert rows["lc-rot-repetition"].endswith("| 2 | 1 | 0 | 1.0000 | 1.0000 | no detectable difference |")
    assert rows["lc-rot-distractor"] == (
        "| lc-rot-distractor | not measured (1 of 10 chains qualified) | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 1.0000 | - "
        "| could not be measured with this task set |"
    )
    assert "| not measured (0 of 10 chains qualified) | 0 |" in rows["lc-rot-dilution"]
    assert rows["lc-rot-resume"].startswith("| lc-rot-resume | descriptive (D9) | 1 | 1 | 1 | 0 | 0 | 1 | 0 |")
    assert rows["lc-rot-resume"].endswith("| - | descriptive (outside the family) |")
    assert "**Result:** `lc-rot-compact` memkernel_fixed ahead; `lc-rot-repetition` no detectable difference." in lines
    assert any("Holm across the 2 measured group(s) at alpha 0.05" in line for line in lines)


def test_the_group_tables_and_the_exclusions_list_each_slots_trials() -> None:
    receipts = [
        *_verdict_receipts(),
        _r("lc-rot-distractor-0", f"{BASE}:{WE}", outcome="failed"),
        _r(
            "lc-rot-distractor-0",
            f"{BASE}:{WE}",
            run=1,
            valid=False,
            outcome=None,
            invalid_reason="seed_failed",
            stage="seed",
        ),
        _r(
            "lc-rot-distractor-0",
            f"{BASE}:{WE}",
            run=2,
            valid=False,
            outcome=None,
            invalid_reason="exclusion_probe_failed",
        ),
    ]
    lines = report.rot_sections(receipts, _report_params())
    at = lines.index("## lc-rot-compact")
    assert lines[at + 4 : at + 6] == [
        "| memkernel_05:with_effect | 10 | 2 | 8 | 0 | 0 |", "| memkernel_fixed:with_effect | 10 | 9 | 0 | 1 | 0 |",
    ]  # fmt: skip
    assert "| memkernel_05:with_effect | 3 | 0 | 1 | 0 | 2 |" in lines
    assert lines[lines.index("## lc-rot-dilution") + 2] == "Not run."
    assert "| lc-rot-compact | memkernel_fixed:with_effect | lc-rot-compact-9 | 0 | seed_record_gone: superseded |" in (
        lines
    )
    invalid = lines[lines.index("## Invalid trials") :]
    assert invalid[2:5] == [
        "| Group | Slot | Chain | Run | Session | Stage | Reason |", "|---|---|---|---|---|---|---|",
        "| lc-rot-distractor | memkernel_05:with_effect | lc-rot-distractor-0 | 1 | 0 | seed | seed_failed |",
    ]  # fmt: skip
    assert invalid[5:7] == [
        "| lc-rot-distractor | memkernel_05:with_effect | lc-rot-distractor-0 | 2 | 0 | evaluation "
        "| exclusion_probe_failed |", "",
    ]  # fmt: skip
    clean = report.rot_sections(_verdict_receipts(), _report_params())
    assert clean[clean.index("## Invalid trials") : clean.index("## Invalid trials") + 3] == [
        "## Invalid trials",
        "",
        "None.",
    ]
    assert any(line.startswith("- **Selection (FR-006).**") for line in lines)
    selection = next(line for line in lines if line.startswith("- **Selection (FR-006).**"))  # plan-pilot.md PR A
    assert "its calibration results were seen before the measured preregistration, by design" in selection
    assert "The measured run's trials are fresh; none comes from the calibration" in selection
    assert any(line.startswith("- **The hook ledger's limit (FR-004).**") for line in lines)


def _hook(event: str, ms: int | None, chars: int, block: str | None = None, status: int = 0) -> dict[str, Any]:
    source = "stream" if event == "SessionStart" else "ledger"
    return {"event": event, "exit_status": status, "ts": "t", "duration_ms": ms, "stdout_chars": chars,
            "from": source, "source": "startup" if block else None, "block_sha256": block,
            "tokens": None if event == "SessionStart" else "not applicable"}  # fmt: skip


def test_the_hook_table_gives_times_characters_and_sessionstart_tokens_when_counted() -> None:
    hooks = [_hook("SessionStart", 10, 100, "a"), _hook("PreCompact", 5, 0, status=1)]
    receipts = [_r("lc-rot-compact-0", f"{FIXED}:{WE}", hooks=hooks),
                _r("lc-rot-compact-1", f"{FIXED}:{WE}", hooks=[_hook("SessionStart", 30, 300, "b")])]  # fmt: skip
    lines = report.rot_sections(receipts, _report_params(), {"a": 42})
    assert (
        "| memkernel_fixed | lc-rot-compact | SessionStart | 2 | 0 | 20 | 40 | 200 | 400 | 42 / 42 (1 of 2 counted) |"
        in (lines)
    )
    assert "| memkernel_fixed | lc-rot-compact | PreCompact | 1 | 1 | 5 | 5 | 0 | 0 | not applicable |" in lines
    plain = report.rot_sections(receipts, _report_params())
    assert any(line.endswith("| 400 | not counted |") for line in plain)
    assert "No hook ran." in report.rot_sections([_r("lc-rot-compact-0", f"{BASE}:{WE}")], _report_params())


def _segment(shown: int, distinct: int, repeated: int, **blocks: tuple[int, int]) -> dict[str, Any]:
    by_block = {name.replace("_", ":"): {"shown": s, "repeated": r} for name, (s, r) in blocks.items()}
    return {"shown": shown, "distinct": distinct, "repeated": repeated, "by_block": by_block}


def test_the_repetition_table_sums_the_counts_by_block_before_and_after_a_compaction() -> None:
    first = {"log_lines": 6, "unmatched_lines": 1, "after_compaction": None,
             "before_compaction": _segment(5, 3, 2, hook_start=(3, 1), mcp_recall=(2, 1))}  # fmt: skip
    second = {"log_lines": 4, "unmatched_lines": 0, "before_compaction": _segment(2, 2, 0, hook_start=(2, 0)),
              "after_compaction": _segment(2, 1, 1, mcp_recall=(2, 1))}  # fmt: skip
    receipts = [_r("lc-rot-compact-0", f"{FIXED}:{WE}", repetition=first),
                _r("lc-rot-compact-1", f"{FIXED}:{WE}", repetition=second)]  # fmt: skip
    lines = report.rot_sections(receipts, _report_params())
    assert (
        "| memkernel_fixed | lc-rot-compact | 2 | 10 | 1 | 7 / 5 / 2 | hook:start 1, mcp:recall 1 | 2 / 1 / 1 "
        "| mcp:recall 1 |"
    ) in lines
    assert "No session had the recall log on." in report.rot_sections(receipts[:0], _report_params())


# ── the measured report's preregistration ─────────────────────


def _measured(task: str, slot: str, run: int = 0, **fields: Any) -> dict[str, Any]:
    return {**_r(task, slot, run), "model": "m", "code_sha": "c", "run_id": "measured", "phase": "measured", **fields}


def _rot_preregistration(**overrides: Any) -> bytes:
    params = _rot_params("measured", ["lc-rot-compact-a"], runs_per_slot_per_task=1, model="m", alpha=0.05,
                         min_qualified_chains=1)  # fmt: skip
    params.update(overrides)
    return _block(**params).encode()


def test_a_measured_rot_report_takes_its_analysis_from_the_preregistration_and_binds_the_receipts() -> None:
    text = _rot_preregistration()
    digest = records.sha256_bytes(text)
    measured = [_measured("lc-rot-compact-a", slot, preregistration_sha256=digest)
                for slot in (f"{FIXED}:{WE}", f"{BASE}:{WE}", "bare:with_effect", "claude_md:with_effect")]  # fmt: skip
    params = report.preregistered_params({"code_sha": "c"}, text, measured)
    assert params["alpha"] == 0.05 and params["min_qualified_chains"] == 1
    assert params["rot_schedule"] == {"tasks": {"lc-rot-compact-a": "lc-rot-compact"}, "runs": 1}
    with pytest.raises(ValueError, match="--params disagrees with the preregistration on: alpha"):
        report.preregistered_params({"code_sha": "c", "alpha": 0.1}, text, measured)
    informed = [*measured, {**measured[0], "slot": f"{INFORMED}:{WE}", "arm": INFORMED}]
    with pytest.raises(ValueError, match=f"outside the preregistered experiment: slot {INFORMED}:{WE}"):
        report.preregistered_params({"code_sha": "c"}, text, informed)
    calibration = _rot_preregistration(phase="calibration")
    with pytest.raises(ValueError, match="phase is calibration, not measured"):
        report.preregistered_params({"code_sha": "c"}, calibration, [])
    with pytest.raises(ValueError, match="min_qualified_chains must be a positive integer"):
        report.preregistered_params({"code_sha": "c"}, _rot_preregistration(min_qualified_chains=0), [])
    with pytest.raises(ValueError, match="report them on their own"):
        report.preregistered_params({"code_sha": "c"}, _rot_preregistration(tasks=["lc-rot-compact-a", "lc-compact-a"]),
                                    [])  # fmt: skip
    zero_five = (REPO_ROOT / "eval" / "lifecycle-suite" / "preregistration.md").read_bytes()
    with pytest.raises(ValueError, match="need a context-rot preregistration"):
        report.preregistered_params({"code_sha": "c"}, zero_five, [{**m, "preregistration_sha256": records.sha256_bytes(
            zero_five)} for m in measured])  # fmt: skip


def test_the_report_cli_renders_a_complete_measured_rot_run_from_its_preregistration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real receipts from a stub run of every fixture group, relabelled as one measured run's four slots per task, go
    through report.py's CLI: validation, the preregistration, completeness, and the rot report."""
    slots = [("bare", WE), ("claude_md", WE)]
    folder, receipts = _run(tmp_path / "stub", monkeypatch, FIXTURE_IDS, slots)
    tasks = sorted({r["task_id"] for r in receipts})
    block = _rot_preregistration(tasks=tasks, model="stub", min_qualified_chains=1)
    preregistration = tmp_path / "preregistration.md"
    preregistration.write_bytes(block)
    digest = records.sha256_bytes(block)
    measured = []
    for r in receipts:  # bare and claude_md as they ran, and the same sessions again as the two memkernel arms
        arm = r["arm"]
        for name in [arm, FIXED if arm == "bare" else BASE]:
            measured.append({**r, "phase": "measured", "arm": name, "slot": rot.slot_name(name, WE),
                             "chain_id": r["chain_id"].replace(arm, name), "preregistration_sha256": digest,
                             "run_id": "measured"})  # fmt: skip
    path = tmp_path / "receipts.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in measured))
    params = tmp_path / "params.json"
    params.write_text(json.dumps({"title": "Context rot (stub)", "code_sha": "c", "preregistration_commit": "p",
                                  "tag": "t", "model": "stub"}))  # fmt: skip
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = report.main(
            ["--receipts", str(path), "--params", str(params), "--preregistration", str(preregistration)]
        )
    assert code == 0, err.getvalue()
    text = out.getvalue()
    assert "## Primary comparison (context-rot groups)" in text and "## Label" not in text
    for group in rot.GROUPS:
        assert f"\n## {group}\n" in text
    assert "## Hooks" in text and "## Repetition" in text and "## Exclusions" in text
    assert "The context-rot calibration is graded to qualify chains" in text and "are not graded" not in text
    broken = tmp_path / "hook-tokens.jsonl"
    broken.write_text('{"model": "stub"}\n')
    with redirect_stdout(io.StringIO()), redirect_stderr(err := io.StringIO()):
        code = report.main(["--receipts", str(path), "--params", str(params), "--preregistration",
                            str(preregistration), "--hook-tokens", str(broken)])  # fmt: skip
    assert code == 1 and "is not count_tokens.py's output: KeyError(" in err.getvalue()
    incomplete = tmp_path / "incomplete.jsonl"
    incomplete.write_text("".join(json.dumps(r) + "\n" for r in measured if r["arm"] != BASE))
    with redirect_stdout(io.StringIO()), redirect_stderr(err := io.StringIO()):
        code = report.main(
            ["--receipts", str(incomplete), "--params", str(params), "--preregistration", str(preregistration)]
        )
    assert (
        code == 1
        and "the rot receipts are incomplete" in err.getvalue()
        and "memkernel_05:with_effect" in (err.getvalue())
    )
    assert folder.is_dir()
