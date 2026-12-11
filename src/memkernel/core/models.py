# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Domain models for MemKernel.

Memory is organised in three tiers (see docs/architecture/memory-tiers.md):

* ``working``    — the agent's scratchpad for the current task. Session-scoped,
                   expires within hours. Cognitive analogue: working memory.
* ``short_term`` — episodic memory: what happened, what was observed. Subject
                   to decay; frequently recalled items survive longer.
* ``long_term``  — semantic and procedural memory: decisions, conventions,
                   facts, procedures, code understanding. Never expires; curated
                   through consolidation and (optionally) an LLM wiki.

A :class:`MemoryType` is written in one tier (``TYPE_TIER``), so callers only choose a type; the tier, default
importance and decay policy follow. ``lesson`` is the one type written in either of two tiers, by its decision
(memkernel-0-19-experience-library D9); a record's stored tier drives its retention and decay.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class MemoryTier(StrEnum):
    """Lifecycle tier of a memory. Drives decay policy and recall weighting."""

    WORKING = "working"
    SHORT_TERM = "short_term"
    LONG_TERM = "long_term"


class MemoryType(StrEnum):
    """Classification of stored memories. Determines tier, importance and TTL policy."""

    # Long-term, semantic
    DECISION = "decision"
    CONVENTION = "convention"
    FACT = "fact"
    CODE = "code"
    # Long-term, procedural
    PROCEDURE = "procedure"
    # Long-term, a large artefact whose body lives in the document store (ADR-009)
    DOCUMENT = "document"
    # Short-term, episodic
    EPISODE = "episode"
    OBSERVATION = "observation"
    # Working memory
    TASK = "task"
    # A Harness² lesson (memkernel-0-19-experience-library): written short-term or long-term, by its decision (D9)
    LESSON = "lesson"


TYPE_TIER: dict[MemoryType, MemoryTier] = {
    MemoryType.DECISION: MemoryTier.LONG_TERM,
    MemoryType.CONVENTION: MemoryTier.LONG_TERM,
    MemoryType.FACT: MemoryTier.LONG_TERM,
    MemoryType.CODE: MemoryTier.LONG_TERM,
    MemoryType.PROCEDURE: MemoryTier.LONG_TERM,
    MemoryType.DOCUMENT: MemoryTier.LONG_TERM,
    MemoryType.EPISODE: MemoryTier.SHORT_TERM,
    MemoryType.OBSERVATION: MemoryTier.SHORT_TERM,
    MemoryType.TASK: MemoryTier.WORKING,
    MemoryType.LESSON: MemoryTier.SHORT_TERM,  # an accepted lesson's tier; D9 decides the others'
}

# Default importance (0..1) when the caller does not supply one.
# Mirrors the "importance" axis of Generative Agents (Park et al., 2023):
# durable, high-consequence knowledge scores high; raw observations score low.
DEFAULT_IMPORTANCE: dict[MemoryType, float] = {
    MemoryType.DECISION: 0.9,
    MemoryType.CONVENTION: 0.9,
    MemoryType.PROCEDURE: 0.8,
    MemoryType.FACT: 0.7,
    MemoryType.LESSON: 0.7,
    MemoryType.CODE: 0.6,
    MemoryType.DOCUMENT: 0.6,
    MemoryType.TASK: 0.5,
    MemoryType.EPISODE: 0.4,
    MemoryType.OBSERVATION: 0.3,
}


# Tags that mark the records a document store keeps beside the memkernel summary
# record: the canonical body and its indexed chunks. Both are hidden from
# top-level recall / list results; a chunk hit resolves to the document summary.
DOCUMENT_BODY_TAG = "document_body"
DOCUMENT_CHUNK_TAG = "document_chunk"
# Boolean metadata key set on body/chunk records so search can exempt them
# from owner-specific filters (session, type, tier, checkpoint): one body may
# be owned by several summaries in different sessions, so the filters are
# applied to the owning summary a hit resolves to, not to the shared part.
DOCUMENT_PART_KEY = "document_part"

# Reasoning modes accepted by ask(): RLM Studio's Direct / RAG / RLM / auto
# selection, passed through to the ReasonerPort unchanged (ADR-009).
ASK_MODES: tuple[str, ...] = ("direct", "rag", "rlm", "auto")
DEFAULT_ASK_MODE = "auto"

# Chunk records of a `code` memory (0.4): owner-specific index entries, never
# deduplicated by content, tagged and linked to their canonical record.
CODE_CHUNK_TAG = "code_chunk"
CODE_CHUNK_KEY = "code_chunk"  # boolean metadata so adapters can skip chunk records
PARENT_REF_KEY = "parent_ref"
# Durable liveness marker (0.4): set on a record that another record replaced.
SUPERSEDED_BY_KEY = "superseded_by"
# Durable liveness marker (0.7, memkernel-0-7 D1): set on a record taken out of the current answers with no
# replacing record (a deleted, deprecated or superseded wiki page); the reason and the time it happened.
WITHDRAWN_REASON_KEY = "withdrawn_reason"
WITHDRAWN_AT_KEY = "withdrawn_at"
WITHDRAWN_DELETED = "deleted"
WITHDRAWN_DEPRECATED = "deprecated"
WITHDRAWN_SUPERSEDED = "superseded"
WITHDRAWN_REASONS = frozenset({WITHDRAWN_DELETED, WITHDRAWN_DEPRECATED, WITHDRAWN_SUPERSEDED})
# Revalidation flags (0.4).
NEEDS_REVIEW_KEY = "needs_review"
REVIEW_REASON_KEY = "review_reason"
REVIEW_REASON_CHANGED = "changed"
REVIEW_REASON_MISSING = "missing"
# The content hash of a decision's ``source`` file when the decision was created (memkernel-0-10-decision-revalidation
# FR-001); absent, so empty, on older records and on decisions whose source was not a readable project file.
SOURCE_HASH_KEY = "source_hash"
# Correlation (memkernel-0-15-harness-foundations FR-002, A1, A2, A7): the run that created a record, set on new records
# only; absent, so empty, on older records. Run, agent and task ids are caller text of at most ID_MAX_CHARS.
RUN_ID_KEY = "run_id"
ID_MAX_CHARS = 128
# Content hashing schemes (memkernel-0-17-supersede-and-canonical-hash D5, D6): a record states the scheme that made
# its content_hash and source_hash under HASH_SCHEME_KEY; a record without it is HASH_SCHEME_RAW (every record written
# by memkernel 0.9.0 and earlier). New records use HASH_SCHEME_CANONICAL.
HASH_SCHEME_KEY = "hash_scheme"
HASH_SCHEME_RAW = "sha256-raw"
HASH_SCHEME_CANONICAL = "sha256-canonical-v1"
# Supersede suggestions at retain (memkernel-0-17 FR-001, D2): which new records get them, how many nearest records the
# search asks for before filtering, and how many it returns.
SUGGEST_TYPES = frozenset({"decision", "convention", "fact", "procedure"})
SUGGEST_FETCH = 20
SUGGEST_MAX = 3
# Why the live filter dropped a candidate, as a recall receipt counts it (A3, A4, B10); withdrawn counts as superseded.
# Each candidate counts once, under the first reason that applies, in this order.
EXCLUDED_OUT_OF_SCOPE = "out_of_scope"
EXCLUDED_SUPERSEDED = "superseded"
EXCLUDED_FLAGGED = "flagged"
EXCLUDED_EXPIRED = "expired"
EXCLUDED_CAPPED = "capped"  # the limit of captured records per session in one result
# memkernel-0-18 FR-003: an ancestor (promoted source, or a wiki page's source) of a memory the result shows
EXCLUDED_COLLAPSED = "collapsed"
EXCLUSION_REASONS = (
    EXCLUDED_OUT_OF_SCOPE,
    EXCLUDED_SUPERSEDED,
    EXCLUDED_FLAGGED,
    EXCLUDED_EXPIRED,
    EXCLUDED_CAPPED,
    EXCLUDED_COLLAPSED,
)
# Why an empty recall is empty (FR-005, B11).
EMPTY_NO_MATCH = "no_match"
EMPTY_OUT_OF_SCOPE = "out_of_scope"
EMPTY_EXCLUDED = "excluded"
# Scope (memkernel-0-15-harness-foundations FR-001, H2): who may read a record. Stored as SCOPE_KEY only when not
# SCOPE_PROJECT; a record without the key (an older store) is SCOPE_PROJECT (B6). retain's scope argument names the
# caller's own agent or task (B1).
SCOPE_KEY = "scope"
SCOPE_PROJECT = "project"
SCOPE_AGENT = "agent"
SCOPE_TASK = "task"
AGENT_SCOPE_PREFIX = "agent:"
TASK_SCOPE_PREFIX = "task:"
# Wiki-import tags (memkernel-0-6, memkernel-0-7-wiki-scope): what the wiki import writes on a memory. The two
# identity tags name the wiki a memory belongs to; only the import sets them (S8).
WIKI_TAG = "wiki"
WIKI_PAGE_TAG = "page:"
WIKI_PAGE_TYPE_TAG = "page_type:"
PAGE_KEY_TAG = "page_key:"
PAGE_SHA_TAG = "page_sha:"
WIKI_PATH_TAG = "wiki-path:"
WIKI_ID_TAG = "wiki-id:"
WIKI_IDENTITY_TAGS = (WIKI_PATH_TAG, WIKI_ID_TAG)
# memkernel-0-18 FR-002: a wiki page's memory names the memory the page was exported from; only the import writes it
WIKI_SOURCE_TAG = "wiki-source:"
WIKI_IMPORT_TAG_PREFIXES = (
    WIKI_PAGE_TAG,
    WIKI_PAGE_TYPE_TAG,
    PAGE_KEY_TAG,
    PAGE_SHA_TAG,
    *WIKI_IDENTITY_TAGS,
    WIKI_SOURCE_TAG,
)
IMPORT_ONLY_TAGS = (*WIKI_IDENTITY_TAGS, WIKI_SOURCE_TAG)  # retain refuses them from any caller
# Captured records (memkernel-0-12-capture-core FR-003): what capture writes on each record, and its source. Their
# key is (session, call, extractor); the version is a tag only (D1).
CAPTURE_SOURCE = "capture"
CAPTURE_ORIGIN_TAG = "origin:capture"
CAPTURE_SESSION_TAG = "origin-session:"
CAPTURE_CALL_TAG = "origin-call:"
CAPTURE_EXTRACTOR_TAG = "origin-extractor:"
CAPTURE_VERSION_TAG = "origin-version:"
# memkernel-0-14-capture-signals: the owner-answer extractor's name, how many of its records may be promotion
# candidates (D6), and how many captured records from one origin session one recall result may hold (D7). Kept here,
# not in capture.py, because MemoryService (core) applies them and core imports no adapter module.
CAPTURE_EXTRACTOR_OWNER_ANSWER = "owner-answer"
CAPTURE_ANSWER_CANDIDATES = 2
CAPTURE_RECALL_PER_SESSION = 3
# Store locks (memkernel-0-7-store-locks L2): the names a caller may take with ``VectorStorePort.exclusive``.
STORE_LOCK_WIKI_IMPORT = "wiki-import"
STORE_LOCK_TAGS = "tags"  # held by ``merge_tags``, the only writer of a record's tags
STORE_LOCK_NAMES = frozenset({STORE_LOCK_WIKI_IMPORT, STORE_LOCK_TAGS})


def tier_of(memory_type: MemoryType) -> MemoryTier:
    """Return the tier a memory type belongs to."""
    return TYPE_TIER[memory_type]


# Type values of the long-term tier: the health pass filters neighbours on
# these, never on the `tier` key, which records written before 0.2 lack.
LONG_TERM_TYPE_VALUES: tuple[str, ...] = tuple(t.value for t, tier in TYPE_TIER.items() if tier == MemoryTier.LONG_TERM)

# Health report categories (0.4), in report order.
HEALTH_ORPHANS = "orphans"
HEALTH_DANGLING_LINKS = "dangling_links"
HEALTH_UNMARKED_SUPERSESSIONS = "unmarked_supersessions"
HEALTH_STALE_SOURCES = "stale_sources"
HEALTH_NEEDS_REVIEW = "needs_review"
HEALTH_EXPIRED_PRESENT = "expired_present"
HEALTH_NEAR_DUPLICATES = "near_duplicates"
HEALTH_CATEGORIES: tuple[str, ...] = (
    HEALTH_ORPHANS,
    HEALTH_DANGLING_LINKS,
    HEALTH_UNMARKED_SUPERSESSIONS,
    HEALTH_STALE_SOURCES,
    HEALTH_NEEDS_REVIEW,
    HEALTH_EXPIRED_PRESENT,
    HEALTH_NEAR_DUPLICATES,
)


class Lesson(BaseModel):
    """A Harness² lesson's fields (memkernel-0-19-experience-library FR-001): schema only.

    ``core.lessons.parse_lesson`` checks a caller's object (D10); every field loads with a default from a store, so an
    absent text field is empty, an absent confidence or expiry None and an absent list or map empty. ``expires_at``
    and ``created_at`` are UTC; ``created_at`` is memkernel's, set when the record is first written.
    """

    component: str = ""
    task_type: str = ""
    repo: str = ""
    decision: str = ""
    applicability: str = ""
    confidence: float | None = None
    expires_at: datetime | None = None
    task_ref: str = ""
    evidence: list[str] = []
    evidence_schemas: dict[str, str] = {}
    schema_version: str = ""
    reviewed_by: str = ""
    created_at: datetime | None = None


class LessonFilter(BaseModel):
    """``recall``'s ``lesson_filter`` (FR-003): each set field must match exactly; ``min_confidence`` is inclusive."""

    component: str | None = None
    task_type: str | None = None
    repo: str | None = None
    decision: str | None = None
    applicability: str | None = None
    min_confidence: float | None = None


class Memory(BaseModel):
    """A stored unit of knowledge with full content and metadata."""

    ref_id: str
    content: str
    type: MemoryType
    project_id: str
    session_id: str
    timestamp: datetime
    source: str = ""
    content_hash: str
    token_count: int
    checkpoint: bool = False
    chunk_refs: list[str] = []
    # Tiered-memory metadata (all optional for backward compatibility with
    # records written by memkernel 0.1.x, which carry none of these).
    tier: MemoryTier = MemoryTier.LONG_TERM
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    access_count: int = 0
    last_accessed: datetime | None = None
    tags: list[str] = []
    supersedes: str | None = None
    promoted_from: str | None = None
    # Set on a ``document`` summary record and on the body/chunk records the
    # document store keeps for it (ADR-009).
    document_id: str | None = None
    # 0.4: durable marker on a replaced record; owner link on a code chunk
    # record; revalidation flags. All load with defaults from older stores.
    superseded_by: str | None = None
    parent_ref: str | None = None
    needs_review: bool = False
    review_reason: str = ""
    source_hash: str = ""  # decisions only (memkernel-0-10-decision-revalidation FR-001)
    # 0.7: withdrawn without a replacement (memkernel-0-7 FR-001); absent, so live, in older stores.
    withdrawn_reason: str | None = None
    withdrawn_at: datetime | None = None
    run_id: str = ""  # memkernel-0-15-harness-foundations A2: the run that created the record
    scope: str = SCOPE_PROJECT  # memkernel-0-15-harness-foundations B6: absent in older stores, so project
    hash_scheme: str = HASH_SCHEME_RAW  # memkernel-0-17 D6: absent in older stores, so raw
    lesson: Lesson | None = None  # memkernel-0-19-experience-library FR-001: set only on a `lesson` record

    def retired(self) -> bool:
        """True for history: superseded by another record or withdrawn (memkernel-0-7 FR-002)."""
        return self.superseded_by is not None or self.withdrawn_reason is not None

    @property
    def wiki_source(self) -> str | None:
        """The memory this wiki page's memory was exported from (memkernel-0-18 FR-002), or None."""
        return next((tag[len(WIKI_SOURCE_TAG) :] for tag in self.tags if tag.startswith(WIKI_SOURCE_TAG)), None)

    def ancestor_links(self) -> list[str]:
        """The records this one descends from, one link each: its promoted source and its wiki page source."""
        return [ref for ref in (self.promoted_from, self.wiki_source) if ref]


class HealthItem(BaseModel):
    """One finding of the store health pass.

    For ``near_duplicates`` an item is one pair: ``ref_id`` is the
    lexicographically smaller id and ``detail`` is ``"~ <other id> (cosine x)"``;
    neither side is "the original".
    """

    ref_id: str
    detail: str


class HealthReport(BaseModel):
    """Read-only store health report: per category, every finding counted and up to a bounded number listed."""

    full: bool = True
    counts: dict[str, int] = {}
    orphans: list[HealthItem] = []
    dangling_links: list[HealthItem] = []
    unmarked_supersessions: list[HealthItem] = []
    stale_sources: list[HealthItem] = []
    needs_review: list[HealthItem] = []
    expired_present: list[HealthItem] = []
    near_duplicates: list[HealthItem] = []

    @property
    def summary(self) -> dict[str, int]:
        """``{category: count}`` — the counts-only view used by the status resource and consolidate reports."""
        return dict(self.counts)


class ReasonerError(RuntimeError):
    """A ReasonerPort implementation ran but did not produce an answer (provider error, timeout, budget)."""


class AmbiguousDedupError(ValueError):
    """Two or more live records qualify as one retain's dedup hit (memkernel-0-7-wiki-scope S2): none is chosen."""

    def __init__(self, ref_ids: list[str]) -> None:
        super().__init__(f"several records qualify as the dedup hit: {', '.join(ref_ids)}")
        self.ref_ids = ref_ids


def has_wiki_identity(tags: list[str]) -> bool:
    """Whether a memory carries a wiki identity tag (``wiki-path:`` or ``wiki-id:``)."""
    return any(tag.startswith(WIKI_IDENTITY_TAGS) for tag in tags)


class TranscriptTooLargeError(OSError):
    """A transcript is larger than the reader was allowed to read (memkernel-0-12-capture-core FR-008)."""


class LockReentryError(RuntimeError):
    """A thread took a store lock it already holds (memkernel-0-7-store-locks L2): store locks are not re-entrant."""


class Answer(BaseModel):
    """Result of ``ask``: the answer text, the reasoning mode actually used, and provenance."""

    answer: str
    mode: str
    citations: list[str] = []
    usage: dict[str, float | int] = {}


class ArtifactRef(BaseModel):
    """Lightweight reference returned by recall — no full content.

    Matches spec FR-003: ref_id, preview, score, token_count, type, timestamp.
    No checkpoint field — checkpoint filtering is query-side via checkpoint_only param.
    ``tier`` and ``importance`` are included so the caller can see why a result
    ranked where it did without a second round trip.
    """

    ref_id: str
    preview: str
    score: float
    token_count: int
    type: MemoryType
    timestamp: datetime
    tier: MemoryTier = MemoryTier.LONG_TERM
    importance: float = 0.5
    # memkernel-0-10-decision-revalidation FR-004: a flagged decision is returned with its flag and reason.
    needs_review: bool = False
    review_reason: str = ""
    # memkernel-0-19-experience-library FR-003: a lesson's fields, so a caller can read and order by its confidence;
    # None for every other record, and then left out of the MCP result
    lesson: Lesson | None = None


class SupersedeSuggestion(BaseModel):
    """A live record a new one could supersede (memkernel-0-17 FR-001): its id, the cosine similarity of the two
    embeddings, and a preview made as ``recall``'s is."""

    ref_id: str
    similarity: float
    preview: str


class RecallReceipt(BaseModel):
    """What one recall returned and left out (memkernel-0-15-harness-foundations FR-003, A3, A4), filled in by
    ``MemoryService.recall`` when the caller passes one.

    ``memories`` holds the returned records in result order. ``excluded`` counts, by reason, the candidates the
    search's last window returned and the live filter dropped; None for ``order="newest"``, which selects by metadata.
    """

    memories: list[Memory] = []
    excluded: dict[str, int] | None = None
    empty_reason: str | None = None  # B11: set only when nothing was returned
    # memkernel-0-18 FR-003: each hidden candidate as {"ref_id", "by", "path"}, in the order hidden; [] when none
    collapsed: list[dict[str, Any]] = []


@dataclass(frozen=True)
class Caller:
    """Who reads or writes (memkernel-0-15-harness-foundations FR-001, B1–B7): the harness's agent and task ids.

    A caller sees ``project`` records and the records of its own agent and task; ``everyone`` (store maintenance and
    the operator, B7, B8) sees every record. Scope is a convention between cooperating callers, not access control.
    """

    agent_id: str = ""
    task_id: str = ""
    everyone: bool = False

    def visible(self, scope: str) -> bool:
        """True when this caller may read a record of ``scope`` (B5's one predicate)."""
        return (
            self.everyone
            or scope == SCOPE_PROJECT
            or (bool(self.agent_id) and scope == f"{AGENT_SCOPE_PREFIX}{self.agent_id}")
            or (bool(self.task_id) and scope == f"{TASK_SCOPE_PREFIX}{self.task_id}")
        )

    def can_see(self, memory: Memory) -> bool:
        return self.visible(memory.scope)

    @property
    def effective_scope(self) -> str:
        """Where this caller's automatic and implicit checkpoints go, and the only scope its latest-checkpoint
        recovery reads (B4): its task, otherwise its agent, otherwise ``project``."""
        if self.task_id:
            return f"{TASK_SCOPE_PREFIX}{self.task_id}"
        if self.agent_id:
            return f"{AGENT_SCOPE_PREFIX}{self.agent_id}"
        return SCOPE_PROJECT

    def resolve(self, scope: str) -> str:
        """The stored scope for ``retain``'s or ``promote``'s ``scope`` argument (B1): ``project``, ``agent`` or
        ``task`` (the caller's own id), or the caller's own stored ``agent:<id>``/``task:<id>``. Anything else, or
        ``agent``/``task`` without that id, raises ``ValueError``."""
        own = {
            SCOPE_PROJECT: SCOPE_PROJECT,
            **({SCOPE_AGENT: f"{AGENT_SCOPE_PREFIX}{self.agent_id}"} if self.agent_id else {}),
            **({SCOPE_TASK: f"{TASK_SCOPE_PREFIX}{self.task_id}"} if self.task_id else {}),
        }
        if scope in own:
            return own[scope]
        if scope in own.values():
            return scope
        if scope in (SCOPE_AGENT, SCOPE_TASK):
            raise ValueError(f"scope={scope!r} needs the caller's {scope}_id")
        raise ValueError(f"scope must be {SCOPE_PROJECT!r}, {SCOPE_AGENT!r} or {SCOPE_TASK!r}, got {scope!r}")


EVERYONE = Caller(everyone=True)


def check_id(name: str, value: str) -> str:
    """``value`` if it is a valid run, agent or task id (at most ID_MAX_CHARS); else ValueError naming the limit."""
    if len(value) > ID_MAX_CHARS:
        raise ValueError(f"{name} is {len(value)} characters; the limit is {ID_MAX_CHARS}")
    return value


class SearchResult(BaseModel):
    """Internal pre-fusion search result from a single source."""

    ref_id: str
    score: float
    rank: int


class SearchQuery(BaseModel):
    """Internal query representation for HybridSearchService."""

    query_text: str
    type_filter: MemoryType | None = None
    tier_filter: MemoryTier | None = None
    session_id_filter: str | None = None
    checkpoint_only: bool = False
    top_k: int = 5
    # memkernel-0-19-experience-library FR-003, FR-011: lessons matching it only; with neither it nor a type, no lesson
    lesson_filter: LessonFilter | None = None


class ToolStep(BaseModel):
    """One tool call in a coding session's transcript, with its result (memkernel-0-12-capture-core FR-004).

    ``uuid`` is the transcript entry holding the result; several results can share it, ``tool_use_id`` cannot (R2).
    ``agent_id`` is empty on the main thread; a subagent's steps carry ``sidechain`` and its id (R12, R15).
    """

    uuid: str = ""
    tool_use_id: str
    time: datetime
    tool: str
    command: str = ""
    file_path: str = ""
    query: str = ""
    has_result: bool = False
    is_error: bool = False
    denied: bool = False
    result: str = ""
    sidechain: bool = False
    agent_id: str = ""
    # memkernel-0-14-capture-signals FR-001, FR-003: the call's whole input (an MCP tool's method, owner, repo,
    # PR number), and an AskUserQuestion call's structured questions and answers (question text → answer).
    tool_input: dict[str, Any] = {}
    questions: list[dict[str, Any]] = []
    answers: dict[str, str] = {}


class TranscriptSession(BaseModel):
    """One session read from a transcript: its window and its tool steps in order."""

    session_id: str
    start: datetime
    end: datetime
    steps: list[ToolStep] = []
