# Origin alignment check — memkernel-0-19-experience-library, build PR 2, phase US3

Origin: as in origin-alignment-2026-11-30-0005-plan-additions.md. The owner said "start" for PR 2 on 2026-12-05 and
"commit" for US2 on 2026-12-06 (`ae87f52`, local).

Origin claim: as in plan.md's frontmatter.

Working claim: this commit builds plan US3 and nothing else.
- **The tier a lesson is written in (D9):** long-term when its decision is `rejected` or `deferred`, when it supersedes
  a long-term lesson, or when it is a promotion; otherwise short-term. `_new_metadata` writes the tier it is given
  (`_ExtraMeta.tier`; every record that is not a lesson keeps its type's tier).
- **An accepted, unpromoted lesson's retention window** is `MEMKERNEL_LESSON_TTL_DAYS` (90, P1), read by
  `get_ttl_days`. A long-term lesson has no window and no decay (PR 1's mechanism).
- **`expires_at` (D5):** `lesson_past_expiry` and `hidden_as_expired` in `memory/lifecycle.py`. `_filter_live` (so
  `recall` and its receipt's `expired` count) and the context diff use `hidden_as_expired`. The purge, health and
  the checkpoint list keep `memory_is_expired`, so `expires_at` never deletes a record. `get` returns an expired
  lesson.
- **"Live" counts an expired lesson** for dedup (US2) and as a `supersedes` target (a test pins both).
- **`promote` for lessons (FR-010, D12):** a crossing in either direction raises `ValueError`. The copy keeps the
  lesson's fields (`expires_at` included) with a new `created_at`, is long-term with `promoted_from`, and dedups only
  into a long-term lesson. A retried promotion, and re-recording the lesson, return the copy. Promoting a long-term
  lesson returns it unchanged. `retain` treats a lesson with `promoted_from` as a promotion.
- **The test the external review asked for** (US2 review, note 3): a retried accepted lesson restarts its retention
  window, and the purge counts from the refreshed time.

Moved from a later phase: `MEMKERNEL_LESSON_TTL_DAYS` (tasks.md lists P1's settings under US5). An accepted lesson's
retention window needs it here; the other P1 and P2 settings stay in US5. Its README configuration row is added with it
(CLAUDE.md: every new setting is documented in that table).

Still open until later phases in this PR: the target rules of FR-007 and D12's `supersedes` crossing (US5); lessons
in plain recall and other surfaces (US4); `lesson_purge_soon` (US5).

Open question for the owner: `retain(type=lesson, checkpoint=True)` makes a lesson a checkpoint, which the
latest-checkpoint recovery could then show (FR-011). The plan's caller table assumes a lesson is never a checkpoint,
but nothing enforces it. Not changed here.

Mismatches:
  - none in scope. One setting is moved from US5 to US3, for the reason above.

Verdict: aligned
Confidence: high
