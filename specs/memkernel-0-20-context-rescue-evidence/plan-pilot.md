---
feature_id: memkernel-0-20-context-rescue-evidence
spec_mode: full
status: draft
date: 2026-12-22
collaboration_mode: single
origin:
  issue: gosha70/memkernel#170
  urls:
    - https://github.com/gosha70/memkernel/issues/170
    - https://github.com/gosha70/memkernel/issues/59
  transcripts:
    - specs/memkernel-0-20-context-rescue-evidence/origin/2026-12-19-issue-170.md
  origin_claim: |
    #170, #59's Phase 4: new lifecycle-suite tasks and a `memkernel_fixed` arm (memkernel 0.10.0, the released
    package, with its hook templates; the owner, 2026-11-27), measuring the rescue and each of #59's five
    context-rot effects, in a new measured run with its own calibration and preregistration. The arm runs beside the
    0.5 memkernel arm's configuration, so the rescue is measured as a difference. Tasks, arms, endpoints, model, run
    counts, prices and spend limit are approved by the owner before any paid run. This plan covers D6 step 3 only:
    the pilot.
---

# Plan: the pilot for #170 (D6 step 3)

Status: **draft, 2026-12-22, second revision: O1, O2 and O4 decided by the owner on 2026-12-22, O3's values still
open.** The spec is `spec.md`; the harness build (D6 step 2,
`plan.md`, US1–US4) is merged (#202, #203, #204, #206). This plan covers D6 step 3 only: what the pilot needs before
it can run, and the run itself. Every paid step needs the owner's approval, and so does building the image (spec,
"Constraints").

## What the pilot is (D6 step 3, as accepted on 2026-12-20)

> a pilot: 2 chains per group, run under FR-006's three conditions with 2 runs each, on the new image, with the
> owner's approval for the spend (48 chains, about $3–$15)

Its purpose (D6): find a group where 0.5 does not fail with the effect present before twelve chains of it are
written. Step 4 then writes the full set of chains only for the groups where the pilot's 0.5 arm fails, and the
owner confirms D5's numbers (chains per group, runs, the minimum to measure a group) after the pilot.

## Findings that shape it (checked on `main` at `0b7a060`)

- **The runner does not grade a rot calibration.** `runner.py:1542` grades a calibration only for lc-correct
  (`gradeable = cfg.phase != CALIBRATION_PHASE or task.group == CORRECT_GROUP`). A rot calibration's receipts would
  carry no outcome, `rot.trial_result` counts a valid trial without "passed" as failed, and `qualify.py --rot` would
  drop every chain ("informed_rot failed N of N"). FR-006 needs the calibration's pass/fail for `informed_rot` and
  both `memkernel_05` variants, so the rot groups must be graded in calibration, as lc-correct's bare and informed
  are (memkernel-0-16 decision B3). US3's and US4's tests did not catch it: the stub runs use the graded `demo`
  phase, and the qualification tests use hand-made receipts.
- **The pilot runs in the runner's calibration phase.** The runner has two paid phases, `calibration` and
  `measured`; the pilot runs the calibration's slots (`rot.SLOT_TABLE`, "the pilot runs the calibration's"), so it
  is a calibration run of the pilot's chains. `estimate.py --rot` already prices it (`phase: pilot`, G1).
- **The image has no 0.5 runtime.** `calibration/Dockerfile` installs the current commit into `/opt/mk-venv` only.
  `install_runtime_mk05.sh` needs the full history (it checks out `641a508`), and the image is built from
  `git archive` of one commit, which has none; so `build.sh` must hand the pinned tree and requirements into the
  build context, and the Dockerfile installs the runtime from them with the same hash checks.
- **Three harness paths the image needs are not reachable from the CLI or the agent's users:**
  - `seed_ops.py` has no runner flag (`RunConfig.seed_ops_script` defaults to the suite's copy), and in the image the
    repository under `/opt/memkernel` is root's alone, so the `grader` user cannot read it. It needs a
    `--seed-ops-script` flag and a copy in `/opt/agent-tools`, as `memkernel_ops.py` has (`--ops-script`).
  - The 0.5 runtime's hooks folder must be readable by `agent`, and its venv by `agent` and `grader`.
  - `run.sh` has no mode for a rot run: it must take `--slot` arguments from a parameter block, run
    `estimate.py --rot` with the limit before the key is used, and pass `--runtime mk05=...`.
- **Claude Code 2.1.288** is the image's pin and every run so far used it (the 0.5 runs, lc-correct's calibration
  and measured run). The stub agent mimics what US3 assumed of the real CLI: SessionStart with `resume` on
  `--resume` and `compact` after a compaction, SessionEnd as each invocation ends, the session id kept on `--resume`,
  and an init event carrying it. The pilot is the first run that checks those against the real CLI; the
  effect-present validity rules (`no_compaction_in_session_0`, `no_resume_before_evaluation`) make a trial invalid
  rather than wrong if they do not hold.
- **No real rot chain exists.** `tests/fixtures/lc-rot/tasks/` holds one small fixture per group (P4), not for paid
  runs. The pilot's chains go under `eval/lifecycle-suite/tasks/`, each with its checker and oracle, following
  FR-003's design for its group.

## Design: three PRs, then two approvals

1. **PR A, the harness fixes (no spend).**
   - Grade a rot calibration: the rot groups join lc-correct in `gradeable`. The calibration runs `informed_rot` and
     `memkernel_05` only, and FR-006 is defined on exactly these. **`memkernel_05` is a measured arm, so its
     calibration results are seen before the measured preregistration, by design (FR-006):** that is how a chain
     qualifies. The report discloses it, and the measured run uses fresh trials: no calibration trial is reused or
     scored in it (the owner, 2026-12-22). `memkernel_fixed`, the other side of the primary comparison, runs in no
     calibration.
   - The measured report's selection disclosure says so (`report.ROT_DISCLOSURES`).
   - `--seed-ops-script` on the runner, used by `run.sh` from `/opt/agent-tools`.
   - Tests: a calibration-phase rot run (the calibration's checks met as `run.sh` meets them in tests) is graded,
     and `qualify.py --rot` qualifies and drops chains from its real receipts; the measured report carries the
     disclosure.
2. **PR B, the pilot's chains (no spend).** 2 chains per group under `eval/lifecycle-suite/tasks/`, each with its
   task, checker, oracle and fixture tree, `rot`, `variants.effect_removed`, `seed`, `reference` and `exclusion`
   (FR-003). Tests: each loads and validates; each passes its own checker with the oracle answer and fails with the
   old rule's; the effect-removed variant differs only by its override; the stub run of each with every
   calibration slot is valid.
   - **A mechanism check per chain, at no cost (the owner, 2026-12-22).** Each chain is seeded under both runtimes
     (the 0.5 runtime and the stand-in's current code) and its hooks are run without an agent, in the order its
     sessions fire them (startup, PreCompact and PostCompact with SessionStart `compact` where the chain compacts,
     `resume` for each later step). The check passes when, **with the effect, 0.5's injected block shows the stale or
     competing content, and with the effect removed it does not.** Each chain names that content in a new task field,
     `mechanism.stale` (a pattern), validated on load. Two fields more, by group, carry what a check without an agent
     needs: `mechanism.crowded_out` for `lc-rot-dilution` (the deciding decision's pattern) and
     `mechanism.agent_checkpoint` for `lc-rot-compact` (the checkpoint the exposure step asks the agent to save; the
     check seeds it in the agent's place, before the compaction):
     - `lc-rot-compact`: PreCompact's placeholder in 0.5's next session-start block in place of the seeded
       checkpoint's fact; without the compaction, the fact's checkpoint;
     - `lc-rot-distractor`: the source memory's old rule beside the page; without the source, no old rule;
     - `lc-rot-repetition`: the standing rule re-injected in 0.5's `resume` block; in one step there is no resume
       block;
     - `lc-rot-dilution`: the competing memories in 0.5's block, the deciding decision not among them; with the
       deciding decision alone, it is there;
     - `lc-rot-resume` (no effect-removed variant, D9): 0.5's `resume` block shows the seeded fact, which is what 0.5
       should pass with.

     The stand-in's blocks are recorded beside 0.5's in the check's output, not asserted. A chain whose check fails is
     rewritten or dropped before the pilot, not run. The check needs the 0.5 runtime, so it runs in the 0.5 CI job.
3. **PR C, the pilot image (no spend).** The 0.5 runtime installed at build time from the committed pins (P3: the
   pilot image may hold only the 0.5 runtime; `memkernel_fixed` waits for 0.10.0), its hooks and venv readable as
   above, `seed_ops.py` in `/opt/agent-tools`, and a `run.sh` mode, `pilot`, that reads a parameter block (the
   `estimate.py --rot` block, `phase: pilot`) mounted at `/prereg`, refuses before the key unless the image's
   Claude Code version and the limit are the block's, prices it (`estimate.py --rot --limit`), runs the calibration
   slots with `--runtime mk05=...` (two runner invocations: a run's slots must suit every task in it, so the four
   measured groups' three slots and `lc-rot-resume`'s two run apart), and scans the run for secrets. `run.sh demo` gains the 0.5 runtime's checks:
   its pin check, its hooks run as `agent` and exit 0, and a stub rot chain seeded as `grader`. The image is built
   only after the owner approves, in the Lima VM, under a new tag; the existing image and its runs are not touched.
4. **The pilot's parameter block, for the owner's approval:** model, Claude Code version, tasks, runs (2), the price
   vector and its date, the invalid-trial allowance, the spend limit. `estimate.py --rot` prints the estimate.
5. **The pilot run, with the owner's approval of the spend.** Then `qualify.py --rot` on its receipts: the two runner
   invocations' receipts files read together, concatenated into one, and both files committed with the result
   (the owner, 2026-12-23); per group, which chains qualify and why the others do not; the owner then confirms D5's numbers and
   which groups get step 4's full set.

## Decisions (owner, 2026-12-22)

- **O1 (b):** the pilot runs all five groups: 2 chains each, 56 chains (the four measured groups' 48 under three
  conditions, and `lc-rot-resume`'s 8 under its two slots), 2 runs each.
- **O2 (a):** Claude Code 2.1.288.
- **O3:** open. The owner enters the price vector for `claude-sonnet-5-5` with its date, the allowance and the
  spend limit; the block is not written until then.
- **O4:** PR A, then B, then C, each with its own go.
- **Qualification of the pilot (2026-12-23):** `qualify.py --rot` reads both pilot runs' receipts together (the two
  runner invocations' files concatenated), and both are committed with the result.
- **Plan changes:** PR A states that `memkernel_05`'s calibration results are seen before the measured
  preregistration by design, disclosed, and that the measured run uses fresh trials; PR B adds the no-cost
  mechanism check per chain.

## The options as they were put (2026-12-22)

- **O1 Which groups the pilot runs.** D6 says "2 chains per group" and counts 48 chains: 4 groups × 2 chains × 3
  conditions × 2 runs, so the four measured groups only. D9's `lc-rot-resume` has two calibration slots and its own
  eligibility rule (0.5 must pass, so there is something for 0.10 to lose). Options: (a) the four measured groups,
  as D6 counts (48 chains); (b) all five, adding 2 chains × 2 slots × 2 runs = 8 chains (56 in all).
  **Recommendation: (b).** The resume group has the opposite risk (0.5 failing, leaving nothing to lose), which the
  pilot is as cheap a place to find as the others'.
- **O2 Claude Code version.** (a) Keep 2.1.288, as every run so far; (b) the newest release at build time.
  **Recommendation: (a)** for the pilot: the stub's assumptions about resume and compaction were written against the
  CLI's documented behaviour, and the 0.5 and lc-correct runs' streams come from 2.1.288; a change of CLI is its own
  decision before the calibration.
- **O3 The pilot's prices, allowance and spend limit.** G1 approved the method only. The block needs the price
  vector for `claude-sonnet-5-5` as of the run (from the pricing page, entered by the owner), an allowance
  (lc-correct's was 20%) and a limit set in the Console on the dedicated workspace. No recommendation on the values:
  they are the owner's.
- **O4 The order of PRs A–C.** A first (the pilot cannot qualify anything without it), then B (the image holds one
  commit, so the chains must be in it), then C. **Recommendation:** that order, each PR with its own go.

## What this plan does not do

It writes no chain beyond the pilot's, builds `memkernel_fixed` (0.10.0 is not published), writes no preregistration
(the calibration's and the measured run's come in D6 step 5), and runs nothing paid without the owner's approval.
