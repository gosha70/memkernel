# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Harness² lessons (memkernel-0-19-experience-library): the record, its rules and its identity (plan US2)."""

from __future__ import annotations

import importlib.util
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import chromadb
import pytest

from memkernel.config import MemKernelSettings
from memkernel.core.lessons import (
    LESSON_CONFIDENCE_KEY,
    LESSON_CREATED_AT_KEY,
    LESSON_EVIDENCE_KEY,
    LESSON_EXPIRES_AT_KEY,
    LESSON_IDENTITY_KEY,
    lesson_from_metadata,
    parse_lesson,
    parse_lesson_filter,
)
from memkernel.core.models import (
    EXCLUDED_EXPIRED,
    Caller,
    LessonFilter,
    MemoryTier,
    MemoryType,
    RecallReceipt,
    SearchQuery,
    SupersedeSuggestion,
)
from memkernel.factory import build_service
from memkernel.lifecycle import MemoryLifecycle
from memkernel.retrieval.search import _build_where_filter, _metadata_matches
from memkernel.wiki.sync import WikiExporter
from tests.conftest import MockEmbedding
from tests.unit.test_documents import _build as _build_with_documents
from tests.unit.test_documents import _long_document

if TYPE_CHECKING:
    from memkernel.core.services import MemoryService

pytestmark = pytest.mark.unit

CONTENT = "Add a guardrail that refuses edits to generated files."


def _service(**overrides: Any) -> MemoryService:
    settings = MemKernelSettings(project_id=f"lessons-{uuid.uuid4().hex[:8]}", chroma_persist_path="", **overrides)
    return build_service(settings, embedding=MockEmbedding(), chroma_client=chromadb.EphemeralClient())


def _lesson(**overrides: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "component": "guardrail",
        "decision": "accepted",
        "applicability": "general",
        "schema_version": "1",
    }
    fields.update(overrides)
    return fields


def _full_lesson() -> dict[str, Any]:
    return _lesson(
        task_type="refactor",
        repo="gosha70/memkernel",
        applicability="repo",
        confidence=0.85,
        expires_at="2027-03-01T12:00:00+02:00",
        task_ref="task-42",
        evidence=["trace:run-7/step-3", "contrast:report-12"],
        evidence_schemas={"haa-trace": "2", "contrast-report": "1"},
        reviewed_by="a reviewer",
    )


# --- SC-1: the record and its defaults ---


def test_a_lesson_with_every_field_reads_back_with_the_same_values() -> None:
    svc = _service()
    before = datetime.now(UTC)
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=_full_lesson())
    memory = svc.get(ref, touch=False)
    assert memory is not None and memory.lesson is not None
    lesson = memory.lesson
    assert memory.content == CONTENT
    assert memory.type == MemoryType.LESSON
    assert lesson.component == "guardrail"
    assert lesson.task_type == "refactor"
    assert lesson.repo == "gosha70/memkernel"
    assert lesson.decision == "accepted"
    assert lesson.applicability == "repo"
    assert lesson.confidence == 0.85
    assert lesson.expires_at == datetime(2027, 3, 1, 10, 0, tzinfo=UTC)
    assert lesson.task_ref == "task-42"
    assert lesson.evidence == ["trace:run-7/step-3", "contrast:report-12"]
    assert lesson.evidence_schemas == {"haa-trace": "2", "contrast-report": "1"}
    assert lesson.schema_version == "1"
    assert lesson.reviewed_by == "a reviewer"
    assert lesson.created_at is not None and lesson.created_at >= before


def test_created_at_is_set_once_and_a_retry_does_not_change_it() -> None:
    svc = _service()
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    first = svc.get(ref, touch=False)
    assert first is not None and first.lesson is not None
    assert svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson()) == ref
    again = svc.get(ref, touch=False)
    assert again is not None and again.lesson is not None
    assert again.lesson.created_at == first.lesson.created_at
    assert again.timestamp >= first.timestamp  # the retry refreshes the record as any dedup hit does


def test_a_lesson_record_without_lesson_keys_loads_with_defaults() -> None:
    lesson = lesson_from_metadata({"type": "lesson"})
    assert lesson.component == lesson.repo == lesson.task_type == lesson.task_ref == lesson.reviewed_by == ""
    assert lesson.confidence is None and lesson.expires_at is None and lesson.created_at is None
    assert lesson.evidence == [] and lesson.evidence_schemas == {}


def test_a_damaged_evidence_value_loads_empty() -> None:
    assert lesson_from_metadata({LESSON_EVIDENCE_KEY: "not json"}).evidence == []
    assert lesson_from_metadata({LESSON_EVIDENCE_KEY: '{"a": "b"}'}).evidence == []


@pytest.mark.parametrize(
    "meta",
    [
        {LESSON_CONFIDENCE_KEY: "abc"},
        {LESSON_CONFIDENCE_KEY: "nan"},
        {LESSON_EXPIRES_AT_KEY: "not-a-date"},
        {LESSON_CREATED_AT_KEY: "yesterday"},
    ],
)
def test_a_damaged_scalar_loads_as_none(meta: dict[str, Any]) -> None:
    lesson = lesson_from_metadata(meta)
    assert lesson.confidence is None and lesson.expires_at is None and lesson.created_at is None


def test_a_stored_time_without_a_time_zone_is_read_as_utc() -> None:
    lesson = lesson_from_metadata({LESSON_EXPIRES_AT_KEY: "2027-01-01T00:00:00"})
    assert lesson.expires_at == datetime(2027, 1, 1, tzinfo=UTC)


def test_records_that_are_not_lessons_carry_no_lesson_and_no_lesson_keys() -> None:
    svc = _service()
    ref = svc.retain("We use PostgreSQL.", MemoryType.DECISION)
    memory = svc.get(ref, touch=False)
    assert memory is not None and memory.lesson is None
    raw = svc._vector_store._collection.get(ids=[ref], include=["metadatas"])["metadatas"]  # type: ignore[attr-defined]
    assert raw is not None and not [key for key in raw[0] if key.startswith("lesson_")]


def test_an_absent_confidence_writes_no_key() -> None:
    svc = _service()
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    raw = svc._vector_store._collection.get(ids=[ref], include=["metadatas"])["metadatas"]  # type: ignore[attr-defined]
    assert raw is not None and LESSON_CONFIDENCE_KEY not in raw[0] and LESSON_IDENTITY_KEY in raw[0]


# --- SC-6: evidence comes back byte for byte ---


@pytest.mark.parametrize(
    "evidence",
    [
        ["a,b", "c,,d", ","],
        ['say "hi"', "it's", "\\back\\slash"],
        ["ünïcödé", "日本語", "emoji 🚀"],
        ["x" * 5000],
        [],
        ["", " leading and trailing "],
    ],
)
def test_evidence_and_schema_versions_come_back_byte_for_byte(evidence: list[str]) -> None:
    svc = _service()
    schemas = {"trace, v": '"2"', "ü": ""}
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(evidence=evidence, evidence_schemas=schemas))
    memory = svc.get(ref, touch=False)
    assert memory is not None and memory.lesson is not None
    assert memory.lesson.evidence == evidence
    assert memory.lesson.evidence_schemas == schemas


# --- SC-11 (FR-001): expires_at in UTC ---


def test_expires_at_with_an_offset_is_stored_in_utc() -> None:
    lesson = parse_lesson(_lesson(expires_at="2027-01-01T00:30:00-05:00"))
    assert lesson.expires_at == datetime(2027, 1, 1, 5, 30, tzinfo=UTC)
    assert parse_lesson(_lesson(expires_at="2027-01-01T00:00:00Z")).expires_at == datetime(2027, 1, 1, tzinfo=UTC)


def test_expires_at_in_the_past_is_accepted() -> None:
    past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    assert parse_lesson(_lesson(expires_at=past)).expires_at is not None


# --- SC-13 (D10): each rule refuses the lesson and writes nothing ---


@pytest.mark.parametrize(
    ("lesson", "message"),
    [
        ("not an object", "must be an object"),
        (_lesson(scope="general"), "unknown keys"),
        (_lesson(created_at="2026-01-01T00:00:00Z"), "created_at is set by memkernel"),
        ({k: v for k, v in _lesson().items() if k != "decision"}, "decision is required"),
        (_lesson(decision="approved"), "is not one of"),
        ({k: v for k, v in _lesson().items() if k != "component"}, "component is required"),
        (_lesson(component="  "), "component is required"),
        (_lesson(component=3), "must be a string"),
        ({k: v for k, v in _lesson().items() if k != "applicability"}, "applicability is required"),
        (_lesson(applicability="global"), "is not one of"),
        (_lesson(applicability="repo"), "repo is required"),
        ({k: v for k, v in _lesson().items() if k != "schema_version"}, "schema_version is required"),
        (_lesson(schema_version="2"), "is not one of"),
        (_lesson(schema_version=1), "must be a string"),
        (_lesson(confidence=1.5), "in [0, 1]"),
        (_lesson(confidence=-0.1), "in [0, 1]"),
        (_lesson(confidence=True), "in [0, 1]"),
        (_lesson(confidence="0.5"), "in [0, 1]"),
        (_lesson(confidence=float("nan")), "in [0, 1]"),
        (_lesson(confidence=float("inf")), "in [0, 1]"),
        (_lesson(expires_at="2027-01-01T00:00:00"), "no time zone"),
        (_lesson(expires_at="next week"), "not an ISO 8601 time"),
        (_lesson(expires_at=1767225600), "must be an ISO 8601 string"),
        (_lesson(evidence="trace:1"), "evidence must be a list of strings"),
        (_lesson(evidence=["ok", 2]), "evidence must be a list of strings"),
        (_lesson(evidence_schemas=["haa"]), "evidence_schemas must be an object"),
        (_lesson(evidence_schemas={"haa": 2}), "evidence_schemas must be an object"),
        (_lesson(task_ref=7), "must be a string"),
        (_lesson(reviewed_by=None), "must be a string"),
    ],
)
def test_each_rule_refuses_the_lesson_and_writes_nothing(lesson: Any, message: str) -> None:
    svc = _service()
    with pytest.raises(ValueError, match=message.replace("[", r"\[").replace("]", r"\]")):
        svc.retain(CONTENT, MemoryType.LESSON, lesson=lesson)
    assert svc._vector_store.count() == 0


def test_confidence_bounds_are_inclusive() -> None:
    assert parse_lesson(_lesson(confidence=0)).confidence == 0.0
    assert parse_lesson(_lesson(confidence=1)).confidence == 1.0


def test_type_lesson_and_the_lesson_argument_go_together() -> None:
    svc = _service()
    with pytest.raises(ValueError, match="go together"):
        svc.retain(CONTENT, MemoryType.LESSON)
    with pytest.raises(ValueError, match="go together"):
        svc.retain(CONTENT, MemoryType.FACT, lesson=_lesson())
    assert svc._vector_store.count() == 0


@pytest.mark.parametrize(
    ("lesson_filter", "message"),
    [
        ("component", "must be an object"),
        ({"confidence": 0.5}, "unknown keys"),
        ({"decision": "approved"}, "is not one of"),
        ({"applicability": "global"}, "is not one of"),
        ({"min_confidence": 2}, "in [0, 1]"),
        ({"repo": 5}, "must be a string"),
    ],
)
def test_each_filter_rule_refuses_the_filter(lesson_filter: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message.replace("[", r"\[").replace("]", r"\]")):
        parse_lesson_filter(lesson_filter)


def test_a_filter_keeps_the_fields_it_was_given() -> None:
    assert parse_lesson_filter({}) == LessonFilter()
    assert parse_lesson_filter(
        {"component": "memory", "repo": "r", "decision": "rejected", "applicability": "repo", "min_confidence": 0.8}
    ) == LessonFilter(component="memory", repo="r", decision="rejected", applicability="repo", min_confidence=0.8)


# --- SC-9 (FR-010): identity ---


def test_retaining_the_same_lesson_twice_returns_one_record() -> None:
    svc = _service()
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=_full_lesson())
    reordered = dict(reversed(list(_full_lesson().items())))
    assert svc.retain(CONTENT, MemoryType.LESSON, lesson=reordered) == ref
    assert svc.retain(CONTENT + "\n", MemoryType.LESSON, lesson=_full_lesson()) == ref  # the canonical content hash
    assert svc._vector_store.count() == 1


def test_an_equal_expires_at_in_another_offset_is_the_same_lesson() -> None:
    svc = _service()
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(expires_at="2027-01-01T05:00:00+05:00"))
    assert svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(expires_at="2027-01-01T00:00:00Z")) == ref


@pytest.mark.parametrize(
    "change",
    [
        {"repo": "other/repo"},
        {"decision": "rejected"},
        {"confidence": 0.5},
        {"evidence": ["trace:other"]},
        {"evidence": ["contrast:report-12", "trace:run-7/step-3"]},  # lists are compared in order
        {"evidence_schemas": {"haa-trace": "3"}},
        {"task_ref": "task-43"},
        {"task_type": "bugfix"},
        {"reviewed_by": "another reviewer"},
        {"component": "memory"},
        {"applicability": "domain"},
        {"expires_at": "2028-01-01T00:00:00Z"},
    ],
)
def test_any_difference_in_the_fields_makes_a_new_record(change: dict[str, Any]) -> None:
    svc = _service()
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=_full_lesson())
    assert svc.retain(CONTENT, MemoryType.LESSON, lesson={**_full_lesson(), **change}) != ref
    assert svc._vector_store.count() == 2


def test_the_same_lesson_in_another_scope_or_with_other_content_is_a_new_record() -> None:
    svc = _service()
    caller = Caller(agent_id="editor")
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(), caller=caller)
    assert svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(), scope="agent", caller=caller) != ref
    assert svc.retain(CONTENT + " Always.", MemoryType.LESSON, lesson=_lesson(), caller=caller) != ref
    assert svc._vector_store.count() == 3


def test_a_lesson_and_another_type_with_the_same_text_never_dedup_into_each_other() -> None:
    svc = _service()
    fact = svc.retain(CONTENT, MemoryType.FACT)
    lesson = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    assert lesson != fact
    assert svc.retain(CONTENT, MemoryType.FACT) == fact


def test_a_lesson_naming_the_one_it_supersedes_is_a_new_record_and_the_old_one_is_superseded() -> None:
    svc = _service()
    old = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    outcome = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(), supersedes=old)
    assert outcome != old
    retired = svc.get(old, touch=False)
    assert retired is not None and retired.superseded_by == outcome
    assert svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(), supersedes=old) == outcome  # a retried outcome
    # The superseded lesson is no longer live, so recording it again writes a new record.
    assert svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson()) not in {old, outcome}


def test_a_retry_of_an_expired_lesson_dedups_into_it() -> None:
    svc = _service()
    past = _lesson(expires_at=(datetime.now(UTC) - timedelta(days=1)).isoformat())
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=past)
    assert svc.retain(CONTENT, MemoryType.LESSON, lesson=past) == ref


# --- US3, SC-12 (D9): the tier follows the decision ---


def _age(svc: MemoryService, ref: str, days: float) -> None:
    svc._vector_store.update_metadata(ref, {"timestamp": (datetime.now(UTC) - timedelta(days=days)).isoformat()})


def _past() -> str:
    return (datetime.now(UTC) - timedelta(minutes=1)).isoformat()


@pytest.mark.parametrize(
    ("decision", "tier"),
    [("accepted", MemoryTier.SHORT_TERM), ("rejected", MemoryTier.LONG_TERM), ("deferred", MemoryTier.LONG_TERM)],
)
def test_the_tier_follows_the_decision(decision: str, tier: MemoryTier) -> None:
    svc = _service()
    memory = svc.get(svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision=decision)), touch=False)
    assert memory is not None and memory.tier == tier


def test_a_review_outcome_never_drops_below_the_lesson_it_supersedes() -> None:
    svc = _service()
    rejected = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"))
    accepted = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(), supersedes=rejected)
    short = svc.retain("Another edit.", MemoryType.LESSON, lesson=_lesson())
    replaced = svc.retain("Another edit, revised.", MemoryType.LESSON, lesson=_lesson(), supersedes=short)
    tiers = {ref: m.tier for ref in (accepted, replaced) if (m := svc.get(ref, touch=False)) is not None}
    assert tiers == {accepted: MemoryTier.LONG_TERM, replaced: MemoryTier.SHORT_TERM}


def test_a_rejected_lesson_is_never_purged_and_an_accepted_one_is_after_its_window() -> None:
    svc = _service(lesson_ttl_days=90)
    rejected = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"))
    accepted = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    fresh = svc.retain("A fresh edit.", MemoryType.LESSON, lesson=_lesson())
    _age(svc, rejected, 10_000)
    _age(svc, accepted, 91)
    assert svc.forget_expired() == 1
    assert svc.get(accepted, touch=False) is None
    assert svc.get(rejected, touch=False) is not None and svc.get(fresh, touch=False) is not None


def test_a_retried_accepted_lesson_restarts_its_retention_window() -> None:
    """A dedup hit refreshes ``timestamp``, as for every record, and the purge counts the window from it."""
    svc = _service(lesson_ttl_days=90)
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    _age(svc, ref, 91)
    assert svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson()) == ref
    assert svc.forget_expired() == 0 and svc.get(ref, touch=False) is not None


# --- US3, SC-5 (D5): expires_at hides a lesson and deletes nothing ---


def test_a_lesson_past_its_expires_at_is_left_out_of_recall_and_counted_as_expired() -> None:
    svc = _service()
    expired = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(expires_at=_past()))
    future = (datetime.now(UTC) + timedelta(days=30)).isoformat()
    live = svc.retain("Refuse edits to vendored files.", MemoryType.LESSON, lesson=_lesson(expires_at=future))
    receipt = RecallReceipt()
    refs = [r.ref_id for r in svc.recall("edits", type=MemoryType.LESSON, receipt=receipt, touch=False)]
    assert live in refs and expired not in refs
    assert receipt.excluded is not None and receipt.excluded[EXCLUDED_EXPIRED] == 1


def test_a_lesson_past_its_expires_at_is_kept_returned_by_get_and_not_listed_by_health() -> None:
    svc = _service()
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(expires_at=_past()))
    assert svc.forget_expired() == 0
    assert svc.get(ref, touch=False) is not None
    assert ref not in [item.ref_id for item in svc.health().expired_present]


def test_the_checkpoint_list_returns_no_lesson_expired_or_not() -> None:
    svc = _service()
    svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(expires_at=_past()))
    svc.retain("Another edit.", MemoryType.LESSON, lesson=_lesson())
    assert [m for m in svc.checkpoints_newest_first() if m.type == MemoryType.LESSON] == []


def _context_diff() -> Any:
    path = Path(__file__).resolve().parents[2] / "eval" / "context-diff" / "diff.py"
    spec = importlib.util.spec_from_file_location("context_diff_lessons", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_the_context_diff_reports_a_lesson_expired_since_the_run_as_missing() -> None:
    diff = _context_diff()
    svc = _service()
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    assert diff.MISSING not in diff.judge(svc._vector_store, svc._settings, ref, None).statuses
    svc._vector_store.update_metadata(ref, {"lesson_expires_at": _past()})
    assert diff.judge(svc._vector_store, svc._settings, ref, None).statuses == [diff.MISSING]


# --- US3, SC-13 (D11): expiring a lesson through a review outcome ---


def test_superseding_a_lesson_with_an_expired_one_hides_both() -> None:
    svc = _service()
    old = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    new = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(expires_at=_past()), supersedes=old)
    assert svc.recall("guardrail edits", type=MemoryType.LESSON, touch=False) == []
    assert svc.get(old, touch=False) is not None and svc.get(new, touch=False) is not None


def test_an_expired_lesson_can_be_superseded() -> None:
    svc = _service()
    expired = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(expires_at=_past()))
    outcome = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"), supersedes=expired)
    memory = svc.get(expired, touch=False)
    assert memory is not None and memory.superseded_by == outcome


# --- US3, SC-9 and SC-13 (FR-010, D12): promotion ---


def test_promoting_a_short_term_lesson_makes_one_long_term_copy() -> None:
    svc = _service()
    source = svc.retain(CONTENT, MemoryType.LESSON, lesson=_full_lesson())
    copy = svc.promote(source, MemoryType.LESSON)
    assert copy is not None and copy != source
    original, promoted = svc.get(source, touch=False), svc.get(copy, touch=False)
    assert original is not None and original.lesson is not None
    assert promoted is not None and promoted.lesson is not None
    assert promoted.tier == MemoryTier.LONG_TERM and promoted.promoted_from == source
    assert promoted.lesson.model_dump(exclude={"created_at"}) == original.lesson.model_dump(exclude={"created_at"})
    assert promoted.lesson.expires_at == original.lesson.expires_at  # promotion never outlives the stated expiry
    assert promoted.lesson.created_at is not None and original.lesson.created_at is not None
    assert promoted.lesson.created_at > original.lesson.created_at

    assert svc.promote(source, MemoryType.LESSON) == copy  # a retried promotion
    assert svc.retain(CONTENT, MemoryType.LESSON, lesson=_full_lesson()) == copy  # re-recorded after promotion
    assert svc.promote(copy, MemoryType.LESSON) == copy  # already long-term: unchanged
    assert svc._vector_store.count() == 2


def test_promotion_across_the_lesson_type_is_refused() -> None:
    svc = _service()
    lesson = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    episode = svc.retain("The build was slow.", MemoryType.EPISODE)
    with pytest.raises(ValueError, match="promoted only to lesson"):
        svc.promote(lesson, MemoryType.CONVENTION)
    with pytest.raises(ValueError, match="promoted only to lesson"):
        svc.promote(episode, MemoryType.LESSON)
    assert svc._vector_store.count() == 2


# --- US4, SC-3 and SC-11 (FR-003): lesson_filter ---


def _library(svc: MemoryService) -> dict[str, str]:
    """Lessons with distinct fields, and records of other types, in one store."""
    return {
        "guardrail": svc.retain(
            "Refuse edits to generated files.",
            MemoryType.LESSON,
            lesson=_lesson(confidence=0.9, task_type="refactor", applicability="repo", repo="org/a"),
        ),
        "edge": svc.retain(
            "Refuse edits to lock files.", MemoryType.LESSON, lesson=_lesson(confidence=0.8, task_type="bugfix")
        ),
        "low": svc.retain("Refuse edits to docs.", MemoryType.LESSON, lesson=_lesson(confidence=0.3)),
        "none": svc.retain("Refuse edits to tests.", MemoryType.LESSON, lesson=_lesson()),  # no confidence
        "memory": svc.retain(
            "Recall before editing.",
            MemoryType.LESSON,
            lesson=_lesson(component="memory", decision="rejected", applicability="domain", confidence=0.95),
        ),
        "fact": svc.retain("Refuse edits to generated files, says the README.", MemoryType.FACT),
        "episode": svc.retain("Refused an edit to a generated file today.", MemoryType.EPISODE),
    }


def _recalled(svc: MemoryService, lesson_filter: dict[str, Any] | None = None, **kwargs: Any) -> set[str]:
    parsed = parse_lesson_filter(lesson_filter) if lesson_filter is not None else None
    return {r.ref_id for r in svc.recall("refuse edits", top_k=20, touch=False, lesson_filter=parsed, **kwargs)}


@pytest.mark.parametrize(
    ("lesson_filter", "expected"),
    [
        ({}, {"guardrail", "edge", "low", "none", "memory"}),
        ({"component": "guardrail"}, {"guardrail", "edge", "low", "none"}),
        ({"component": "Guardrail"}, set()),  # matched exactly, case included (D10)
        ({"task_type": "bugfix"}, {"edge"}),
        ({"repo": "org/a"}, {"guardrail"}),
        ({"decision": "rejected"}, {"memory"}),
        ({"applicability": "domain"}, {"memory"}),
        ({"min_confidence": 0.8}, {"guardrail", "edge", "memory"}),  # equal to the minimum passes
        ({"min_confidence": 0.0}, {"guardrail", "edge", "low", "memory"}),  # no confidence never passes
        ({"component": "guardrail", "min_confidence": 0.85}, {"guardrail"}),
    ],
)
def test_lesson_filter_returns_only_the_matching_lessons(lesson_filter: dict[str, Any], expected: set[str]) -> None:
    svc = _service()
    refs = _library(svc)
    assert _recalled(svc, lesson_filter) == {refs[name] for name in expected}


def test_each_lesson_result_carries_its_fields() -> None:
    svc = _service()
    refs = _library(svc)
    results = svc.recall("refuse edits", touch=False, lesson_filter=LessonFilter(task_type="refactor"))
    assert [r.ref_id for r in results] == [refs["guardrail"]]
    assert results[0].lesson is not None and results[0].lesson.confidence == 0.9
    plain = svc.recall("refuse edits", touch=False)
    assert plain and all(r.lesson is None for r in plain)


def test_type_lesson_alone_returns_lessons_unfiltered() -> None:
    svc = _service()
    refs = _library(svc)
    assert _recalled(svc, type=MemoryType.LESSON) == {refs[n] for n in ("guardrail", "edge", "low", "none", "memory")}


def test_lesson_filter_with_another_type_or_newest_order_is_refused() -> None:
    svc = _service()
    with pytest.raises(ValueError, match="lessons only"):
        svc.recall("x", type=MemoryType.FACT, lesson_filter=LessonFilter())
    with pytest.raises(ValueError, match="relevance recall"):
        svc.recall("x", checkpoint_only=True, order="newest", lesson_filter=LessonFilter())


def test_lesson_filter_returns_top_k_matches_when_other_lessons_rank_above() -> None:
    svc = _service()
    for i in range(12):
        svc.retain(f"refuse edits {i}", MemoryType.LESSON, lesson=_lesson(component="script"))
    wanted = {
        svc.retain(f"an unrelated guardrail lesson {i}", MemoryType.LESSON, lesson=_lesson(component="subagent"))
        for i in range(2)
    }
    receipt = RecallReceipt()
    found = svc.recall(
        "refuse edits", top_k=2, touch=False, lesson_filter=LessonFilter(component="subagent"), receipt=receipt
    )
    assert {r.ref_id for r in found} == wanted
    assert receipt.excluded is not None and not any(receipt.excluded.values())  # filtered out is not excluded


def test_dense_and_sparse_filters_keep_exactly_the_same_records() -> None:
    """P3: the store's ``where`` and ``_metadata_matches`` (the sparse side) agree for every lesson filter and for
    the default exclusion, on one store with lessons (one without a confidence) and other records."""
    svc = _service()
    _library(svc)
    every = svc._vector_store.list_all()
    filters: list[LessonFilter | None] = [
        None,
        LessonFilter(),
        LessonFilter(component="guardrail"),
        LessonFilter(min_confidence=0.0),
        LessonFilter(min_confidence=0.8),
        LessonFilter(decision="rejected", applicability="domain"),
        LessonFilter(repo="org/a", task_type="refactor", min_confidence=0.9),
    ]
    for lesson_filter in filters:
        where = _build_where_filter(SearchQuery(query_text="q", lesson_filter=lesson_filter))
        dense = {m.ref_id for m in svc._vector_store.list_all(where)}
        sparse = {m.ref_id for m in every if _metadata_matches(m, where)}
        assert dense == sparse, lesson_filter


def test_a_lesson_filter_never_returns_a_document_through_its_chunks() -> None:
    """A document's chunk records pass every metadata filter and resolve to their summary, which the filter checks."""
    svc, _, _ = _build_with_documents()
    document = svc.retain(_long_document(), MemoryType.DOCUMENT, source="notes.md")
    lesson = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    assert document in {r.ref_id for r in svc.recall("section", top_k=20, touch=False)}
    found = {r.ref_id for r in svc.recall("section", top_k=20, touch=False, lesson_filter=LessonFilter())}
    assert found == {lesson}


@pytest.mark.parametrize(
    "where",
    [
        {"lesson_confidence": {"$ne": 0.9}},  # ChromaDB keeps a record without the key on $ne
        {"lesson_confidence": {"$gte": 0.0}},  # and leaves it out on $gte
        {"lesson_confidence": 0.9},  # and on equality
    ],
)
def test_an_absent_key_is_judged_as_chromadb_judges_it(where: dict[str, Any]) -> None:
    svc = _service()
    _library(svc)  # one lesson without a confidence, and records that are not lessons
    every = svc._vector_store.list_all()
    assert {m.ref_id for m in svc._vector_store.list_all(where)} == {
        m.ref_id for m in every if _metadata_matches(m, where)
    }


@pytest.mark.parametrize("condition", [{"$lt": "z"}, {"$gte": "a", "$ne": "b"}])
def test_an_unsupported_filter_operator_is_refused(condition: dict[str, str]) -> None:
    svc = _service()
    memory = svc.get(svc.retain("x", MemoryType.FACT), touch=False)
    assert memory is not None
    with pytest.raises(ValueError, match="unsupported"):
        _metadata_matches(memory, {"type": condition})


# --- US4, SC-10 (FR-011): lessons appear only when asked for ---


def _with_promoted_lesson(svc: MemoryService) -> tuple[str, str]:
    source = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    copy = svc.promote(source, MemoryType.LESSON)
    assert copy is not None
    return source, copy


def test_a_plain_recall_returns_no_lesson_and_counts_none() -> None:
    svc = _service()
    _with_promoted_lesson(svc)
    svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"))
    fact = svc.retain(CONTENT + " (a fact)", MemoryType.FACT)
    receipt = RecallReceipt()
    assert [r.ref_id for r in svc.recall(CONTENT, touch=False, receipt=receipt)] == [fact]
    assert receipt.excluded is not None and not any(receipt.excluded.values())


HOOK_PATHS = ("startup", "compact", "resume", "post-compact", "pre-compact", "session-end")
SHOWS_MEMORIES = ("startup", "compact", "post-compact")  # the blocks that list long-term memories


def _run_hook(lifecycle: MemoryLifecycle, path: str) -> str:
    if path == "post-compact":
        return lifecycle.on_post_compact()
    if path == "pre-compact":
        return lifecycle.on_pre_compact("Compacting: the user store migration is half done.")
    if path == "session-end":
        return lifecycle.on_session_end("Ending: the user store migration is half done.")
    return lifecycle.on_session_start(path)


@pytest.mark.parametrize("path", HOOK_PATHS)
def test_no_hook_block_shows_a_lesson(path: str) -> None:
    """SC-10 on every hook path: the latest checkpoint's text, which the compact and post-compact blocks recall by,
    is the lessons' own text, so a lesson would rank first if any block could see one."""
    svc = _service()
    source, copy = _with_promoted_lesson(svc)
    rejected = svc.retain(CONTENT + " Never.", MemoryType.LESSON, lesson=_lesson(decision="rejected"))
    convention = svc.retain(CONTENT + " (the convention)", MemoryType.CONVENTION)
    svc.retain(CONTENT, MemoryType.EPISODE, checkpoint=True)
    lifecycle = MemoryLifecycle(svc, svc._settings)
    assert [m.ref_id for m in lifecycle._startup_context()] == [convention]
    text = _run_hook(lifecycle, path)
    assert all(ref not in text for ref in (source, copy, rejected)), path
    if path in SHOWS_MEMORIES:
        assert convention in text, path  # the block does list long-term memories, so the check above is not vacuous


def test_consolidate_candidates_hold_no_lesson() -> None:
    svc = _service()
    svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(confidence=1.0), importance=1.0)
    episode = svc.retain("The build was slow on Monday.", MemoryType.EPISODE)
    report = svc.consolidate(purge=False)
    assert [c["ref_id"] for c in report["candidates"]] == [episode]


def test_health_near_duplicates_hold_no_lesson() -> None:
    svc = _service()
    svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"))  # long-term, same text
    svc.retain(CONTENT, MemoryType.DECISION)
    assert svc.health(full=True).near_duplicates == []


def test_wiki_export_neither_drafts_nor_counts_a_lesson(tmp_path: Path) -> None:
    svc = _service()
    _with_promoted_lesson(svc)
    svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"))
    svc.retain("Use ruff for linting.", MemoryType.CONVENTION)
    report = WikiExporter(svc, tmp_path).export()
    assert report.written == ["concepts/use-ruff-for-linting.md"] and report.skipped == 0


def test_supersede_suggestions_never_name_a_lesson() -> None:
    svc = _service()
    svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"))
    suggestions: list[SupersedeSuggestion] = []
    svc.retain(CONTENT + " Always.", MemoryType.FACT, suggestions=suggestions)
    assert suggestions == []


# --- US4, SC-13 (D10, amended 2026-12-06): a lesson is never a checkpoint ---


def test_a_lesson_is_never_a_checkpoint() -> None:
    svc = _service()
    with pytest.raises(ValueError, match="never a checkpoint"):
        svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(), checkpoint=True)
    assert svc._vector_store.count() == 0
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    with pytest.raises(ValueError, match="never a checkpoint"):  # a retry cannot mark an existing lesson either
        svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(), checkpoint=True)
    memory = svc.get(ref, touch=False)
    assert memory is not None and not memory.checkpoint
    assert svc.checkpoints_newest_first() == []


# --- US5, SC-9 and SC-13 (FR-007, D12): review chains ---


def test_a_second_outcome_for_a_superseded_lesson_is_refused_naming_its_successor() -> None:
    svc = _service()
    old = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    first = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"), supersedes=old)
    assert svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"), supersedes=old) == first
    with pytest.raises(ValueError, match=f"already superseded by {first}"):
        svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="deferred"), supersedes=old)
    assert svc._vector_store.count() == 2
    memory = svc.get(old, touch=False)
    assert memory is not None and memory.superseded_by == first


def test_a_lesson_with_a_live_promoted_copy_is_superseded_through_the_copy() -> None:
    svc = _service()
    source, copy = _with_promoted_lesson(svc)
    with pytest.raises(ValueError, match=f"live promoted copy {copy}"):
        svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"), supersedes=source)
    assert svc._vector_store.count() == 2
    outcome = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"), supersedes=copy)
    marks = {ref: m.superseded_by for ref in (source, copy) if (m := svc.get(ref, touch=False)) is not None}
    assert marks == {source: outcome, copy: outcome}  # the stale source cannot reappear beside the outcome
    assert [r.ref_id for r in svc.recall(CONTENT, type=MemoryType.LESSON, touch=False)] == [outcome]


def test_a_retried_outcome_completes_the_source_marker() -> None:
    svc = _service()
    source, copy = _with_promoted_lesson(svc)
    args: dict[str, Any] = {"lesson": _lesson(decision="rejected"), "supersedes": copy}
    outcome = svc.retain(CONTENT, MemoryType.LESSON, **args)
    svc._vector_store.update_metadata(source, {"superseded_by": ""})  # as if the write failed part-way
    assert svc.retain(CONTENT, MemoryType.LESSON, **args) == outcome
    memory = svc.get(source, touch=False)
    assert memory is not None and memory.superseded_by == outcome


def test_a_withdrawn_lesson_cannot_be_superseded() -> None:
    svc = _service()
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    assert svc.withdraw(ref, "deprecated")
    with pytest.raises(ValueError, match="withdrawn"):
        svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"), supersedes=ref)


@pytest.mark.parametrize("crossing", ["fact supersedes lesson", "lesson supersedes fact", "lesson supersedes nothing"])
def test_supersedes_never_crosses_the_lesson_type(crossing: str) -> None:
    svc = _service()
    lesson = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    fact = svc.retain("We use PostgreSQL.", MemoryType.FACT)
    with pytest.raises(ValueError, match="D12"):
        if crossing == "fact supersedes lesson":
            svc.retain("We use PostgreSQL 17.", MemoryType.FACT, supersedes=lesson)
        elif crossing == "lesson supersedes fact":
            svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"), supersedes=fact)
        else:
            svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"), supersedes="no-such-ref")
    assert svc._vector_store.count() == 2
    assert all((m := svc.get(ref, touch=False)) is not None and m.superseded_by is None for ref in (lesson, fact))


def test_re_recording_an_outcome_whose_promoted_original_was_purged() -> None:
    """The external review's sequence: an outcome is promoted, its short-term original is purged, then the outcome is
    re-recorded. No record is written beside the live copy, and the reviewed lesson's marker is not overwritten."""
    svc = _service(lesson_ttl_days=90)
    reviewed = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    args: dict[str, Any] = {"lesson": _lesson(task_ref="review-1"), "supersedes": reviewed}
    outcome = svc.retain(CONTENT, MemoryType.LESSON, **args)
    copy = svc.promote(outcome, MemoryType.LESSON)
    assert copy is not None
    _age(svc, outcome, 91)
    assert svc.forget_expired() == 1 and svc.get(outcome, touch=False) is None

    with pytest.raises(ValueError, match=f"superseded by {outcome}, which is no longer in the store; .* copy {copy}"):
        svc.retain(CONTENT, MemoryType.LESSON, **args)
    assert svc._vector_store.count() == 2  # the reviewed lesson and the copy
    memory = svc.get(reviewed, touch=False)
    assert memory is not None and memory.superseded_by == outcome
    assert [r.ref_id for r in svc.recall(CONTENT, type=MemoryType.LESSON, touch=False)] == [copy]


def test_a_purged_successor_with_no_copy_is_named_as_gone() -> None:
    svc = _service(lesson_ttl_days=90)
    reviewed = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    outcome = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(task_ref="review-1"), supersedes=reviewed)
    _age(svc, outcome, 91)
    assert svc.forget_expired() == 1
    with pytest.raises(ValueError, match=f"superseded by {outcome}, which is no longer in the store; no live promoted"):
        svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(decision="rejected"), supersedes=reviewed)


def test_overlapping_lessons_are_merged_in_two_steps() -> None:
    """The documented merge (SC-4, D2, D11): a lesson supersedes one lesson, so the merged lesson supersedes one of the
    overlapping lessons and each other one is retired the way a lesson is expired. Only the merged lesson is returned,
    and every record stays readable."""
    svc = _service(lesson_overlap_threshold=0.99)
    first = svc.retain(CONTENT, MemoryType.LESSON, lesson=_same_edit("t1"))
    second = svc.retain(CONTENT, MemoryType.LESSON, lesson=_same_edit("t2"))
    assert [o["ref_ids"] for o in svc.consolidate(purge=False, lessons=True)["lesson_overlaps"]] == [
        sorted([first, second])
    ]
    merged = svc.retain(CONTENT, MemoryType.LESSON, lesson=_same_edit("t1+t2"), supersedes=first)
    now = datetime.now(UTC).isoformat()
    retired = svc.retain(
        f"Merged into {merged}.", MemoryType.LESSON, lesson=_same_edit("t2", expires_at=now), supersedes=second
    )
    assert [r.ref_id for r in svc.recall(CONTENT, type=MemoryType.LESSON, top_k=10, touch=False)] == [merged]
    marks = {ref: m.superseded_by for ref in (first, second) if (m := svc.get(ref, touch=False)) is not None}
    assert marks == {first: merged, second: retired}
    assert svc.consolidate(purge=False, lessons=True)["lesson_overlaps"] == []


# --- US5, SC-4, SC-5 and SC-12 (FR-004, FR-005, D9): consolidate's lesson report ---


def test_lesson_candidates_follow_the_configured_rule_and_nothing_is_promoted() -> None:
    svc = _service(lesson_promote_min_confidence=0.8)
    at_min = svc.retain("Edit A.", MemoryType.LESSON, lesson=_lesson(confidence=0.8))
    high = svc.retain("Edit B.", MemoryType.LESSON, lesson=_lesson(confidence=0.95))
    svc.retain("Edit C.", MemoryType.LESSON, lesson=_lesson(confidence=0.79))
    svc.retain("Edit D.", MemoryType.LESSON, lesson=_lesson())  # no confidence
    svc.retain("Edit E.", MemoryType.LESSON, lesson=_lesson(decision="rejected", confidence=0.99))  # long-term
    svc.retain("Edit F.", MemoryType.LESSON, lesson=_lesson(confidence=0.9, expires_at=_past()))
    promoted = svc.retain("Edit G.", MemoryType.LESSON, lesson=_lesson(confidence=0.9))
    assert svc.promote(promoted, MemoryType.LESSON) is not None
    before = svc._vector_store.count()
    report = svc.consolidate(purge=False, lessons=True)
    assert [c["ref_id"] for c in report["lesson_candidates"]] == [high, at_min]
    assert report["lesson_candidates"][0]["lesson"]["confidence"] == 0.95
    assert report["candidates"] == [] and svc._vector_store.count() == before


def _same_edit(task_ref: str, **overrides: Any) -> dict[str, Any]:
    return _lesson(task_ref=task_ref, **overrides)


def test_overlapping_lessons_are_reported_once_and_nothing_is_merged() -> None:
    # MockEmbedding is not semantic (unrelated texts score about 0.8), so only identical text counts here
    svc = _service(lesson_overlap_threshold=0.99)
    first = svc.retain(CONTENT, MemoryType.LESSON, lesson=_same_edit("t1"))
    second = svc.retain(CONTENT, MemoryType.LESSON, lesson=_same_edit("t2"))
    svc.retain(CONTENT, MemoryType.LESSON, lesson=_same_edit("t3", component="memory"))  # another component
    svc.retain(CONTENT, MemoryType.LESSON, lesson=_same_edit("t4", applicability="repo", repo="org/b"))  # another repo
    svc.retain("A different edit entirely.", MemoryType.LESSON, lesson=_same_edit("t5"))
    before = svc._vector_store.count()
    report = svc.consolidate(purge=False, lessons=True)
    assert report["lesson_overlaps"] == [{"ref_ids": sorted([first, second]), "similarity": 1.0}]
    assert report["lesson_overlaps_truncated"] is False
    assert svc._vector_store.count() == before
    assert all((m := svc.get(ref, touch=False)) is not None and not m.retired() for ref in (first, second))


def test_a_promoted_copy_and_its_source_are_not_an_overlap() -> None:
    svc = _service()
    _with_promoted_lesson(svc)
    assert svc.consolidate(purge=False, lessons=True)["lesson_overlaps"] == []


def test_the_overlap_check_stops_at_its_cap_and_says_so() -> None:
    svc = _service(lesson_overlap_scan_limit=2)
    oldest = svc.retain(CONTENT, MemoryType.LESSON, lesson=_same_edit("t1"))
    middle = svc.retain(CONTENT, MemoryType.LESSON, lesson=_same_edit("t2"))
    newest = svc.retain(CONTENT, MemoryType.LESSON, lesson=_same_edit("t3"))
    _age(svc, oldest, 3)
    _age(svc, middle, 2)
    _age(svc, newest, 1)
    report = svc.consolidate(purge=False, lessons=True)
    assert [o["ref_ids"] for o in report["lesson_overlaps"]] == [sorted([middle, newest])]
    assert report["lesson_overlaps_truncated"] is True


def test_lessons_close_to_being_purged_are_listed_and_listing_changes_nothing() -> None:
    svc = _service(lesson_ttl_days=90, lesson_purge_warning_days=14)
    soon = svc.retain("Edit A.", MemoryType.LESSON, lesson=_lesson())
    hidden = svc.retain("Edit B.", MemoryType.LESSON, lesson=_lesson(expires_at=_past()))
    later = svc.retain("Edit C.", MemoryType.LESSON, lesson=_lesson())
    rejected = svc.retain("Edit D.", MemoryType.LESSON, lesson=_lesson(decision="rejected"))
    for ref in (soon, hidden, rejected):
        _age(svc, ref, 80)
    _age(svc, later, 10)
    report = svc.consolidate(purge=False, lessons=True)
    listed = {item["ref_id"]: item["purge_at"] for item in report["lesson_purge_soon"]}
    assert set(listed) == {soon, hidden}  # one already hidden by expires_at is listed: the purge deletes it anyway
    memory = svc.get(soon, touch=False)
    assert memory is not None
    assert datetime.fromisoformat(listed[soon]) == memory.timestamp + timedelta(days=90)
    assert svc.forget_expired() == 0 and svc._vector_store.count() == 4


def test_a_retry_takes_a_lesson_off_the_purge_soon_list() -> None:
    """The purge counts the window from the refreshed time after a retry (US3), and so does the report."""
    svc = _service(lesson_ttl_days=90, lesson_purge_warning_days=14)
    ref = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    _age(svc, ref, 80)
    assert [i["ref_id"] for i in svc.consolidate(purge=False, lessons=True)["lesson_purge_soon"]] == [ref]
    assert svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson()) == ref
    assert svc.consolidate(purge=False, lessons=True)["lesson_purge_soon"] == []


def test_a_consolidate_without_lessons_has_no_lesson_key() -> None:
    svc = _service()
    svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(confidence=1.0))
    assert not [key for key in svc.consolidate(purge=False) if key.startswith("lesson")]


def test_no_hook_runs_the_lesson_report(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each hook's consolidate (session start, pre-compact, post-compact, session end) does no lesson work."""
    svc = _service()
    svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson(confidence=1.0))
    svc.retain(CONTENT, MemoryType.EPISODE, checkpoint=True)
    reports: list[object] = []
    lesson_searches: list[object] = []
    real_search = svc._vector_store.search_dense
    monkeypatch.setattr(svc, "_lesson_report", lambda *a, **k: reports.append(a) or {})

    def search(embedding: list[float], top_k: int, where: dict[str, Any] | None = None) -> Any:
        if "lesson_component" in repr(where):
            lesson_searches.append(where)
        return real_search(embedding, top_k, where)

    monkeypatch.setattr(svc._vector_store, "search_dense", search)
    lifecycle = MemoryLifecycle(svc, svc._settings)
    for path in ("startup", "pre-compact", "post-compact", "session-end"):
        _run_hook(lifecycle, path)
    assert reports == [] and lesson_searches == []


@pytest.mark.parametrize("direction", ["a fact marks a lesson", "a lesson marks a fact"])
def test_supersede_never_crosses_the_lesson_type(direction: str) -> None:
    """D12 through ``MemoryService.supersede``, which the wiki import's ``corrects:`` uses."""
    svc = _service()
    lesson = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    fact = svc.retain("We use PostgreSQL.", MemoryType.FACT)
    target, by = (lesson, fact) if direction == "a fact marks a lesson" else (fact, lesson)
    with pytest.raises(ValueError, match="D12"):
        svc.supersede(target, by)
    assert all((m := svc.get(ref, touch=False)) is not None and m.superseded_by is None for ref in (lesson, fact))


def test_supersede_between_two_lessons_still_works() -> None:
    svc = _service()
    old = svc.retain(CONTENT, MemoryType.LESSON, lesson=_lesson())
    new = svc.retain(CONTENT + " Always.", MemoryType.LESSON, lesson=_lesson())
    assert svc.supersede(old, new) is True
    memory = svc.get(old, touch=False)
    assert memory is not None and memory.superseded_by == new
