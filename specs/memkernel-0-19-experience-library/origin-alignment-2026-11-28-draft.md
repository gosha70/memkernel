# Origin alignment check — memkernel-0-19-experience-library, draft spec

Origin: #171 and its comment, the memkernel lines of the epic code-copilot-team#552, and the owner's message of
2026-11-28, all verbatim in origin/2026-11-28-issue-171.md.

Origin claim: as in spec.md's frontmatter.

Working claim: a draft spec that states what memkernel does today against each of #171's asks, and puts the six
conflicts the review found, plus the owner's seventh point, to the owner as D1–D7 with recommendations. The owner
answered D1–D7 provisionally on 2026-11-28 (D3: one structured `lesson` argument on `retain` and one `lesson_filter`
on `recall`; D5 with receipts and the context diff stated; D7 with one versions map), added FR-009 (decision and
confidence are the caller's claims; nothing applied automatically) and made the shared-or-per-repository question D8.
The owner then chose D8 (a) and asked for FR-010 (a lesson's identity under retain's dedup), D9 (tiers; rejected
and deferred lessons never purged), FR-011 (where lessons appear by default), FR-012 (quoting of returned lessons),
UTC for `expires_at`, and filtering after the vector search; all are in the spec. No plan yet, by the owner's
instruction.

Mismatches:
  - none between the origin and this spec. (The conflicts the spec lists are between #171 and memkernel's standing
    rules; they are put to the owner as D1–D9, not departures from the origin.) Every #171 support item and
    acceptance criterion maps to an FR or SC; out-of-scope items are carried into the constraints. The requirements
    are drafts that wait on D1–D9.

Verdict: aligned
Confidence: medium (the decisions are open; the check script runs once plan.md exists)
