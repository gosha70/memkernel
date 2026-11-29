# Origin alignment check — memkernel-0-19-experience-library, plan with the owner's answers

Origin: as in origin-alignment-2026-11-29-2300-plan.md, plus the owner's message of 2026-11-29 answering P1–P6 (in
origin/2026-11-28-issue-171.md).

Origin claim: as in plan.md's frontmatter.

Working claim: plan.md with the owner's answers. P1: lesson retention 90 days, purge warning 14 days, promotion at
confidence 0.8. P2: a separate overlap threshold documented as uncalibrated. P3: a store filter, with a test that dense
and sparse search filter identically. P4: `reviewed_by`, added to FR-009's claims (the spec amended to say so). P5:
`docs/schemas/lesson-v1.md`. P6: the tier mechanism as its own PR first (US1), the rest after it (US2–US6). The owner's
fix: `expires_at` never makes the purge delete anything (D5). `memory_is_expired` keeps its meaning (the retention
window), a separate check hides a lesson past its `expires_at`, and the plan lists each caller of `memory_is_expired`
and whether `expires_at` applies there; `get` still returns an expired lesson.

Mismatches:
  - corrected: the plan of `1d0c5e2` put `expires_at` inside `memory_is_expired`, which the purge calls, so a
    short-term lesson past its `expires_at` would have been deleted, against D5 ("`expires_at` alone never deletes
    anything"). The owner caught it; the plan now keeps the two checks apart. No other departure from the origin.

Verdict: aligned
Confidence: high
