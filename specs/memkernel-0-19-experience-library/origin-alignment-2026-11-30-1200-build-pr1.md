# Origin alignment check — memkernel-0-19-experience-library, build PR 1 (US1)

Origin: as in origin-alignment-2026-11-30-0005-plan-additions.md. The plan was approved by the owner, who merged
PR #174 (`5de6505`, 2026-11-30).

Origin claim: as in plan.md's frontmatter.

Working claim: PR #175 builds plan US1 and nothing else. A record's stored tier drives its retention window and its
ranking decay (`get_ttl_days`, `get_half_life_days`, `effective_ttl_days`, `is_expired`, `recency_score`;
`memory_is_expired` and `rescore` pass the stored tier). A short-term or working record of a type with no retention
setting has no retention window. ADR-007 and the tiers document say so. Tests:
- the stored tier decides retention and decay;
- the no-setting definition, with decay asserted for the short-term and working tiers;
- recall, the purge and `rescore` follow the stored tier;
- no write path changes the tier, for every retained type including `task` and `code` (with its chunks) and a
  document's parts;
- a record with no stored tier keeps its type's behaviour.

There is no lesson code.

Mismatches:
  - none. Every record is still written in its type's tier, so no behaviour changes, as the plan requires.

Verdict: aligned
Confidence: high
