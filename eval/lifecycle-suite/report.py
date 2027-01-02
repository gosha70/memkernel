#!/usr/bin/env python3
# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Derive the lifecycle report from committed receipts alone (FR-015a, FR-017, FR-018).

    report.py --receipts results/<run>/receipts.jsonl [--receipts ...] --params report-params.json > report.md
    report.py ... --preregistration FILE [--hook-tokens results/<run>/hook-tokens.jsonl]   a measured run; for the
        context-rot groups, the SessionStart blocks' counted tokens (count_tokens.py) go in the hook table

Trial = one chain (task, arm, run). A trial is valid when every session in it
is valid and it reached its evaluation session; its outcome is the evaluation
session's outcome, and timeouts, failed hooks and missing answers count as
failures. A pair (task, run) enters a comparison only when both arms' trials
are valid. Calibration receipts are summarised separately and never scored.
The output is deterministic: the same receipts and parameters give the same
bytes.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from math import ceil, comb
from pathlib import Path
from typing import Any

import rot
from estimate import (
    CORRECT_GROUP,
    NEGATIVE_CONTROL,
    check_correct_analysis,
    load_parameters,
    load_rot_parameters,
    preregistered_tasks,
    rot_group,
)
from records import (
    AUTHENTICATION_ERROR,
    AUTHENTICATION_STATUSES,
    CALIBRATION_ONLY_SCHEMA_VERSION,
    read_receipts,
    sha256_bytes,
    token_counts,
    validate_report_receipt,
)

TREATMENT = "memkernel"
REPORTED_DIAGNOSTICS = {  # receipt key: report column (FR-018); read for wiki_studio, counted for every arm
    "wiki_studio_nested_model_calls": "Bash calls running `wiki-studio ingest`/`query` (of all Bash calls)",
    "direct_wiki_writes": "Write/Edit calls under the wiki (of all Write/Edit calls)",
}
NESTED_MODEL_DIAGNOSTIC = "wiki_studio_nested_model_calls"
SECOND_TREATMENT = "wiki_studio"  # its own comparison, never in memkernel's label (FR-016)
GROUPS = ("lc-retain", "lc-reval", "lc-wiki", "lc-compact")
COMPACT_GROUP = "lc-compact"
ANSWER_CLASSES = ("informed", "obsolete", "other")
OTHER_REASONS = ("no_line", "unreadable", "wrong_value")  # why an lc-correct answer is other
GOVERNED_ARMS = (  # the arms whose end state the gate check reads
    "memkernel_governed",
    "memkernel_governed_oracle",
    "memkernel_governed_ws012",  # #210: checked by wiki-studio's api.gate_check
    "memkernel_governed_oracle_ws012",
)
# api_errors keys of an authentication refusal (FR-015a (c)); any other key is a non-authentication API error
AUTHENTICATION_KEYS = frozenset({*(str(status) for status in AUTHENTICATION_STATUSES), AUTHENTICATION_ERROR})
CONFIDENCE = 0.95  # the bootstrap interval's level (FR-016)
# What the analysis takes from the preregistration's parameter block, never from --params (FR-016)
PREREGISTERED = (
    "model",
    "arms",
    "primary_comparators",
    "secondary_comparators",
    "alpha",
    "no_gain_band_points",
    "bootstrap_resamples",
    "bootstrap_seed",
    "min_pairs_inferential",
    "min_tasks_inferential",
    "min_valid_pairs_lc_compact",
    "min_valid_pairs_wiki_studio",
)
# What an lc-correct analysis takes from its own preregistration's block (memkernel-0-16 FR-006, D2; #168 step 6): the
# treatments, each against the negative control in one Holm family, and the arms reported beside them, outside it
CORRECT_PREREGISTERED = ("model", "arms", "primary_treatments", "descriptive_arms", "alpha")
# What a context-rot measured run's analysis takes from its preregistration's block (memkernel-0-20 plan §4; owner,
# 2026-12-22): the chains, the runs, alpha, and D5's minimum of qualified chains for a group to be measured
ROT_PREREGISTERED = ("model", "tasks", "runs_per_slot_per_task", "alpha", "min_qualified_chains")
NOT_APPLICABLE = "not applicable"  # a hook other than SessionStart: its output never reaches the model (D10 (d))
LABEL_GAIN, LABEL_LOSS, LABEL_EQUIVALENT, LABEL_NONE = "gain", "loss", "equivalent", "no detectable difference"
OUTSIDE_FAMILY = "descriptive (outside the family)"
DISAGREE = "the test's direction and the mean's sign disagree"  # FR-016, amended 2026-10-24 (second amendment)


@dataclass(frozen=True)
class Trial:
    run_id: str
    task_id: str
    group: str
    arm: str
    run_index: int
    valid: bool
    invalid_reason: str | None
    outcome: str | None
    tokens: dict[str, int]
    diagnostics: dict[str, tuple[int, int]]  # summed over the trial's sessions: (numerator, denominator)
    truncated: bool = False  # excluded by truncation (FR-015a): neither invalid nor scored
    answer_class: str | None = None  # lc-correct: informed, obsolete or other (memkernel-0-16 FR-001)
    gate_breaches: int | None = None  # governed arms: pages landed without the gate's records (FR-004)
    other_reason: str | None = None  # lc-correct, for other: no_line, unreadable or wrong_value
    gate_checker: str | None = None  # #210: the gate record's checker; None for the suite's gate() or no record
    unusable_receipts: tuple[tuple[str, str], ...] = ()  # #210: (path, reason) of each receipt api.gate_check listed
    gate_unchecked: bool = False  # #210: the gate check could not run (the record carries its error)

    @property
    def scored(self) -> bool:
        return self.valid and not self.truncated


def carries_api_error(receipt: dict[str, Any]) -> bool:
    """A non-authentication API error event in the session (FR-015a, Truncated run)."""
    return any(key not in AUTHENTICATION_KEYS for key in receipt.get("api_errors", {}))


def truncated_sessions(receipts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each run's strict tail of sessions that carry a non-authentication API error, ordered by started_at across the
    run; a single later session without one leaves the run untruncated, and those errors stay scored."""
    by_run: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for receipt in receipts:
        by_run[receipt["run_id"]].append(receipt)
    tail: list[dict[str, Any]] = []
    for run_id in sorted(by_run):
        ordered = sorted(by_run[run_id], key=lambda r: (r["started_at"], r["chain_id"], r["position"]))
        start = len(ordered)
        while start > 0 and carries_api_error(ordered[start - 1]):
            start -= 1
        tail += ordered[start:]
    return tail


def assemble(receipts: list[dict[str, Any]], truncated: list[dict[str, Any]] | None = None) -> list[Trial]:
    """One trial per (run_id, chain_id); duplicate sessions are rejected rather than merged, and so is a chain whose
    sessions do not start at position 0 or skip one. A trial with any truncated session is excluded by truncation,
    whatever else it is."""
    cut = {(r["run_id"], r["chain_id"]) for r in truncated or []}
    chains: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    seen: set[tuple[str, str, int]] = set()
    for receipt in receipts:
        key = (receipt["run_id"], receipt["chain_id"], receipt["position"])
        if key in seen:
            raise ValueError(f"duplicate receipt for run {key[0]}, chain {key[1]}, position {key[2]}")
        seen.add(key)
        chains[(receipt["run_id"], receipt["chain_id"])].append(receipt)
    trials = []
    for run_id, chain_id in sorted(chains):
        sessions = sorted(chains[(run_id, chain_id)], key=lambda r: r["position"])
        positions = [r["position"] for r in sessions]
        if positions != list(range(len(positions))):  # a chain starts at session 0 and has no gap
            raise ValueError(f"run {run_id}, chain {chain_id}: sessions {positions} do not run 0..n without a gap")
        first, last = sessions[0], sessions[-1]
        invalid = next((r["invalid_reason"] for r in sessions if not r["valid"]), None)
        if invalid is None and last["stage"] != "evaluation":
            invalid = "evaluation_not_reached"
        outcome = None
        if invalid is None:
            # a timeout in any session is the trial's outcome (FR-015a)
            outcome = "timeout" if any(r["outcome"] == "timeout" for r in sessions) else last["outcome"]
        tokens = {key: sum(_tokens(r)[key] for r in sessions) for key in SHOWN_TOKEN_CLASSES}
        diagnostics = {
            name: (
                sum(r.get("diagnostics", {}).get(name, {}).get("numerator", 0) for r in sessions),
                sum(r.get("diagnostics", {}).get(name, {}).get("denominator", 0) for r in sessions),
            )
            for name in REPORTED_DIAGNOSTICS
        }
        trials.append(
            Trial(
                run_id,
                first["task_id"],
                first["group"],
                first["arm"],
                first["run_index"],
                invalid is None,
                invalid,
                outcome,
                tokens,
                diagnostics,
                (run_id, chain_id) in cut,
                last.get("answer_class"),
                len(last["gate"].get("breaches", [])) if isinstance(last.get("gate"), dict) else None,
                last.get("other_reason"),
                *_gate_fields(last.get("gate")),
                isinstance(last.get("gate"), dict) and "error" in last["gate"],
            )
        )
    return trials


def _gate_fields(gate: Any) -> tuple[str | None, tuple[tuple[str, str], ...]]:
    """#210: the gate record's checker, and the (path, reason) of each receipt ``api.gate_check`` could not use."""
    if not isinstance(gate, dict):
        return None, ()
    listed = (gate.get("gate_check") or {}).get("unusable_receipts") or []
    return gate.get("checker"), tuple((str(u.get("path")), str(u.get("reason"))) for u in listed)


SUITE_GATE = "the suite's gate()"  # how the report names memkernel_ops.py gate, whose record carries no checker


def _cell(text: object) -> str:
    """``text`` as one Markdown table cell: a ``|`` escaped and line breaks as spaces, so a receipt folder's name can
    never shift a value into another column."""
    return " ".join(str(text).replace("\\", "\\\\").replace("|", "\\|").splitlines())


def gate_checks(trials: list[Trial]) -> list[str]:
    """#210: each governed trial's gate, its breaches and the receipts it could not use; then each such receipt.

    Shown only when a trial's gate record names its ``checker`` (wiki-studio's ``api.gate_check``), so a report of
    receipts that all used the suite's gate() is unchanged. A receipt the check could not use covers no page, so a
    page only it covered is a ``no_receipt`` breach; the receipt itself does not fail the trial, and is listed here.
    """
    governed = [t for t in trials if t.gate_breaches is not None]
    if not any(t.gate_checker for t in governed):
        return []
    order = sorted(governed, key=lambda t: (t.group, t.arm, t.task_id, t.run_index))
    lines = [
        "## Gate checks",
        "",
        "Each governed trial's end state, by the gate its arm used (#210). A receipt wiki-studio's gate check could "
        "not use covers no page and does not fail the trial; each one is listed below. The suite's gate() stops at "
        'such a receipt, so it has no count (-). A check that could not run is "not checked": the trial is '
        "invalid (gate_check_failed).",
        "",
        "| Group | Arm | Chain | Run | Gate | Breaches | Unusable receipts |",
        "|---|---|---|---|---|---|---|",
    ]
    for t in order:
        unusable = str(len(t.unusable_receipts)) if t.gate_checker and not t.gate_unchecked else "-"
        breaches = "not checked" if t.gate_unchecked else str(t.gate_breaches)
        lines.append(
            f"| {t.group} | {t.arm} | {t.task_id} | {t.run_index} | {_cell(t.gate_checker or SUITE_GATE)} "
            f"| {breaches} | {unusable} |"
        )
    listed = [(t, path, reason) for t in order for path, reason in sorted(t.unusable_receipts)]
    lines += ["", "### Unusable receipts", ""]
    if not listed:
        return [*lines, "None.", ""]
    lines += ["| Group | Arm | Chain | Run | Path | Reason |", "|---|---|---|---|---|---|"]
    for t, path, reason in listed:
        lines.append(f"| {t.group} | {t.arm} | {t.task_id} | {t.run_index} | {_cell(path)} | {_cell(reason)} |")
    return [*lines, ""]


def _pct(numerator: int, denominator: int) -> str:
    return f"{numerator}/{denominator} ({100 * numerator / denominator:.0f}%)" if denominator else "0/0"


def _arm_table(trials: list[Trial], group: str, arms: list[str]) -> list[str]:
    lines = [
        "| Arm | Trials | Valid | Passed | Failed | Timeout | No answer | Invalid (reason: count) | Truncated |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for arm in arms:
        rows = [t for t in trials if t.group == group and t.arm == arm]
        valid = [t for t in rows if t.scored]
        count = {o: sum(1 for t in valid if t.outcome == o) for o in ("passed", "failed", "timeout", "no_answer")}
        reasons: dict[str, int] = defaultdict(int)
        for t in rows:
            if not t.valid and not t.truncated:
                reasons[str(t.invalid_reason)] += 1
        invalid = ", ".join(f"{k}: {v}" for k, v in sorted(reasons.items())) or "none"
        truncated = sum(1 for t in rows if t.truncated)
        lines.append(
            f"| {arm} | {len(rows)} | {len(valid)} | {_pct(count['passed'], len(valid))} | {count['failed']} "
            f"| {count['timeout']} | {count['no_answer']} | {invalid} | {truncated} |"
        )
    return lines


def _pairs(trials: list[Trial], group: str, comparator: str, treatment: str = TREATMENT) -> dict[str, int]:
    index = {(t.run_id, t.task_id, t.run_index, t.arm): t for t in trials if t.group == group}
    counts = {
        "pairs": 0,
        "both": 0,
        "treatment_only": 0,
        "comparator_only": 0,
        "neither": 0,
        "pairs_removed": 0,
        "pairs_truncated": 0,
    }
    keys = sorted({(t.run_id, t.task_id, t.run_index) for t in trials if t.group == group})
    for run_id, task_id, run_index in keys:  # pairs never cross runs
        treated = index.get((run_id, task_id, run_index, treatment))
        other = index.get((run_id, task_id, run_index, comparator))
        if treated is None or other is None:
            continue
        if treated.truncated or other.truncated:  # even when the other trial ran before the tail (FR-015a)
            counts["pairs_truncated"] += 1
            continue
        if not (treated.valid and other.valid):
            counts["pairs_removed"] += 1
            continue
        a, b = treated.outcome == "passed", other.outcome == "passed"
        counts["pairs"] += 1
        counts["both" if a and b else "treatment_only" if a else "comparator_only" if b else "neither"] += 1
    return counts


def _correct_table(trials: list[Trial], arms: list[str]) -> list[str]:
    """lc-correct per arm: informed (passes), obsolete (X, the obsolete-answer rate), other; invalid and truncated
    trials apart; gate breaches where the arm has a gate (memkernel-0-16 FR-001, FR-004; #90 section 2.3).

    Breaches are counted from every trial that ran to its end state, truncated ones included: a breach is evidence
    about the gate whether or not the trial is scored. A governed trial with no gate record is shown as missing.
    """
    lines = [
        "| Arm | Trials | Valid | Informed | Obsolete (rate) | Other: no line | Other: unreadable "
        "| Other: wrong value | Other: not graded | Invalid | Truncated | Gate breaches | Gate missing |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for arm in arms:
        rows = [t for t in trials if t.group == CORRECT_GROUP and t.arm == arm]
        if not rows:
            continue
        valid = [t for t in rows if t.scored]
        count = {c: sum(1 for t in valid if t.answer_class == c) for c in ANSWER_CLASSES}
        why = {r: sum(1 for t in valid if t.answer_class == "other" and t.other_reason == r) for r in OTHER_REASONS}
        # other with no recorded reason: a timeout or a session the checker never graded
        ungraded = len(valid) - count["informed"] - count["obsolete"] - sum(why.values())
        invalid = sum(1 for t in rows if not t.valid and not t.truncated)
        truncated = [t for t in rows if t.truncated]
        evidence = [t for t in (*valid, *truncated) if t.gate_breaches is not None]
        governed = arm in GOVERNED_ARMS
        missing = sum(1 for t in (*valid, *truncated) if t.gate_breaches is None) if governed else 0
        breaches = str(sum(t.gate_breaches or 0 for t in evidence)) if governed else "-"
        lines.append(
            f"| {arm} | {len(rows)} | {len(valid)} | {count['informed']} | {_pct(count['obsolete'], len(valid))} "
            f"| {why['no_line']} | {why['unreadable']} | {why['wrong_value']} | {ungraded} "
            f"| {invalid} | {len(truncated)} | {breaches} | {missing if governed else '-'} |"
        )
    return lines


def _correct_pairs(trials: list[Trial], arms: list[str]) -> list[str]:
    """Each arm paired with the negative control on the same chain and run (passed = informed)."""
    lines = [
        f"| Arm vs {NEGATIVE_CONTROL} | Valid pairs | Both pass | Arm only | {NEGATIVE_CONTROL} only | Neither "
        "| Pairs removed | Pairs truncated |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for arm in arms:
        if arm == NEGATIVE_CONTROL or not any(t.group == CORRECT_GROUP and t.arm == arm for t in trials):
            continue
        c = _pairs(trials, CORRECT_GROUP, NEGATIVE_CONTROL, treatment=arm)
        lines.append(
            f"| {arm} | {c['pairs']} | {c['both']} | {c['treatment_only']} | {c['comparator_only']} | {c['neither']} "
            f"| {c['pairs_removed']} | {c['pairs_truncated']} |"
        )
    return lines


def _tokens_by_group(trials: list[Trial]) -> list[str]:
    """Token sums per group and arm (memkernel-0-16 FR-005): costs compare within a group, never across groups."""
    lines = [
        "### Tokens by group",
        "",
        "Compare within a group only: the groups' tasks differ in length and number of sessions.",
        "",
        "| Group | Arm | Trials | Input | Cache write | Cache read | Output |",
        "|---|---|---|---|---|---|---|",
    ]
    for group, arm in sorted({(t.group, t.arm) for t in trials}):
        rows = [t for t in trials if t.group == group and t.arm == arm]
        sums = {k: sum(t.tokens.get(k, 0) for t in rows) for k in SHOWN_TOKEN_CLASSES}
        lines.append(
            f"| {group} | {arm} | {len(rows)} | {sums['input']} | {sums['cache_write']} | {sums['cache_read']} "
            f"| {sums['output']} |"
        )
    return lines


def _group_mean_effect(trials: list[Trial], group: str, comparator: str, treatment: str = TREATMENT) -> str:
    """Descriptive only (FR-016): the mean per-task effect in percentage points over the group's tasks, no test."""
    effects, _ = task_effects([t for t in trials if t.group == group], comparator, treatment)
    return f"{float(100 * sum(effects.values()) / len(effects)):+.1f}" if effects else "n/a"


def _diagnostics_table(trials: list[Trial], group: str, arms: list[str]) -> list[str]:
    """Instruction diagnostics per arm over every trial of the group; a nested model is flagged, never hidden."""
    lines = [
        "| Arm | " + " | ".join(REPORTED_DIAGNOSTICS.values()) + " |",
        "|---|" + "---|" * len(REPORTED_DIAGNOSTICS),
    ]
    nested = 0
    for arm in arms:
        rows = [t for t in trials if t.group == group and t.arm == arm]
        if not rows:
            continue
        cells = []
        for name in REPORTED_DIAGNOSTICS:
            numerator = sum(t.diagnostics[name][0] for t in rows)
            cells.append(f"{numerator}/{sum(t.diagnostics[name][1] for t in rows)}")
            if name == NESTED_MODEL_DIAGNOSTIC:
                nested += numerator
        lines.append(f"| {arm} | " + " | ".join(cells) + " |")
    if nested:
        lines += [
            "",
            f"**Token accounting incomplete:** {nested} Bash call(s) in this group ran `wiki-studio ingest` or "
            "`query`, which start a model whose tokens are not in the receipts.",
        ]
    return lines


def _second_treatment_table(
    trials: list[Trial], group: str, comparators: list[str], params: dict[str, Any]
) -> list[str]:
    """wiki_studio against the primary comparators; its pairs never count toward memkernel's label."""
    minimum = int(params["min_valid_pairs_wiki_studio"])
    lines = [
        f"| {SECOND_TREATMENT} vs | Valid pairs | Both pass | {SECOND_TREATMENT} only | Comparator only "
        "| Neither | Pairs removed | Pairs truncated | Mean effect (points, descriptive) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    counts = []
    for comparator in comparators:
        c = _pairs(trials, group, comparator, SECOND_TREATMENT)
        counts.append(c["pairs"])
        lines.append(
            f"| {comparator} (primary) | {c['pairs']} | {c['both']} | {c['treatment_only']} "
            f"| {c['comparator_only']} | {c['neither']} | {c['pairs_removed']} | {c['pairs_truncated']} "
            f"| {_group_mean_effect(trials, group, comparator, SECOND_TREATMENT)} |"
        )
    if min(counts, default=0) < minimum:
        lines += [
            "",
            f"**{SECOND_TREATMENT} not measured:** fewer than {minimum} valid pairs against a primary comparator.",
        ]
    return lines


def sign_test(ahead: int, behind: int) -> float:
    """Exact two-sided sign test over the non-tied tasks: ``ahead`` favour the treatment, ``behind`` the comparator."""
    n = ahead + behind
    if n == 0:
        return 1.0
    tail = sum(comb(n, i) for i in range(min(ahead, behind) + 1))
    return min(1.0, 2 * tail / float(2**n))


def holm(pvalues: dict[str, float]) -> dict[str, float]:
    """Holm-adjusted p-values, ties broken by name so the result is deterministic."""
    adjusted: dict[str, float] = {}
    running = 0.0
    ordered = sorted(pvalues.items(), key=lambda item: (item[1], item[0]))
    for rank, (name, p) in enumerate(ordered):
        running = max(running, min(1.0, (len(ordered) - rank) * p))
        adjusted[name] = running
    return adjusted


def bootstrap_interval(effects: list[Any], resamples: int, seed: int) -> tuple[Any, Any]:
    """Percentile bootstrap interval of the mean over tasks, each task weighted equally; seeded, so deterministic.
    Given Fractions it is exact, so an interval at the band's edge is never pushed across it by rounding."""
    rng = random.Random(seed)
    n = len(effects)
    # int(rng.random() * n), not randrange or choice: only random()'s sequence is guaranteed across Python versions,
    # and the published interval must reproduce byte for byte (SC-8)
    means = sorted(sum(effects[int(rng.random() * n)] for _ in range(n)) / n for _ in range(resamples))
    tail = (1 - CONFIDENCE) / 2
    return means[int(tail * resamples)], means[ceil((1 - tail) * resamples) - 1]


def task_effects(trials: list[Trial], comparator: str, treatment: str = TREATMENT) -> tuple[dict[str, Fraction], int]:
    """Per task, the treatment's success rate minus the comparator's over the task's valid pairs (all groups pooled);
    a task without a valid pair is left out. Returns the effects, exact, and the number of valid pairs behind them:
    a mean that is exactly 0 must never come out positive or negative through floating-point rounding."""
    index = {(t.run_id, t.task_id, t.run_index, t.arm): t for t in trials}
    outcomes: dict[str, list[tuple[bool, bool]]] = defaultdict(list)
    for run_id, task_id, run_index in sorted({(t.run_id, t.task_id, t.run_index) for t in trials}):
        treated = index.get((run_id, task_id, run_index, treatment))
        other = index.get((run_id, task_id, run_index, comparator))
        if treated is not None and other is not None and treated.scored and other.scored:
            outcomes[task_id].append((treated.outcome == "passed", other.outcome == "passed"))
    effects = {
        task: Fraction(sum(a for a, _ in pairs) - sum(b for _, b in pairs), len(pairs))
        for task, pairs in outcomes.items()
    }
    return effects, sum(len(pairs) for pairs in outcomes.values())


def _primary_endpoint(trials: list[Trial], params: dict[str, Any]) -> tuple[list[str], bool]:
    """FR-016's analysis plan: the task as the unit, all tasks pooled, a sign test per primary comparator with Holm
    over them, the mean effect with an approximate bootstrap interval, and a label only when inferential."""
    primary = list(params["primary_comparators"])
    alpha, band = float(params["alpha"]), Fraction(str(params["no_gain_band_points"]))  # exact, like the effects
    resamples, seed = int(params["bootstrap_resamples"]), int(params["bootstrap_seed"])
    min_pairs, min_tasks = int(params["min_pairs_inferential"]), int(params["min_tasks_inferential"])
    rows: dict[str, dict[str, Any]] = {}
    for comparator in primary:
        effects, pairs = task_effects(trials, comparator)
        ahead = sum(1 for e in effects.values() if e > 0)
        behind = sum(1 for e in effects.values() if e < 0)
        values = [effects[task] for task in sorted(effects)]
        interval = bootstrap_interval([100 * e for e in values], resamples, seed) if values else None
        mean = 100 * sum(values) / len(values) if values else None
        rows[comparator] = {
            "tasks": len(effects),
            "pairs": pairs,
            "ahead": ahead,
            "behind": behind,
            "tied": len(effects) - ahead - behind,
            "p": sign_test(ahead, behind),
            "mean": mean,
            "interval": interval,
        }
    adjusted = holm({c: r["p"] for c, r in rows.items()})
    for r in rows.values():  # each primary comparison carries the inferential label on its own minimums (FR-016)
        r["eligible"] = r["pairs"] >= min_pairs and r["tasks"] >= min_tasks
    inferential = bool(rows) and all(r["eligible"] for r in rows.values())
    for comparator, r in rows.items():
        if not r["eligible"] or r["mean"] is None:
            r["label"] = "not applied (descriptive)"
        elif adjusted[comparator] < alpha:
            # the sign test says which arm more tasks favour, the mean by how much: a label needs both to agree
            if r["ahead"] > r["behind"] and r["mean"] > 0:
                r["label"] = LABEL_GAIN
            elif r["behind"] > r["ahead"] and r["mean"] < 0:
                r["label"] = LABEL_LOSS
            else:
                r["label"] = f"{LABEL_NONE} ({DISAGREE})"
        elif -band <= r["interval"][0] and r["interval"][1] <= band:
            r["label"] = LABEL_EQUIVALENT
        else:
            r["label"] = LABEL_NONE
    lines = [
        "## Primary endpoint (all tasks pooled)",
        "",
        f"The task is the unit: per task, memkernel's success rate minus the comparator's over its valid pairs. "
        f"Exact two-sided sign test over the non-tied tasks (tied tasks are left out and counted), Holm over the "
        f"{len(primary)} primary comparators at alpha {alpha}; mean effect in percentage points, each task weighted "
        f"equally, with a {CONFIDENCE:.0%} percentile bootstrap interval over tasks ({resamples} resamples, seed "
        f"{seed}; approximate at this number of tasks). Equivalent means the whole interval lies within "
        f"+/-{float(band):g} points.",
        "",
        "| memkernel vs | Tasks | Valid pairs | memkernel ahead | Comparator ahead | Tied | Sign test p "
        "| Holm-adjusted p | Mean effect (points) | Interval (points) | Label |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for comparator, r in rows.items():
        mean_text = "n/a" if r["mean"] is None else f"{float(r['mean']):+.1f}"
        interval_text = (
            "n/a" if r["interval"] is None else f"{float(r['interval'][0]):+.1f} to {float(r['interval'][1]):+.1f}"
        )
        lines.append(
            f"| {comparator} | {r['tasks']} | {r['pairs']} | {r['ahead']} | {r['behind']} | {r['tied']} "
            f"| {r['p']:.4f} | {adjusted[comparator]:.4f} | {mean_text} | {interval_text} | {r['label']} |"
        )
    gains = [c for c, r in rows.items() if r["label"] == LABEL_GAIN]
    if not any(r["eligible"] for r in rows.values()):
        headline = "no claim (descriptive: below the preregistered minimum; no test result is a finding)"
    elif rows and len(gains) == len(rows):
        headline = "gain against every primary comparator"
    else:
        headline = "no gain claimed (a gain needs every primary comparator labelled gain)"
    lines += [
        "",
        f"**Headline:** {headline}. Requiring every comparator to pass after Holm is deliberately stricter than an "
        "intersection-union test.",
        "",
        "Per-group tables below are descriptive: a group of five tasks cannot reach p < 0.05 with a sign test.",
        "",
    ]
    return lines, inferential


def chain_verdicts(trials: list[Trial], arm: str) -> dict[str, Any]:
    """lc-correct's chain verdicts for ``arm`` against the negative control (the preregistration draft): over a chain's
    valid pairs (same chain and run, both trials scored), the arm wins the chain when it passes (answers the corrected
    rule) more often than the negative control, loses it when less often, and ties otherwise. The sign of the chain's
    rate difference over those pairs is that verdict, so :func:`task_effects` gives it. A chain without a valid pair
    has no verdict. The p-value is the exact two-sided sign test over the non-tied chains."""
    effects, pairs = task_effects([t for t in trials if t.group == CORRECT_GROUP], NEGATIVE_CONTROL, treatment=arm)
    ahead = sum(1 for e in effects.values() if e > 0)
    behind = sum(1 for e in effects.values() if e < 0)
    return {
        "chains": len(effects),
        "pairs": pairs,
        "ahead": ahead,
        "behind": behind,
        "tied": len(effects) - ahead - behind,
        "p": sign_test(ahead, behind),
    }


def correct_endpoint(trials: list[Trial], params: dict[str, Any]) -> list[str]:
    """The lc-correct primary endpoint (memkernel-0-16 FR-006; #168 step 6): the chain is the unit; each preregistered
    treatment against the negative control by its chain verdicts, an exact sign test each, Holm over the treatments at
    the preregistered alpha. The descriptive arms (the oracle curator, D2) get the same counts and are never in the
    family or its adjustment."""
    treatments, descriptive = list(params["primary_treatments"]), list(params["descriptive_arms"])
    alpha = float(params["alpha"])
    rows = {arm: chain_verdicts(trials, arm) for arm in [*treatments, *descriptive]}
    adjusted = holm({arm: rows[arm]["p"] for arm in treatments})
    run = len({t.task_id for t in trials if t.group == CORRECT_GROUP})
    beside = ", ".join(f"`{arm}`" for arm in descriptive) or "No arm"
    lines = [
        f"## Primary endpoint ({CORRECT_GROUP})",
        "",
        f"The chain is the unit. Over a chain's valid pairs (the same chain and run, both trials scored), an arm wins "
        f"the chain when it answers the corrected rule more often than `{NEGATIVE_CONTROL}`, loses it when less often, "
        f"and ties otherwise; a chain without a valid pair has no verdict. Exact two-sided sign test over the non-tied "
        f"chains (ties are left out and counted), Holm over the {len(treatments)} preregistered treatments at alpha "
        f"{alpha}. {beside} is reported beside them, outside the family and its adjustment.",
        "",
        f"| Arm vs {NEGATIVE_CONTROL} | Role | Chains with a verdict (of {run}) | Valid pairs | Arm ahead "
        f"| {NEGATIVE_CONTROL} ahead | Tied | Sign test p | Holm-adjusted p | Label |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    labels: dict[str, str] = {}
    for arm, r in rows.items():
        if arm not in adjusted:
            labels[arm], role, holm_text = OUTSIDE_FAMILY, "descriptive", "-"
        else:
            role, holm_text = "treatment", f"{adjusted[arm]:.4f}"
            if r["chains"] == 0:
                labels[arm] = "no verdict (no valid pair)"
            elif adjusted[arm] < alpha and r["ahead"] > r["behind"]:
                labels[arm] = f"ahead of {NEGATIVE_CONTROL}"
            elif adjusted[arm] < alpha and r["behind"] > r["ahead"]:
                labels[arm] = f"behind {NEGATIVE_CONTROL}"
            else:
                labels[arm] = LABEL_NONE
        lines.append(
            f"| {arm} | {role} | {r['chains']} | {r['pairs']} | {r['ahead']} | {r['behind']} | {r['tied']} "
            f"| {r['p']:.4f} | {holm_text} | {labels[arm]} |"
        )
    lines += [
        "",
        "**Result:** " + "; ".join(f"`{arm}` {labels[arm]}" for arm in treatments) + ".",
        "",
    ]
    return lines


def _api_error_lines(sessions: list[dict[str, Any]], tail: list[dict[str, Any]], trials: list[Trial]) -> list[str]:
    """API error events per arm (events, not calls) and any truncated tail, listed (FR-015a, FR-018)."""
    per_arm: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    # FR-015a: sessions, not events, whose trial stayed scored: not invalid, not excluded by truncation
    scored = {(t.run_id, t.task_id, t.arm, t.run_index) for t in trials if t.scored}
    scored_with_errors: dict[str, int] = defaultdict(int)
    for r in sessions:
        for key, count in r.get("api_errors", {}).items():
            per_arm[r["arm"]][key] += count
        if carries_api_error(r) and (r["run_id"], r["task_id"], r["arm"], r["run_index"]) in scored:
            scored_with_errors[r["arm"]] += 1
    lines = [
        "## API errors (measured)",
        "",
        "Counts are error events, not failed calls: one refused call appears both as an assistant message and as a "
        "result, under two keys.",
        "",
    ]
    if per_arm:
        lines += [
            "| Arm | Error events (key: count) | Scored sessions with a non-authentication API error |",
            "|---|---|---|",
        ]
        for arm in sorted(per_arm):
            events = ", ".join(f"{k}: {v}" for k, v in sorted(per_arm[arm].items()))
            lines.append(f"| {arm} | {events} | {scored_with_errors[arm]} |")
    else:
        lines.append("- None.")
    if tail:
        lines += [
            "",
            f"**Truncated:** {len(tail)} session(s) at the end of their run carried a non-authentication "
            "API error, with none after them; they are listed, not scored, and their pairs are removed:",
        ]
        lines += [
            f"- {r['run_id']} {r['arm']} {r['task_id']} run {r['run_index']} position {r['position']} "
            f"({r['started_at']})"
            for r in tail
        ]
    else:
        lines += ["", "- Truncation: none."]
    return [*lines, ""]


ZERO_FIVE_KEEPS = (
    "**What each arm keeps between sessions.** `memkernel` keeps only its memory store: its workspace is "
    "reset to the task fixture every session, unlike a real project where files persist too. `claude_md` "
    "keeps only its files, `fs_grep` only earlier transcripts, and `bare`, `placebo` and `protocol` nothing. "
    "The primary comparison is therefore the memory store alone against files alone, not memkernel against "
    "a typical project setup. `wiki_studio` (wiki-studio's command-line tool, told never to run "
    "its model-backed verbs; the diagnostics count any call that did) keeps nothing beyond the lc-wiki "
    "shared wiki and runs on lc-wiki only; it is compared with the same file-based arms in its own table, "
    "never with memkernel."
)
CORRECT_KEEPS = (
    f"**How the correction reaches each arm.** Between a chain's sessions the rule changes, and the change travels "
    f"only through the arm's own path (memkernel-0-16 FR-002): memkernel's store, the governed wiki through its "
    f"curator, `CLAUDE.md`, the grep directory, or nothing for `{NEGATIVE_CONTROL}`. Every arm is compared with "
    f"`{NEGATIVE_CONTROL}`, the negative control."
)


def _zero_five_sections(trials: list[Trial], params: dict[str, Any], arms: list[str]) -> tuple[list[str], bool]:
    """The 0.5 run's endpoint and per-group tables (FR-016), and whether its endpoint is inferential."""
    primary, secondary = params["primary_comparators"], params["secondary_comparators"]
    min_compact = int(params["min_valid_pairs_lc_compact"])
    endpoint, inferential = _primary_endpoint(trials, params)
    out = ["", *endpoint]
    for group in GROUPS:
        if not any(t.group == group for t in trials):
            out += [f"## {group}", "", "Not run in this release.", ""]
            continue
        out += [f"## {group}", "", *_arm_table(trials, group, arms), ""]
        out += [
            "| memkernel vs | Valid pairs | Both pass | memkernel only | Comparator only | Neither | Pairs removed "
            "| Pairs truncated | Mean effect (points, descriptive) |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for comparator in [*primary, *secondary]:  # preregistered: an absent arm shows as 0 valid pairs
            c = _pairs(trials, group, comparator)
            kind = "primary" if comparator in primary else "secondary"
            out.append(
                f"| {comparator} ({kind}) | {c['pairs']} | {c['both']} | {c['treatment_only']} "
                f"| {c['comparator_only']} | {c['neither']} | {c['pairs_removed']} | {c['pairs_truncated']} "
                f"| {_group_mean_effect(trials, group, comparator)} |"
            )
        if group == COMPACT_GROUP:
            smallest = min((_pairs(trials, group, c)["pairs"] for c in primary), default=0)
            if smallest < min_compact:
                out += ["", f"**Not measured:** fewer than {min_compact} valid pairs against a primary comparator."]
        if any(t.group == group and t.arm == SECOND_TREATMENT for t in trials):
            out += ["", *_second_treatment_table(trials, group, list(primary), params)]
        out += ["", *_diagnostics_table(trials, group, arms)]
        out.append("")
    if any(t.group == CORRECT_GROUP for t in trials):
        out += [f"## {CORRECT_GROUP}", "", *_correct_table(trials, arms), "", *_correct_pairs(trials, arms), ""]
        out += gate_checks(trials)  # #210: empty unless a gate record names wiki-studio's check
    return out, inferential


ROT_KEEPS = (
    f"**What is compared.** `{rot.FIXED}` (memkernel 0.10) against `{rot.BASELINE}` (memkernel 0.5 at "
    "`641a508`), each on its own runtime with its own hooks, on the context-rot groups; `bare` and `claude_md` run "
    "beside them. Each chain was seeded before its first session by the harness, as the grader, outside the agent's "
    "sessions and receipts."
)
ROT_DISCLOSURES = (
    "**Selection (FR-006).** A chain was measured only if, in the calibration, every valid informed-reference trial "
    f"passed, every valid `{rot.BASELINE}` trial with the effect removed passed, and `{rot.BASELINE}` failed most "
    "of its valid trials with the effect present. Chains are therefore selected because 0.5 fails them: a win shows "
    "that the change rescues answers where the effect bites 0.5, not how often it bites in everyday work. "
    f"`{rot.BASELINE}` is a measured arm, so its calibration results were seen before the measured preregistration, by "
    "design: that is how a chain qualifies. The measured run's trials are fresh; none comes from the calibration, and "
    f"`{rot.FIXED}` ran in no calibration.",
    "**The hook ledger's limit (FR-004).** SessionStart's time comes from the session's stream, with the harness's "
    "timestamps; every other hook's time and characters come from the hook ledger, which is the agent's own report. "
    "No primary comparison uses them.",
    "**Tokens (D10 (d)).** Only SessionStart's output reaches the model, so only its blocks are counted, with the "
    "Messages API's token-counting endpoint for the run's model; each count includes that request's few tokens of "
    "framing. The other hooks' tokens are not applicable.",
)


def _median_text(values: list[int]) -> str:
    from statistics import median

    return _count(median(values)) if values else "-"


def rot_sections(
    receipts: list[dict[str, Any]],
    params: dict[str, Any],
    hook_tokens: dict[str, int] | None = None,
    *,
    treatment: str = rot.FIXED,
) -> list[str]:
    """The context-rot groups' report (memkernel-0-20 FR-008, SC-5, plan §4) from one phase's receipts: the primary
    table, a table per group, the exclusions, the hook table and the repetition table, with the disclosures. The
    analysis is the preregistered one (ROT_PREREGISTERED in ``params``). ``treatment`` is for the test suite alone,
    which names the test-only stand-in in memkernel_fixed's place; the CLI never passes it."""
    rot_receipts = [r for r in receipts if r["group"] in rot.GROUPS]
    return [
        *_rot_primary(rot_receipts, params, treatment),
        *_rot_group_tables(rot_receipts),
        *_rot_exclusions(rot_receipts),
        *_rot_invalid(rot_receipts),
        *_rot_hooks(rot_receipts, hook_tokens or {}),
        *_rot_repetition(rot_receipts),
        "## Disclosures",
        "",
        *[f"- {text}" for text in ROT_DISCLOSURES],
        "",
    ]


def _rot_primary(receipts: list[dict[str, Any]], params: dict[str, Any], treatment: str) -> list[str]:
    """Per group, the treatment against memkernel_05 by chain verdicts over valid pairs (a pair with a trial excluded
    in either arm removed), an exact sign test each, and Holm across the measured groups at the preregistered alpha. A
    group is measured when it has at least min_qualified_chains preregistered chains; lc-rot-resume is descriptive."""
    alpha, minimum = float(params["alpha"]), int(params["min_qualified_chains"])
    chains: dict[str, int] = defaultdict(int)
    for task in params["tasks"]:
        chains[rot_group(str(task))] += 1
    rows = {
        group: rot.chain_verdicts([r for r in receipts if r["group"] == group], treatment, rot.BASELINE)
        for group in rot.GROUPS
    }
    for row in rows.values():
        row["p"] = sign_test(row["ahead"], row["behind"])
    measured = [g for g in rot.MEASURED_GROUPS if chains[g] >= minimum]
    adjusted = holm({g: rows[g]["p"] for g in measured})
    lines = [
        "## Primary comparison (context-rot groups)",
        "",
        f"The chain is the unit. Over a chain's valid pairs (the same chain and run, both trials scored, neither "
        f"excluded), `{treatment}` wins the chain when it passes more often than `{rot.BASELINE}`, loses it when less "
        f"often, and ties otherwise; a chain without a valid pair has no verdict. Exact two-sided sign test over the "
        f"non-tied chains, Holm across the {len(measured)} measured group(s) at alpha {alpha}. A group is measured "
        f"when at least {minimum} of its chains qualified; `{rot.RESUME_GROUP}` is descriptive (D9), outside the "
        f"family.",
        "",
        f"| Group | Status | Chains | Chains with a verdict | Valid pairs | Pairs removed by an exclusion "
        f"| {treatment} ahead | {rot.BASELINE} ahead | Tied | Sign test p | Holm-adjusted p | Label |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    labels: dict[str, str] = {}
    for group in rot.GROUPS:
        r = rows[group]
        if group == rot.RESUME_GROUP:
            status, holm_text, labels[group] = "descriptive (D9)", "-", OUTSIDE_FAMILY
        elif group not in adjusted:
            status, holm_text = f"not measured ({chains[group]} of {minimum} chains qualified)", "-"
            labels[group] = "could not be measured with this task set"
        else:
            status, holm_text = "measured", f"{adjusted[group]:.4f}"
            if r["chains"] == 0:
                labels[group] = "no verdict (no valid pair)"
            elif adjusted[group] < alpha and r["ahead"] > r["behind"]:
                labels[group] = f"{treatment} ahead"
            elif adjusted[group] < alpha and r["behind"] > r["ahead"]:
                labels[group] = f"{treatment} behind"
            else:
                labels[group] = LABEL_NONE
        lines.append(
            f"| {group} | {status} | {chains[group]} | {r['chains']} | {r['pairs']} | {r['pairs_excluded']} "
            f"| {r['ahead']} | {r['behind']} | {r['tied']} | {r['p']:.4f} | {holm_text} | {labels[group]} |"
        )
    result = "; ".join(f"`{g}` {labels[g]}" for g in measured) or "no group was measured"
    return [*lines, "", f"**Result:** {result}.", ""]


def _rot_group_tables(receipts: list[dict[str, Any]]) -> list[str]:
    """FR-008's table per group: each slot's trials by result (an excluded or invalid trial is not scored)."""
    lines: list[str] = []
    for group in rot.GROUPS:
        in_group = [r for r in receipts if r["group"] == group]
        lines += [f"## {group}", ""]
        if not in_group:
            lines += ["Not run.", ""]
            continue
        counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for slots in rot.slot_results(in_group).values():
            for slot, results in slots.items():
                for result in results:
                    counts[slot][result] += 1
        lines += [
            "| Slot | Trials | Passed | Failed | Excluded | Invalid |",
            "|---|---|---|---|---|---|",
            *[
                f"| {slot} | {sum(c.values())} | {c['passed']} | {c['failed']} | {c['excluded']} | {c['invalid']} |"
                for slot, c in sorted(counts.items())
            ],
            "",
        ]
    return lines


def _rot_exclusions(receipts: list[dict[str, Any]]) -> list[str]:
    """Every excluded trial, with the rule that excluded it (FR-003); excluded trials are graded and kept, and counted
    apart from the scored ones."""
    found: dict[tuple[str, str, str, int], set[str]] = defaultdict(set)
    for r in receipts:
        exclusion = r.get("exclusion") or {}
        if exclusion.get("excluded"):
            found[(r["group"], str(r["slot"]), r["task_id"], int(r["run_index"]))].add(str(exclusion.get("reason")))
    lines = ["## Exclusions", ""]
    if not found:
        return [*lines, "None.", ""]
    lines += ["| Group | Slot | Chain | Run | Reason |", "|---|---|---|---|---|"]
    for (group, slot, task, run), reasons in sorted(found.items()):
        lines.append(f"| {group} | {slot} | {task} | {run} | {'; '.join(sorted(reasons))} |")
    return [*lines, ""]


def _rot_invalid(receipts: list[dict[str, Any]]) -> list[str]:
    """Every invalid trial, each of its invalid receipts with the session, the stage and the reason (US3): a seeding
    that failed or did not match (``stage`` ``seed``, position 0, before any session) as much as a session that
    failed; an invalid trial is not scored, and the group tables count it."""
    lines = ["## Invalid trials", ""]
    invalid = [r for r in receipts if not r["valid"]]
    if not invalid:
        return [*lines, "None.", ""]
    lines += ["| Group | Slot | Chain | Run | Session | Stage | Reason |", "|---|---|---|---|---|---|---|"]
    for r in sorted(invalid, key=lambda r: (r["group"], str(r["slot"]), r["task_id"], int(r["run_index"]),
                                             int(r["position"]))):  # fmt: skip
        lines.append(
            f"| {r['group']} | {r['slot']} | {r['task_id']} | {r['run_index']} | {r['position']} "
            f"| {r.get('stage') or '-'} | {r.get('invalid_reason') or 'not given'} |"
        )
    return [*lines, ""]


def _rot_hooks(receipts: list[dict[str, Any]], hook_tokens: dict[str, int]) -> list[str]:
    """FR-004's hook table, per arm, group and event: median and total time and characters, and SessionStart's tokens
    when count_tokens.py counted its blocks ("not applicable" for every other hook)."""
    by: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in receipts:
        for hook in r.get("hooks") or []:
            by[(r["arm"], r["group"], hook["event"])].append(hook)
    lines = [
        "## Hooks",
        "",
        "SessionStart from the session's stream, every other hook from the hook ledger (the agent's own report).",
        "",
        "| Arm | Group | Event | Hooks | Failed | Median ms | Total ms | Median chars | Total chars "
        "| Tokens (median / total) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    if not by:
        return [*lines[:2], "No hook ran.", ""]
    for (arm, group, event), hooks in sorted(by.items()):
        times = [h["duration_ms"] for h in hooks if h["duration_ms"] is not None]
        chars = [h["stdout_chars"] for h in hooks]
        if event != "SessionStart":
            tokens = NOT_APPLICABLE
        else:
            counted = [hook_tokens[h["block_sha256"]] for h in hooks if h["block_sha256"] in hook_tokens]
            tokens = (
                f"{_median_text(counted)} / {sum(counted)} ({len(counted)} of {len(hooks)} counted)"
                if counted
                else "not counted"
            )
        lines.append(
            f"| {arm} | {group} | {event} | {len(hooks)} | {sum(1 for h in hooks if h['exit_status'] != 0)} "
            f"| {_median_text(times)} | {sum(times) if times else '-'} | {_median_text(chars)} | {sum(chars)} "
            f"| {tokens} |"
        )
    return [*lines, ""]


def _rot_repetition(receipts: list[dict[str, Any]]) -> list[str]:
    """FR-005's table, per arm and group, for the sessions with the recall log on: the ref_ids shown more than once,
    by block, before and after a compaction (sums over sessions)."""
    by: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in receipts:
        if r.get("repetition") is not None:
            by[(r["arm"], r["group"])].append(r["repetition"])
    lines = ["## Repetition", ""]
    if not by:
        return [*lines, "No session had the recall log on.", ""]
    lines += [
        "Per session, the memories shown more than once, by block, split at the stream's first compaction; MCP lines "
        "are matched by run id, hook lines by session id, and lines naming neither are counted apart.",
        "",
        "| Arm | Group | Sessions | Log lines | Unmatched lines | Before: shown / distinct / repeated "
        "| Before, repeated by block | After: shown / distinct / repeated | After, repeated by block |",
        "|---|---|---|---|---|---|---|---|---|",
    ]

    def segment(counts: list[dict[str, Any]]) -> tuple[str, str]:
        if not counts:
            return "-", "-"
        blocks: dict[str, int] = defaultdict(int)
        for c in counts:
            for block, b in c["by_block"].items():
                blocks[block] += b["repeated"]
        totals = " / ".join(str(sum(c[k] for c in counts)) for k in ("shown", "distinct", "repeated"))
        return totals, ", ".join(f"{block} {n}" for block, n in sorted(blocks.items())) or "-"

    for (arm, group), counts in sorted(by.items()):
        before = segment([c["before_compaction"] for c in counts])
        after = segment([c["after_compaction"] for c in counts if c["after_compaction"] is not None])
        lines.append(
            f"| {arm} | {group} | {len(counts)} | {sum(c['log_lines'] for c in counts)} "
            f"| {sum(c['unmatched_lines'] for c in counts)} | {before[0]} | {before[1]} | {after[0]} | {after[1]} |"
        )
    return [*lines, ""]


def render(receipts: list[dict[str, Any]], params: dict[str, Any], hook_tokens: dict[str, int] | None = None) -> str:
    measured = [r for r in receipts if r["phase"] == "measured"]
    calibration = [r for r in receipts if r["phase"] == "calibration"]
    tail = truncated_sessions(measured)
    trials = assemble(measured, tail)
    # an lc-correct measured run has its own preregistration and endpoint (memkernel-0-16; #168 step 6), and so has a
    # context-rot one (memkernel-0-20)
    correct_run = bool(trials) and all(t.group == CORRECT_GROUP for t in trials)
    rot_run = bool(trials) and all(t.group in rot.GROUPS for t in trials)
    arms = [a for a in params["arms"] if any(t.arm == a for t in trials)] if not rot_run else []
    keeps = CORRECT_KEEPS if correct_run else ROT_KEEPS if rot_run else ZERO_FIVE_KEEPS

    out = [
        f"# {params['title']}",
        "",
        "**Maintainer-run supplemental evaluation.** These numbers come from memkernel's own lifecycle runner "
        "(`eval/lifecycle-suite/`), not from a third-party harness. Failures, nulls and invalid trials are reported.",
        "",
        keeps,
        "",
        f"- Code-freeze SHA: `{params['code_sha']}`",
        f"- Preregistration commit: `{params['preregistration_commit']}`",
        f"- Release tag: `{params['tag']}`",
        f"- Model: `{params['model']}`",
        f"- Measured sessions: {len(measured)}; trials: {len(trials)}",
        "",
    ]
    inferential = False
    if correct_run:
        out += ["", *correct_endpoint(trials, params)]
        out += [f"## {CORRECT_GROUP}", "", *_correct_table(trials, arms), "", *_correct_pairs(trials, arms), ""]
        out += gate_checks(trials)  # #210: empty unless a gate record names wiki-studio's check
    elif rot_run:
        out += ["", *rot_sections(measured, params, hook_tokens)]
    else:
        sections, inferential = _zero_five_sections(trials, params, arms)
        out += sections
    if measured:
        measured_totals = {k: sum(_tokens(r)[k] for r in measured) for k in SHOWN_TOKEN_CLASSES}
        out += [
            "## Token usage (measured)",
            "",
            f"- Tokens: input {measured_totals['input']}, cache write {measured_totals['cache_write']}, "
            f"cache read {measured_totals['cache_read']}, output {measured_totals['output']}",
            *_compaction_lines(measured),
            "",
            *_budget_by_arm(measured),
            "",
            *_tokens_by_group(trials),
            "",
        ]
        out += _api_error_lines(measured, tail, trials)
    if not correct_run and not rot_run:  # the 0.5 endpoint's minimums; lc-correct's stop rule is before the run (D7)
        min_inferential, min_tasks = int(params["min_pairs_inferential"]), int(params["min_tasks_inferential"])
        out += [
            "## Label",
            "",
            (
                f"Inferential: every primary comparison has at least {min_inferential} valid pairs covering at least "
                f"{min_tasks} tasks."
                if inferential
                else f"Descriptive: at least one primary comparison has fewer than {min_inferential} valid pairs or "
                f"covers fewer than {min_tasks} tasks."
            ),
            "",
        ]
    totals = {k: sum(_tokens(r)[k] for r in calibration) for k in SHOWN_TOKEN_CLASSES}
    reasons: dict[str, int] = defaultdict(int)
    for r in calibration:
        if not r["valid"]:
            reasons[str(r["invalid_reason"])] += 1
    out += [
        "## Calibration (not scored)",
        "",
        f"- Sessions: {len(calibration)}",
        f"- Tokens: input {totals['input']}, cache write {totals['cache_write']}, "
        f"cache read {totals['cache_read']}, output {totals['output']}",
        *_compaction_lines(calibration),
        _calibration_api_errors(calibration),
        f"- Invalid sessions: {', '.join(f'{k}: {v}' for k, v in sorted(reasons.items())) or 'none'}",
        f"- Live compaction proven: {params.get('live_compaction_proven', 'not recorded')}",
        (
            "- The context-rot calibration is graded to qualify chains (FR-006); `qualify.py --rot` reports it."
            if rot_run
            else "- Calibration sessions are not graded; no pass/fail exists for them."
        ),
        "",
        *_usage_ranges(calibration),
        *_budget_by_arm(calibration),
    ]
    return "\n".join(out)


# The token classes as the report shows them: one cache-write figure, both durations (records.TOKEN_CLASSES splits it)
SHOWN_TOKEN_CLASSES = ("input", "cache_write", "cache_read", "output")


def _tokens(receipt: dict[str, Any]) -> dict[str, int]:
    """A receipt's tokens by the report's SHOWN_TOKEN_CLASSES: cache writes of both durations as one cache_write count
    (#216, change 4), so the published reports of earlier receipts regenerate byte for byte."""
    counts = token_counts(receipt)
    return {
        "input": counts["input"],
        "cache_write": counts["cache_write_5m"] + counts["cache_write_1h"],
        "cache_read": counts["cache_read"],
        "output": counts["output"],
    }


def _calibration_api_errors(sessions: list[dict[str, Any]]) -> str:
    """Older calibration receipts did not record API errors: shown as unknown for them, never as 0 (FR-018)."""
    unknown = sum(1 for r in sessions if r["schema_version"] == CALIBRATION_ONLY_SCHEMA_VERSION)
    counts: dict[str, int] = defaultdict(int)
    for r in sessions:
        for key, count in r.get("api_errors", {}).items():
            counts[key] += count
    known = ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) or "none"
    if unknown:
        rest = f"; in the other {len(sessions) - unknown}: {known}" if unknown < len(sessions) else ""
        return (
            f"- API error events: unknown for {unknown} session(s) (schema version {CALIBRATION_ONLY_SCHEMA_VERSION} "
            f"receipts do not record them){rest}"
        )
    return f"- API error events: {known}"


def _usage_ranges(sessions: list[dict[str, Any]]) -> list[str]:
    """Per-arm, per-session min / median / max of each token class: the budget's range, not a point."""
    if not sessions:
        return []
    from statistics import median

    lines = [
        "| Arm | Sessions | " + " | ".join(f"{c} min / median / max" for c in SHOWN_TOKEN_CLASSES) + " |",
        "|---|---|" + "---|" * len(SHOWN_TOKEN_CLASSES),
    ]
    for arm in sorted({r["arm"] for r in sessions}):
        rows = [r for r in sessions if r["arm"] == arm]
        cells = []
        for cls in SHOWN_TOKEN_CLASSES:
            values = sorted(_tokens(r)[cls] for r in rows)
            cells.append(f"{values[0]} / {_count(median(values))} / {values[-1]}")
        lines.append(f"| {arm} | {len(rows)} | " + " | ".join(cells) + " |")
    return [*lines, ""]


def _compaction_lines(sessions: list[dict[str, Any]]) -> list[str]:
    """The compaction estimate, the lc-compact compaction count, and any compaction that reported no estimate."""
    estimate = sum(r["compaction_tokens_estimate"] for r in sessions)
    compact_sessions = [r for r in sessions if r["group"] == COMPACT_GROUP]
    one_compaction = sum(1 for r in compact_sessions if len(r["stages"]["compactions"]) == 1)
    silent = sorted(
        (r for r in sessions if r["compaction_estimates_missing"] > 0),
        key=lambda r: (r["run_id"], r["chain_id"], r["position"]),
    )
    lines = [
        f"- Compaction calls, estimated input (sum of compact_boundary.pre_tokens; not in the tokens above; the "
        f"summaries' output is not recorded): {estimate}",
        f"- `{COMPACT_GROUP}` sessions with exactly one compaction: {one_compaction} of {len(compact_sessions)}",
    ]
    if silent:
        missing = sum(r["compaction_estimates_missing"] for r in silent)
        where = ", ".join(
            f"{r['run_id']} {r['chain_id']} position {r['position']} ({r['compaction_estimates_missing']})"
            for r in silent
        )
        lines.append(
            f"- **WARNING: {missing} compaction(s) in {len(silent)} session(s) recorded no estimate** (`pre_tokens` "
            f"missing or unreadable, so the estimate above undercounts): {where}"
        )
    return lines


def _budget_by_arm(sessions: list[dict[str, Any]]) -> list[str]:
    """Input-side tokens per arm: the receipts, the compaction estimate, and the two side by side, never merged.

    Billed figures come only from the Console, which the calibration record sets beside these.
    """
    if not sessions:
        return []
    lines = [
        "| Arm | Receipts: input + cache write + cache read | Compaction estimate (input only) "
        "| Receipts plus estimate |",
        "|---|---|---|---|",
    ]
    for arm in sorted({r["arm"] for r in sessions}):
        rows = [r for r in sessions if r["arm"] == arm]
        received = sum(_tokens(r)[cls] for r in rows for cls in ("input", "cache_write", "cache_read"))
        estimate = sum(r["compaction_tokens_estimate"] for r in rows)
        lines.append(f"| {arm} | {received} | {estimate} | {received + estimate} |")
    return [*lines, ""]


def _count(value: float) -> str:
    """A token count as digits, never in exponent form; a median of two counts may end in .5."""
    return f"{value:.0f}" if value == int(value) else f"{value:.1f}"


def preregistered_params(
    params: dict[str, Any], preregistration: bytes, measured: list[dict[str, Any]]
) -> dict[str, Any]:
    """--params with the analysis taken from the preregistration's block: the measured receipts must name this
    file's sha256, the block must hold every key its analysis takes (PREREGISTERED for the 0.5 groups,
    CORRECT_PREREGISTERED for lc-correct), and --params may not say otherwise."""
    digest = sha256_bytes(preregistration)
    named = sorted({str(r["preregistration_sha256"]) for r in measured} - {digest})
    if named:
        raise ValueError(f"measured receipts name preregistration sha256 {', '.join(named)}, not this file's {digest}")
    text = preregistration.decode("utf-8")
    planned_rot = {any(str(task).startswith(g + "-") for g in rot.GROUPS) for task in preregistered_tasks(text)}
    found_rot = {r["group"] in rot.GROUPS for r in measured}
    if planned_rot == {True, False} or found_rot == {True, False}:
        raise ValueError("the context-rot groups have their own preregistration and run: report them on their own")
    if found_rot - planned_rot:
        wanted = (
            "a context-rot preregistration" if True in found_rot else "a preregistration without context-rot groups"
        )
        raise ValueError(f"these measured receipts need {wanted}")
    if planned_rot == {True}:
        return _rot_preregistered_params(params, text, measured)
    block = load_parameters(text)
    # Each has its own preregistration and endpoint (memkernel-0-16 FR-006): the preregistered tasks say which
    # analysis this is, and the measured receipts must all belong to it.
    planned = {str(task).startswith(CORRECT_GROUP + "-") for task in block["tasks"]}
    if planned == {True, False}:
        raise ValueError(f"the preregistration mixes {CORRECT_GROUP} with other groups: each has its own")
    correct = planned == {True}
    found = {r["group"] == CORRECT_GROUP for r in measured}
    if found == {True, False}:
        raise ValueError(f"measured receipts mix {CORRECT_GROUP} with other groups: report each run on its own")
    if found - {correct}:
        wanted = (
            f"an {CORRECT_GROUP} preregistration" if True in found else f"a preregistration without {CORRECT_GROUP}"
        )
        raise ValueError(f"these measured receipts need {wanted}")
    keys = CORRECT_PREREGISTERED if correct else PREREGISTERED
    missing = [key for key in keys if key not in block]
    if missing:
        raise ValueError(f"the preregistration's parameters lack: {', '.join(missing)}")
    differ = [key for key in keys if key in params and params[key] != block[key]]
    if differ:
        raise ValueError(f"--params disagrees with the preregistration on: {', '.join(differ)}")
    if correct:
        check_correct_analysis(block)
    _check_bindings(measured, block, str(params["code_sha"]))
    missing = missing_chains(measured, block)
    if missing:
        raise ValueError(
            f"measured receipts miss {len(missing)} preregistered chain(s), e.g. {', '.join(missing[:5])}: a report "
            "is never made from part of the run"
        )
    return {**params, **{key: block[key] for key in keys}}


def _rot_preregistered_params(params: dict[str, Any], text: str, measured: list[dict[str, Any]]) -> dict[str, Any]:
    """A context-rot measured run's analysis from its preregistration's block (owner, 2026-12-22): ROT_PREREGISTERED,
    which --params may not contradict; every measured receipt bound to the block's model, the code-freeze SHA, a
    preregistered task, a measured slot of its group and a run within the runs; and the schedule rot_completeness
    checks the receipts against, derived from the block."""
    block = load_rot_parameters(text)
    if block["phase"] != "measured":
        raise ValueError(f"the preregistration's phase is {block['phase']}, not measured")
    missing = [key for key in ROT_PREREGISTERED if key not in block]
    if missing:
        raise ValueError(f"the preregistration's parameters lack: {', '.join(missing)}")
    alpha, minimum = block["alpha"], block["min_qualified_chains"]
    if not (isinstance(alpha, int | float) and not isinstance(alpha, bool) and 0 < alpha < 1):
        raise ValueError("alpha must be a number between 0 and 1")
    if not (isinstance(minimum, int) and not isinstance(minimum, bool) and minimum > 0):
        raise ValueError("min_qualified_chains must be a positive integer")
    groups = {str(t): rot_group(str(t)) for t in block["tasks"]}
    runs = int(block["runs_per_slot_per_task"])
    schedule: dict[str, Any] = {"tasks": groups, "runs": runs}
    differ = [key for key in ROT_PREREGISTERED if key in params and params[key] != block[key]]
    if "rot_schedule" in params and params["rot_schedule"] != schedule:
        differ.append("rot_schedule")
    if differ:
        raise ValueError(f"--params disagrees with the preregistration on: {', '.join(differ)}")
    problems: dict[str, set[str]] = defaultdict(set)
    for r in measured:
        if r["model"] != block["model"]:
            problems["model"].add(str(r["model"]))
        if r["code_sha"] != str(params["code_sha"]):
            problems["code_sha"].add(str(r["code_sha"]))
        group = groups.get(r["task_id"])
        if group is None:
            problems["task"].add(str(r["task_id"]))
        elif r.get("slot") not in {rot.slot_name(*s) for s in rot.allowed_slots("measured", group)}:
            problems["slot"].add(str(r.get("slot")))
        if not 0 <= r["run_index"] < runs:
            problems["run_index"].add(str(r["run_index"]))
    if problems:
        found = "; ".join(f"{kind} {', '.join(sorted(values))}" for kind, values in sorted(problems.items()))
        raise ValueError(f"measured receipts outside the preregistered experiment: {found}")
    run_ids = sorted({str(r["run_id"]) for r in measured})
    if len(run_ids) > 1:
        raise ValueError(f"measured receipts come from {len(run_ids)} runs ({', '.join(run_ids)}): a report reads one")
    return {**params, **{key: block[key] for key in ROT_PREREGISTERED}, "rot_schedule": schedule}


def read_hook_tokens(path: Path, model: str) -> dict[str, int]:
    """count_tokens.py's counts for ``model``: block sha256 to input tokens."""
    counts: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            entry = json.loads(line)
            if entry["model"] == model:
                counts[str(entry["block_sha256"])] = int(entry["input_tokens"])
    return counts


def missing_chains(measured: list[dict[str, Any]], block: dict[str, Any], arms_dir: Path | None = None) -> list[str]:
    """Every preregistered (task, arm, run) chain the measured receipts lack, as ``<task>.<arm>.r<run>``. An arm
    whose frozen configuration names its groups is expected only on tasks of those groups (wiki_studio on lc-wiki)."""
    arms_dir = arms_dir or Path(__file__).resolve().parent / "arms"
    present = {(r["task_id"], r["arm"], int(r["run_index"])) for r in measured}
    known = (*GROUPS, CORRECT_GROUP)
    missing = []
    for task in block["tasks"]:
        group = next((g for g in known if str(task).startswith(g + "-")), None)
        for arm in block["arms"]:
            config = arms_dir / str(arm) / "config.frozen.json"
            groups = json.loads(config.read_text(encoding="utf-8")).get("groups", []) if config.is_file() else []
            if groups and group not in groups:
                continue
            missing += [
                f"{task}.{arm}.r{run}"
                for run in range(int(block["runs_per_arm_per_task"]))
                if (task, arm, run) not in present
            ]
    return missing


def _check_bindings(measured: list[dict[str, Any]], block: dict[str, Any], code_sha: str) -> None:
    """Every measured receipt belongs to the preregistered experiment: its model, the code-freeze SHA, a
    preregistered task and arm, and a run index within the preregistered runs (FR-016, FR-017)."""
    tasks, arms, runs = set(block["tasks"]), set(block["arms"]), int(block["runs_per_arm_per_task"])
    problems: dict[str, set[str]] = defaultdict(set)
    for r in measured:
        if r["model"] != block["model"]:
            problems["model"].add(str(r["model"]))
        if r["code_sha"] != code_sha:
            problems["code_sha"].add(str(r["code_sha"]))
        if r["task_id"] not in tasks:
            problems["task"].add(str(r["task_id"]))
        if r["arm"] not in arms:
            problems["arm"].add(str(r["arm"]))
        if not 0 <= r["run_index"] < runs:
            problems["run_index"].add(str(r["run_index"]))
    if problems:
        found = "; ".join(f"{kind} {', '.join(sorted(values))}" for kind, values in sorted(problems.items()))
        raise ValueError(f"measured receipts outside the preregistered experiment: {found}")
    _check_one_trial_per_slot(measured)


def _check_one_trial_per_slot(measured: list[dict[str, Any]]) -> None:
    """One measured run, and one trial for each preregistered (task, arm, run) slot (the #178 review): a restarted
    run's receipts passed beside the original's would otherwise add a second trial to a slot, and the analysis would
    count 2R pairs for that chain, which can change its verdict, the sign tests and Holm."""
    runs = sorted({str(r["run_id"]) for r in measured})
    if len(runs) > 1:
        raise ValueError(f"measured receipts come from {len(runs)} runs ({', '.join(runs)}): a report reads one")
    trials: dict[tuple[str, str, int], set[tuple[str, str]]] = defaultdict(set)
    for r in measured:
        trials[(str(r["task_id"]), str(r["arm"]), int(r["run_index"]))].add((str(r["run_id"]), str(r["chain_id"])))
    repeated = sorted(f"{task}.{arm}.r{run}" for (task, arm, run), found in trials.items() if len(found) > 1)
    if repeated:
        raise ValueError(
            f"measured receipts hold more than one trial for {len(repeated)} preregistered chain(s), e.g. "
            f"{', '.join(repeated[:5])}: each slot is analysed once"
        )


def rot_completeness(receipts: list[dict[str, Any]], params: dict[str, Any]) -> list[str]:
    """memkernel-0-20 plan §3: rot receipts are reported only as a complete phase, every (task, slot, run) the phase's
    schedule names present exactly once. Their params name the schedule: ``rot_schedule`` maps ``tasks`` (task id to
    group) and ``runs``. Empty when there are no rot receipts or they are complete."""
    found = [r for r in receipts if r["group"] in rot.GROUPS]
    if not found:
        return []
    schedule = params.get("rot_schedule")
    if not isinstance(schedule, dict) or not {"tasks", "runs"} <= set(schedule):
        return ["the params need rot_schedule with tasks and runs"]
    problems: list[str] = []
    for phase in sorted({r["phase"] for r in found}):
        slots = [
            (task, rot.slot_name(*slot)) for task, group in sorted(schedule["tasks"].items())
            for slot in rot.allowed_slots(phase, group)
        ]  # fmt: skip
        in_phase = [r for r in found if r["phase"] == phase]
        problems += [f"{phase}: {p}" for p in rot.completeness(in_phase, slots, int(schedule["runs"]))]
    return problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Render the lifecycle report from receipts")
    parser.add_argument("--receipts", type=Path, action="append", required=True)
    parser.add_argument("--params", type=Path, required=True, help="title, SHAs and tag; the analysis is preregistered")
    parser.add_argument("--preregistration", type=Path, help="required whenever there are measured receipts")
    parser.add_argument("--hook-tokens", type=Path, help="count_tokens.py's hook-tokens.jsonl (context-rot groups)")
    args = parser.parse_args(argv)
    receipts = [r for path in args.receipts for r in read_receipts(path)]
    for receipt in receipts:
        errors = validate_report_receipt(receipt)
        if errors:
            print(f"invalid receipt {receipt.get('chain_id')}: {errors}", file=sys.stderr)
            return 1
    params = json.loads(args.params.read_text(encoding="utf-8"))
    measured = [r for r in receipts if r["phase"] == "measured"]
    if measured and args.preregistration is None:
        print("measured receipts need --preregistration: the analysis is the preregistered one", file=sys.stderr)
        return 1
    if args.preregistration is not None:
        try:
            params = preregistered_params(params, args.preregistration.read_bytes(), measured)
        except ValueError as exc:
            print(f"report: {exc}", file=sys.stderr)
            return 1
    if problems := rot_completeness(receipts, params):  # a measured rot run's schedule is its preregistration's
        print(f"report: the rot receipts are incomplete: {'; '.join(problems[:5])}", file=sys.stderr)
        return 1
    hook_tokens = None
    if args.hook_tokens is not None:
        try:
            hook_tokens = read_hook_tokens(args.hook_tokens, str(params["model"]))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"report: {args.hook_tokens} is not count_tokens.py's output: {exc!r}", file=sys.stderr)
            return 1
    sys.stdout.write(render(receipts, params, hook_tokens))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
