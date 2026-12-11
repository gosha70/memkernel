# Origin alignment check — memkernel-0-19-experience-library, build PR 2, phase US4

Origin: as in origin-alignment-2026-11-30-0005-plan-additions.md. PR #183 (draft) carries US2 (`ae87f52`) and US3
(`5e9c07b`). The owner said "start US4" on 2026-12-07, after #185 merged.

Origin claim: as in plan.md's frontmatter.

Working claim: this commit builds plan US4 and the D10 amendment the owner approved, and nothing else.
- **`lesson_filter` as a store filter (FR-003, P3):** `SearchQuery.lesson_filter`. `_build_where_filter` adds
  `type = lesson`, each set field's `lesson_*` key equal to its value, and `lesson_confidence $gte min_confidence`.
  `_metadata_matches` (the sparse side) supports `$gte` and `$ne` and reads a lesson's keys exactly as written. It
  judges an absent key as ChromaDB 1.5.9 does, checked on the installed version: the record fails equality and `$gte`
  and passes `$ne`. The plan said an absent value "fails the condition"; that holds for the conditions the plan uses on
  optional keys (`$gte`), and the `$ne` case was found by the DeepSeek review. Tests compare both sides on one store,
  for each filter, for the default exclusion and for each operator on an absent key. A `lesson_filter` with another `type`, or with `order="newest"`, is refused (D10).
- **Lessons only when asked for (FR-011):** a search with neither `type` nor `lesson_filter` carries
  `type != lesson`, so a plain recall, and the hook blocks' recalls, return no lesson and count none. Lessons are also
  left out of the startup context (`_startup_context`), `consolidate`'s ordinary candidates (also `synthesize`'s
  input), health's near-duplicate check and `wiki_export`'s candidates, before they are counted. Supersede suggestions
  were already of the new record's own type; a test pins it.
- **Results (FR-003):** `ArtifactRef.lesson` carries a lesson's fields; MCP `recall` leaves the key out for a result
  that is not a lesson, and the recall log records `lesson_filter` only when one is given, so non-lesson output is
  unchanged.
- **D10 amendment, approved by the owner on 2026-12-06** (the owner's message: "On #2: … yes, refuse it"):
  `retain` refuses `checkpoint=true` with a lesson, also as a retry, so the recovery block can never show a lesson.
  The spec's D10 and SC-13 and the plan's caller table say so. The US3 record called this question open; this record
  closes it.

Changed existing tests: three in `tests/unit/test_search.py` pinned `_build_where_filter` without a type condition. The
plan's Risks section names this change ("Every recall's `where` changes"); their expected values are updated to the new
exact filter, so they stay exact.

Still open until later phases in this PR: FR-007's target rules and D12's `supersedes` crossing, and
`consolidate(lessons=True)` (US5); the docs (US6).

Mismatches:
  - none.

Verdict: aligned
Confidence: high
