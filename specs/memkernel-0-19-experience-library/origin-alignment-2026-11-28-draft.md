# Origin alignment check — memkernel-0-19-experience-library, draft spec

Origin: #171 and its comment, the memkernel lines and an open question of the epic code-copilot-team#552, the owner's
messages of 2026-11-28 and the owner's review of PR #173 of 2026-11-29, all verbatim in
origin/2026-11-28-issue-171.md.

Origin claim: as in spec.md's frontmatter.

Working claim: a draft spec that states what memkernel does today against each of #171's asks and puts the conflicts
with memkernel's standing rules to the owner as decisions. The owner answered D1–D8 provisionally on 2026-11-28 and
asked for FR-010 to FR-012, D9, UTC for `expires_at` and filtering after the vector search. The revision for the
owner's review of 2026-11-29 adds `task_type` and `created_at` (FR-001), D9's mechanism (the stored tier drives
retention, decay and the purge; a review outcome never drops below the lesson it supersedes), an identity that makes
retries idempotent and promotions new records (FR-010), FR-009 restated, the surfaces FR-011 and FR-012 had left out,
and D10 (validation), D11 (expire and demote) and D12 (promote across types). On 2026-11-29 the owner accepted
D10–D12 as recommended, kept D9 (b) with `consolidate`'s lesson report listing accepted lessons close to being purged,
and made where `lesson_filter` is applied a plan choice, a store filter by default. No plan yet, by the owner's
instruction.

Mismatches:
  - corrected: the record of 2026-11-28 said every #171 item mapped to an FR or SC. The owner's review found three
    that did not: "task type" (now `task_type`, FR-001, FR-003), `created_at` (FR-001) and "demote" (D11). Each now
    maps. No other departure from the origin: the conflicts the spec lists are between #171 and memkernel's standing
    rules, put to the owner as D1–D12.

Verdict: aligned
Confidence: medium (the decisions are provisional until the owner approves; the check script runs once plan.md
exists)
