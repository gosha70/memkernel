# Origin alignment check — memkernel-0-19-experience-library, build PR 2, phase US6

Origin: as in origin-alignment-2026-11-30-0005-plan-additions.md. PR #183 (draft) carries US2–US5 (`0802216`). The
owner said "go" for US6 on 2026-12-07.

Origin claim: as in plan.md's frontmatter.

Working claim: this commit builds plan US6, the last phase, plus three follow-ups the external reviews asked for.
- **`docs/schemas/lesson-v1.md` (FR-008, D6, D7, P5):**
  - schema version `1`, with every field's type, rule, default when absent, and storage key;
  - the rules `retain` refuses;
  - the identity and `lesson_filter`;
  - how a later version is added.
- **README (FR-008, FR-012, D8, P2), "Experience library":**
  - the one-shared-library setup, as a complete `mcpServers` object;
  - recording a lesson, with `schema_version` as the string `"1"` (US2 review, note 2) and #171's component values;
  - retrieving lessons with `lesson_filter`;
  - a harness quoting returned lessons as data before prompting (FR-012);
  - review outcomes, expiry and demotion (D11); tiers and promotion; the lesson report;
  - the limits (FR-009's claims, and the uncalibrated overlap threshold).

  The tools and types tables gain `lesson`, `lesson_filter` and `lessons`. The `MEMKERNEL_LESSON_OVERLAP_SCAN_LIMIT` row
  says the limit caps the number of searches, not their size (US5 review, non-blocking note). The four other settings
  rows came with US3 and US5.
- **`docs/architecture/memory-tiers.md` and ADR-007:** `lesson` is the one type written in either of two tiers.
- **CHANGELOG `[Unreleased]` → Added:** the experience library.
- **The plan's caller table** cites the line numbers as built (US4 review, note 2).
- **One code change** (US5 review, non-blocking note): a refusal naming a superseding lesson that the purge has deleted
  says so, and names that lesson's live promoted copy if there is one, or says no live lesson carries it. Tests cover
  both.

Two findings of the external review of US6, both confirmed by a probe, are fixed here:
- **Merging overlapping lessons.** `retain` takes one `supersedes`, and MCP has no `supersede` tool, so "retain one lesson
  that supersedes both" wrote two merged lessons. The spec's D2 assumed a combined lesson superseding several, while
  D3 kept `supersedes` single. The owner chose (2026-12-08) to document a two-step merge with no API change: the merged
  lesson supersedes one overlapping lesson, and each other one is retired by D11's expire path (a lesson that supersedes
  it with `expires_at` now). A test pins it: only the merged lesson is returned, every original stays readable, and the
  overlap is no longer reported. The README, the MCP `consolidate` description and the CHANGELOG say so. A
  multi-lesson `supersedes` is not built.
- **Promotion does not save the original from the purge.** A promoted accepted lesson's short-term original is still
  purged after its window; only the long-term copy stays. The README (two places) and the tiers document said "unless
  it is promoted", and now say what happens.

Checked: the README's JSON block parses. Its `retain` and `recall` arguments, run unchanged through an in-process MCP
client, return the lesson, and its quoting snippet builds the prompt from that real result.

Mismatches:
  - none. Every task in tasks.md is ticked.

Verdict: aligned
Confidence: high
