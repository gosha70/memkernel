# Origin alignment check — memkernel-0-20-context-rescue-evidence, after the harness build (D6 step 2 done)

Fired because plan.md changed after the last record (2026-12-20-1200): US3 and US4 recorded the owner's decisions of
2026-12-22 there. Checked before planning D6 step 3 (the pilot).

Origin read in full: #170's body as it stands on 2026-12-22 (unchanged from `origin/2026-12-19-issue-170.md`, no
comments); #59's section 2 (the five context-rot effects) and its Phase 4; the owner's decisions recorded in spec.md
(D1–D4, D6, D7, D9, D10 accepted on 2026-12-20, with D10's amendment (d); D5 provisional; D8 settled on 2026-12-19)
and plan.md (P1–P5 and G1's pricing method, 2026-12-20; the resume rule, the exclusion-probe rule and three US4
decisions, 2026-12-22).

Origin claim (#170):
> New lifecycle-suite tasks and a `memkernel_fixed` arm, measuring the rescue and each of the five effects, in a new
> measured run with its own calibration and preregistration.

and from #170's scope: the arm is memkernel 0.10.0, the released package, with its hook templates, beside the 0.5
memkernel arm's configuration; hook time and injected tokens per block; the repetition left after Phase 1; one
preregistration with its own calibration, which decides which effects' tasks are measured; tasks, arms, endpoints,
model, run counts, prices and spend limit approved by the owner before any paid run.

Working claim:
> The spec measures `memkernel_fixed` (0.10.0) against `memkernel_05` (0.5 at `641a508`), each on its own pinned
> runtime with its own hooks, on four context-rot groups (the rescue at compaction, distractor amplification,
> repetition bias, attention dilution) plus D9's descriptive resume group, with cost and latency measured on every
> session; hook time per block and SessionStart's injected tokens; the repetition left after Phase 1 from the recall
> log; one calibration (FR-006's three conditions) choosing the chains measured, and one preregistration. D6 orders
> the work: the spec, the no-spend harness build (done: PRs #202, #203, #204, #206), a pilot of 2 chains per group
> on a new image with the owner's approval of its spend, the full chains for the groups where 0.5 fails, then the
> calibration and the measured run, each with its own preregistration and approval. Nothing paid has run.

Mismatches (each a decision the owner made, recorded in spec.md or plan.md):
  - #170 asks for all five effects; three get a group, plus the rescue; cost and latency is measured on every session
    and lost in the middle is not measured (D10 (a), (b), accepted 2026-12-20).
  - #170 measures memkernel "with those changes", Phases 1 and 2; capture (#134, #147) is off and #153's supersede
    suggestions are not exercised (D8, settled 2026-12-19; D10 (c), accepted 2026-12-20).
  - #170 asks for injected tokens per block; only SessionStart's blocks are counted, the other hooks report time,
    characters and "not applicable" (D10 (d), accepted 2026-12-20).
  - #170 names `memkernel_fixed` as the 0.10.0 release; the harness has only a test-only stand-in until 0.10.0 is
    published (P1, the owner's decision).
  - #170's open decision, whether this run shares #168's calibration image: decided as a separate image PR (P3).
  - The pilot (D6 step 3) is a step #170 does not name; it precedes the calibration #170 asks for and spends only
    with the owner's approval (D6, accepted 2026-12-20).

None of the 2026-12-22 decisions (the resume rule, a failed exclusion probe making a session invalid, complete pilot
means over full-length chains, the rot report's analysis from the preregistration, the stub run's report through the
rendering function) departs from the origin.

Verdict: aligned
Confidence: high
