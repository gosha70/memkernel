# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The measured run's cost estimate and its runner arguments, read from the preregistration (FR-016).

The estimate is computed, never typed in: from the committed calibration receipts (their token classes, plus
``compaction_tokens_estimate`` at the input price), as mean cost per chain per group, scaled to the preregistered
tasks, arms and runs, at the preregistered prices, plus the preregistered allowance for invalid trials.

    estimate.py --preregistration FILE [--limit USD]   print the estimate (lc-correct: by the approved method, see
                                                        CORRECT_COST_GROUP); with --limit, refuse (exit 1) when the
                                                        estimate plus PREFLIGHT_MARGIN exceeds the limit, or when the
                                                        limit is not the preregistered one
    estimate.py --preregistration FILE --runner-args   print the runner's --task/--arm/--runs/--model arguments; an
                                                        lc-correct preregistration must also hold a complete analysis

    estimate.py --calibration --preregistration FILE [--claude-code-version V] [--limit USD] [--runner-args]
        the lc-correct calibration (#168 steps 4 and 5): refuse (exit 1) unless the image's Claude Code version and
        the limit are the preregistered ones; no cost estimate

The preregistration carries its parameters in exactly one fenced ``json`` block.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from records import read_receipts

SUITE_DIR = Path(__file__).resolve().parent
REPO_DIR = SUITE_DIR.parent.parent
PREFLIGHT_MARGIN = 0.30  # FR-016: preflight refuses when the estimate plus 30 percent exceeds the spend limit
GROUPS = ("lc-retain", "lc-reval", "lc-wiki", "lc-compact")
TOKEN_CLASSES = ("input", "cache_write", "cache_read", "output")
PER_TOKEN = 1_000_000  # prices are USD per million tokens
REQUIRED = (
    "model",
    "tasks",
    "arms",
    "runs_per_arm_per_task",
    "prices_usd_per_mtok",
    "prices_as_of",
    "invalid_allowance",
    "calibration_receipts",
    "spend_limit_usd",
)
CORRECT_GROUP = "lc-correct"  # memkernel-0-16-lifecycle-corrections: its own preregistration and endpoint
NEGATIVE_CONTROL = "bare"
# What an lc-correct measured run's block must add for its analysis (memkernel-0-16 FR-006, D2; #168 step 6)
CORRECT_ANALYSIS = ("primary_treatments", "descriptive_arms", "alpha")
# The lc-correct calibration (FR-003, decision B3): every chain, with the negative control and the informed reference
CALIBRATION_ARMS = (NEGATIVE_CONTROL, "informed")
CALIBRATION_REQUIRED = ("model", "claude_code_version", "tasks", "arms", "runs_per_arm_per_task", "spend_limit_usd")
# The cost method the owner approved for an lc-correct measured run (#168 step 7, 2026-12-17): an lc-correct
# calibration runs only bare and informed, so each measured arm is priced at its own mean cost per chain on
# lc-wiki, a two-session group, in the receipts calibration_receipts names (0.5's measured run). The governed arms
# are priced as memkernel: their curator and governed import make no model call.
CORRECT_COST_GROUP = "lc-wiki"
CORRECT_COST_PROXY = {"memkernel_governed": "memkernel", "memkernel_governed_oracle": "memkernel"}
_JSON_BLOCK = re.compile(r"^```json\n(.*?)^```", re.MULTILINE | re.DOTALL)


def _json_block(text: str, required: tuple[str, ...]) -> dict[str, Any]:
    blocks = _JSON_BLOCK.findall(text)
    if len(blocks) != 1:
        raise ValueError(f"the preregistration must hold exactly one ```json block of parameters, found {len(blocks)}")
    parameters: dict[str, Any] = json.loads(blocks[0])
    missing = [key for key in required if key not in parameters]
    if missing:
        raise ValueError(f"the preregistration's parameters lack: {', '.join(missing)}")
    return parameters


def load_parameters(text: str) -> dict[str, Any]:
    parameters = _json_block(text, ())
    missing = [key for key in REQUIRED if key not in parameters]
    if missing:
        raise ValueError(f"the preregistration's parameters lack: {', '.join(missing)}")
    _check_numbers(parameters)
    return parameters


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _check_numbers(parameters: dict[str, Any]) -> None:
    """A spend check on NaN or a negative price passes anything; refuse such parameters outright."""
    prices = parameters["prices_usd_per_mtok"]
    bad = [] if isinstance(prices, dict) else ["prices_usd_per_mtok"]
    if isinstance(prices, dict):
        bad += [
            f"prices_usd_per_mtok.{cls}" for cls in TOKEN_CLASSES if not (_number(prices.get(cls)) and prices[cls] > 0)
        ]
    runs = parameters["runs_per_arm_per_task"]
    if not (isinstance(runs, int) and not isinstance(runs, bool) and runs > 0):
        bad.append("runs_per_arm_per_task")
    if not (_number(parameters["invalid_allowance"]) and parameters["invalid_allowance"] >= 0):
        bad.append("invalid_allowance")
    if not (_number(parameters["spend_limit_usd"]) and parameters["spend_limit_usd"] > 0):
        bad.append("spend_limit_usd")
    if bad:
        raise ValueError(f"the preregistration's parameters are not finite, positive numbers: {', '.join(bad)}")


def correct_tasks(suite: Path = SUITE_DIR) -> list[str]:
    """Every lc-correct chain in the suite, as qualify.py lists them."""
    return sorted(p.name for p in (suite / "tasks").iterdir() if p.name.startswith(CORRECT_GROUP + "-"))


def load_calibration(text: str, suite: Path = SUITE_DIR) -> dict[str, Any]:
    """The lc-correct calibration's preregistered block: the model, the Claude Code version, exactly every lc-correct
    chain (qualify.py qualifies only a complete calibration), the negative control and the informed reference, R_cal
    as ``runs_per_arm_per_task``, and the spend limit."""
    parameters = _json_block(text, CALIBRATION_REQUIRED)
    problems = []
    for key in ("model", "claude_code_version"):
        if not (isinstance(parameters[key], str) and parameters[key].strip()):
            problems.append(f"{key} must be a non-empty string")
    tasks, planned = parameters["tasks"], correct_tasks(suite)
    if not (isinstance(tasks, list) and all(isinstance(t, str) for t in tasks) and sorted(tasks) == planned):
        problems.append(f"tasks must name every {CORRECT_GROUP} chain once ({len(planned)} in the suite)")
    arms = parameters["arms"]
    if not (
        isinstance(arms, list) and all(isinstance(a, str) for a in arms) and sorted(arms) == sorted(CALIBRATION_ARMS)
    ):
        problems.append(f"arms must be exactly {', '.join(CALIBRATION_ARMS)}")
    runs = parameters["runs_per_arm_per_task"]
    if not (isinstance(runs, int) and not isinstance(runs, bool) and runs > 0):
        problems.append("runs_per_arm_per_task (R_cal) must be a positive integer")
    if not (_number(parameters["spend_limit_usd"]) and parameters["spend_limit_usd"] > 0):
        problems.append("spend_limit_usd must be a finite, positive amount")
    if problems:
        raise ValueError(f"the calibration preregistration is incomplete: {'; '.join(problems)}")
    return parameters


def check_correct_analysis(block: dict[str, Any]) -> None:
    """The lc-correct analysis inputs are complete and consistent (#168 step 6): the negative control and every
    treatment and descriptive arm are preregistered arms; the treatments are distinct, at least one, and never the
    negative control or a descriptive arm; the descriptive arms are distinct and never the negative control; alpha
    lies between 0 and 1."""
    arms, treatments, descriptive = block["arms"], block["primary_treatments"], block["descriptive_arms"]
    problems = []
    if NEGATIVE_CONTROL not in arms:
        problems.append(f"the negative control {NEGATIVE_CONTROL} is not among the arms")
    if not isinstance(treatments, list) or not treatments or len(set(treatments)) != len(treatments):
        problems.append("primary_treatments must be a non-empty list of distinct arms")
    elif NEGATIVE_CONTROL in treatments:
        problems.append(f"primary_treatments may not include the negative control {NEGATIVE_CONTROL}")
    if not isinstance(descriptive, list) or len(set(descriptive)) != len(descriptive):
        problems.append("descriptive_arms must be a list of distinct arms")
    elif NEGATIVE_CONTROL in descriptive:
        problems.append(f"descriptive_arms may not include the negative control {NEGATIVE_CONTROL}")
    elif isinstance(treatments, list) and set(descriptive) & set(treatments):
        problems.append(
            f"an arm is both a treatment and descriptive: {', '.join(sorted(set(descriptive) & set(treatments)))}"
        )
    named = [
        *(treatments if isinstance(treatments, list) else []),
        *(descriptive if isinstance(descriptive, list) else []),
    ]
    unknown = sorted({str(arm) for arm in named} - {str(arm) for arm in arms})
    if unknown:
        problems.append(f"not among the preregistered arms: {', '.join(unknown)}")
    alpha = block["alpha"]
    if not (isinstance(alpha, int | float) and not isinstance(alpha, bool) and 0 < alpha < 1):
        problems.append("alpha must be a number between 0 and 1")
    if problems:
        raise ValueError(f"the {CORRECT_GROUP} analysis is incomplete: {'; '.join(problems)}")


def check_measured_analysis(parameters: dict[str, Any]) -> None:
    """Before a paid session: an lc-correct measured block holds the analysis report.py will need (#168 step 6), so a
    run is never paid for that its report would refuse."""
    if not isinstance(parameters["tasks"], list):
        raise ValueError("tasks must be a list of task IDs")
    correct = {str(task).startswith(CORRECT_GROUP + "-") for task in parameters["tasks"]}
    if correct == {True, False}:
        raise ValueError(f"the preregistration mixes {CORRECT_GROUP} with other groups: each has its own")
    if correct != {True}:
        return
    missing = [key for key in CORRECT_ANALYSIS if key not in parameters]
    if missing:
        raise ValueError(f"the preregistration's parameters lack: {', '.join(missing)}")
    check_correct_analysis(parameters)


def task_group(task_id: str) -> str:
    for group in GROUPS:
        if task_id.startswith(group + "-"):
            return group
    raise ValueError(f"task {task_id} belongs to no lifecycle group")


def arm_groups(arm: str, suite: Path = SUITE_DIR) -> tuple[str, ...]:
    """The groups an arm runs on, from its frozen configuration (empty: every group)."""
    config = json.loads((suite / "arms" / arm / "config.frozen.json").read_text(encoding="utf-8"))
    return tuple(config.get("groups", [])) or GROUPS


def _priced_chains(
    receipts: list[dict[str, Any]], prices: dict[str, float]
) -> dict[tuple[str, str], tuple[str, str, float]]:
    """Each chain's group, arm and cost in USD; the compaction calls' input is priced as input."""
    chains: dict[tuple[str, str], float] = defaultdict(float)
    labels: dict[tuple[str, str], tuple[str, str]] = {}
    for r in receipts:
        key = (r["run_id"], r["chain_id"])
        tokens = sum(r["tokens"][cls] * prices[cls] for cls in TOKEN_CLASSES)
        chains[key] += (tokens + r["compaction_tokens_estimate"] * prices["input"]) / PER_TOKEN
        labels[key] = (r["group"], r["arm"])
    return {key: (*labels[key], chains[key]) for key in sorted(chains)}


def chain_costs(receipts: list[dict[str, Any]], prices: dict[str, float]) -> dict[str, list[float]]:
    """Cost of each calibration chain in USD, by group."""
    by_group: dict[str, list[float]] = defaultdict(list)
    for group, _, cost in _priced_chains(receipts, prices).values():
        by_group[group].append(cost)
    return dict(by_group)


def _correct_estimate(parameters: dict[str, Any], receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """An lc-correct measured run priced by the approved method: each arm's mean cost per CORRECT_COST_GROUP
    chain (its proxy's, for the governed arms), times the preregistered tasks and runs."""
    prices = {k: float(v) for k, v in parameters["prices_usd_per_mtok"].items()}
    by_arm: dict[str, list[float]] = defaultdict(list)
    for group, arm, cost in _priced_chains(receipts, prices).values():
        if group == CORRECT_COST_GROUP:
            by_arm[arm].append(cost)
    chains = int(parameters["runs_per_arm_per_task"]) * len(parameters["tasks"])
    per_arm = {}
    for arm in parameters["arms"]:
        proxy = CORRECT_COST_PROXY.get(arm, arm)
        if not by_arm.get(proxy):
            raise ValueError(f"the receipts hold no {CORRECT_COST_GROUP} chain of {proxy} to price {arm} from")
        mean = sum(by_arm[proxy]) / len(by_arm[proxy])
        label = f"{CORRECT_GROUP} {arm}" + (f" (priced as {proxy})" if proxy != arm else "")
        per_arm[label] = {"chains": chains, "mean_chain_usd": mean, "usd": mean * chains}
    subtotal = sum(a["usd"] for a in per_arm.values())
    return {
        "per_group": per_arm,
        "subtotal_usd": subtotal,
        "total_usd": subtotal * (1 + float(parameters["invalid_allowance"])),
    }


def estimate(parameters: dict[str, Any], receipts: list[dict[str, Any]], suite: Path = SUITE_DIR) -> dict[str, Any]:
    if parameters["tasks"] and all(str(task).startswith(CORRECT_GROUP + "-") for task in parameters["tasks"]):
        return _correct_estimate(parameters, receipts)
    costs = chain_costs(receipts, {k: float(v) for k, v in parameters["prices_usd_per_mtok"].items()})
    runs = int(parameters["runs_per_arm_per_task"])
    chains: dict[str, int] = defaultdict(int)
    for task in parameters["tasks"]:
        group = task_group(task)
        chains[group] += runs * sum(1 for arm in parameters["arms"] if group in arm_groups(arm, suite))
    per_group = {}
    for group in sorted(chains):
        if not costs.get(group):
            raise ValueError(f"the calibration receipts hold no {group} chain to estimate from")
        mean = sum(costs[group]) / len(costs[group])
        per_group[group] = {"chains": chains[group], "mean_chain_usd": mean, "usd": mean * chains[group]}
    subtotal = sum(g["usd"] for g in per_group.values())
    return {
        "per_group": per_group,
        "subtotal_usd": subtotal,
        "total_usd": subtotal * (1 + float(parameters["invalid_allowance"])),
    }


def runner_args(parameters: dict[str, Any]) -> list[str]:
    args = [item for task in parameters["tasks"] for item in ("--task", task)]
    args += [item for arm in parameters["arms"] for item in ("--arm", arm)]
    return [*args, "--runs", str(int(parameters["runs_per_arm_per_task"])), "--model", str(parameters["model"])]


def _calibration_main(args: argparse.Namespace) -> int:
    """The calibration's checks before any paid session: the block, the image's Claude Code version, the limit."""
    try:
        parameters = load_calibration(args.preregistration.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"estimate: {exc}", file=sys.stderr)
        return 1
    preregistered_version = parameters["claude_code_version"]
    if args.claude_code_version is not None and args.claude_code_version != preregistered_version:
        print(
            f"estimate: the image runs Claude Code {args.claude_code_version}, not the preregistered "
            f"{preregistered_version}; refusing",
            file=sys.stderr,
        )
        return 1
    if args.limit is not None:
        preregistered = float(parameters["spend_limit_usd"])
        if not (math.isfinite(args.limit) and args.limit == preregistered):
            print(
                f"estimate: the limit entered, ${args.limit:.2f}, is not the preregistered ${preregistered:.2f}; "
                "refusing",
                file=sys.stderr,
            )
            return 1
    if args.runner_args:
        print("\n".join(runner_args(parameters)))
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="The measured run's cost estimate, from the preregistration")
    parser.add_argument("--preregistration", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=REPO_DIR, help="where calibration_receipts is relative to")
    parser.add_argument("--limit", type=float, help="the workspace's spend limit in USD, as the Console shows it")
    parser.add_argument("--runner-args", action="store_true")
    parser.add_argument("--calibration", action="store_true", help="an lc-correct calibration's preregistration")
    parser.add_argument("--claude-code-version", help="the image's Claude Code version (with --calibration)")
    args = parser.parse_args(argv)
    if args.calibration:
        return _calibration_main(args)
    try:
        parameters = load_parameters(args.preregistration.read_text(encoding="utf-8"))
        check_measured_analysis(parameters)
    except (OSError, ValueError) as exc:
        print(f"estimate: {exc}", file=sys.stderr)
        return 1
    if args.runner_args:
        print("\n".join(runner_args(parameters)))
        return 0
    receipts = read_receipts(args.repo / parameters["calibration_receipts"])
    result = estimate(parameters, receipts)
    for group, g in result["per_group"].items():
        print(f"estimate: {group}: {g['chains']} chains x ${g['mean_chain_usd']:.4f} = ${g['usd']:.2f}")
    print(
        f"estimate: ${result['total_usd']:.2f} (${result['subtotal_usd']:.2f} plus "
        f"{float(parameters['invalid_allowance']):.0%} for invalid trials; prices of {parameters['prices_as_of']}, "
        f"priced from {parameters['calibration_receipts']})"
    )
    if args.limit is None:
        return 0
    if not (math.isfinite(args.limit) and args.limit > 0 and math.isfinite(result["total_usd"])):
        print("estimate: the limit and the estimate must be finite, positive amounts; refusing", file=sys.stderr)
        return 1
    preregistered = float(parameters["spend_limit_usd"])
    if args.limit != preregistered:
        print(
            f"estimate: the limit entered, ${args.limit:.2f}, is not the preregistered ${preregistered:.2f}; refusing",
            file=sys.stderr,
        )
        return 1
    needed = result["total_usd"] * (1 + PREFLIGHT_MARGIN)
    if needed > args.limit:
        print(
            f"estimate: the estimate plus {PREFLIGHT_MARGIN:.0%}, ${needed:.2f}, exceeds the spend limit "
            f"${args.limit:.2f}; refusing",
            file=sys.stderr,
        )
        return 1
    print(f"estimate: plus {PREFLIGHT_MARGIN:.0%}, ${needed:.2f}, is within the spend limit ${args.limit:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
