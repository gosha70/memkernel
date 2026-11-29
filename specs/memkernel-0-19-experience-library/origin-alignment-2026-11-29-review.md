# Origin alignment check — memkernel-0-19-experience-library, revision for the reviews of 2026-11-29

Origin: #171 and its comment, the memkernel lines and an open question of the epic code-copilot-team#552, the owner's
messages of 2026-11-28 and 2026-11-29, and the reviewer's two reviews of PR #173 of 2026-11-29, all verbatim in
origin/2026-11-28-issue-171.md. The earlier record, origin-alignment-2026-11-28-draft.md, is kept as written for the
first draft.

Origin claim: as in spec.md's frontmatter.

Working claim: the spec as revised through `c563605` and the revision after it. Since the first draft, the owner
answered D1–D8 (2026-11-28), asked for FR-010 to FR-012, D9, UTC for `expires_at` and filtering after the vector
search, kept D9 at (b), accepted D10–D12 as recommended, made where `lesson_filter` is applied a plan choice (a store
filter by default) and asked for `consolidate`'s lesson report to list accepted lessons close to being purged
(2026-11-29). The revisions for the two reviews add `task_type` and `created_at`; D9's mechanism (the stored tier
drives retention, decay and the purge; a review outcome never drops below the lesson it supersedes); an identity that
makes retries idempotent, makes a promotion a new record and makes re-recording a promoted lesson return its copy;
one supersede chain per lesson; FR-009 restated; the surfaces FR-011 and FR-012 had left out; and D10's added fields
and D12's `supersedes` rule, marked for the owner's confirmation. D9 (b) is attributed to the owner's message of
2026-11-29 ("D9 stays (b)"); the reviews are the reviewer's. No plan yet, by the owner's instruction.

Mismatches:
  - corrected: the first draft's record said every #171 item mapped to an FR or SC. The first review found three that
    did not: "task type" (now `task_type`, FR-001, FR-003), `created_at` (FR-001) and "demote" (D11, a narrowing the
    spec now names). Each now maps. No other departure from the origin: the conflicts the spec lists are between
    #171 and memkernel's standing rules, put to the owner as D1–D12.

Verdict: aligned
Confidence: medium (the decisions are provisional, and two additions await the owner's confirmation, until the owner
approves; the check script runs once plan.md exists)
