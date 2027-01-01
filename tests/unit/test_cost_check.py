# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""A paid run's estimate against its cost (#216, change 3), on the committed #170 rot calibration."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from tests.unit._lifecycle_suite import REPO_ROOT, SUITE_DIR, load

if TYPE_CHECKING:
    from pathlib import Path

cost_check = load("cost_check")
records = load("records")

CALIBRATION = SUITE_DIR / "rot-calibration"
BLOCK = CALIBRATION / "calibration-parameters.md"
RECEIPTS = [
    CALIBRATION / "results" / "receipts-20261229T154845Z-measured.jsonl",
    CALIBRATION / "results" / "receipts-20261229T154845Z-resume.jsonl",
]
PILOT = SUITE_DIR / "pilot"
PILOT_BLOCK = PILOT / "pilot-parameters.md"  # both attempts were priced at its prices of 2026-12-26


def _pilot(run: str) -> list[str]:
    return [str(PILOT / "results" / f"receipts-{run}-{kind}.jsonl") for kind in ("measured", "resume")]


FIRST, SECOND = _pilot("20261226T234521Z"), _pilot("20261227T182426Z")
PRICES = {"input": 2.0, "cache_write": 2.5, "cache_read": 0.1, "output": 10.0}


def _receipt(input_: int, cache_write: int, cache_read: int, output: int, compaction: int = 0) -> dict[str, Any]:
    tokens = {"input": input_, "cache_write": cache_write, "cache_read": cache_read, "output": output}
    return {"tokens": tokens, "compaction_tokens_estimate": compaction}


def test_receipts_are_priced_tokens_only_and_by_the_estimators_method() -> None:
    receipts = [_receipt(1_000_000, 0, 1_000_000, 100_000), _receipt(0, 400_000, 0, 0, compaction=500_000)]
    cost = cost_check.receipts_cost(receipts, PRICES)
    # 2.0 + 0.1 + 1.0 + 1.0 tokens; the compaction input adds 0.5 M x $2.0
    assert cost["tokens_usd"] == pytest.approx(4.1)
    assert cost["method_usd"] == pytest.approx(5.1)


PRICES_BY_DURATION = {"input": 2.0, "cache_write_5m": 2.5, "cache_write_1h": 4.0, "cache_read": 0.1, "output": 10.0}
V5_WRITES = {"input": 0, "cache_write_5m": 1_000_000, "cache_write_1h": 1_000_000, "cache_read": 0, "output": 0}


def test_cache_writes_are_priced_by_duration() -> None:
    """#216, change 4: a version-5 receipt's 5-minute and 1-hour writes, each at its own rate; an earlier receipt's
    one cache_write count at the 5-minute rate."""
    v5 = {"tokens": V5_WRITES, "compaction_tokens_estimate": 0}
    assert cost_check.receipts_cost([v5], PRICES_BY_DURATION)["tokens_usd"] == pytest.approx(6.5)
    assert cost_check.receipts_cost([_receipt(0, 1_000_000, 0, 0)], PRICES_BY_DURATION)["tokens_usd"] == 2.5


def test_one_cache_write_rate_cannot_price_1_hour_writes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A block written before change 4 names one cache_write rate, the 5-minute one: it refuses 1-hour writes
    rather than guess their rate."""
    v5 = {"tokens": V5_WRITES, "compaction_tokens_estimate": 0}
    with pytest.raises(ValueError, match="1000000 cache_write_1h tokens, and the prices name no cache_write_1h price"):
        cost_check.receipts_cost([v5], PRICES)
    receipts = tmp_path / "receipts.jsonl"
    receipts.write_text(json.dumps(v5) + "\n", encoding="utf-8")
    argv = ["--rot", "--preregistration", str(BLOCK), "--receipts", str(receipts), "--billed", "7.04"]
    assert cost_check.main(argv) == 2
    assert "no cache_write_1h price" in capsys.readouterr().err


def test_the_committed_calibration_agrees_with_its_bill() -> None:
    """The #170 calibration (RECORD-2026-12-29): $7.04 billed, $7.04 at the block's prices, $6.87 estimated."""
    parameters, forecast = cost_check.block_estimate(BLOCK.read_text(encoding="utf-8"), REPO_ROOT, rot=True)
    receipts = [r for path in RECEIPTS for r in records.read_receipts(path)]
    agrees, lines = cost_check.check(parameters, forecast, receipts, billed=7.04)
    assert agrees
    assert "| Receipts at the block's prices, low: tokens only | 7.04 |" in lines
    assert "| Estimate | 6.87, or 8.24 with the 20% allowance |" in lines
    assert "The bill is inside the receipts' range ($7.04 to $7.04): a gap of 0." in lines
    assert lines[-1] == "The estimator's method is +2.5% from the estimate before the allowance."


@pytest.mark.parametrize(
    ("low", "high", "billed", "expected"),
    [
        (1.00, 1.32, 1.18, (0.0, "inside")),
        (1.00, 1.32, 1.00, (0.0, "inside")),
        (7.0399, 7.0399, 7.04, (0.0, "inside")),  # compared in cents, as the bill is
        (1.00, 1.32, 0.85, (0.176, "low")),
        (1.00, 1.32, 1.60, (-0.175, "high")),
    ],
)
def test_the_bill_is_compared_with_the_receipts_range(
    low: float, high: float, billed: float, expected: tuple[float, str]
) -> None:
    assert cost_check.bill_gap(low, high, billed) == expected


@pytest.mark.parametrize(
    ("block", "receipts", "billed", "code"),
    [
        # The three paid runs at their bills (RECORD-2026-12-29, RECORD-2026-12-27): all inside their ranges.
        (BLOCK, list(map(str, RECEIPTS)), 7.04, 0),
        (PILOT_BLOCK, SECOND, 2.66, 0),  # receipts $2.49 to $2.80
        (PILOT_BLOCK, FIRST, 1.18, 0),  # receipts $1.00 to $1.32: +11.5% from the high end alone
        # The first attempt's range, $1.00 to $1.32: within 10% of each end passes, more fails.
        (PILOT_BLOCK, FIRST, 0.95, 0),
        (PILOT_BLOCK, FIRST, 1.40, 0),
        (PILOT_BLOCK, FIRST, 0.85, 1),
        (PILOT_BLOCK, FIRST, 1.60, 1),
        (BLOCK, list(map(str, RECEIPTS)), 0, 2),
        (BLOCK, list(map(str, RECEIPTS)), float("nan"), 2),
    ],
)
def test_the_cli_fails_a_bill_over_ten_percent_outside_the_receipts_range(
    block: Path, receipts: list[str], billed: float, code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--rot", "--preregistration", str(block), "--receipts", *receipts, "--billed", str(billed)]
    assert cost_check.main(argv) == code
    out = capsys.readouterr()
    if code == 1:
        assert "more than 10% outside the receipts' range: check the block's prices" in out.out
    if code == 2:
        assert "--billed must be a finite, positive amount" in out.err


def test_a_zero_estimate_is_refused() -> None:
    with pytest.raises(ValueError, match="not a positive amount"):
        cost_check.check({"prices_usd_per_mtok": PRICES}, {"subtotal_usd": 0.0}, [], billed=1.0)


def test_a_missing_receipts_file_is_an_error(capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["--rot", "--preregistration", str(BLOCK), "--receipts", str(SUITE_DIR / "missing.jsonl"), "--billed", "1"]
    assert cost_check.main(argv) == 2
    assert "cost check:" in capsys.readouterr().err
