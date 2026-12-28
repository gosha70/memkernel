# Origin alignment check — memkernel-0-20-context-rescue-evidence, the D5 amendment after the pilot

Fired because spec.md changed after the last record (2026-12-22-2312): the owner's D5 choices of 2026-12-27, after
the pilot (`eval/lifecycle-suite/pilot/results/RECORD-2026-12-27.md`), amend FR-003, D5, D9 and the Analysis.

Origin read in full: #170's body as it stands on 2026-12-27 (unchanged from `origin/2026-12-19-issue-170.md`, no
comments); #59's section 2 and its Phase 4; the owner's decisions in spec.md (D1–D10, with D5 now confirmed and D9
amended) and plan.md, plan-pilot.md (O1–O4).

Origin claim (#170):
> New lifecycle-suite tasks and a `memkernel_fixed` arm, measuring the rescue and each of the five effects, in a new
> measured run with its own calibration and preregistration.

and from #170's scope: "the preregistration covers all five effects, and the calibration decides which effects'
tasks are measured, as `qualify.py` does for lc-correct."

Working claim:
> The spec measures `memkernel_fixed` (0.10.0) against `memkernel_05` (0.5 at `641a508`) on one context-rot group,
> `lc-rot-distractor` (about 20 chains, R_cal 3, R 3, at least 10 qualified, no Holm correction), plus D9's
> descriptive resume group (4 chains). `lc-rot-compact`, `lc-rot-dilution` and `lc-rot-repetition` are recorded as
> not measured, with the pilot's reasons: in compact and dilution 0.5's injected block was wrong in every session
> and the agent's own `recall` corrected it in 7 of 8; in repetition the exception was in the agent's own
> conversation and retained record. Cost and latency stay measured on every session; hook time and tokens and the
> repetition left after Phase 1 are unchanged. One calibration and one preregistration follow, each with the
> owner's approval.

Mismatches (each a decision the owner made, recorded in spec.md or plan.md):
  - #170 asks for each of the five effects to be measured; after the pilot, one effect (distractor) goes forward as a
    measured group and three are recorded as not measured, with their reasons (FR-003 and D5, amended 2026-12-27).
    This follows #170's own rule that the calibration decides which effects' tasks are measured: the pilot ran the
    calibration's slots and was graded by `qualify.py --rot`, and D6 (accepted 2026-12-20) already ordered the full
    chains only "for the groups where 0.5 fails". What is new is that the three groups are decided on 2 chains each
    rather than on a full calibration set; the owner chose that on 2026-12-27, and the spec records it.
  - The earlier mismatches stand as recorded on 2026-12-22 (D8, D10, P1, P3, the pilot step).

Verdict: aligned
Confidence: medium
