# Origin alignment check — memkernel-0-19-experience-library, four plan additions

Origin: as in origin-alignment-2026-11-29-2355-pr1-test.md, plus the owner's message of 2026-11-29 asking for four
additions before merging PR #174 (in origin/2026-11-28-issue-171.md).

Origin claim: as in plan.md's frontmatter.

Working claim: plan.md and tasks.md add:
- the lesson report only with `consolidate(lessons=True)`, which the hooks never pass, with a cap on the overlap check
  (`MEMKERNEL_LESSON_OVERLAP_SCAN_LIMIT`, default 200, the plan's value, and a truncation flag) and a test that each
  hook's `consolidate` does no lesson work;
- "live" for dedup and superseding counts an expired lesson;
- `recall` and `get` results omit `lesson` when there is none, so non-lesson results are exactly today's;
- PR 1's definition of a short-term or working record of a type with no retention setting: no retention window
  (never expired by tier, never purged), decaying as its stored tier, with a test. This is the plan's choice for the
  owner to accept; deletion is never the fallback.

Mismatches:
  - none.

Verdict: aligned
Confidence: high
