---
feature_id: memkernel-0-19-experience-library
spec_mode: full
status: draft
date: 2026-11-29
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
    task; record human-review outcomes. It supports the epic code-copilot-team#552. The spec (merged in #173) settles
    D1–D12; this plan builds it.
---

# Plan: the Harness² experience library (#171)

The spec, `spec.md`, was approved by the owner by merging PR #173 (`8d77704`, 2026-11-29); D1–D12 are final. This plan
says how to build it and settles what the spec left to the plan; the owner answered P1–P6 on 2026-11-29 (below).
Code facts are checked at `main` `8d77704`.

## Approach

One new memory type, `lesson`, whose fields live in one structured object. No new MCP tool (D3). Two build PRs (P6),
six phases, one `## US<n>` group each in `tasks.md`:

- **PR 1, the tier mechanism, first:**
  1. **US1 The stored tier drives retention and decay** for every record (D9's mechanism), with the tiers document
     and ADR-007. No lesson code: every record is still written in its type's tier, so behaviour does not change, and
     the existing tests are the check.
- **PR 2, the experience library, after PR 1 merges:**
  2. **US2 The record.** The `Lesson` model, its validation (D10), its storage, its identity (FR-010), and `retain`'s
     `lesson` argument.
  3. **US3 Lesson tiers, expiry and promotion.** The tier a lesson is written in (D9), `expires_at` (D5), and
     `promote` for lessons (D12, FR-010).
  4. **US4 Retrieval and visibility.** `recall`'s `lesson_filter` as a store filter, lessons left out of every surface
     FR-011 names, and results that carry the lesson's fields.
  5. **US5 Review chains and the lesson report.** FR-007's supersede rules, D12's `supersedes` rule, and
     `consolidate`'s lesson report: candidates, overlaps, lessons close to being purged.
  6. **US6 Docs.** The schema document, the README section with a Harness² example, the configuration rows, and
     CHANGELOG.

## Design

### The tier mechanism (US1, PR 1; D9)

- **The stored tier drives retention and decay.** `memory/types.py`: `get_ttl_days` and `get_half_life_days` take the
  record's tier as a keyword-only `tier` (defaulting to `tier_of(type)` only for callers that have no record: today
  only the unit tests of `is_expired` and `effective_ttl_days`; every caller in `src/` passes it, and a test fails if
  `memory_is_expired` or `search.py` stops doing so). `memory/lifecycle.py`: `effective_ttl_days`, `is_expired` and
  `recency_score` pass it through, and `memory_is_expired` passes `memory.tier`; it is used at
  `core/services.py:1249`, `:1395`, `:1706` and `:1884` and in `eval/context-diff/diff.py:255`, and none of them
  changes in PR 1. `retrieval/search.py:169` passes `ref.tier` to `recency_score`. A long-term record has no tier
  retention window and no decay. No record changes behaviour in PR 1: every record is still written in its type's tier
  (the only writes of `tier` are `_new_metadata`, `core/services.py:973`, and the document store,
  `storage/documents.py:175`, both `tier_of(type)`; a PR 1 test pins it), and a record without a stored tier loads its
  type's tier (`storage/chroma.py:177`). PR 2 adds the first type written in another tier, `lesson`, whose short-term
  window is `MEMKERNEL_LESSON_TTL_DAYS` (P1) and whose `expires_at` is a separate check (US3).
- **A short-term (or working) record of a type with no retention setting** (the owner, 2026-11-29). Today
  `get_ttl_days` returns None for it only behind `# pragma: no cover`, since no such record exists. PR 1 defines it:
  such a record has no retention window, so it never expires by tier and the purge never deletes it, and it decays as
  its stored tier does (the short-term or working half-life). Deleting data is never the fallback. A test pins it, and
  the `pragma` goes. PR 2's `lesson` has its own setting, so no lesson falls into this case.
- **Docs in the same PR:** `docs/architecture/memory-tiers.md` and ADR-007 say that a record's stored tier drives
  its retention and decay, and that `TYPE_TIER` is the tier a type is written in (PR 2 adds that `lesson` is the one
  type written in more than one tier).

### The record (US2; FR-001, D3, D6, D7, D10)

- **`core/lessons.py`** (new, in `core/`, no adapter imports): the constants and the validation.
  - Constants: `LESSON_DECISIONS = ("accepted", "rejected", "deferred")`, `LESSON_APPLICABILITY = ("general",
    "domain", "repo")`, `LESSON_SCHEMA_VERSIONS = ("1",)` (the versions memkernel reads; D6), the field names, and the
    ChromaDB metadata keys (below).
  - `parse_lesson(obj) -> Lesson`: the D10 rules, raising `ValueError` naming the rule: unknown keys; `decision`,
    `component`, `applicability` and `schema_version` required; `repo` required for `applicability: repo`;
    `confidence` in [0, 1]; `expires_at` an ISO 8601 string with a time zone, converted to UTC (a past one is
    accepted: the lesson is written and hidden at once, D10, D11);
    `evidence` a list of strings; `evidence_schemas` a map of strings to strings; a caller's `created_at` refused.
  - `parse_lesson_filter(obj) -> LessonFilter`: the filter keys only (`component`, `task_type`, `repo`, `decision`,
    `applicability`, `min_confidence`), each checked as above; unknown keys refused.
- **`core/models.py`:** `MemoryType.LESSON = "lesson"`; `TYPE_TIER[LESSON] = SHORT_TERM` (the tier an accepted lesson
  is written in; D9 overrides it for the others); `DEFAULT_IMPORTANCE[LESSON]`; `Lesson` and `LessonFilter` (pydantic
  models, schema only); `Memory.lesson: Lesson | None = None`. `LONG_TERM_TYPE_VALUES` does not change (`lesson`
  maps to short-term), so health's near-duplicate query never matches a lesson by type; a promoted lesson is left
  out explicitly (US4).
- **Storage** (`storage/chroma.py`): the lesson's fields as scalar metadata keys with a `lesson_` prefix:
  `lesson_component`, `lesson_task_type`, `lesson_repo`, `lesson_decision`, `lesson_applicability`,
  `lesson_confidence` (a float, absent when not given), `lesson_expires_at` (ISO 8601 UTC), `lesson_task_ref`,
  `lesson_schema_version`, `lesson_created_at`, `lesson_reviewed_by` (P4); `lesson_evidence` and
  `lesson_evidence_schemas` as JSON-encoded strings (D7); `lesson_identity` (below). A record is loaded with a
  `Lesson` only when its type is `lesson`; absent keys load with FR-001's defaults. No other record gains a key.
- **`retain`** (service and MCP tool) gains `lesson: dict | None`. With `type="lesson"` it is required, and with any
  other type it is refused (D10). The proposed edit is the content. With a lesson, `checkpoint=true` is refused (D10,
  amended with the owner's approval on 2026-12-06).

### Identity (US2, US3; FR-010)

- `lesson_identity` is the SHA-256 of a canonical JSON object: the content's canonical hash (memkernel-0-17's
  scheme), the lesson object without `created_at` (keys sorted, lists in order), the scope, and the `supersedes`
  target or `""`.
- A lesson `retain` skips today's content dedup (`_dedup_hit`) and looks up live lessons with an equal
  `lesson_identity` (a store `where` on the key), long-term first; a hit refreshes the record as today
  (`_refresh_existing`). `promote` adds `tier = long_term` to that lookup, so a promotion is a new record and its
  retry finds the first copy.
- **"Live" means not superseded and not withdrawn, for dedup and superseding alike; an expired lesson counts as live**
  (the owner, 2026-11-29). `expires_at` only hides a lesson from `recall` (D5): a retry of a lesson whose `expires_at`
  has passed dedups into that record, which stays expired, and an expired lesson can be superseded (D11 relies on it).
  The retention window does not matter either, until the purge deletes the record; after that, a retry finds nothing
  and writes a new record, as for any deleted record.
- **The order inside `retain` for a lesson:** shape validation (D10) → identity and dedup → the target rules
  (FR-007, D12) → tier (D9) → write → markers. A retry therefore dedups before any rule about its target can
  refuse it.

### Lesson tiers and expiry (US3; D9, D5)

- **The tier a lesson is written in** (`_lesson_tier`): long-term when `decision` is `rejected` or `deferred`, or when
  it supersedes a long-term lesson; otherwise short-term. `promote` writes long-term. `_new_metadata` takes the tier
  instead of deriving it.
- **`expires_at` hides a lesson; it never deletes one (D5).** `memory_is_expired` keeps its meaning: the tier's
  retention window only. Two new functions in `memory/lifecycle.py`, both taking `now: datetime | None = None` (the
  current UTC time when None): `lesson_past_expiry(memory, now)` says a lesson's `expires_at` has passed, and
  `hidden_as_expired(memory, settings, now)` is either that or `memory_is_expired`. Each caller of `memory_is_expired`
  today:

  Line numbers as built (US6, the last phase); the rest of the plan cites `main` at `8d77704`.

  | Caller | What it does | `expires_at` applies? |
  |---|---|---|
  | `_filter_live` (`core/services.py:1406`) | `recall` leaves the record out and counts it under `expired` | yes: uses `hidden_as_expired`, so the receipt counts an expired lesson as `expired` |
  | `checkpoints_newest_first` (`:1552`) | skips expired checkpoints | no: a lesson is never a checkpoint, enforced at `retain` since 2026-12-06 (D10); unchanged |
  | `health` (`:1973`) | lists "expired, not yet purged" items | no: that item means "the purge will delete it"; a lesson past its `expires_at` alone is not, so it stays off the list |
  | `forget_expired` (`:2152`), the purge | deletes short-term records past their window | **no**: `expires_at` must never make the purge delete anything; the retention window alone decides, as today |
  | the context diff (`eval/context-diff/diff.py:255`) | reports `missing` | yes: uses `hidden_as_expired`, so a lesson expired since the run is `missing` (D5) |

  `get` checks neither and returns an expired lesson, as it returns any record a caller names. `consolidate`'s lesson
  candidates and overlaps leave out lessons past their `expires_at` (a plan decision under D5: an expired lesson is
  not current, so it is neither a promotion candidate nor half of an overlap); `lesson_purge_soon` is computed from
  the retention window only, and lists a lesson already hidden by its `expires_at` too, since the purge will delete it
  either way.
- **The purge** (`forget_expired`) keeps deleting short-term records past their retention window, and nothing else.
  Its `tier != LONG_TERM` condition already reads the stored tier (`core/services.py:1883`); after US1,
  `memory_is_expired` reads it too, so a long-term lesson is never deleted, and `expires_at` is not consulted.

### Promotion (US3; D5, D12, FR-010)

- `promote` of a lesson copies its `Lesson` (a new `created_at`), writes it long-term with `promoted_from`, and keeps
  `expires_at`. Promoting a lesson to another type, or another type to `lesson`, raises `ValueError` (D12).
- The candidates: accepted, live, short-term, unpromoted lessons with `confidence >=
  MEMKERNEL_LESSON_PROMOTE_MIN_CONFIDENCE` (P1), under `consolidate`'s `lesson_candidates` key.

### Retrieval and visibility (US4; FR-003, FR-011, FR-012)

- **`lesson_filter` as a store filter** (the spec's default). `SearchQuery` gains `lesson_filter`; `_build_where_filter`
  adds the equality conditions and `{"lesson_confidence": {"$gte": min}}`. `_metadata_matches`, which filters the
  sparse results the same way, supports equality, `$and` and `$or` only today, so it gains `$gte` and `$ne`. A
  candidate the filter leaves out never reaches the live filter, so it is not counted in `excluded` (FR-003). No
  window-widening cost arises.
- **`lesson_filter` implies `type="lesson"`:** the store filter adds `{"type": "lesson"}` with it, so results hold
  lessons only, and a `type` other than `lesson` beside it is refused (D10). `type="lesson"` alone returns lessons
  unfiltered.
- **A missing key:** ChromaDB leaves out a record without the key a `$gte` names (checked on chromadb 1.5.9: even
  `$gte 0.0` leaves it out, in `get` and `query`), and `_metadata_matches` does the
  same (an absent value fails the condition), so a lesson without `lesson_confidence` passes no confidence filter on
  either search path (SC-3); `$ne` is only used on `type`, which every record has. A test pins both paths on one
  store.
- **Leaving lessons out by default:** a `recall` with neither `type="lesson"` nor `lesson_filter` adds
  `{"type": {"$ne": "lesson"}}` to the store filter. The hook blocks' recalls go through this, so they never see a
  lesson.
- **Other surfaces** (each filters out `type == lesson` in Python):
  - `MemoryLifecycle._startup_context` (`list_memories`);
  - `consolidate`'s ordinary `candidates`, which are also `synthesize`'s input;
  - health's near-duplicate candidates;
  - `wiki_export`'s candidates, before they are counted, since an unmapped type is counted as `skipped` today
    (`wiki/sync.py:283`).
- **Results:** `ArtifactRef` gains `lesson: dict | None`, the lesson's fields, so a caller can read `confidence` and
  order by it; `get` returns the memory with its `lesson`. A result without a lesson omits the key: `recall`'s JSON
  (`mcp/tools/memory.py:155`) and `get`'s leave out `lesson` when it is None, so every non-lesson result is exactly
  what it is today (the owner, 2026-11-29; a test compares a non-lesson result's keys with today's). Nothing is quoted
  (FR-012); the README shows a harness quoting a lesson.

### Review chains and the lesson report (US5; FR-007, D12, FR-004, D9)

- **Target rules**, checked after dedup:
  - a lesson's `supersedes` must name a lesson, and a non-lesson's must not name one (D12);
    - the target must be live (not superseded and not withdrawn; an expired lesson is live), or `ValueError` names its
    successor (`superseded_by`);
  - a target with a live promoted copy is refused, naming the copy;
  - a target that is a promoted copy: after the write, its live source also gets `superseded_by` = the new record.
    The marker writes follow `_mark_superseded`'s order (the target's chunks, then the target, then the source), so a
    failure part-way is completed by a retry, as today.
- **`consolidate`'s lesson report:** computed only when asked for, by a new argument `lessons: bool = False` on the
  service method and on the MCP tool (the owner, 2026-11-29). The hooks never pass it: the four calls in
  `lifecycle.py` (`:162` session start, `:209` pre-compact, `:249` post-compact, `:274` session end) keep their
  arguments, so a hook's `consolidate` does no lesson work, adds no time, and returns no lesson key. With
  `lessons=True`, three keys, each listing only lessons the caller can see:
  - `lesson_candidates`: the promotion candidates above.
  - `lesson_overlaps` (FR-004): pairs of live lessons with the same `component` and the same `repo` (or both without
    one), whose content embeddings' cosine is at or above `MEMKERNEL_LESSON_OVERLAP_THRESHOLD` (P2). Pairs already
    linked by `supersedes` or `promoted_from` are left out. Each pair is reported once. A dense search with a `where`
    on `type` and `lesson_component`, as health's near-duplicate check does. The check is capped: it compares at most
    `MEMKERNEL_LESSON_OVERLAP_SCAN_LIMIT` lessons (default `200`, the most recently written), and the report says
    `lesson_overlaps_truncated: true` when the library holds more, so one call's cost stays bounded. Newest first
    means older pairs can go unreported in a large library; the flag tells the caller so.
  - `lesson_purge_soon` (D9): accepted, short-term, unpromoted lessons whose retention window ends within
    `MEMKERNEL_LESSON_PURGE_WARNING_DAYS` (P1), each with `purge_at` (UTC). The end is computed as the purge computes
    it: `effective_ttl_days` from the later of `timestamp` and `last_accessed`.

### Docs (US6; FR-008)

- `docs/schemas/lesson-v1.md`: schema version `1`, every field with its type, rule and default, and the storage keys;
  how a later version is added (D6).
- README:
  - an "Experience library (Harness²)" section: the `lesson` type, `retain`'s `lesson`, `recall`'s `lesson_filter`,
    review outcomes, promotion, expiry and the lesson report;
  - an example that quotes a returned lesson as data before prompting with it (FR-012);
  - the one-shared-library setup (D8);
  - the configuration rows for P1 and P2's settings, with `MEMKERNEL_LESSON_OVERLAP_THRESHOLD` marked uncalibrated
    (P2).
- `docs/architecture/memory-tiers.md` and ADR-007: `lesson` is the one type written in more than one tier (the
  mechanism itself is documented in PR 1).
- CHANGELOG under `[Unreleased]`.

## Files

PR 1 (US1) changes `memory/types.py`, `memory/lifecycle.py`, the decay call in `retrieval/search.py`, the tiers
document and ADR-007, and their tests; PR 2 (US2–US6) changes the rest.

| File | Change | Requirement |
|---|---|---|
| `src/memkernel/core/lessons.py` (new) | constants, `parse_lesson`, `parse_lesson_filter`, the identity hash | FR-001, FR-010, D10 |
| `src/memkernel/core/models.py` | `LESSON`, `TYPE_TIER`, `DEFAULT_IMPORTANCE`, `Lesson`, `LessonFilter`, `Memory.lesson`, `SearchQuery.lesson_filter`, `ArtifactRef.lesson` | FR-001, FR-003 |
| `src/memkernel/core/services.py` | `retain`'s lesson path (identity, target rules, tier, markers), `promote` (D12, long-term lookup), `recall`'s filter, `consolidate`'s lesson keys and exclusions, health's exclusion | FR-002–FR-011 |
| `src/memkernel/memory/types.py`, `memory/lifecycle.py` | retention and decay from the stored tier; `expires_at` | D9, D5 |
| `src/memkernel/retrieval/search.py` | `lesson_filter` and the default exclusion in the `where`; `$gte`/`$ne` in `_metadata_matches`; decay from `ref.tier` | FR-003, FR-011, D9 |
| `src/memkernel/storage/chroma.py` | the `lesson_` keys, load and save | FR-001, D7 |
| `src/memkernel/lifecycle.py` | `_startup_context` leaves lessons out | FR-011 |
| `src/memkernel/wiki/sync.py` | export candidates leave lessons out before counting | FR-011 |
| `src/memkernel/mcp/tools/memory.py` | `retain`'s `lesson`, `recall`'s `lesson_filter`, docstrings | D3 |
| `src/memkernel/config.py` | P1 and P2's settings | D5, D9, FR-004 |
| `docs/schemas/lesson-v1.md` (new), `docs/architecture/memory-tiers.md`, `docs/adr/ADR-007-tiered-memory.md` | schema; tiers | FR-008, D9 |
| `README.md`, `CHANGELOG.md` | section, example, settings; `[Unreleased]` | FR-008 |
| `tests/unit/test_lessons.py` (new), `tests/e2e/test_mcp_roundtrip.py` | below | SC-1–SC-13 |

## Tests

`tests/unit/test_lessons.py`, one block per success criterion:
- the record and defaults (SC-1);
- replacement and review outcomes, including a retried one (SC-2);
- the filter, including a lesson without a confidence (SC-3); and, on one store with lessons and other records,
  that dense and sparse search keep exactly the same records for each `lesson_filter` and for the default exclusion
  (P3);
- overlaps (SC-4);
- candidates, expiry and receipts, plus the context diff's `missing` through `eval/context-diff/diff.py` on an
  in-memory store (SC-5);
- the byte-for-byte evidence cases: commas, quotes, non-ASCII, long strings, empty and absent (SC-6);
- the caller's claims (SC-8);
- identity, including re-recording after promotion, a retried promotion, and the chain rules (SC-9);
- every surface FR-011 names, with a promoted lesson (SC-10);
- the store filter returning `top_k` when non-matching lessons rank above, and the UTC cases (SC-11);
- tiers, including a non-lesson record unchanged and the purge-soon list (SC-12);
- each D10 rule, D11's expire path and D12's crossings (SC-13).

`tests/e2e/test_mcp_roundtrip.py`: a lesson through MCP `retain` and `recall` with `lesson_filter`, and the pinned
tool set unchanged (SC-7). Existing tests that pin retention and decay by type keep passing unchanged, which is the
check that no other record changes. PR 1 adds tests that a record's stored tier, not its type, decides its retention
and decay; that no write path changes the tier a record is written in; that a short-term record of a type with no
retention setting never expires by tier and decays as short-term; and that a record with no stored tier (a store from
before 0.2) keeps its type's retention and decay, through the loader's fallback (`storage/chroma.py:177`) (the owner,
2026-11-29).

The `expires_at` tests also pin the caller table: a short-term lesson past its `expires_at` but inside its retention
window is not deleted by the purge and not listed by health as "expired, not yet purged", is left out of `recall` and
counted as `expired`, is `missing` in the context diff, and is still returned by `get`; and `checkpoints_newest_first`
never returns a lesson, expired or not. Further PR 2 tests: each hook's `consolidate` (session start, pre-compact,
post-compact, session end) runs no lesson query and returns no lesson key, checked by spying on the lesson report and
on the store's searches; the overlap check stops at its cap and says so; a retry of an expired lesson dedups into it
and it can be superseded; and a non-lesson `recall` or `get` result has no `lesson` key.

## Plan decisions (P1–P6, answered by the owner, 2026-11-29)

- **P1 Settings and defaults.** `MEMKERNEL_LESSON_TTL_DAYS = 90` (an accepted lesson's retention window),
  `MEMKERNEL_LESSON_PURGE_WARNING_DAYS = 14`, `MEMKERNEL_LESSON_PROMOTE_MIN_CONFIDENCE = 0.8`. Each is documented in
  the README table. The overlap check's cap, `MEMKERNEL_LESSON_OVERLAP_SCAN_LIMIT = 200`, is added with the owner's
  instruction to cap it (2026-11-29); the value is the plan's.
- **P2 The overlap threshold.** A separate `MEMKERNEL_LESSON_OVERLAP_THRESHOLD`, default `0.61`, documented as
  uncalibrated: the value is the supersede-suggestion threshold's, which was calibrated on decisions and other
  long-term memories, not on proposed edits.
- **P3 Where `lesson_filter` is applied.** A store filter, with a test that dense and sparse search filter
  identically.
- **P4 A reviewer field.** An optional `reviewed_by` (free text) in the `lesson` object, part of the identity: the same
  lesson recorded by two reviewers is two records, each a claim of its own. It is a caller's claim, added to FR-009
  (the spec is amended to say so): memkernel never checks who the reviewer is.
- **P5 The schema document.** `docs/schemas/lesson-v1.md`, a markdown table per version.
- **P6 Two build PRs.** The tier mechanism (US1) as its own PR first; the rest (US2–US6) after it merges.

## Risks

- **Every recall's `where` changes.** A plain recall now carries `{"type": {"$ne": "lesson"}}`. The sparse side's
  `_metadata_matches` must support it exactly, or BM25 results would drop or keep the wrong records; a test pins both
  sides on one store.
- **The tier change touches retention for every record.** The tier defaults to the type's, and the existing tests
  pin today's behaviour.
- **Tool argument shape.** `lesson` and `lesson_filter` are JSON objects in the MCP schema. A harness that sends a
  string gets a clear error, and the README shows the object form.
