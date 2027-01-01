# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""A paid run's estimate against its cost (#216, change 3).

    cost_check.py --preregistration BLOCK --receipts FILE [FILE ...] --billed USD [--rot] [--repo DIR]

After a paid run, put three amounts side by side, at the block's prices:

- the estimate, computed again from the block as ``estimate.py`` computes it (without the preflight margin);
- the cost of the run's own receipts, as a range: low, its tokens only, which leave out the compaction calls the API
  billed; high, the estimator's method, which adds those calls' input as estimated (``compaction_tokens_estimate``,
  priced as input). A run without compaction has one figure;
- the billed amount, typed from the Console (or the Usage & Cost API).

It prints a Markdown table for the run's record. A bill inside the receipts' range is a gap of 0; outside it, the gap
is measured from the nearer end. It exits 1 when that gap is more than GAP_LIMIT (10 percent) of the bill: then the
prices or the token counts are wrong, as when Claude Code priced cache reads at $0.20 per million tokens instead of
the published $0.10. The estimate's own gap is reported, not
enforced: an estimate is a forecast, and the preflight margin already covers it. Exit 2: an input that cannot be
read (the block, a receipts file, a receipt's token counts), a receipt's tokens the block has no price for (1-hour
cache writes, priced by a block with one cache_write rate; #216, change 4), a billed amount that is not a positive
number, or a block whose estimate is not a positive amount.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import Any

import estimate
from records import read_receipts

GAP_LIMIT = 0.10  # #216: investigate a gap of more than about 10 percent


def receipts_cost(receipts: list[dict[str, Any]], prices: dict[str, float]) -> dict[str, float]:
    """The run's cost at ``prices``: its tokens only, and with the compaction calls' input priced as input (the
    estimator's method; a receipt's own tokens never include that input)."""
    tokens = sum(estimate.priced_tokens(r, prices) for r in receipts)
    compaction = sum(r["compaction_tokens_estimate"] for r in receipts) * prices["input"]
    return {"tokens_usd": tokens / estimate.PER_TOKEN, "method_usd": (tokens + compaction) / estimate.PER_TOKEN}


def block_estimate(block_text: str, repo: Path, *, rot: bool) -> tuple[dict[str, Any], dict[str, Any]]:
    """The block's parameters and its estimate, from the receipts ``estimate.py`` prices it from."""
    if rot:
        parameters = estimate.load_rot_parameters(block_text)
        sources = estimate.rot_estimate_sources(parameters)
        priced_from = [receipt for source in sources for receipt in read_receipts(repo / source)]
        return parameters, estimate.rot_estimate(parameters, priced_from)
    parameters = estimate.load_parameters(block_text)
    return parameters, estimate.estimate(parameters, read_receipts(repo / parameters["calibration_receipts"]))


def gap(amount: float, reference: float) -> float:
    """``amount`` relative to ``reference``: 0.025 is 2.5 percent above it (rounded to 0.1 percent, so a tiny
    negative difference never prints as -0.0%)."""
    return round((amount - reference) / reference, 3) + 0.0


def bill_gap(low: float, high: float, billed: float) -> tuple[float, str]:
    """The receipts' range [low, high] against the bill: 0 inside it, else from the nearer end, as a fraction of the
    bill (positive when the receipts are above it); and which end it is measured from. Compared in cents, as the
    bill is: receipts of $7.0399 and a bill of $7.04 agree."""
    low, high, billed = round(low, 2), round(high, 2), round(billed, 2)
    if low <= billed <= high:
        return 0.0, "inside"
    if billed < low:
        return gap(low, billed), "low"
    return gap(high, billed), "high"


def check(
    parameters: dict[str, Any], forecast: dict[str, Any], receipts: list[dict[str, Any]], billed: float
) -> tuple[bool, list[str]]:
    """The table's lines and whether the receipts and the bill agree within GAP_LIMIT."""
    if not forecast["subtotal_usd"] > 0:  # "not > 0", not "<= 0": it refuses NaN too
        raise ValueError("the block's estimate is not a positive amount, so there is nothing to compare")
    prices = estimate.block_prices(parameters)
    cost = receipts_cost(receipts, prices)
    low, high = cost["tokens_usd"], cost["method_usd"]
    to_bill, end = bill_gap(low, high, billed)
    to_estimate = gap(high, forecast["subtotal_usd"])
    allowance = float(parameters["invalid_allowance"])
    where = {
        "inside": f"The bill is inside the receipts' range (${low:.2f} to ${high:.2f}): a gap of 0.",
        "low": f"The bill is below the receipts' range: {to_bill:+.1%} of the bill, from its low end (tokens only).",
        "high": f"The bill is above the receipts' range: {to_bill:+.1%} of the bill, from its high end (the "
        "estimator's method).",
    }[end]
    lines = [
        f"Prices of {parameters['prices_as_of']}; {len(receipts)} receipts.",
        "",
        "| | USD |",
        "|---|---|",
        f"| Billed (Console) | {billed:.2f} |",
        f"| Receipts at the block's prices, low: tokens only | {low:.2f} |",
        f"| Receipts at the block's prices, high: the estimator's method (compaction input as estimated) | "
        f"{high:.2f} |",
        f"| Estimate | {forecast['subtotal_usd']:.2f}, or {forecast['total_usd']:.2f} with the {allowance:.0%} "
        "allowance |",
        "",
        where,
        f"The estimator's method is {to_estimate:+.1%} from the estimate before the allowance.",
    ]
    agrees = abs(to_bill) <= GAP_LIMIT
    if not agrees:
        lines.append(
            f"The bill is more than {GAP_LIMIT:.0%} outside the receipts' range: check the block's prices against "
            "the price page and the receipts' token counts against the raw streams."
        )
    return agrees, lines


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="A paid run's estimate, receipts cost and bill (#216, change 3)")
    parser.add_argument("--preregistration", type=Path, required=True, help="the run's parameter block")
    parser.add_argument("--receipts", type=Path, nargs="+", required=True, help="the run's receipts files")
    parser.add_argument("--billed", type=float, required=True, help="the billed amount in USD, from the Console")
    parser.add_argument("--rot", action="store_true", help="a context-rot phase's block (pilot, calibration, measured)")
    parser.add_argument(
        "--repo", type=Path, default=estimate.REPO_DIR, help="where the block's receipts are relative to"
    )
    args = parser.parse_args(argv)
    if not (math.isfinite(args.billed) and args.billed > 0):
        print("cost check: --billed must be a finite, positive amount", file=sys.stderr)
        return 2
    try:
        parameters, forecast = block_estimate(args.preregistration.read_text(encoding="utf-8"), args.repo, rot=args.rot)
        receipts = [receipt for path in args.receipts for receipt in read_receipts(path)]
    except (OSError, ValueError, KeyError) as exc:
        print(f"cost check: {exc}", file=sys.stderr)
        return 2
    try:
        agrees, lines = check(parameters, forecast, receipts, args.billed)
    except KeyError as exc:
        print(f"cost check: a receipt or the block lacks the key {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"cost check: {exc}", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 0 if agrees else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
