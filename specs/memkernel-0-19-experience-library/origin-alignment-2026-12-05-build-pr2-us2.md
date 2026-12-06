# Origin alignment check — memkernel-0-19-experience-library, build PR 2, phase US2

Origin: as in origin-alignment-2026-11-30-0005-plan-additions.md. The plan was approved by the owner, who merged
PR #174 (`5de6505`, 2026-11-30); PR 1 (#175, US1) is merged. The owner said "start" for PR 2 on 2026-12-05. PR 2 is
one PR (P6) with one commit per US phase, US2 to US6.

Origin claim: as in plan.md's frontmatter.

Working claim: this commit builds plan US2 and nothing else.
- `core/lessons.py`: the decision, applicability and schema-version constants; `parse_lesson` with every D10 rule
  (unknown keys, a caller's `created_at`, the required fields, `repo` for `applicability: repo`, `confidence` in
  [0, 1], `expires_at` with a time zone converted to UTC and accepted in the past, the shapes of `evidence` and
  `evidence_schemas`, `reviewed_by` as free text); `parse_lesson_filter`; the FR-010 identity hash; the `lesson_`
  metadata keys and their write and load, with evidence and schema versions JSON-encoded (D7).
- `MemoryType.LESSON` (written short-term, `TYPE_TIER`), `DEFAULT_IMPORTANCE[LESSON] = 0.7` (a value the plan left
  open), `Lesson`, `LessonFilter`, `Memory.lesson`; the Chroma loader sets `lesson` on `lesson` records only.
- `retain`'s `lesson` argument (service and MCP): it goes with `type=lesson` only. A lesson skips content dedup and
  dedups into a live lesson with an equal identity, long-term first; an expired lesson counts as live. A new record
  gets `created_at`; a dedup hit keeps it.
- MCP `get` leaves out `lesson` for a memory that is not a lesson. The plan puts that under US4, but `Memory.lesson`
  arrives here, and without it every `get` result would gain `"lesson": null` in this commit.

Intermediate state, until later phases in the same PR: every lesson is written short-term, and the type has no
retention setting, so no lesson expires by tier (US3). `expires_at` is stored but hides nothing (US3). `promote` and
the target rules are unchanged (US3, US5). Lessons are not yet left out of plain recall, the hook blocks,
`consolidate`, health or `wiki_export` (US4).

Mismatches:
  - none in scope. The `get` change is moved from US4 to US2, for the reason above.

Verdict: aligned
Confidence: high
