# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The context-rot groups' task model, slots, completeness, qualification and scoring
(specs/memkernel-0-20-context-rescue-evidence FR-003, FR-006, plan §3).

Shared by runner.py (which runs slots), qualify.py (which qualifies chains from a calibration) and report.py (which
refuses an incomplete phase and scores the primary comparison). Standard library only.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

MEASURED_GROUPS = ("lc-rot-compact", "lc-rot-distractor", "lc-rot-repetition", "lc-rot-dilution")
RESUME_GROUP = "lc-rot-resume"  # D9: descriptive, outside the Holm family
GROUPS = (*MEASURED_GROUPS, RESUME_GROUP)
WITH_EFFECT, EFFECT_REMOVED = "with_effect", "effect_removed"
VARIANTS = (WITH_EFFECT, EFFECT_REMOVED)
MEASURED_KIND, RESUME_KIND = "measured", "resume"
INFORMED, BASELINE, FIXED = "informed_rot", "memkernel_05", "memkernel_fixed"

# The allowed (arm, variant) slots per phase and kind of group (plan §3); the pilot runs the calibration's.
SLOT_TABLE: dict[str, dict[str, list[tuple[str, str]]]] = {
    "calibration": {
        MEASURED_KIND: [(INFORMED, WITH_EFFECT), (BASELINE, WITH_EFFECT), (BASELINE, EFFECT_REMOVED)],
        RESUME_KIND: [(INFORMED, WITH_EFFECT), (BASELINE, WITH_EFFECT)],
    },
    "measured": {
        MEASURED_KIND: [
            (FIXED, WITH_EFFECT),
            (BASELINE, WITH_EFFECT),
            ("bare", WITH_EFFECT),
            ("claude_md", WITH_EFFECT),
        ],
        RESUME_KIND: [(FIXED, WITH_EFFECT), (BASELINE, WITH_EFFECT), ("bare", WITH_EFFECT), ("claude_md", WITH_EFFECT)],
    },
}

ROT_FIELDS = ("rot", "variants", "seed", "reference", "exclusion", "mechanism")
OVERRIDES = ("drop_steps", "merge_steps", "delete_seeded")
EXCLUSION_RULES = {"non_checkpoint_fact": "pattern", "seed_record_gone": "key"}
SEED_RECORD_KEYS = {"key", "content", "type", "importance", "tags", "checkpoint"}
SEED_PAGE_KEYS = {"source", "old_rule", "new_rule"}
# The no-cost mechanism check's fields (plan-pilot.md PR B): ``stale``, the pattern of the stale or competing content
# 0.5's injected block shows with the effect; ``crowded_out``, the deciding record's pattern, for lc-rot-dilution; and
# ``agent_checkpoint``, the checkpoint lc-rot-compact's exposure step asks the agent to save, which the check retains
# in the agent's place.
MECHANISM_KEYS = {"stale": None, "crowded_out": "lc-rot-dilution", "agent_checkpoint": "lc-rot-compact"}


def kind(group: str) -> str:
    return RESUME_KIND if group == RESUME_GROUP else MEASURED_KIND


def slot_name(arm: str, variant: str) -> str:
    return f"{arm}:{variant}"


def parse_slot(value: str) -> tuple[str, str]:
    arm, _, variant = value.partition(":")
    if not arm or variant not in VARIANTS:
        raise ValueError(f"--slot {value!r}: expected ARM:VARIANT with a variant in {', '.join(VARIANTS)}")
    return arm, variant


def allowed_slots(
    phase: str, group: str, schedule: dict[str, list[tuple[str, str]]] | None = None
) -> list[tuple[str, str]]:
    """The slots ``phase`` allows for ``group``: the fixed table, or the test suite's internal schedule."""
    table = schedule if schedule is not None else SLOT_TABLE.get(phase, {})
    return list(table.get(kind(group), []))


# ── the task model ────────────────────────────────────────────


def validate_task(raw: dict[str, Any]) -> None:
    """A rot task's own fields (plan §3), checked on load; raises ValueError naming the first problem."""
    name = raw.get("task_id", "?")
    if not isinstance(raw.get("rot"), dict) or not {"effect", "change", "mechanism"} <= set(raw["rot"]):
        raise ValueError(f"{name}: rot needs effect, change and mechanism")
    if not isinstance(raw.get("reference"), str) or not raw["reference"].strip():
        raise ValueError(f"{name}: reference (the informed reference's brief) is required")
    variants = raw.get("variants", {})
    if not isinstance(variants, dict) or set(variants) - {EFFECT_REMOVED}:
        raise ValueError(f"{name}: variants may name only {EFFECT_REMOVED}")
    if kind(raw["group"]) == MEASURED_KIND and EFFECT_REMOVED not in variants:
        raise ValueError(f"{name}: a measured group needs variants.{EFFECT_REMOVED}")
    overrides = variants.get(EFFECT_REMOVED, {})
    if EFFECT_REMOVED in variants and (
        not isinstance(overrides, dict) or not overrides or set(overrides) - set(OVERRIDES)
    ):
        raise ValueError(f"{name}: {EFFECT_REMOVED} overrides are {', '.join(OVERRIDES)}, at least one")
    seed = raw.get("seed", {"records": [], "pages": []})
    keys = set()
    for record in seed.get("records", []):
        if set(record) - SEED_RECORD_KEYS or not {"key", "content", "type"} <= set(record):
            raise ValueError(
                f"{name}: a seed record has key, content, type and optionally importance, tags, checkpoint"
            )
        keys.add(record["key"])
    for item in seed.get("pages", []):
        if set(item) != SEED_PAGE_KEYS or item["source"] not in keys or item["old_rule"] == item["new_rule"]:
            raise ValueError(f"{name}: a seed page names a seeded source and a different old and new rule")
    for key in overrides.get("delete_seeded", []):
        if key not in keys:
            raise ValueError(f"{name}: delete_seeded names {key!r}, which is not seeded")
    mechanism = raw.get("mechanism")
    if mechanism is not None:
        if not isinstance(mechanism, dict) or "stale" not in mechanism or set(mechanism) - set(MECHANISM_KEYS):
            raise ValueError(f"{name}: mechanism has stale and, by group, crowded_out or agent_checkpoint")
        for key, value in mechanism.items():
            if MECHANISM_KEYS[key] not in (None, raw["group"]):
                raise ValueError(f"{name}: mechanism.{key} is for {MECHANISM_KEYS[key]} only")
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name}: mechanism.{key} must be a non-empty string")
            if key != "agent_checkpoint":
                try:
                    re.compile(value)
                except re.error as exc:
                    raise ValueError(f"{name}: mechanism.{key} is not a valid pattern: {exc}") from exc
    exclusion = raw.get("exclusion")
    if exclusion is not None:
        rule = exclusion.get("rule") if isinstance(exclusion, dict) else None
        if rule not in EXCLUSION_RULES or set(exclusion) != {"rule", EXCLUSION_RULES[rule]}:
            raise ValueError(f"{name}: exclusion is non_checkpoint_fact with a pattern, or seed_record_gone with a key")
        if rule == "non_checkpoint_fact":
            re.compile(exclusion["pattern"])
        elif exclusion["key"] not in keys:
            raise ValueError(f"{name}: exclusion names {exclusion['key']!r}, which is not seeded")


# ── completeness, qualification, eligibility and scoring ──────


def _trials(receipts: list[dict[str, Any]]) -> dict[tuple[str, str, int], list[dict[str, Any]]]:
    """A phase's receipts by (task, slot, run)."""
    by: dict[tuple[str, str, int], list[dict[str, Any]]] = defaultdict(list)
    for receipt in receipts:
        by[(receipt["task_id"], str(receipt.get("slot")), int(receipt["run_index"]))].append(receipt)
    return by


def completeness(receipts: list[dict[str, Any]], schedule: list[tuple[str, str]], runs: int) -> list[str]:
    """What is missing or doubled against the phase's schedule of (task, slot) for ``runs`` runs: every (task, slot,
    run) present exactly once, as all its session receipts each recorded once, or one pre-session failure receipt
    (stage seed) and no session receipt. Empty when complete."""
    by = _trials(receipts)
    problems: list[str] = []
    expected = {(task, slot, run) for task, slot in schedule for run in range(runs)}
    for key in sorted(set(by) - expected):
        problems.append(f"{key[0]} {key[1]} r{key[2]}: not in the schedule")
    for task, slot, run in sorted(expected):
        trial = by.get((task, slot, run), [])
        label = f"{task} {slot} r{run}"
        if not trial:
            problems.append(f"{label}: missing")
            continue
        seeds = [r for r in trial if r["stage"] == "seed"]
        if seeds:
            if len(trial) != 1:
                problems.append(f"{label}: a pre-session failure receipt beside session receipts")
            continue
        positions = sorted(int(r["position"]) for r in trial)
        length = int(trial[0]["chain_length"])
        stopped = any(not r["valid"] for r in trial)  # a chain stops at its first invalid session
        if len(set(positions)) != len(positions):
            problems.append(f"{label}: a session recorded more than once")
        elif positions != list(range(len(positions))) or (len(positions) != length and not stopped):
            problems.append(f"{label}: sessions {positions} of {length}")
    return problems


def trial_result(trial: list[dict[str, Any]]) -> str:
    """One (task, slot, run): ``excluded`` (an exclusion rule held for any session), ``invalid``, ``passed`` or
    ``failed`` (the evaluation session's outcome)."""
    if any((r.get("exclusion") or {}).get("excluded") for r in trial):
        return "excluded"
    if any(not r["valid"] for r in trial):
        return "invalid"
    final = max(trial, key=lambda r: int(r["position"]))
    return "passed" if final.get("outcome") == "passed" else "failed"


def qualify_chain(results: dict[str, list[str]]) -> tuple[bool, str]:
    """FR-006 for a measured rot group, from each calibration slot's trial results: at least one valid trial in each
    slot; every valid informed and effect-removed trial passes; the baseline with the effect fails most of its valid
    trials. Excluded and invalid trials are not valid."""
    informed = _valid(results.get(slot_name(INFORMED, WITH_EFFECT), []))
    present = _valid(results.get(slot_name(BASELINE, WITH_EFFECT), []))
    removed = _valid(results.get(slot_name(BASELINE, EFFECT_REMOVED), []))
    for slot, valid in (
        (INFORMED, informed),
        (f"{BASELINE} with the effect", present),
        (f"{BASELINE} without", removed),
    ):
        if not valid:
            return False, f"no valid trial of {slot}"
    if any(r != "passed" for r in informed):
        return False, f"{INFORMED} failed {sum(r != 'passed' for r in informed)} of {len(informed)}"
    if any(r != "passed" for r in removed):
        return False, f"{BASELINE} without the effect failed {sum(r != 'passed' for r in removed)} of {len(removed)}"
    failed = sum(r == "failed" for r in present)
    if failed * 2 <= len(present):
        return False, f"{BASELINE} with the effect failed only {failed} of {len(present)}"
    return True, "qualified"


def resume_eligible(results: dict[str, list[str]]) -> tuple[bool, str]:
    """D9's descriptive rule for lc-rot-resume, outside the Holm family: at least one valid trial in each of its two
    calibration slots; every valid informed trial passes; the baseline passes most of its valid trials, so there is
    something for memkernel_fixed to lose."""
    informed = _valid(results.get(slot_name(INFORMED, WITH_EFFECT), []))
    baseline = _valid(results.get(slot_name(BASELINE, WITH_EFFECT), []))
    if not informed or not baseline:
        return False, "no valid trial of " + (INFORMED if not informed else BASELINE)
    if any(r != "passed" for r in informed):
        return False, f"{INFORMED} failed {sum(r != 'passed' for r in informed)} of {len(informed)}"
    passed = sum(r == "passed" for r in baseline)
    if passed * 2 <= len(baseline):
        return False, f"{BASELINE} passed only {passed} of {len(baseline)}"
    return True, "eligible"


def _valid(results: list[str]) -> list[str]:
    return [r for r in results if r in ("passed", "failed")]


def slot_results(receipts: list[dict[str, Any]]) -> dict[str, dict[str, list[str]]]:
    """Per task, per slot: the trial results, in run order."""
    out: dict[str, dict[str, list[str]]] = defaultdict(dict)
    for (task, slot, _run), trial in sorted(_trials(receipts).items()):
        out[task].setdefault(slot, []).append(trial_result(trial))
    return out


def chain_verdicts(receipts: list[dict[str, Any]], treatment: str = FIXED, control: str = BASELINE) -> dict[str, Any]:
    """The primary comparison as report.chain_verdicts scores lc-correct (plan §3): over a chain's valid pairs (same
    task and run, both trials scored), the chain is won when the treatment passes more often, lost when less often,
    tied otherwise. A trial excluded in either arm removes that pair (counted in ``pairs_excluded``); a chain without a
    valid pair has no verdict."""
    by = _trials(receipts)
    tasks = sorted({task for task, _slot, _run in by})
    wins = losses = ties = pairs = excluded = 0
    for task in tasks:
        diff = count = 0
        runs = sorted({run for t, _slot, run in by if t == task})
        for run in runs:
            a = trial_result(by.get((task, slot_name(treatment, WITH_EFFECT), run), []) or [{"valid": False}])
            b = trial_result(by.get((task, slot_name(control, WITH_EFFECT), run), []) or [{"valid": False}])
            if a in ("passed", "failed") and b in ("passed", "failed"):
                diff += (a == "passed") - (b == "passed")
                count += 1
            elif "excluded" in (a, b):
                excluded += 1
        if count:
            pairs += count
            wins += diff > 0
            losses += diff < 0
            ties += diff == 0
    return {
        "chains": wins + losses + ties,
        "pairs": pairs,
        "ahead": wins,
        "behind": losses,
        "tied": ties,
        "pairs_excluded": excluded,
    }
