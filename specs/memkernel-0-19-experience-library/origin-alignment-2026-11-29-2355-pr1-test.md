# Origin alignment check — memkernel-0-19-experience-library, a PR 1 test

Origin: as in origin-alignment-2026-11-29-2345-plan-answers.md, plus the owner's message of 2026-11-29 asking for a
PR 1 test (in origin/2026-11-28-issue-171.md).

Origin claim: as in plan.md's frontmatter.

Working claim: plan.md and tasks.md add to PR 1 (US1) a test that a record with no stored tier (a store from before
0.2) keeps its type's retention and decay, through the loader's fallback (`storage/chroma.py:177`). Nothing else
changes.

Mismatches:
  - none.

Verdict: aligned
Confidence: high
