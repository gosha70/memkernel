# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The measured run's cost estimate and its runner arguments, read from the preregistration (FR-016).

The estimate is computed, never typed in: from the committed calibration receipts (their token classes, plus
``compaction_tokens_estimate`` at the input price), as mean cost per chain per group, scaled to the preregistered
tasks, arms and runs, at the preregistered prices, plus the preregistered allowance for invalid trials.

    estimate.py --preregistration FILE [--limit USD]   print the estimate (lc-correct: by the approved method, see
                                                        CORRECT_COST_GROUP); with --limit, refuse (exit 1) when the
                                                        estimate plus PREFLIGHT_MARGIN exceeds the limit, when the
                                                        limit is not the preregistered one, or when the prices are
                                                        stale (#216: prices_as_of over PRICES_MAX_AGE_DAYS before
                                                        --as-of, default today, or no https prices_source), or when
                                                        the block names one cache_write price instead of
                                                        cache_write_5m and cache_write_1h (#216, change 4)
    estimate.py --preregistration FILE --runner-args   print the runner's --task/--arm/--runs/--model arguments; an
                                                        lc-correct preregistration must also hold a complete analysis

    estimate.py --calibration --preregistration FILE [--claude-code-version V] [--limit USD] [--runner-args]
        the lc-correct calibration (#168 steps 4 and 5): refuse (exit 1) unless the image's Claude Code version and
        the limit are the preregistered ones; no cost estimate

    estimate.py --rot --preregistration FILE [--phase P] [--claude-code-version V] [--limit USD]
        a context-rot phase (pilot, calibration or measured), priced by G1's approved method (memkernel-0-20 plan,
        G1): see rot_estimate; FILE is the phase's parameter block, ROT_REQUIRED. Refuse (exit 1) unless the block is
        phase P's and the image's Claude Code version is the block's; with --limit, the same price and limit checks
    estimate.py --rot --preregistration FILE [--phase P] [--claude-code-version V] --runner-args --invocation KIND
        the same checks, then the runner's --task/--slot/--runs/--phase/--model arguments for one runner invocation:
        the block's tasks of KIND (measured: the four measured groups; resume: lc-rot-resume) with the phase's slots
        for it; nothing when the block has none (a run's slots must suit every task in it, so the two run apart)

The preregistration carries its parameters in exactly one fenced ``json`` block.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import rot
from records import LEGACY_CACHE_WRITE, TOKEN_CLASSES, read_receipts, token_counts

SUITE_DIR = Path(__file__).resolve().parent
REPO_DIR = SUITE_DIR.parent.parent
PREFLIGHT_MARGIN = 0.30  # FR-016: preflight refuses when the estimate plus 30 percent exceeds the spend limit
GROUPS = ("lc-retain", "lc-reval", "lc-wiki", "lc-compact")
PER_TOKEN = 1_000_000  # prices are USD per million tokens
# #216 (4): a block prices each TOKEN_CLASSES class, cache writes by duration. A block written before then names one
# LEGACY_CACHE_WRITE price, the 5-minute rate, and no 1-hour rate: it can price only receipts without 1-hour writes.
LEGACY_PRICE_CLASSES = ("input", LEGACY_CACHE_WRITE, "cache_read", "output")
# #216 (1): before a paid run, the block's prices must have been read within the last PRICES_MAX_AGE_DAYS days,
# from the https page PRICES_SOURCE names, so prices are re-read before every paid run.
PRICES_MAX_AGE_DAYS = 7
PRICES_SOURCE = "prices_source"
PRICES_SOURCE_SCHEME = "https://"
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")  # date.fromisoformat also takes 20261222 and week dates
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
CORRECT_COST_PROXY = {  # #210: the ws012 arms make the same model calls as the arms they copy
    "memkernel_governed": "memkernel",
    "memkernel_governed_oracle": "memkernel",
    "memkernel_governed_ws012": "memkernel",
    "memkernel_governed_oracle_ws012": "memkernel",
}
# The context-rot phases' parameter block (memkernel-0-20 plan §4, G1): the pilot runs the calibration's slots
ROT_PHASES = ("pilot", "calibration", "measured")
ROT_SLOT_TABLE = {"pilot": "calibration", "calibration": "calibration", "measured": "measured"}
ROT_REQUIRED = (
    "phase",
    "model",
    "claude_code_version",
    "tasks",
    "runs_per_slot_per_task",
    "prices_usd_per_mtok",
    "prices_as_of",
    "invalid_allowance",
    "spend_limit_usd",
)
ROT_PILOT_RECEIPTS = "pilot_receipts"  # the calibration's and the measured run's: the pilot's committed receipts files,
# listed in the order they are read (the pilot's measured invocation, then its resume invocation)
# G1's pilot proxy: the largest arm-specific mean chain cost among 0.5's 150 measured lc-compact chains, each chain
# with its compaction estimate priced as input ($0.237997, placebo, at the 0.5 preregistration's 2026-10-26 prices)
PILOT_PROXY_RECEIPTS = "eval/lifecycle-suite/results/measured-20261027T002737Z/receipts.jsonl"
PILOT_PROXY_GROUP = "lc-compact"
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


def _check_numbers(parameters: dict[str, Any], runs_key: str = "runs_per_arm_per_task") -> None:
    """A spend check on NaN or a negative price passes anything; refuse such parameters outright."""
    prices = parameters["prices_usd_per_mtok"]
    bad = [] if isinstance(prices, dict) else ["prices_usd_per_mtok"]
    if isinstance(prices, dict):
        classes = LEGACY_PRICE_CLASSES if LEGACY_CACHE_WRITE in prices else TOKEN_CLASSES
        unknown = sorted(key for key in prices if key not in classes)
        if unknown:  # such as a 1-hour rate beside the one LEGACY_CACHE_WRITE rate: one form or the other
            raise ValueError(
                f"the preregistration's prices_usd_per_mtok names {', '.join(unknown)}: it prices either "
                f"{', '.join(TOKEN_CLASSES)} or, as before #216's change 4, {', '.join(LEGACY_PRICE_CLASSES)}"
            )
        bad += [f"prices_usd_per_mtok.{cls}" for cls in classes if not (_number(prices.get(cls)) and prices[cls] > 0)]
    runs = parameters[runs_key]
    if not (isinstance(runs, int) and not isinstance(runs, bool) and runs > 0):
        bad.append(runs_key)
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


def rates(prices: dict[str, Any]) -> dict[str, float]:
    """Prices by TOKEN_CLASSES class, in either form: one LEGACY_CACHE_WRITE price is the 5-minute rate."""
    return {("cache_write_5m" if k == LEGACY_CACHE_WRITE else k): float(v) for k, v in prices.items()}


def block_prices(parameters: dict[str, Any]) -> dict[str, float]:
    """The block's prices by TOKEN_CLASSES class (rates)."""
    return rates(parameters["prices_usd_per_mtok"])


def priced_tokens(receipt: dict[str, Any], prices: dict[str, Any]) -> float:
    """A receipt's tokens at ``prices`` (either form, see rates), each class at its own rate, in USD times PER_TOKEN.
    Refuses a class with tokens and no price, such as 1-hour cache writes priced by a block without a 1-hour rate."""
    counts, per_class = token_counts(receipt), rates(prices)
    unpriced = [cls for cls in TOKEN_CLASSES if counts[cls] and cls not in per_class]
    if unpriced:
        raise ValueError(
            f"a receipt holds {', '.join(f'{counts[cls]} {cls}' for cls in unpriced)} tokens, and the prices name "
            f"no {', '.join(unpriced)} price"
        )
    return sum(counts[cls] * per_class.get(cls, 0.0) for cls in TOKEN_CLASSES)


def _priced_chains(
    receipts: list[dict[str, Any]], prices: dict[str, float]
) -> dict[tuple[str, str], tuple[str, str, float]]:
    """Each chain's group, arm and cost in USD; the compaction calls' input is priced as input."""
    chains: dict[tuple[str, str], float] = defaultdict(float)
    labels: dict[tuple[str, str], tuple[str, str]] = {}
    for r in receipts:
        key = (r["run_id"], r["chain_id"])
        chains[key] += (priced_tokens(r, prices) + r["compaction_tokens_estimate"] * prices["input"]) / PER_TOKEN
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
    prices = block_prices(parameters)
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
    costs = chain_costs(receipts, block_prices(parameters))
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


def preregistered_tasks(text: str) -> list[Any]:
    """The tasks a parameter block names, whatever kind of block it is."""
    tasks = _json_block(text, ("tasks",))["tasks"]
    if not isinstance(tasks, list):
        raise ValueError("tasks must be a list of task IDs")
    return tasks


def rot_group(task_id: str) -> str:
    for group in rot.GROUPS:
        if task_id.startswith(group + "-"):
            return group
    raise ValueError(f"task {task_id} belongs to no context-rot group")


def load_rot_parameters(text: str) -> dict[str, Any]:
    """A context-rot phase's parameter block: ROT_REQUIRED, and the pilot's receipts for the calibration and the
    measured run; every task in a rot group."""
    parameters = _json_block(text, ROT_REQUIRED)
    if parameters["phase"] not in ROT_PHASES:
        raise ValueError(f"phase must be one of {', '.join(ROT_PHASES)}")
    if parameters["phase"] != "pilot" and ROT_PILOT_RECEIPTS not in parameters:
        raise ValueError(
            f"the parameters lack {ROT_PILOT_RECEIPTS}: the {parameters['phase']} is priced from the pilot"
        )
    if ROT_PILOT_RECEIPTS in parameters:
        files = parameters[ROT_PILOT_RECEIPTS]
        if not (isinstance(files, list) and files and all(isinstance(f, str) and f for f in files)):
            raise ValueError(f"{ROT_PILOT_RECEIPTS} must be a non-empty list of receipts files, read in order")
    tasks = parameters["tasks"]
    if not (
        isinstance(tasks, list) and tasks and all(isinstance(t, str) for t in tasks) and len(set(tasks)) == len(tasks)
    ):
        raise ValueError("tasks must be a non-empty list of distinct task IDs")
    for task in tasks:
        rot_group(task)
    _check_numbers(parameters, "runs_per_slot_per_task")
    return parameters


def pilot_proxy(receipts: list[dict[str, Any]], prices: dict[str, float]) -> tuple[str, float]:
    """G1's pilot proxy: the largest arm-specific mean chain cost among the PILOT_PROXY_GROUP chains, unrounded, with
    the arm it belongs to."""
    by_arm: dict[str, list[float]] = defaultdict(list)
    for group, arm, cost in _priced_chains(receipts, prices).values():
        if group == PILOT_PROXY_GROUP:
            by_arm[arm].append(cost)
    if not by_arm:
        raise ValueError(f"the receipts hold no {PILOT_PROXY_GROUP} chain to price the pilot from")
    return max(((arm, sum(costs) / len(costs)) for arm, costs in by_arm.items()), key=lambda item: (item[1], item[0]))


def pilot_means(receipts: list[dict[str, Any]], prices: dict[str, float]) -> dict[tuple[str, str], float]:
    """Each complete pilot (group, condition) mean (owner, 2026-12-22): the mean cost of the condition's full-length
    chains, every session recorded; a chain cut short by an invalid session or a seed failure is left out."""
    sessions: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in receipts:
        if r["group"] in rot.GROUPS and r.get("slot"):
            sessions[(r["run_id"], r["chain_id"])].append(r)
    full = [
        chain
        for chain in sessions.values()
        if all(r["stage"] != "seed" for r in chain)
        and sorted(int(r["position"]) for r in chain) == list(range(int(chain[0]["chain_length"])))
    ]
    priced = _priced_chains([r for chain in full for r in chain], prices)
    by: dict[tuple[str, str], list[float]] = defaultdict(list)
    for chain in full:
        by[(chain[0]["group"], chain[0]["slot"])].append(priced[(chain[0]["run_id"], chain[0]["chain_id"])][2])
    return {key: sum(costs) / len(costs) for key, costs in sorted(by.items())}


def rot_estimate_sources(parameters: dict[str, Any]) -> list[str]:
    """The receipts files a context-rot phase is priced from, in reading order: the pilot proxy for the pilot, else
    the block's pilot_receipts. ``cost_check.py`` uses the same rule."""
    return [PILOT_PROXY_RECEIPTS] if parameters["phase"] == "pilot" else list(parameters[ROT_PILOT_RECEIPTS])


def rot_estimate(parameters: dict[str, Any], receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """A context-rot phase by G1's approved method, repriced at the phase's prices: every chain of the phase's slots
    (ROT_SLOT_TABLE) for each task and run. The pilot: each chain at the pilot proxy. The calibration: each (group,
    condition) at its complete pilot mean, refusing a condition without one. The measured run: a condition at its
    complete pilot mean, else (an arm the pilot did not run, or no full-length chain) the group's largest complete
    mean, else the largest across groups, else refuse. Then the invalid-trial allowance; the preflight margin is the
    limit check's."""
    prices = block_prices(parameters)
    phase, runs = parameters["phase"], int(parameters["runs_per_slot_per_task"])
    tasks: dict[str, int] = defaultdict(int)
    for task in parameters["tasks"]:
        tasks[rot_group(task)] += 1
    if phase == "pilot":
        proxy_arm, proxy = pilot_proxy(receipts, prices)
    else:
        means = pilot_means(receipts, prices)
    per_slot: dict[str, dict[str, Any]] = {}
    for group in sorted(tasks):
        for arm, variant in rot.allowed_slots(ROT_SLOT_TABLE[phase], group):
            slot = rot.slot_name(arm, variant)
            if phase == "pilot":
                mean, basis = proxy, f"the pilot proxy: 0.5 {PILOT_PROXY_GROUP} {proxy_arm}"
            elif (group, slot) in means:
                mean, basis = means[(group, slot)], "its pilot mean"
            elif phase == "calibration":
                raise ValueError(f"the pilot receipts hold no full-length {group} {slot} chain to price it from")
            else:
                own = {s: m for (g, s), m in means.items() if g == group}
                if own:
                    worst = max(own, key=lambda s: (own[s], s))
                    mean, basis = own[worst], f"the group's largest pilot mean, {worst}"
                elif means:
                    (g, worst) = max(means, key=lambda key: (means[key], key))
                    mean, basis = means[(g, worst)], f"the largest pilot mean, {g} {worst}"
                else:
                    raise ValueError(f"the pilot receipts hold no full-length chain to price {group} {slot} from")
            chains = runs * tasks[group]
            per_slot[f"{group} {slot}"] = {
                "chains": chains,
                "mean_chain_usd": mean,
                "usd": mean * chains,
                "basis": basis,
            }
    subtotal = sum(g["usd"] for g in per_slot.values())
    return {
        "per_group": per_slot,
        "subtotal_usd": subtotal,
        "total_usd": subtotal * (1 + float(parameters["invalid_allowance"])),
    }


def check_prices_fresh(parameters: dict[str, Any], today: date) -> tuple[bool, str]:
    """#216 (1): the block's prices were read at most PRICES_MAX_AGE_DAYS days before ``today`` (not after it), from
    the https page its ``prices_source`` names. Returns whether it passes, and the line to print."""
    source = parameters.get(PRICES_SOURCE)
    if not (isinstance(source, str) and source.startswith(PRICES_SOURCE_SCHEME)):
        return False, f"estimate: the block names no {PRICES_SOURCE} (an https URL of the price page); refusing"
    try:
        if not _ISO_DATE.match(str(parameters["prices_as_of"])):
            raise ValueError("not YYYY-MM-DD")
        read_on = date.fromisoformat(str(parameters["prices_as_of"]))
    except ValueError:
        return False, f"estimate: prices_as_of {parameters['prices_as_of']!r} is not a date (YYYY-MM-DD); refusing"
    age = (today - read_on).days
    if age < 0:
        return False, f"estimate: prices_as_of {read_on} is after today, {today}; refusing"
    if age > PRICES_MAX_AGE_DAYS:
        return False, (
            f"estimate: the prices of {read_on} are {age} days old, more than {PRICES_MAX_AGE_DAYS}; re-read them "
            f"from {source} and update the block; refusing"
        )
    return True, f"estimate: prices of {read_on}, {age} day(s) old, from {source}"


def check_prices_by_duration(parameters: dict[str, Any]) -> tuple[bool, str]:
    """#216 (4): a paid run's block prices both cache-write durations. A block with one LEGACY_CACHE_WRITE price, as
    every block before change 4 has, is still priced as before, but never starts a paid run."""
    if LEGACY_CACHE_WRITE in parameters["prices_usd_per_mtok"]:
        return False, (
            f"estimate: the block names one {LEGACY_CACHE_WRITE} price; a paid run's block names cache_write_5m and "
            "cache_write_1h, each from the price page; refusing"
        )
    return True, ""


def preflight(total: float, parameters: dict[str, Any], limit: float, today: date) -> tuple[bool, list[str]]:
    """Every check before the key: the prices are fresh (#216), price both cache-write durations (#216, change 4),
    then the spend limit (FR-016)."""
    fresh, line = check_prices_fresh(parameters, today)
    if not fresh:
        return False, [line]
    by_duration, duration_line = check_prices_by_duration(parameters)
    if not by_duration:
        return False, [line, duration_line]
    passed, limit_line = check_limit(total, parameters, limit)
    return passed, [line, limit_line]


def check_limit(total: float, parameters: dict[str, Any], limit: float) -> tuple[bool, str]:
    """The preflight check (FR-016): the limit entered is the preregistered one, and the estimate plus
    PREFLIGHT_MARGIN is within it. Returns whether it passes, and the line to print."""
    if not (math.isfinite(limit) and limit > 0 and math.isfinite(total)):
        return False, "estimate: the limit and the estimate must be finite, positive amounts; refusing"
    preregistered = float(parameters["spend_limit_usd"])
    if limit != preregistered:
        return (
            False,
            f"estimate: the limit entered, ${limit:.2f}, is not the preregistered ${preregistered:.2f}; refusing",
        )
    needed = total * (1 + PREFLIGHT_MARGIN)
    if needed > limit:
        return False, (
            f"estimate: the estimate plus {PREFLIGHT_MARGIN:.0%}, ${needed:.2f}, exceeds the spend limit "
            f"${limit:.2f}; refusing"
        )
    return True, f"estimate: plus {PREFLIGHT_MARGIN:.0%}, ${needed:.2f}, is within the spend limit ${limit:.2f}"


def rot_runner_args(parameters: dict[str, Any], invocation: str) -> list[str]:
    """The runner's arguments for one invocation of a context-rot phase: the block's tasks of ``invocation``'s kind
    (rot.MEASURED_KIND or rot.RESUME_KIND), each slot the phase's table allows for that kind, the runs, the runner's
    phase and the model, last; empty when the block names no task of that kind."""
    tasks = [task for task in parameters["tasks"] if rot.kind(rot_group(task)) == invocation]
    if not tasks:
        return []
    phase = ROT_SLOT_TABLE[parameters["phase"]]
    slots = rot.allowed_slots(phase, rot_group(tasks[0]))
    args = [item for task in tasks for item in ("--task", task)]
    args += [item for slot in slots for item in ("--slot", rot.slot_name(*slot))]
    runs = str(int(parameters["runs_per_slot_per_task"]))
    return [*args, "--runs", runs, "--phase", phase, "--model", str(parameters["model"])]


def _rot_main(args: argparse.Namespace) -> int:
    """A context-rot phase's checks: the block is the expected phase's and names the image's Claude Code version;
    then with --runner-args one invocation's arguments, or else the estimate and, with --limit, its preflight check."""
    try:
        parameters = load_rot_parameters(args.preregistration.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"estimate: {exc}", file=sys.stderr)
        return 1
    if args.phase is not None and parameters["phase"] != args.phase:
        print(f"estimate: the block is the {parameters['phase']}'s, not the {args.phase}'s; refusing", file=sys.stderr)
        return 1
    version = parameters["claude_code_version"]
    if args.claude_code_version is not None and args.claude_code_version != version:
        print(
            f"estimate: the image runs Claude Code {args.claude_code_version}, not the block's {version}; refusing",
            file=sys.stderr,
        )
        return 1
    if args.runner_args:
        if args.invocation is None:
            print("estimate: --rot --runner-args needs --invocation measured or resume", file=sys.stderr)
            return 1
        print("\n".join(rot_runner_args(parameters, args.invocation)))
        return 0
    try:
        sources = rot_estimate_sources(parameters)
        receipts = [receipt for source in sources for receipt in read_receipts(args.repo / source)]
        source = ", ".join(sources)
        result = rot_estimate(parameters, receipts)
    except (OSError, ValueError) as exc:
        print(f"estimate: {exc}", file=sys.stderr)
        return 1
    for slot, g in result["per_group"].items():
        print(f"estimate: {slot}: {g['chains']} chains x ${g['mean_chain_usd']:.4f} ({g['basis']}) = ${g['usd']:.2f}")
    print(
        f"estimate: the {parameters['phase']}: ${result['total_usd']:.2f} (${result['subtotal_usd']:.2f} plus "
        f"{float(parameters['invalid_allowance']):.0%} for invalid trials; prices of {parameters['prices_as_of']}, "
        f"priced from {source})"
    )
    if args.limit is None:
        return 0
    return _report_preflight(result["total_usd"], parameters, args)


def _report_preflight(total: float, parameters: dict[str, Any], args: argparse.Namespace) -> int:
    passed, lines = preflight(total, parameters, args.limit, args.as_of)
    for line in lines[:-1]:
        print(line)
    print(lines[-1], file=sys.stdout if passed else sys.stderr)
    return 0 if passed else 1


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
    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        default=datetime.now(UTC).date(),
        help="with --limit: the date the prices' age is counted to (default: today, UTC)",
    )
    parser.add_argument("--runner-args", action="store_true")
    parser.add_argument("--calibration", action="store_true", help="an lc-correct calibration's preregistration")
    parser.add_argument("--claude-code-version", help="the image's Claude Code version (with --calibration or --rot)")
    parser.add_argument("--rot", action="store_true", help="a context-rot phase's parameter block (pilot, calibration "
                        "or measured)")  # fmt: skip
    parser.add_argument("--phase", choices=ROT_PHASES, help="with --rot: the phase the block must be")
    parser.add_argument("--invocation", choices=(rot.MEASURED_KIND, rot.RESUME_KIND),
                        help="with --rot --runner-args: which runner invocation's arguments")  # fmt: skip
    args = parser.parse_args(argv)
    if args.calibration:
        return _calibration_main(args)
    if args.rot:
        return _rot_main(args)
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
    return _report_preflight(result["total_usd"], parameters, args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
