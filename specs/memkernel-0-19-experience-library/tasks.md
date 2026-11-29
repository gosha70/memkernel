# Tasks: memkernel-0-19-experience-library

## US1: the record
- [ ] `core/lessons.py`: constants, `parse_lesson` and `parse_lesson_filter` with every D10 rule (FR-001, D10; SC-13)
- [ ] `MemoryType.LESSON`, `Lesson`, `LessonFilter`, `Memory.lesson`; the `lesson_` storage keys, load and save
  (FR-001, D7; SC-1, SC-6)
- [ ] `retain`'s `lesson` argument (service and MCP) and the identity dedup (FR-002, FR-010, D3; SC-9)

## US2: tiers and promotion
- [ ] Retention and decay from the stored tier (`memory/types.py`, `memory/lifecycle.py`, `retrieval/search.py`) (D9;
  SC-12)
- [ ] The tier a lesson is written in; `expires_at` in `memory_is_expired` (D9, D5; SC-5, SC-12)
- [ ] `promote` for lessons: long-term lookup, copied fields, D12's type rule (FR-010, D12; SC-9, SC-13)

## US3: retrieval and visibility
- [ ] `lesson_filter` as a store filter; `$gte` and `$ne` in `_metadata_matches`; `ArtifactRef.lesson` (FR-003, P3;
  SC-3, SC-11)
- [ ] Lessons left out of plain recall, the hook blocks, `consolidate`'s candidates, health and `wiki_export` (FR-011;
  SC-10)

## US4: review chains and the lesson report
- [ ] FR-007's target rules and D12's `supersedes` rule, including the source marker of a promoted copy (FR-007, D12;
  SC-9, SC-13)
- [ ] `consolidate`'s `lesson_candidates`, `lesson_overlaps` and `lesson_purge_soon` (FR-004, FR-005, D5, D9; SC-4,
  SC-5, SC-12)

## US5: docs and checks
- [ ] `docs/schemas/lesson-v1.md`, README section and settings, tiers doc and ADR-007, CHANGELOG (FR-008, D9; SC-7)
