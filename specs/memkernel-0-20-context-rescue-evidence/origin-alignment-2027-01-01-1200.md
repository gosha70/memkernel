# Origin alignment check — memkernel-0-20-context-rescue-evidence, D11: a defect the measured run finds blocks the release

Fired because spec.md changed after the last record (2026-12-30-1700): the owner answered D11's open question on
2027-01-01. A defect that the measured run finds blocks 0.10.0; it does not wait for 0.10.1. This amends D11, the
Constraints and the Order in spec.md, and P1 and the stand-in paragraph in plan.md (which still said the production
arm waits for 0.10.0 to be published).

Origin read in full: #170's body as it stands on 2027-01-01 (unchanged from `origin/2026-12-19-issue-170.md`, no
comments); the owner's decisions in spec.md (D1–D11 and both amendments); #234, opened on 2027-01-01 from #207's
contract test.

Origin claim (#170):
> A `memkernel_fixed` arm: memkernel 0.10.0, the released package, with its hook templates (the owner, 2026-11-27).

Working claim:
> As on 2026-12-30, with one addition: a defect the measured run finds goes in its own issue and is fixed before the
> release. The fix needs a new freeze, a new wheel and a new measured run (each paid run approved by the owner), and
> the report names every voided freeze and run. So the file measured is still the file released.

Mismatches: none new. The change keeps "the released package" true, because a fix after the run is measured again
before release instead of shipping unmeasured in 0.10.1. The mismatches recorded on 2026-12-22, 2026-12-27 and
2026-12-30 stand.

Also recorded: #234 joins #216, #207 and #210 ahead of the freeze (spec.md, Order).

Verdict: aligned. Confidence: high. `check-origin-alignment.sh` was not run: the repository has no such script.
