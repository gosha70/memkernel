---
feature_id: memkernel-0-19-experience-library
spec_mode: full
status: approved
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

Status: approved by the owner, who merged PR #173 (`8d77704`, 2026-11-29); D1–D12 and the three rules marked **(added;
confirmed by the owner, 2026-11-29)** are final. Amended on 2026-11-29 with the owner's approval of the plan's P4:
`reviewed_by` (FR-001, FR-009, D3, D10). Amended on 2026-12-06 with the owner's approval: a lesson is never a
checkpoint (D10, SC-13). The plan is `plan.md`. #171 supports the epic code-copilot-team#552 ("Define
the **experience record schema** in `memkernel`", its Phase 0).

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
| Tiers | Every type has exactly one tier (`TYPE_TIER`; `docs/architecture/memory-tiers.md`, ADR-007). `retain` writes `tier_of(type)` (`core/services.py:973`), and retention and ranking decay are computed from the type, not the stored tier (`memory/types.py`, `memory/lifecycle.py`, and the decay in `retrieval/search.py:169`). A record without a stored tier loads its type's tier (`storage/chroma.py:177`). | One `lesson` type in two tiers changes that invariant (D9). |
| `promote` | Goes through `retain`, with dedup (`core/services.py:1548`). Promoting to the same type and scope returns the source's own `ref_id`: one record, no `promoted_from`, the tier unchanged (checked on `main`). | Promoting a lesson to `lesson` would be a no-op (FR-010). |
| A record's time | A dedup hit rewrites `timestamp` (`_refresh_existing`, `core/services.py:1025`). | #171's `created_at` cannot be `timestamp` (FR-001). |
| `consolidate`, health, `ask` | `consolidate`'s `candidates` (also the input to `synthesize=True`) come from every short-term record; health's near-duplicate check reads every live long-term record; `ask(ref_id)` sends a memory's text to the reasoner. | Each needs a rule for lessons (FR-011, FR-012). |

## User Scenarios

- **US1:** A Harness² loop finishes a probe: an edit to a component was proposed, tested against a contrast report,
  and accepted, rejected or deferred. The harness records the lesson with its evidence references.
- **US2:** Before proposing edits for a new task, the editor retrieves the lessons relevant to that component, task
  type and repository, above a confidence it chooses, and none that have expired or been replaced.
- **US3:** A human reviewer overturns a decision, or a later lesson replaces an earlier one. The library keeps the
  history and returns only the current lesson.
- **US4:** Lessons accumulate. Overlapping ones are found and combined; lessons that proved themselves become
  long-term; stale ones stop being returned.

## Requirements (draft; each names the decision it depends on)

- **FR-001 The record (D1, D4, D5, D7, D8, D10).** A lesson carries #171's fields under the names D1 and D4 settle:
  component, proposed edit (the memory's content), evidence references, decision, applicability, confidence, an
  optional expiry, the task it came from (`task_ref`), its task type (`task_type`), the versions of the schemas its
  references follow (`evidence_schemas`), its own schema version (`schema_version`), `repo` (D8), `created_at`, and
  who reviewed it (`reviewed_by`, optional; amended 2026-11-29, the plan's P4).
  - **`created_at`** is set by memkernel, in UTC, when the lesson's record is first written, and is never changed: not
    by a dedup hit (which rewrites the memory's `timestamp`, as today) and not by anything else. It is not part of the
    lesson's identity (FR-010): a retry that dedups writes no new record (it refreshes the existing one's `timestamp`,
    FR-010), so the first record's `created_at` stands. A promoted copy or a review outcome is a new record with its
    own `created_at`.
  - **`expires_at`** is an ISO 8601 string with a time zone (JSON has no datetime type): memkernel converts it to UTC,
    stores it in UTC and compares it with the current UTC time; a value without a time zone, or one that does not
    parse, raises `ValueError`. It may lie in the past (D11).
  - **Defaults.** Every new key loads with a default, so a store written before this feature keeps working
    (CLAUDE.md): an absent text field loads empty, an absent confidence loads as none (no confidence filter matches
    it), an absent `expires_at` means no explicit expiry, an absent list loads empty and an absent map loads empty.
    Only records written as lessons carry lesson fields; no older record becomes a lesson.
- **FR-002 Create and replace (D2, D3).** Creating a lesson and replacing one go through the existing tools; a
  replacement is a new record that supersedes the old one.
- **FR-003 Query (D3).** Lessons can be retrieved with `recall`'s `lesson_filter`: component, task type, `repo`,
  decision, applicability and a minimum confidence, ranked by `recall`'s relevance; each result carries its
  confidence, so a caller can order by it. Where the filter is applied is for the plan, with a store filter as the
  default choice: the filtered fields are scalars, so the search can return only matching lessons, as it does for
  `type` and `tier` today. If the plan applies it in `recall`'s live filter instead, the search window widens until
  `top_k` lessons pass or the store is exhausted; that loop has no ceiling today, so a filter that matches few lessons
  could read the whole store, and the plan would measure that cost on a library of realistic size. Either way, a
  candidate the filter leaves out is not counted in the receipt's `excluded`, as a record that misses `type` or `tier`
  is not: it was not asked for.
- **FR-004 Overlap (D2).** Overlapping lessons are found and reported by `consolidate`, under its own key; combining
  them follows D2. What counts as an overlap (for example the same component and a similar proposed edit) is defined
  in the plan.
- **FR-005 Promotion (D5, D9).** Which lessons become promotion candidates follows a configurable rule (#171:
  "Promotion rules are configurable"), under a setting with the `MEMKERNEL_` prefix. `consolidate`'s lesson report
  also lists accepted lessons close to being purged (D9).
- **FR-006 Expiry (D5, D11).** An expired lesson is not returned; receipts, the context diff and the purge treat it as
  D5 says. A caller expires an existing lesson as D11 says.
- **FR-007 Review outcomes (D2, D9, D12).** A human-review outcome is a new lesson that supersedes the reviewed one,
  with the reviewer's `decision`; its tier follows D9. Whether it also carries a reviewer field, beside the `run_id`
  every record already carries (harness foundations A2), is for the plan. Two rules keep each lesson's history one
  chain, so `recall` returns exactly one current lesson (US3); `retain` raises `ValueError`, and writes nothing, for
  a lesson that breaks either **(added; confirmed by the owner, 2026-11-29)**:
  - **Only a live lesson can be superseded.** Today a second `supersedes` of one record overwrites its marker
    (`_mark_superseded`, `core/services.py:716`), so two different live outcomes could both supersede it. For a
    lesson, a `supersedes` naming a lesson already superseded is refused, naming its current successor; an exact
    retry of the first outcome dedups before this check (FR-010).
  - **A lesson with a live promoted copy is superseded through the copy.** Superseding only the short-term source
    would leave the long-term copy live beside the outcome. A `supersedes` naming a lesson that has a live promoted
    copy is refused, naming the copy, which the caller supersedes instead. A `retain` that supersedes a promoted copy
    also writes the `superseded_by` marker of the copy's source, if it is still live, pointing at the same new record,
    so the stale short-term source cannot reappear beside the outcome. The new record names only the copy in
    `supersedes`, and that is the target in its identity (FR-010). This follows from the caller's `supersedes`, not
    from any decision or confidence (FR-009).
- **FR-008 Schema (D6, D7).** The schema is documented and versioned (#171's first acceptance criterion), with a
  Harness² usage example.
- **FR-009 The caller's claims.** A lesson's `decision`, `confidence` and `reviewed_by` are the caller's claims:
  memkernel never computes or verifies them (it never checks who a reviewer is). It uses them only in the rules this
  spec states, and in no other way (amended 2026-11-29, approved by the owner, to add `reviewed_by`, the plan's P4):
  - `decision` must be one of the closed set (D10) and picks the tier a lesson is written in (D9);
  - `confidence` selects lessons for `lesson_filter`'s minimum and for the promotion candidates (D5);
  - `reviewed_by` is stored and returned, and is part of the lesson's identity (FR-010).

  On the strength of any of them, memkernel never applies an edit anywhere, and never supersedes, merges, promotes,
  expires or deletes a lesson. A lesson is expired only by its own `expires_at` or its tier's retention window, and
  deleted only by `forget` or, for a short-term lesson, the purge.
- **FR-010 Identity and dedup.** `retain` dedups a record into a live one with the same content, type and scope
  (harness foundations B9), and a hit refreshes the existing record (its `timestamp`, as today) instead of writing a
  new one. A lesson's identity is all of:
  - its content;
  - its `lesson` object without `created_at`, compared canonically (keys sorted, lists in order);
  - its scope;
  - the record it supersedes, if any.

  A `retain` of a lesson dedups into a live lesson equal in all four, in either tier, the long-term one first; a live
  short-term source of that copy is left as it is (S5's collapse hides it while the copy is shown). Dedup is checked
  before FR-007's supersede rules and D10's validation of the target, so a retry is never refused. So an exact retry
  is idempotent (a retried lesson, and a retried review outcome with the same content, fields and `supersedes`, come
  back as the record the first call wrote), and re-recording a lesson after its promotion comes back as the promoted
  copy, never as a second record beside it. Any difference makes a new record: the same proposed edit in another
  `repo`, another `decision`, `confidence`, evidence, `task_ref` or `task_type`, and so on. A review outcome names a
  `supersedes` no live lesson has yet, so it is a new record even when its content and fields equal the reviewed
  lesson's.

  `promote` (D5, D12) dedups only into an equal live lesson in the long-term tier. Promoting a short-term lesson is
  therefore a new record with `promoted_from`, a retried promotion comes back as the first copy, and promoting a
  lesson that is already long-term returns it unchanged. How the comparison is stored (for example a hash of the
  identity beside the content hash) is for the plan.
- **FR-011 Where lessons appear.** Lessons appear only when asked for: in `recall` with `type="lesson"` or a
  `lesson_filter`; in `get` and `ask` by `ref_id`; and in `consolidate`'s lesson candidates and lesson overlap
  report, including the accepted lessons close to being purged (D2, D5, D9).
  - A `recall` with neither leaves lessons out, without counting them in `excluded`.
  - Lessons never appear in:
    - the hook blocks (the startup context, the compact recovery and post-compact context, and the promotion
      candidates the blocks show);
    - `consolidate`'s ordinary `candidates` key, which is also the input to `synthesize=True`;
    - health's near-duplicate check, which only the admin `/health/store` route runs (`consolidate` and the status
      resource call `health(full=False)`, which skips it); overlap between lessons is the lesson overlap report's
      job;
    - `wiki_export` (`lesson` is not in its export map);
    - supersede suggestions (`lesson` is not one of the suggestion types, and suggestions are of the new record's
      own type).
- **FR-012 Returned lessons are data.** A lesson's content and fields come back in `recall` and `get` results as
  JSON string values, as any memory's do; memkernel-0-8 leaves MCP results unchanged ("data the agent asked for").
  memkernel puts no lesson text into a hook block or a wiki page (FR-011) and adds no `<stored-memory>` quoting. Two
  paths do pass a lesson's text on:
  - `ask(ref_id)` on a lesson sends its text to the configured reasoner, as for any memory a caller names;
  - a harness that puts a lesson into a prompt is responsible for quoting it as data; the README's Harness² example
    shows it.

## Constraints / What NOT to Build

- No automatic edits to other repositories and no model-weight learning (#171, out of scope).
- No new runtime dependency without an ADR; no change to H2's scope rules or to S4's "never automatic" rule.
- The tier change of D9 is made in the build together with `docs/architecture/memory-tiers.md` and ADR-007, which
  CLAUDE.md requires reading before tiers change.
- The MCP tool count stays below 10; D3 adds no tool.
- ChromaDB metadata stays scalar: lists are stored as comma-separated strings, except D7's evidence references and
  schema versions, which are JSON-encoded strings.

## Decisions (D1–D12)

The owner answered D1–D8 provisionally on 2026-11-28 (marked **Provisional**), and on 2026-11-29 kept D9 at (b) and
accepted D10–D12 as recommended. The review posted on PR #173 that day, from the owner's account at the owner's
instruction, is the reviewer's; its D9 section recommended (b) with the mechanism below. Rules added after the
owner's acceptance are marked **(added; confirmed by the owner, 2026-11-29)**. All become final when
the owner approves the spec; the plan follows them.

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
  ones.** A lesson is a memory of a new type, `lesson`.
  - `retain` gains one optional argument, `lesson`, an object holding the lesson's fields: component, `task_type`,
    `repo`, decision, applicability, confidence, `expires_at`, `task_ref`, evidence references, `evidence_schemas`
    (D7), `schema_version` (D6) and `reviewed_by` (optional; amended 2026-11-29, the plan's P4). The proposed edit is
    the memory's content; `created_at` is memkernel's (FR-001).
  - `recall` gains one optional argument, `lesson_filter`, an object with the lesson filters: component, `task_type`,
    `repo`, decision, applicability and a minimum confidence.
  - Lessons are promoted by `promote` (D12), removed by `forget`, and reported on by `consolidate`.

  The MCP tool count stays at 9, and the pinned test (which pins tool names) is unchanged.
- **D4 The task a lesson came from.** Options: (a) the same id as H1's `task_id`, which would make a lesson private to
  that task; (b) a separate data field, `task_ref`, that names the task the lesson came from and never decides who can
  read it. **Provisional (owner): (b).** Lessons exist to be reused on new tasks (US2). A caller can still write a
  private lesson through H2's `scope`. The task's type is a separate field, `task_type` (FR-001): the epic's later
  phases measure transfer between task types.
- **D5 Confidence, expiry and the promotion path.** **Provisional (owner): as follows.** Promotion is by candidates
  only: `consolidate` lists accepted, short-term lessons at or above a configured confidence (a `MEMKERNEL_` setting)
  as promotion candidates, under their own key beside today's candidates, and the caller promotes; nothing is
  promoted automatically. `confidence` is a number in [0, 1] set by the caller. The tier a lesson is written in is
  D9; `promote` turns an accepted short-term lesson into a long-term lesson, a new record with `promoted_from` (FR-010,
  D12). The setting's name and default are for the plan.
  - **`expires_at`.** When set, the lesson is expired from that time, in every tier and also after promotion: the
    promoted copy keeps it (`promote` takes no expiry; a different one is a new lesson that supersedes the old), so
    promotion never makes a lesson outlive its stated expiry. A lesson without `expires_at` follows its tier: a
    short-term lesson has a retention window, a long-term one does not expire.
  - **Recall and receipts.** An expired lesson is left out of `recall`, and a recall receipt counts it under the
    existing exclusion reason `expired`, as it counts any expired memory; `empty_reason` follows the existing rule.
  - **The context diff** (`eval/context-diff/diff.py`) judges a memory against the store now, and it already reports
    an expired record as `missing` ("no record, or expired"). It treats an expired lesson the same way: a lesson a run
    received while it was live, and which has expired since, is `missing`, whether or not its record is still kept.
    No new status is added.
  - **The record.** `expires_at` alone never deletes anything: the record stays until someone calls `forget`, so a
    stale lesson stops being returned without losing its history. The purge (`forget_expired`, run by `consolidate`)
    keeps deleting short-term records past their retention window, an unpromoted accepted lesson included, as today;
    it never deletes a long-term lesson.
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
  name to version (`evidence_schemas`; for example haa's trace schema and the contrast report's), as the caller gives
  it; memkernel stores it and does not interpret it. Because ChromaDB metadata is scalar and lists are otherwise
  stored comma-separated, both are stored as one JSON-encoded string each, so a reference may contain any character,
  commas included. memkernel checks only the shape at the boundary: references must be a list of strings and the
  versions a map of strings to strings, or `retain` raises `ValueError`. One map per lesson assumes a lesson's
  references of one schema share its version.
- **D8 One library, or one per repository.** memkernel keeps one store per project; a Harness² library serves several
  repositories. Options: (a) one shared memkernel project for the library, with `repo` as a lesson field (in the
  `lesson` object and in `lesson_filter`); a harness reaches it through a memkernel server configured with the
  library's project id, beside each repository's own store; (b) one library per repository, each lesson in the store
  of the repository it is about. **Provisional (owner): (a).** `general` and `domain` lessons exist to be reused
  across repositories (US2), and memkernel has no recall across stores, so under (b) a lesson learned in one
  repository would never reach another. A repository's ordinary memories stay in its own store either way.
- **D9 Tiers, and which lessons the purge may delete.** The owner's constraint: rejected and deferred lessons are
  never purged; what did not work, or is waiting for review, is evidence a later task must still find (it also answers
  the epic's open question "How long should rejected-edit lessons be retained?"). **Provisional (owner, 2026-11-29:
  "D9 stays (b)"), with the mechanism the review asked for.** The reviewer's second review asked the owner to say
  whether (b) was the owner's choice or only the reviewer's recommendation; the owner's message of that day says it.
  - **The tier follows the decision at write.** An accepted lesson is written short-term, with its own retention
    setting (a `MEMKERNEL_` setting), and becomes long-term only by promotion. A rejected or deferred lesson is
    written long-term: it is never purged, has no retention window and does not decay in ranking (its own
    `expires_at`, if set, still hides it, D5).
  - **Accepted lessons close to being purged** (the owner, 2026-11-29). `consolidate`'s lesson report lists the
    accepted, unpromoted short-term lessons whose retention window ends within a configured time (a `MEMKERNEL_`
    setting), each with when it would be purged, so a caller can promote it, replace it or let it go before the
    purge deletes it. Listing one changes nothing; the setting's name and default are for the plan.
  - **A review outcome never drops below the lesson it supersedes.** A lesson that supersedes a long-term lesson is
    written long-term, whatever its decision. Otherwise a reviewer who accepts a rejected lesson would make the
    rejected one superseded and its accepted replacement short-term, so the purge would leave `recall` with neither.
    The tier is therefore a function of the decision and the superseded record's tier only, so a retried review
    outcome gets the same tier and dedups (FR-010). A record's tier never changes after it is written (nothing
    updates it today, and this spec adds nothing that does).
  - **The mechanism: the stored tier drives retention, decay and the purge.** Today a type has exactly one tier, and
    retention and decay are computed from the type. Under (b), every record's stored `tier` decides its retention
    window, its ranking decay and whether the purge may delete it; `TYPE_TIER` becomes the tier a record of that
    type is written in, except for `lesson`, whose tier follows the two rules above. No existing record changes
    behaviour: every non-lesson record is written in its type's tier, and a record without a stored tier loads its
    type's tier (`storage/chroma.py:177`). The build amends `docs/architecture/memory-tiers.md` ("Every `MemoryType`
    belongs to exactly one tier") and ADR-007 to say so.
  - Options considered: (a) every lesson short-term, with exceptions in both the purge and the expiry check (an exempt
    but expired lesson would still be hidden without the second); (c) every lesson long-term, which removes #171's
    promotion of accepted lessons.
- **D10 Validation at the boundary.** `retain` raises `ValueError`, and writes nothing, for a lesson that breaks a
  rule. **Provisional (owner): as recommended.** The rules:
  - `decision` is one of `accepted`, `rejected`, `deferred` (D9 depends on it); required.
  - `component` is free text, required and not empty, and `lesson_filter` matches it exactly (case included), so
    harnesses must agree on the spelling; the README lists #171's values (`system_prompt`, `guardrail`,
    `memory`, `tool_guidance`, `script`, `subagent`, `skill`, `plugin`) as the convention. A closed set would need a
    memkernel release for each new component the epic adds.
  - `applicability` is one of `general`, `domain`, `repo`; `repo` is required when `applicability` is `repo`, and
    optional otherwise.
  - `type="lesson"` and the `lesson` argument go together on `retain`: one without the other is refused. On
    `recall`, a `lesson_filter` with a `type` other than `lesson` is refused.
  - `confidence`, when given, is a number in [0, 1]; `task_ref`, `task_type` and `reviewed_by` are optional free text
    (`reviewed_by` amended 2026-11-29, the plan's P4).
  - `expires_at` may lie in the past: the lesson is written already expired and is hidden at once (D11 relies on it).
  - **(added; confirmed by the owner, 2026-11-29)** `applicability` is required. `schema_version` is required and must
    be a version memkernel supports, older supported versions included (D6); an unknown version is refused. Keys
    `lesson` or `lesson_filter` do not define are refused, so nothing unchecked enters a lesson's identity. A
    `created_at` from the caller is refused: memkernel sets it (FR-001). This is a deliberate version lock: a caller
    written for a newer schema than memkernel supports is refused, rather than having fields it sent silently dropped
    or kept unchecked.
  - **(added; approved by the owner, 2026-12-06)** A lesson is never a checkpoint: `retain` with `type="lesson"` and
    `checkpoint=true` is refused, also as a retry of an existing lesson. A checkpoint lesson would break FR-011 (the
    latest-checkpoint recovery block would show it), would be written in the caller's own task or agent scope instead
    of `project` (a checkpoint without a scope goes there, harness foundations B4), and a dedup hit, which rewrites
    `checkpoint`, would mark an existing lesson as one. Refusing it at `retain` closes all three at the boundary.
- **D11 Expiring and demoting an existing lesson.** #171 asks to "expire or demote stale lessons", and its API list
  has "expire". **Provisional (owner): as recommended.** Both are review outcomes (D2). Under each, the old record is
  kept, superseded, and nothing is changed in place.
  - **To expire** a lesson, a caller retains a lesson that supersedes it with an `expires_at` of now or earlier; the
    old lesson is then superseded and the new one expired, so neither is returned; both stay readable by `get`
    until the purge deletes them, if they are short-term (D9).
  - **To demote** a lesson, a caller retains a lesson that supersedes it with a lower `confidence`, or with the
    decision `deferred` or `rejected`.

  There is no tier demotion: a long-term lesson never becomes short-term (D9). This narrows #171's "demote" to a lower
  confidence or a changed decision; the owner accepted D11 on that reading.
- **D12 Promote across types.** Today `promote` copies a memory into any type. **Provisional (owner): as
  recommended.** A lesson is promoted only to `lesson`, and no other type is promoted to `lesson`; either crossing
  raises `ValueError`. Promoting a lesson to `convention`, say, would put it in the hook blocks and `wiki_export`,
  against FR-011. A caller who wants a lesson to become a project rule retains a `convention` of its own; nothing
  crosses automatically. **(added; confirmed by the owner, 2026-11-29)** The same holds for `supersedes`: a lesson may
  supersede only a lesson, and a lesson is superseded only by a lesson; either crossing raises `ValueError`.
  Otherwise a `fact` that supersedes a lesson would retire it, so `recall(type="lesson")` would return nothing for
  it, and D9's tier rule assumes the superseded record is a lesson.

## Success Criteria (draft)

- **SC-1** A lesson written with every field reads back with the same values; `created_at` is set once and is
  unchanged by an idempotent retry; a record from before this feature loads with defaults.
- **SC-2** Replacing a lesson or recording a review outcome leaves the old record, superseded; `recall` returns only
  the current one, also after the review outcome's `retain` is retried.
- **SC-3** Retrieval returns matching lessons ranked by relevance, each with its confidence, with filters on
  component, task type, `repo`, decision, applicability and minimum confidence; a confidence equal to the minimum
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
- **SC-8 (FR-009)** A lesson's `decision` and `confidence` come back as written and act only through the stated
  rules: a rejected lesson stays retrievable with a filter for it, and no lesson is superseded, merged, promoted,
  expired, deleted or applied without a caller's call, apart from the purge of an unpromoted short-term lesson.
- **SC-9 (FR-010)** Retaining the same lesson twice returns one record, and so does retrying a review outcome or a
  promotion, and re-recording a lesson after its promotion returns the promoted copy; the same content with another
  `repo`, `decision`, `confidence`, evidence, `task_ref` or `task_type` makes a new record; a review outcome equal in
  content and fields to the lesson it supersedes is a new record, and the reviewed one is superseded; promoting a
  short-term lesson makes a long-term record with `promoted_from`. A second, different outcome for an already
  superseded lesson, and a `supersedes` naming a lesson with a live promoted copy, are refused; superseding a
  promoted copy also supersedes its live source, so `recall` returns only the outcome.
- **SC-10 (FR-011)** A `recall` without `type="lesson"` or `lesson_filter` returns no lesson and counts none; no hook
  block, `wiki_export`, supersede suggestion, ordinary `consolidate` candidate or health near-duplicate item contains
  a lesson, also a promoted (long-term) one.
- **SC-11 (FR-003, FR-001)** `lesson_filter` returns `top_k` matching lessons when the store has them, also when
  non-matching lessons rank above them; an `expires_at` with an offset is stored in UTC, and one without a time zone
  is refused.
- **SC-12 (D9)** A rejected or deferred lesson is never deleted by the purge and has no retention window (only its
  own `expires_at` hides it); an accepted lesson that is not promoted is purged after its retention window; an
  accepted lesson that supersedes a rejected one is long-term; a non-lesson record's retention and decay are
  unchanged; an accepted, unpromoted lesson whose retention window ends within the configured time is listed by
  `consolidate`'s lesson report with its purge time, and listing it changes nothing.
- **SC-13 (D10, D11, D12)** Each D10 rule refuses a breaking lesson with `ValueError` and writes nothing; a lesson
  superseded by one with a past `expires_at` is no longer returned, and neither is its replacement; promoting a lesson
  to another type, or another type to `lesson`, and a `supersedes` across the `lesson` type in either direction, raise
  `ValueError`. A lesson with `checkpoint=true` raises `ValueError` and writes nothing, and its retry leaves the
  existing lesson not a checkpoint (D10, amended 2026-12-06).
