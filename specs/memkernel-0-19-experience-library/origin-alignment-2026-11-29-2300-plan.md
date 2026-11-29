# Origin alignment check — memkernel-0-19-experience-library, plan

Origin: #171 and its comment, the memkernel lines and an open question of the epic code-copilot-team#552, the owner's
messages of 2026-11-28 and 2026-11-29, and the reviewer's two reviews of PR #173, all verbatim in
origin/2026-11-28-issue-171.md. The spec built from them was approved by the owner, who merged PR #173 (`8d77704`,
2026-11-29).

Origin claim: as in plan.md's frontmatter.

Working claim: plan.md builds the approved spec in five phases (the record, tiers and promotion, retrieval and
visibility, review chains and the lesson report, docs). It settles what the spec left to the plan: storage as
`lesson_`-prefixed scalar keys plus two JSON strings; the identity as a hash of content, lesson object, scope and
supersede target, with a long-term lookup for `promote`; the stored tier passed through the retention and decay
functions; `lesson_filter` as a store filter; the overlap rule; and the lesson report's three keys. It puts the
choices that are the owner's as P1–P6 with recommendations (settings and defaults, the overlap threshold, the filter's
placement, a reviewer field, the schema document, one PR or several).

Mismatches:
  - none. Every FR, D and SC of the approved spec has a design section, a file and a test; nothing in the plan goes
    beyond the spec. One surface the spec did not name is covered under FR-011: `wiki_export` counts unmapped types as
    `skipped` (`wiki/sync.py:283`), so lessons are left out before counting.

Verdict: aligned
Confidence: medium (P1–P6 wait on the owner)
