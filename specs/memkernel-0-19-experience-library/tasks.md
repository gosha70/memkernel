# Tasks: memkernel-0-19-experience-library

Two build PRs (P6): PR 1 is US1; PR 2 is US2–US6, after PR 1 merges.

## US1: the stored tier drives retention and decay (PR 1)
- [x] `get_ttl_days`, `get_half_life_days`, `effective_ttl_days`, `is_expired`, `recency_score` take the record's
  tier; `memory_is_expired` and `retrieval/search.py` pass it (D9)
- [x] Tests: the stored tier, not the type, decides retention and decay; no write path changes the tier a record is
  written in; a short-term record of a type with no retention setting never expires by tier (the `pragma` goes); a
  record with no stored tier keeps its type's retention and decay; the existing retention and decay tests pass
  unchanged (SC-12)
- [x] `docs/architecture/memory-tiers.md` and ADR-007 (D9)

## US2: the record (PR 2)
- [x] `core/lessons.py`: constants, `parse_lesson` and `parse_lesson_filter` with every D10 rule, `reviewed_by` (FR-001,
  D10, P4; SC-13)
- [x] `MemoryType.LESSON`, `Lesson`, `LessonFilter`, `Memory.lesson`; the `lesson_` storage keys, load and save
  (FR-001, D7; SC-1, SC-6)
- [x] `retain`'s `lesson` argument (service and MCP) and the identity dedup (FR-002, FR-010, D3; SC-9)

## US3: lesson tiers, expiry and promotion (PR 2)
- [x] The tier a lesson is written in; "live" for dedup and superseding counts an expired lesson (D9, D5; SC-9,
  SC-12)
- [x] `lesson_past_expiry` and `hidden_as_expired` in `_filter_live` and the context diff; the purge, health and
  checkpoints unchanged; `get` returns an expired lesson (D5; SC-5)
- [x] `promote` for lessons: long-term lookup, copied fields, D12's type rule (FR-010, D12; SC-9, SC-13)

## US4: retrieval and visibility (PR 2)
- [x] `lesson_filter` as a store filter; `$gte` and `$ne` in `_metadata_matches`; `ArtifactRef.lesson`, omitted when
  None; a test that dense and sparse search filter identically (FR-003, P3; SC-3, SC-11)
- [x] Lessons left out of plain recall, the hook blocks, `consolidate`'s candidates, health and `wiki_export` (FR-011;
  SC-10)
- [x] D10 amendment (the owner, 2026-12-06): `retain` refuses `checkpoint=true` with a lesson, also on a retry;
  spec D10 and SC-13, and the plan's caller table (SC-13)

## US5: review chains and the lesson report (PR 2)
- [x] FR-007's target rules and D12's `supersedes` rule, including the source marker of a promoted copy (FR-007, D12;
  SC-9, SC-13)
- [x] `consolidate(lessons=True)`'s `lesson_candidates`, `lesson_overlaps` (capped) and `lesson_purge_soon`; the hooks'
  `consolidate` does no lesson work; P1 and P2's settings (FR-004, FR-005, D5, D9, P1, P2; SC-4, SC-5, SC-12)

## US6: docs (PR 2)
- [ ] `docs/schemas/lesson-v1.md`; README section, example and settings (the overlap threshold marked uncalibrated);
  `lesson` in the tiers document and ADR-007; CHANGELOG (FR-008, P2, P5; SC-7)
