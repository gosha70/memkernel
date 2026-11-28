---
feature_id: memkernel-0-19-experience-library
spec_mode: full
status: draft
date: 2026-11-28
collaboration_mode: single
origin:
  issue: gosha70/memkernel#171
  urls:
    - https://github.com/gosha70/memkernel/issues/171
    - https://github.com/gosha70/code-copilot-team/issues/552
  transcripts:
    - specs/memkernel-0-19-experience-library/origin/2026-11-28-issue-171.md
  origin_claim: |
    #171: a first-class experience-library schema and API for Harness² lessons (which harness edits were proposed,
    tested, accepted, rejected, and why): store and query by component, repo, task type and confidence; deduplicate and
    merge overlapping lessons; promote high-confidence lessons; expire or demote stale ones; retrieve lessons for a new
    task; record human-review outcomes. It supports the epic code-copilot-team#552, whose Phase 0 defines the
    experience record schema beside the harness patch schema and haa's trace schema. The owner, 2026-11-28: the six
    points as decisions with recommendations, plus a seventh, evidence references are opaque strings memkernel never
    parses, with the other schemas' versions recorded; ask for the owner's answers before any plan.
---

# Spec: the Harness² experience library (#171)

Status: draft, in review. The owner answered D1–D7 provisionally on 2026-11-28; D8 is open. Nothing is planned or
built: the plan follows the owner's approval of the decisions. #171 supports the epic code-copilot-team#552 ("Define the **experience record schema** in
`memkernel`", its Phase 0).

## What memkernel does today (`main` at `80cfe1c`)

| #171 asks | Today | Conflict or gap |
|---|---|---|
| `scope: general\|domain\|repo` | A memory's `scope` is `project`, `agent` or `task` (`core/models.py`, `SCOPE_KEY`) and decides who can read it (`Caller.visible`, harness foundations H2). | Same name, different meaning: how widely a lesson applies, not who may read it. |
| Update a lesson; merge overlapping lessons | Memories are never edited in place: a replacement is a new record with `supersedes=<old>` (CLAUDE.md). memkernel suggests supersedes and never applies one itself (memkernel-0-17 D4, "Never automatic (a rule, not a choice)"). | "update" and "merge" would edit or combine records. |
| API: create, query, update, promote, expire | 9 MCP tools, pinned by name, the count kept below 10 (`tests/e2e/test_mcp_roundtrip.py::test_tool_count_under_10`): `retain`, `recall`, `get`, `forget`, `promote`, `consolidate`, `ask`, `wiki_export`, `wiki_import`. | At most one new tool. |
| `task_id` on a lesson | H1's `task_id` names the calling harness's task (`Caller.task_id`) and decides the private `task:` scope. | A lesson's task may be a different thing from the caller's task. |
| `confidence`, `expires_at`; promotion by confidence | No confidence field. Expiry comes from a memory's type and tier (`memory_is_expired`; `episode_ttl_days`, `observation_ttl_days`, `task_ttl_hours`); long-term memories do not expire. Promotion candidates come from `consolidate` (importance and access count), and the agent calls `promote`. | Two new kinds of field, and a second promotion path. |
| `evidence: ["trace_ref", "contrast_report_ref"]` | No field for references into other systems. | The references point at records of haa's trace schema and the epic's contrast reports, which are versioned elsewhere (epic: "Schema versioning in Phase 0; shared contract tests"). |
| Store and query by component, repo, task type, confidence | `recall` filters by type, tier, session and checkpoint; tags are free text; metadata is scalar only (ChromaDB). | No structured filters for these fields. |

## User Scenarios

- **US1:** A Harness² loop finishes a probe: an edit to a component was proposed, tested against a contrast report,
  and accepted, rejected or deferred. The harness records the lesson with its evidence references.
- **US2:** Before proposing edits for a new task, the editor retrieves the lessons relevant to that component and
  task, above a confidence it chooses, and none that have expired or been replaced.
- **US3:** A human reviewer overturns a decision, or a later lesson replaces an earlier one. The library keeps the
  history and returns only the current lesson.
- **US4:** Lessons accumulate. Overlapping ones are found and combined; lessons that proved themselves become
  long-term; stale ones stop being returned.

## Requirements (draft; each waits on the decision it names)

- **FR-001 The record (D1, D4, D5, D7).** A lesson carries #171's fields under the names D1 and D4 settle: component,
  proposed edit, evidence references, decision, applicability, confidence, an optional expiry, the task it came from,
  the versions of the schemas its references follow, its own schema version, and `repo` if D8 is (a). Every new key
  loads with a default, so a store written before this feature keeps working (CLAUDE.md): an absent text field loads
  empty, an absent confidence loads as none (no filter on confidence matches it), an absent `expires_at` means no
  explicit expiry, so the tier's policy applies, and an absent list loads as an empty list. Only records written as
  lessons carry lesson fields; no older record becomes a lesson.
- **FR-002 Create and replace (D2, D3).** Creating a lesson and replacing one go through the existing tools; a
  replacement is a new record that supersedes the old one.
- **FR-003 Query (D3).** Lessons can be retrieved for a component and a task, filtered by decision, applicability and
  a minimum confidence (`recall`'s `lesson_filter`), ranked by `recall`'s relevance; each result carries its
  confidence, so a caller can order by it.
- **FR-004 Overlap (D2).** Overlapping lessons are found and reported; combining them follows D2. What counts as an
  overlap (for example the same component and a similar proposed edit) is defined in the plan.
- **FR-005 Promotion (D5).** Which lessons become promotion candidates follows configurable rules (#171: "Promotion
  rules are configurable"), under settings with the `MEMKERNEL_` prefix.
- **FR-006 Expiry (D5).** An expired lesson is not returned; receipts, the context diff and the purge treat it as D5
  says.
- **FR-007 Review outcomes (D2).** A human-review outcome is a new lesson that supersedes the reviewed one, with the
  reviewer's `decision`. Whether it also carries a reviewer field, beside the `run_id` every record already carries
  (harness foundations A2), is for the plan.
- **FR-008 Schema (D6, D7).** The schema is documented and versioned (#171's first acceptance criterion), with a
  Harness² usage example.
- **FR-009 The caller's claims.** A lesson's `decision` and `confidence` are the caller's claims. memkernel stores
  them and filters and lists by them; it never computes, checks or acts on them. Nothing in a lesson is applied
  automatically: no edit is applied anywhere, no lesson is superseded, merged or promoted, and nothing is expired
  except by its own `expires_at` or its tier's policy.

## Constraints / What NOT to Build

- No automatic edits to other repositories and no model-weight learning (#171, out of scope).
- No new runtime dependency without an ADR; no change to H2's scope rules or to S4's "never automatic" rule unless
  the owner decides otherwise in D1 or D2.
- The MCP tool count stays below 10; D3 adds no tool.
- ChromaDB metadata stays scalar: lists are stored as comma-separated strings, except D7's evidence references and
  schema versions, which are JSON-encoded strings.

## Decisions (D1–D8)

The owner answered D1–D7 provisionally on 2026-11-28 (marked **Provisional**); D8 is open. They become final when the
owner approves the spec; the plan follows them.

- **D1 The name for "how widely a lesson applies".** `scope` already means visibility. Options: (a) `applicability`;
  (b) `breadth`; (c) keep `scope` for lessons and rename nothing (two meanings of one key). **Provisional (owner): (a)
  `applicability`**, values `general`, `domain`, `repo`. A lesson's visibility stays H2's `scope`, `project` by
  default, so every agent of the project can learn from it.
- **D2 Update, merge and review outcomes under the standing rules.** Options: (a) keep both rules: an "update" or a
  review outcome is a new lesson that supersedes the old one; "merge" becomes a suggestion, as S4's supersede
  suggestions are, and the caller (the harness or a person) retains the combined lesson, superseding the ones it
  replaces; (b) an exception for lessons: memkernel merges overlapping lessons itself. **Provisional (owner): (a).**
  It keeps history and provenance, and the human review gate the epic asks for ("Human review by default"). Overlap
  is reported by `consolidate`, so no new tool is needed for it.
- **D3 The tool budget.** **Provisional (owner): no new tool, and one structured argument each, not a dozen new
  ones.** A lesson is a memory of a new type, `lesson`. `retain` gains one optional argument, `lesson`, an object
  holding the lesson's fields (component, decision, applicability, confidence, `expires_at`, `task_ref`, evidence
  references, `evidence_schemas`, the versions map of D7, and `schema_version`, the version of this lesson's own
  schema, D6; and `repo` if D8 is (a)); the proposed edit is the memory's content. `recall` gains one optional
  argument, `lesson_filter`, an object with the lesson filters (component, decision, applicability, minimum
  confidence, and `repo` if D8 is (a)). Lessons are promoted by `promote`, removed by `forget`, and reported on by
  `consolidate`. The MCP tool count stays at 9, and the pinned test (which pins tool names) is unchanged.
- **D4 The task a lesson came from.** Options: (a) the same id as H1's `task_id`, which would make a lesson private to
  that task; (b) a separate data field, `task_ref`, that names the task the lesson came from and never decides who can
  read it. **Provisional (owner): (b).** Lessons exist to be reused on new tasks (US2). A caller can still write a
  private lesson through H2's `scope`.
- **D5 Confidence, expiry and the promotion path.** **Provisional (owner): as follows.** Promotion is by candidates
  only: `consolidate` lists accepted lessons at or above a configured confidence (a `MEMKERNEL_` setting) as promotion
  candidates, beside today's candidates, and the caller promotes; nothing is promoted automatically. `confidence` is a
  number in [0, 1] set by the caller. A lesson starts short-term and stays a lesson when promoted (long-term).
  `promote` makes a new record with `promoted_from`, as it does today; nothing is changed in place. How it keeps the
  type and the lesson fields is for the plan, and so are the setting's name and default.
  - **`expires_at`.** When set, the lesson is expired from that time, in every tier and also after promotion: the
    promoted copy keeps it (`promote` takes no expiry; a different one is a new lesson that supersedes the old), so
    promotion never makes a lesson outlive its stated expiry. Lessons without `expires_at` follow their tier's policy
    (long-term ones do not expire).
  - **Recall and receipts.** An expired lesson is left out of `recall` and of the hook blocks, and a recall receipt
    counts it under the existing exclusion reason `expired`, as it counts any expired memory; `empty_reason` follows
    the existing rule.
  - **The context diff** (`eval/context-diff/diff.py`) judges a memory against the store now, and it already reports
    an expired record as `missing` ("no record, or expired"). It treats an expired lesson the same way: a lesson a run
    received while it was live, and which has expired since, is `missing`, whether or not its record is still kept.
    No new status is added.
  - **The record.** `expires_at` alone never deletes anything: the record stays until someone calls `forget`, so a
    stale lesson stops being returned without losing its history. The purge (`forget_expired`, run by `consolidate`)
    keeps deleting short-term records past their tier's retention window, a short-term lesson included, as today; it
    never deletes a long-term lesson.
- **D6 Compatibility with the epic's other schemas.** The epic defines the harness patch schema (shared by rlm-studio,
  code-copilot-team and haa) and haa's trace schema in its Phase 0, and lists "Cross-repo schema churn | Schema
  versioning in Phase 0; shared contract tests". Options: (a) memkernel's experience schema is versioned on its own,
  and each lesson records the version it was written under; a change that breaks old records gets a new version and a
  reader for the old one; (b) wait for a shared contracts package before specifying fields. **Provisional (owner):
  (a).** memkernel owns this schema (the epic assigns it here); where the canonical patch schema lives is an open
  question in the epic, and (a) does not depend on its answer.
- **D7 Evidence references.** **Provisional (owner): as written, with one versions map per lesson.** Evidence
  references are opaque strings: memkernel stores and returns them byte for byte and never parses, resolves or
  validates them. Each lesson records the versions of the other schemas its references follow as one map from schema
  name to version (for example haa's trace schema and the contrast report's), as the caller gives it; memkernel stores
  it and does not interpret it. Because ChromaDB metadata is scalar and lists are otherwise stored comma-separated,
  both are stored as one JSON-encoded string each, so a reference may contain any character, commas included.
  memkernel checks only the shape at the boundary: references must be a list of strings and the versions a map of
  strings to strings, or `retain` raises `ValueError`. One map per lesson assumes a lesson's references of one
  schema share its version.
- **D8 One library, or one per repository.** memkernel keeps one store per project; a Harness² library serves
  several repositories. Options: (a) one shared memkernel project for the library, with `repo` as a lesson field
  (in the `lesson` object and in `lesson_filter`); a harness reaches it through a memkernel server configured with
  the library's project id, beside each repository's own store; (b) one library per repository, each lesson in the
  store of the repository it is about. Recommended: **(a)**. `general` and `domain` lessons exist to be reused across
  repositories (US2), and memkernel has no recall across stores, so under (b) a lesson learned in one repository
  would never reach another. A repository's ordinary memories stay in its own store either way.

## Success Criteria (draft)

- **SC-1** A lesson written with every #171 field reads back with the same values; a record from before this
  feature loads with defaults.
- **SC-2** Replacing a lesson or recording a review outcome leaves the old record, superseded; `recall` returns only
  the current one.
- **SC-3** Retrieval for a component and task returns matching lessons ranked by relevance, each with its
  confidence, with filters on decision, applicability and minimum confidence; a confidence equal to the minimum
  passes, and a lesson without a confidence does not pass a confidence filter.
- **SC-4** Overlapping lessons are reported; nothing is merged without a caller's retain.
- **SC-5** Promotion candidates follow the configured rule, and `consolidate` promotes nothing itself. An expired
  lesson is not returned, a recall receipt counts it under `expired`, and the context diff reports a run's lesson that
  has expired since as `missing`; `expires_at` alone deletes no record, and a promoted copy keeps its `expires_at`.
- **SC-6** Evidence references and the recorded schema versions come back byte for byte, whatever they contain:
  tested with commas, quotes, non-ASCII text, long strings and an empty list; a record without the keys loads them
  as an empty list and an empty map.
- **SC-7** The MCP tool count is unchanged (D3); the fast suite, ruff, `mypy --strict` and coverage pass; the
  schema is documented with a Harness² example.
- **SC-8 (FR-009)** A lesson's `decision` and `confidence` come back as written and change nothing on their own: a
  rejected lesson stays retrievable with a filter for it, and no lesson is superseded, merged, promoted or applied
  without a caller's call.
