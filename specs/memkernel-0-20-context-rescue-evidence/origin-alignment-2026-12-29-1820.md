# Origin alignment check — memkernel-0-20-context-rescue-evidence, after the calibration

Fired because plan.md and spec.md changed after the last record (2026-12-27-2056):
- **plan.md, 2026-12-28 (#224):** it records P3's departure, the calibration image with the 0.5 runtime only.
- **This bookkeeping change (2026-12-29):**
  - spec.md's amendment section now says that D6 step 4 was written (#222, #223) and that the calibration ran (#226),
    giving 10 qualified distractor chains and 4 eligible resume chains;
  - plan.md's status line says US1–US4 are built;
  - tasks.md ticks the items merged in #202–#211 and the pilot gates, and notes the two items still open.

Origin read in full:
- #170's body as it stands on 2026-12-29: unchanged from `origin/2026-12-19-issue-170.md`, no comments;
- #59's section 2 and its Phase 4;
- the owner's decisions in spec.md (D1–D10, with D5 confirmed and D9 amended on 2026-12-27), plan.md (P1–P5, G1, and
  P3's departure) and plan-pilot.md (O1–O4).

Origin claim (#170):
> New lifecycle-suite tasks and a `memkernel_fixed` arm, measuring the rescue and each of the five effects, in a new
> measured run with its own calibration and preregistration.

Working claim: unchanged from `origin-alignment-2026-12-27-1929.md`. Two things are new:
- **The calibration that claim calls for has run.** By `qualify.py --rot`, 10 of the 20 `lc-rot-distractor` chains
  qualified, D5's minimum, so the group can be measured. All 4 `lc-rot-resume` chains are eligible.
- **The measured run is unchanged and has not started.** It still needs `memkernel_fixed` (0.10.0 from PyPI), its
  own image and preregistration, and the owner's approval.

Mismatches:
- **P3's departure (owner, 2026-12-28):** the calibration image carries the 0.5 runtime only. The calibration runs no
  0.10 arm (plan.md: "the pilot and the calibration need no 0.10.0"), so this changes nothing that is measured.
- **The earlier mismatches stand** as recorded on 2026-12-27 and 2026-12-22 (D5, D8, D10, P1, the pilot step).
- **The neutral runtime folder, a departure from the plan.** It is not a departure from the origin: plan.md §1 asks
  for one, but the image installs the 0.5 runtime at `/opt/mk05`. The agent saw `/opt/mk05` in 10 pilot sessions: 8
  `lc-rot-compact` sessions, where `/compact`'s printout lists the hook commands, and 2 `lc-rot-repetition` sessions,
  where the agent's own `find` returned paths under it. In the calibration's 204 streams `mk05` appears only in the
  SessionStart hooks' stderr (exit 0), which is not added to the agent's context: neither route occurred there. The
  pilot's exposures are in groups that are not measured; distractor and resume run no compaction, but the agent's own
  search could still reach the folder in the measured run. tasks.md leaves the item open: the measured
  image needs neutral names that hold against both routes, and a blinding check of the image itself, before its run.
- **A check of the current `main` with the stand-in** (`standin-check-2026-12-29.md`): with the effect present, no
  qualified chain's SessionStart block shows the old rule, but the page the block points to still names the live
  source memory, which `get` returns unmarked. The chains are unchanged (FR-006), and the measured preregistration's
  selection disclosure must cite the check.

Verdict: aligned
Confidence: medium
