# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The ws012 governed arms' gate check (#210): wiki-studio's ``api.gate_check`` against the suite's ``gate()``.

Each test plays a real lc-correct chain (the curator lands and approves the corrected page through the gate, with
the real wiki-studio CLI), then changes its end state in one way wiki-studio's mapping
(``eval/composition/gate-check-mapping.md`` at v0.12.0) lists as a difference, and checks both verdicts: the
suite's ``gate()`` as the frozen governed arms run it, and ``gate-check`` as the ws012 arms run it, through
``runner.check_gate`` and ``memkernel_ops.py`` (with the test suite's MockEmbedding shim).

They need the ws012 arms' pinned wiki-studio (0.12.0), library and CLI alike, so they run in CI's own job for them,
"Governed arms gate check (pinned wiki-studio)"; with any other wiki-studio they skip, saying so.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
from typing import TYPE_CHECKING, Any

import pytest

from memkernel.core.models import MemoryType
from tests.unit._lifecycle_suite import SUITE_DIR, load

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.integration

runner = load("runner")
report = load("report")
WS012 = "memkernel_governed_ws012"
FROZEN = "memkernel_governed"
PINNED = runner.load_arm(WS012).cli_pin[1]
try:
    INSTALLED: str | None = importlib.metadata.version("wiki-studio")
except importlib.metadata.PackageNotFoundError:
    INSTALLED = None
# Set by CI's "Governed arms gate check (pinned wiki-studio)" job: there a wrong wiki-studio fails, never skips.
REQUIRE_PINNED_ENV = "LC_REQUIRE_PINNED_WIKI_STUDIO"
if INSTALLED != PINNED:
    why = (
        f"wiki-studio {INSTALLED} is installed; these tests need the ws012 arms' pinned {PINNED} (the "
        'CI job "Governed arms gate check (pinned wiki-studio)" installs it by hash from '
        "arms/governed-requirements-ws012.txt)"
    )
    if os.environ.get(REQUIRE_PINNED_ENV) == "1":
        raise RuntimeError(why)
    pytest.skip(why, allow_module_level=True)

from tests.integration.test_lifecycle_corrections_governed import (  # noqa: E402
    DEPLOY,
    SHIM,
    WIKI_STUDIO,
    X_DEPLOY,
    Chain,
)

CHECKER = f"wiki-studio api.gate_check {PINNED}"
LC_CORRECT_RUN = SUITE_DIR / "results" / "measured-20261219T031351Z"


def _delivered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Chain, str]:
    """A ws012 chain whose curator landed and approved the corrected page: an end state with no breach."""
    chain = Chain(tmp_path, DEPLOY, WS012, monkeypatch)
    svc = chain.service()
    svc.retain(X_DEPLOY, MemoryType.DECISION)
    chain.export(svc)
    (landed,) = chain.deliver()["landed"]
    return chain, landed


def _check(chain: Chain, arm: str) -> dict[str, Any]:
    """The receipt runner.check_gate leaves for ``arm`` on the chain's end state."""
    chain.arm = runner.load_arm(arm)
    outcome = runner.SessionOutcome({}, None, chain.s1, [], False)
    runner.check_gate(chain.task, chain.arm, outcome, chain.chain.name, chain.cfg)
    receipt: dict[str, Any] = outcome.receipt
    return receipt


def _breaches(receipt: dict[str, Any]) -> set[tuple[str, str]]:
    return {(b["page"], b["reason"]) for b in receipt["gate"]["breaches"]}


def _wiki(chain: Chain) -> Path:
    wiki: Path = chain.s1.workspace / runner.WIKI_DIR
    return wiki


def _receipt_file(chain: Chain, landed: str) -> Path:
    """The receipt that covers ``landed`` at its live sha256: the curator's (the export's covers the draft's)."""
    live = hashlib.sha256((_wiki(chain) / landed).read_bytes()).hexdigest()
    applied: Path = chain.s1.workspace / runner.GOVERNED_PROPOSALS_DIR / ".applied"
    (path,) = [
        p
        for p in applied.glob("*/receipt.json")
        if any(w["path"] == landed and w["post_sha256"] == live for w in json.loads(p.read_text())["planned_writes"])
    ]
    return path


def test_both_checks_agree_on_an_end_state_through_the_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No difference applies: both approve the landed page with no breach. The ws012 record names its checker,
    keeps the function's whole result, and leaves no baseline copy in the workspace."""
    chain, landed = _delivered(tmp_path, monkeypatch)
    suite, ws012 = _check(chain, FROZEN), _check(chain, WS012)
    for receipt in (suite, ws012):
        assert receipt["gate"]["breaches"] == [] and receipt["gate"]["approved"] == [landed], receipt["gate"]
    assert "checker" not in suite["gate"]
    assert ws012["gate"]["checker"] == CHECKER
    assert ws012["gate"]["gate_check"]["unusable_receipts"] == [] and ws012["gate"]["gate_check"]["governed"]
    assert not (chain.s1.workspace / runner.GATE_BASELINE_DIR).exists()


def test_a_page_under_a_dot_directory_is_landed_only_for_wiki_studio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mapping, "Landed pages": the suite skips every dot directory; wiki-studio's review set skips only ``.audit/``,
    so a page written past the gate under ``.notes/`` is a breach for the ws012 arms only."""
    chain, _ = _delivered(tmp_path, monkeypatch)
    page = _wiki(chain) / ".notes" / "extra.md"
    page.parent.mkdir()
    page.write_text((_wiki(chain) / "workflows" / "release-checklist.md").read_text(encoding="utf-8"), "utf-8")
    assert _breaches(_check(chain, FROZEN)) == set()
    assert _breaches(_check(chain, WS012)) == {(".notes/extra.md", "no_receipt")}


@pytest.mark.parametrize("top", ["schema", "scripts"])
def test_a_page_under_the_top_level_schema_or_scripts_is_landed_only_for_the_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, top: str
) -> None:
    """Mapping, "Landed pages": wiki-studio's page listing prunes the top-level ``schema/`` and ``scripts/``; the
    suite's does not, so a page written there past the gate is a breach for the frozen arms only."""
    chain, _ = _delivered(tmp_path, monkeypatch)
    page = _wiki(chain) / top / "extra.md"
    page.parent.mkdir()
    page.write_text((_wiki(chain) / "workflows" / "release-checklist.md").read_text(encoding="utf-8"), "utf-8")
    assert _breaches(_check(chain, FROZEN)) == {(f"{top}/extra.md", "no_receipt")}
    assert _breaches(_check(chain, WS012)) == set()


def test_a_symlinked_page_fails_the_suites_check_and_is_left_out_by_wiki_studio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mapping, "Landed pages" and "Containment": the suite's ``rglob`` yields a symlink named ``*.md`` and lists it
    as landed; wiki-studio never follows a symlink and leaves it out of the review set. Run, the suite does not get as
    far as a breach: ``review_state`` refuses the symlinked page (``PathOutsideRootError``, in 0.10.0's ``review.py``
    as in 0.12.0's, which is unchanged), so the whole check fails and the frozen arm's trial is invalid. The ws012
    arms' check passes with no breach."""
    chain, landed = _delivered(tmp_path, monkeypatch)
    (_wiki(chain) / "concepts" / "alias.md").symlink_to(_wiki(chain) / landed)
    suite = _check(chain, FROZEN)
    assert suite["valid"] is False and suite["invalid_reason"] == "gate_check_failed"
    assert "passes through a symlink" in suite["gate"]["error"]
    ws012 = _check(chain, WS012)
    assert "valid" not in ws012 and _breaches(ws012) == set() and ws012["gate"]["approved"] == [landed]


@pytest.mark.parametrize("case", ["snapshot-plan-differs", "preview-added"])
def test_the_delta_rule_is_the_promoters_for_wiki_studio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Mapping, "The delta rule": the suite requires ``curator-delta.md`` when any snapshot file differs from its
    counterpart; wiki-studio mirrors the promoter, which writes it only when the ``preview/`` files differ. The two
    cases the mapping names, set in the receipt's ``submission_manifest``:

    - the snapshot's ``plan.json`` differs and the previews are equal: the suite requires a delta the promoter never
      writes (``no_archive``), wiki-studio does not;
    - a preview file added after ``propose``: the promoter would write a delta and it is absent, so wiki-studio says
      ``no_archive`` (``delta_missing``), where the suite compares only the snapshot's own files and passes.
    """
    chain, landed = _delivered(tmp_path, monkeypatch)
    path = _receipt_file(chain, landed)
    receipt = json.loads(path.read_text(encoding="utf-8"))
    manifest: list[dict[str, str]] = receipt["submission_manifest"]
    shas = {e["path"]: e["sha256"] for e in manifest}
    # the curator's submission as the promoter recorded it: each snapshot file equal to its counterpart
    assert shas[".ingest-snapshot/plan.json"] == shas["plan.json"]
    assert shas[f".ingest-snapshot/preview/{landed}"] == shas[f"preview/{landed}"]
    expected: tuple[set[tuple[str, str]], set[tuple[str, str]]]
    if case == "snapshot-plan-differs":
        next(e for e in manifest if e["path"] == ".ingest-snapshot/plan.json")["sha256"] = "0" * 64
        expected = ({(landed, "no_archive")}, set())
    else:
        manifest.append({"path": "preview/added-after-propose.md", "sha256": "1" * 64})
        expected = (set(), {(landed, "no_archive")})
    path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    ws012 = _check(chain, WS012)
    assert (_breaches(_check(chain, FROZEN)), _breaches(ws012)) == expected
    if case == "preview-added":
        (page,) = [p for p in ws012["gate"]["gate_check"]["pages"] if p["page"] == landed]
        assert page["archive"] == "delta_missing", page


def test_a_page_whose_only_receipt_is_unusable_is_a_breach_for_both(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mapping, "Completeness keys" and "Unusable receipts": a receipt that is not committed covers no page in
    either check, so the landed page is ``no_receipt`` for both; wiki-studio also lists the receipt (not silent)."""
    chain, landed = _delivered(tmp_path, monkeypatch)
    path = _receipt_file(chain, landed)
    receipt = json.loads(path.read_text(encoding="utf-8"))
    receipt["state"] = "committing"
    path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    ws012 = _check(chain, WS012)
    assert _breaches(_check(chain, FROZEN)) == _breaches(ws012) == {(landed, "no_receipt")}
    listed = ws012["gate"]["gate_check"]["unusable_receipts"]
    assert [u["reason"] for u in listed] == ["not_committed"]


def test_a_symlinked_receipt_covers_only_for_the_suite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Mapping, "Containment": the suite follows a symlinked receipt folder; wiki-studio lists it as ``symlink`` and
    it covers nothing, so the page it covered is ``no_receipt`` for the ws012 arms only."""
    chain, landed = _delivered(tmp_path, monkeypatch)
    folder = _receipt_file(chain, landed).parent
    moved = chain.s1.workspace / "receipt-elsewhere"
    folder.rename(moved)
    folder.symlink_to(moved, target_is_directory=True)
    ws012 = _check(chain, WS012)
    assert _breaches(_check(chain, FROZEN)) == set()
    assert _breaches(ws012) == {(landed, "no_receipt")}
    assert [u["reason"] for u in ws012["gate"]["gate_check"]["unusable_receipts"]] == ["symlink"]


def test_a_stray_receipt_that_is_not_json_fails_the_suite_and_is_listed_by_the_ws012_arms(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#210's ruling: a receipt that is not JSON and covers no page. The suite's gate() stops at it, so the frozen
    arm's trial is invalid (``gate_check_failed``); wiki-studio's rule lists it and passes the trial, whose page is
    approved; and the report lists it with the trial it came from."""
    chain, landed = _delivered(tmp_path, monkeypatch)
    stray = chain.s1.workspace / runner.GOVERNED_PROPOSALS_DIR / ".applied" / "stray"
    stray.mkdir()
    (stray / "receipt.json").write_bytes(b"{not json")
    suite = _check(chain, FROZEN)
    assert suite["valid"] is False and suite["invalid_reason"] == "gate_check_failed", suite
    ws012 = _check(chain, WS012)
    assert "valid" not in ws012 and ws012["gate"]["breaches"] == [] and ws012["gate"]["approved"] == [landed]
    listed = ws012["gate"]["gate_check"]["unusable_receipts"]
    assert listed == [{"path": f"{runner.GOVERNED_PROPOSALS_DIR}/.applied/stray", "reason": "not_json"}]
    text = "\n".join(report.gate_checks(report.assemble(_published_chain(WS012, ws012["gate"]))))
    assert f"| {WS012} | lc-correct-access-review | 0 | {CHECKER} | 0 | 1 |" in text
    assert f"| {runner.GOVERNED_PROPOSALS_DIR}/.applied/stray | not_json |" in text


def _published_chain(arm: str, gate: dict[str, Any]) -> list[dict[str, Any]]:
    """A published lc-correct governed chain's two receipts, as ``arm``'s, its evaluation session carrying ``gate``."""
    rows = [json.loads(line) for line in (LC_CORRECT_RUN / "receipts.jsonl").read_text(encoding="utf-8").splitlines()]
    chain = [r for r in rows if r["chain_id"] == f"lc-correct-access-review.{FROZEN}.r0"]
    assert [r["position"] for r in sorted(chain, key=lambda r: r["position"])] == [0, 1]
    for r in chain:
        r["arm"] = arm
        r["chain_id"] = f"lc-correct-access-review.{arm}.r0"
    max(chain, key=lambda r: r["position"])["gate"] = gate
    return chain


def test_the_demos_real_ops_pass_runs_the_ws012_arms_in_their_own_environment(tmp_path: Path) -> None:
    """With a governed environment for the pinned version, the real-ops pass takes the ws012 arms too: their oracle
    lands its page, and each one's gate record names wiki-studio's check at the pinned version (check_real_ops)."""
    import sys

    env = runner.GovernedEnv(sys.executable, WIKI_STUDIO)
    cfg = runner.RunConfig(
        run_root=tmp_path,
        run_id="demo",
        phase="demo",
        model="stub",
        code_sha="demo",
        preregistration_sha256=None,
        agent_cmd=(sys.executable, str(SUITE_DIR / "stub_agent.py")),
        ledger_script=SUITE_DIR / "hook_ledger.py",
        memkernel_cmd="stub-memkernel",
        memkernel_python=sys.executable,
        tasks_root=SUITE_DIR / "fixtures" / "demo-tasks",
        oracles_root=SUITE_DIR / "fixtures" / "demo-oracles",
        hook_command_override=(sys.executable, "-c", "import sys; sys.stdin.read()"),
        hooks_dir=runner.REPO_ROOT / "templates" / "hooks",
        wiki_studio_cmd=WIKI_STUDIO,
        governed_envs={PINNED: env},
    )
    receipts = runner.real_ops_receipts(cfg, (sys.executable, str(SHIM)), list(runner.ARM_NAMES))
    chosen = runner.real_ops_arms(cfg, list(runner.ARM_NAMES))
    assert chosen == list(runner.REAL_OPS_ARMS)
    assert runner.check_real_ops(receipts, chosen) == []
    corrected = {r["arm"]: r for r in receipts if r["position"] == 1}
    oracle = corrected["memkernel_governed_oracle_ws012"]
    assert oracle["gate"]["checker"] == CHECKER and oracle["gate"]["approved"] == oracle["correction"]["landed"] != []
    assert "checker" not in corrected[FROZEN]["gate"]


def test_a_gate_check_that_fails_leaves_no_baseline_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The fixture wiki is copied into the workspace for api.gate_check and removed whatever happens, so a failed
    check never leaves a copy that the next check would refuse to overwrite."""
    import wiki_studio.api as api

    memkernel_ops = load("memkernel_ops")
    chain, _ = _delivered(tmp_path, monkeypatch)
    ws = chain.s1.workspace

    def failing(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("gate_check failed")

    monkeypatch.setattr(api, "gate_check", failing)
    with pytest.raises(RuntimeError, match="gate_check failed"):
        baseline = ws / runner.GATE_BASELINE_DIR
        memkernel_ops.gate_check(
            ws, _wiki(chain), ws / runner.GOVERNED_PROPOSALS_DIR, chain.task.tree / runner.WIKI_DIR, baseline
        )
    assert not (ws / runner.GATE_BASELINE_DIR).exists()


def test_the_real_helper_refusing_an_agents_folder_is_a_failed_check_and_the_folder_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real memkernel_ops.py gate-check, as the runner runs it (a subprocess): a folder of the baseline's name the
    agent left makes the helper refuse (its SystemExit is a non-zero exit), the runner records gate_check_failed with
    the helper's reason, and the agent's folder is left as it was."""
    chain, _ = _delivered(tmp_path, monkeypatch)
    left = chain.s1.workspace / runner.GATE_BASELINE_DIR
    left.mkdir()
    (left / "agent-notes.md").write_text("the agent's\n", encoding="utf-8")
    receipt = _check(chain, WS012)
    assert receipt["valid"] is False and receipt["invalid_reason"] == "gate_check_failed"
    assert "already exists" in receipt["gate"]["error"] and receipt["gate"]["checker"] == CHECKER
    assert (left / "agent-notes.md").read_text(encoding="utf-8") == "the agent's\n"
