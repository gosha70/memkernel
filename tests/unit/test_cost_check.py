# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""A paid run's estimate against its cost (#216, change 3), on the committed #170 rot calibration."""

from __future__ import annotations

from typing import Any

import pytest

from tests.unit._lifecycle_suite import REPO_ROOT, SUITE_DIR, load

cost_check = load("cost_check")
records = load("records")

CALIBRATION = SUITE_DIR / "rot-calibration"
BLOCK = CALIBRATION / "calibration-parameters.md"
RECEIPTS = [
    CALIBRATION / "results" / "receipts-20261229T154845Z-measured.jsonl",
    CALIBRATION / "results" / "receipts-20261229T154845Z-resume.jsonl",
]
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


def test_the_committed_calibration_agrees_with_its_bill() -> None:
    """The #170 calibration (RECORD-2026-12-29): $7.04 billed, $7.04 at the block's prices, $6.87 estimated."""
    parameters, forecast = cost_check.block_estimate(BLOCK.read_text(encoding="utf-8"), REPO_ROOT, rot=True)
    receipts = [r for path in RECEIPTS for r in records.read_receipts(path)]
    agrees, lines = cost_check.check(parameters, forecast, receipts, billed=7.04)
    assert agrees
    assert "| Receipts at the block's prices, by the estimator's method | 7.04 |" in lines
    assert "| Estimate | 6.87, or 8.24 with the 20% allowance |" in lines
    assert lines[-1] == "The receipts are +0.0% from the bill and +2.5% from the estimate before the allowance."


@pytest.mark.parametrize(("billed", "code"), [(7.04, 0), (7.70, 0), (6.00, 1), (8.00, 1), (0, 2), (float("nan"), 2)])
def test_the_cli_fails_a_gap_over_ten_percent_between_receipts_and_bill(
    billed: float, code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--rot", "--preregistration", str(BLOCK), "--receipts", *map(str, RECEIPTS), "--billed", str(billed)]
    assert cost_check.main(argv) == code
    out = capsys.readouterr()
    if code == 1:
        assert "differ by more than 10%: check the block's prices" in out.out
    if code == 2:
        assert "--billed must be a finite, positive amount" in out.err


def test_a_zero_estimate_is_refused() -> None:
    with pytest.raises(ValueError, match="not a positive amount"):
        cost_check.check({"prices_usd_per_mtok": PRICES}, {"subtotal_usd": 0.0}, [], billed=1.0)


def test_a_missing_receipts_file_is_an_error(capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["--rot", "--preregistration", str(BLOCK), "--receipts", str(SUITE_DIR / "missing.jsonl"), "--billed", "1"]
    assert cost_check.main(argv) == 2
    assert "cost check:" in capsys.readouterr().err
