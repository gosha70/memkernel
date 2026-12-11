# Origin alignment check — memkernel-0-19-experience-library, build PR 2, phase US5

Origin: as in origin-alignment-2026-11-30-0005-plan-additions.md. PR #183 (draft) carries US2–US4 and a US4 test
follow-up (`67b9a79`). The owner said "start" for US5 on 2026-12-07.

Origin claim: as in plan.md's frontmatter.

Working claim: this commit builds plan US5 and nothing else.
- **FR-007's target rules, checked after dedup** (`_lesson_target`). A lesson's `supersedes` is refused with
  `ValueError`, and nothing is written, when the target:
  - is not a lesson, or is not in the store (D12);
  - is superseded (the error names its successor) or withdrawn; an expired lesson is live;
  - has a live promoted copy (the error names the copy).
- **A promoted copy's source:** superseding a promoted copy also writes `superseded_by` on its live source, after the
  copy's own marker, and a retried outcome completes it (`_mark_promoted_source`).
- **D12 for other types:** a record that is not a lesson cannot supersede a lesson.
- **D12 through `MemoryService.supersede`** (the owner's instruction, 2026-12-07, from the external review of US5):
  it raises `ValueError`, and writes no marker, when exactly one of the two records is a lesson; nothing else in it
  changes. The wiki import's `corrects:` calls it, so a page that names a lesson is reported under `unresolved`
  (`{"page", "token", "reason"}`, with the D12 reason), as every refused correction has always been, and the lesson
  stays live. `invalid_corrects` keeps its one meaning, a `corrects:` value that breaks the grammar. The README's
  corrections paragraph and the MCP `wiki_import` description add "a lesson" to the `unresolved` reasons.
  - **Why not `invalid_corrects`:** the review's instruction said the refusal is reported under `invalid_corrects`, and a
    first version followed it (a `LessonCrossingError` caught in `_reconcile`). The owner then withdrew that
    (2026-12-07): the review's claim about where the import puts a refused correction was wrong. A refused supersede
    goes to `unresolved` in `wiki/sync.py`, and `invalid_corrects` is only for an unparsable value. So the exception
    class and its `except` clause are removed, and the wiki import is unchanged by this commit.
- **The tier rule** reads the checked target (`_lesson_tier` no longer looks it up again).
- **`consolidate(lessons=True)`** (service and MCP), computed only when asked; the four hook calls pass nothing:
  - `lesson_candidates`: accepted, live, short-term, not promoted, not past `expires_at`, confidence at or above
    `MEMKERNEL_LESSON_PROMOTE_MIN_CONFIDENCE`, most confident first;
  - `lesson_overlaps`: pairs with the same component and repo at or above `MEMKERNEL_LESSON_OVERLAP_THRESHOLD`, linked
    pairs left out, each pair once, over the `MEMKERNEL_LESSON_OVERLAP_SCAN_LIMIT` most recent lessons, with
    `lesson_overlaps_truncated`;
  - `lesson_purge_soon`: accepted, live, short-term, not promoted lessons whose window (computed as the purge computes
    it, from the later of `timestamp` and `last_accessed`) ends within `MEMKERNEL_LESSON_PURGE_WARNING_DAYS`, with
    `purge_at`. One hidden by `expires_at` is listed too.
- **Settings (P1, P2):** `MEMKERNEL_LESSON_PURGE_WARNING_DAYS` (14), `MEMKERNEL_LESSON_PROMOTE_MIN_CONFIDENCE` (0.8),
  `MEMKERNEL_LESSON_OVERLAP_THRESHOLD` (0.61, marked uncalibrated in the README) and
  `MEMKERNEL_LESSON_OVERLAP_SCAN_LIMIT` (200), each with a README row. `MEMKERNEL_LESSON_TTL_DAYS` arrived in US3.

The external review's sequence (US3 review, note 2) is a test: an outcome is promoted, its short-term original is
purged, and re-recording the outcome is refused, naming the purged successor. No record is written beside the live copy,
and the reviewed lesson's `superseded_by` is not overwritten.

Plan choices made here:
- A `supersedes` naming a record that is not in the store is refused for a lesson (D12: a lesson supersedes only a
  lesson). A record of another type keeps a missing target's link as before.
- `lesson_candidates` and `lesson_purge_soon` are not cut to `consolidate`'s `limit`; the plan gives them no limit.

Still open until the last phase in this PR: the docs (US6).

Mismatches:
  - none.

Verdict: aligned
Confidence: high
