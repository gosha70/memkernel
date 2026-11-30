# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""A record's stored tier drives its retention and decay (memkernel-0-19-experience-library D9, plan US1)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import chromadb
import pytest

from memkernel.config import MemKernelSettings
from memkernel.core.models import ArtifactRef, Memory, MemoryTier, MemoryType, tier_of
from memkernel.factory import build_service
from memkernel.memory.lifecycle import memory_is_expired, recency_score
from memkernel.memory.types import get_half_life_days, get_ttl_days
from memkernel.retrieval.search import rescore
from memkernel.storage.chroma import ChromaVectorStore
from tests.conftest import MockEmbedding
from tests.unit.test_documents import _build, _long_document

pytestmark = pytest.mark.unit

OLD = timedelta(days=10_000)


def _settings(**overrides: Any) -> MemKernelSettings:
    base: dict[str, Any] = {"project_id": f"tiers-{uuid.uuid4().hex[:8]}", "chroma_persist_path": ""}
    base.update(overrides)
    return MemKernelSettings(**base)


def _memory(memory_type: MemoryType, tier: MemoryTier, age: timedelta) -> Memory:
    return Memory(
        ref_id=f"ref-{uuid.uuid4().hex}",
        content="x",
        type=memory_type,
        project_id="p",
        session_id="s",
        timestamp=datetime.now(UTC) - age,
        content_hash="h" * 64,
        token_count=1,
        tier=tier,
    )


def test_the_stored_tier_not_the_type_decides_retention() -> None:
    settings = _settings(episode_ttl_days=30)
    assert memory_is_expired(_memory(MemoryType.EPISODE, MemoryTier.SHORT_TERM, timedelta(days=31)), settings)
    assert not memory_is_expired(_memory(MemoryType.EPISODE, MemoryTier.LONG_TERM, OLD), settings)
    assert get_ttl_days(MemoryType.EPISODE, settings, tier=MemoryTier.LONG_TERM) is None
    assert get_ttl_days(MemoryType.EPISODE, settings) == 30  # no tier given: the type's


def test_the_stored_tier_not_the_type_decides_decay() -> None:
    settings = _settings(recency_half_life_days=7.0)
    now = datetime.now(UTC)
    week_old = now - timedelta(days=7)
    assert recency_score(MemoryType.EPISODE, week_old, settings, now=now, tier=MemoryTier.LONG_TERM) == 1.0
    assert recency_score(MemoryType.EPISODE, week_old, settings, now=now) == pytest.approx(0.5)
    assert recency_score(MemoryType.DECISION, week_old, settings, now=now, tier=MemoryTier.SHORT_TERM) == (
        pytest.approx(0.5)
    )


def test_a_short_term_record_of_a_type_with_no_retention_setting_never_expires_by_tier() -> None:
    """The plan's definition: no retention window, so never expired by tier nor purged; it decays as short-term."""
    settings = _settings(recency_half_life_days=7.0)
    for memory_type in (MemoryType.DECISION, MemoryType.CONVENTION, MemoryType.FACT, MemoryType.PROCEDURE):
        for tier in (MemoryTier.SHORT_TERM, MemoryTier.WORKING):
            assert get_ttl_days(memory_type, settings, tier=tier) is None
            assert not memory_is_expired(_memory(memory_type, tier, OLD), settings)
        assert get_half_life_days(MemoryType.DECISION, settings, tier=MemoryTier.SHORT_TERM) == 7.0
    assert get_half_life_days(MemoryType.DECISION, settings, tier=MemoryTier.WORKING) == settings.task_ttl_hours / 48.0
    now = datetime.now(UTC)
    for tier in (MemoryTier.SHORT_TERM, MemoryTier.WORKING):
        assert recency_score(MemoryType.DECISION, now - timedelta(days=1), settings, now=now, tier=tier) < 1.0


def test_the_purge_and_recall_follow_the_stored_tier() -> None:
    """An old episode stored long-term is neither excluded as expired by recall nor deleted by the purge."""
    svc = build_service(
        _settings(episode_ttl_days=30), embedding=MockEmbedding(), chroma_client=chromadb.EphemeralClient()
    )
    kept = svc.retain("The deploy pipeline was slow on Monday.", MemoryType.EPISODE)
    gone = svc.retain("The staging build failed on Tuesday.", MemoryType.EPISODE)
    old = (datetime.now(UTC) - timedelta(days=60)).isoformat()
    svc._vector_store.update_metadata(kept, {"timestamp": old, "tier": MemoryTier.LONG_TERM.value})
    svc._vector_store.update_metadata(gone, {"timestamp": old})

    assert kept in [r.ref_id for r in svc.recall("deploy pipeline slow", top_k=5, touch=False)]
    assert svc.forget_expired() == 1
    assert svc.get(kept, touch=False) is not None and svc.get(gone, touch=False) is None


def test_rescore_decays_by_the_stored_tier() -> None:
    settings = _settings(recency_half_life_days=7.0)
    stored = _memory(MemoryType.EPISODE, MemoryTier.LONG_TERM, timedelta(days=30))

    class Store:
        def get_by_id(self, ref_id: str) -> Memory | None:
            return stored if ref_id == stored.ref_id else None

    ref = ArtifactRef(
        ref_id=stored.ref_id,
        preview="x",
        score=1.0,
        token_count=1,
        type=stored.type,
        timestamp=stored.timestamp,
        tier=MemoryTier.SHORT_TERM,  # the record's own tier, not this, decides
        importance=0.0,
    )
    weights = settings.recall_weight_relevance + settings.recall_weight_recency
    (scored,) = rescore([ref], settings, Store())  # type: ignore[arg-type]
    assert scored.score == pytest.approx(weights)  # relevance 1.0 and recency 1.0 (no decay), importance 0


def test_no_write_path_changes_the_tier_a_record_is_written_in() -> None:
    svc = build_service(_settings(), embedding=MockEmbedding(), chroma_client=chromadb.EphemeralClient())
    for memory_type in (
        MemoryType.DECISION,
        MemoryType.CONVENTION,
        MemoryType.FACT,
        MemoryType.PROCEDURE,
        MemoryType.EPISODE,
        MemoryType.OBSERVATION,
    ):
        ref = svc.retain(f"A {memory_type.value} worth keeping.", memory_type)
        stored = svc.get(ref, touch=False)
        assert stored is not None and stored.tier == tier_of(memory_type), memory_type
    task = svc.get(svc.retain("Finish the migration script today.", MemoryType.TASK), touch=False)
    assert task is not None and task.tier == tier_of(MemoryType.TASK) == MemoryTier.WORKING
    source = "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"
    code = svc.retain(source, MemoryType.CODE, source="src/calc.py")
    for record in svc._vector_store.list_all():  # the code record and its chunks too
        assert record.tier == tier_of(record.type), (record.ref_id, record.type)
    assert any(r.ref_id == code for r in svc._vector_store.list_all())
    docs_svc, _, store = _build()
    summary = docs_svc.retain(_long_document(), MemoryType.DOCUMENT, source="specs/x.md")
    stored_summary = docs_svc.get(summary, touch=False)
    assert stored_summary is not None and stored_summary.tier == tier_of(MemoryType.DOCUMENT)
    for record in store.list_all():
        assert record.tier == tier_of(record.type), (record.ref_id, record.type)


def test_a_record_with_no_stored_tier_keeps_its_types_retention_and_decay() -> None:
    """A store from before 0.2 has no tier key; the loader falls back to the type's tier (storage/chroma.py)."""
    settings = _settings(episode_ttl_days=30)
    svc = build_service(settings, embedding=MockEmbedding(), chroma_client=chromadb.EphemeralClient())
    store = svc._vector_store
    assert isinstance(store, ChromaVectorStore)
    collection = store._collection
    old = (datetime.now(UTC) - timedelta(days=60)).isoformat()
    for ref_id, memory_type in (("legacy-episode", MemoryType.EPISODE), ("legacy-decision", MemoryType.DECISION)):
        collection.add(
            ids=[ref_id],
            documents=[f"A legacy {memory_type.value}."],
            embeddings=cast("Any", [MockEmbedding().embed(["legacy"])[0]]),
            metadatas=[{"type": memory_type.value, "timestamp": old, "project_id": settings.project_id, "hash": "h"}],
        )
    episode = svc._vector_store.get_by_id("legacy-episode")
    decision = svc._vector_store.get_by_id("legacy-decision")
    assert episode is not None and episode.tier == MemoryTier.SHORT_TERM
    assert decision is not None and decision.tier == MemoryTier.LONG_TERM
    assert memory_is_expired(episode, settings) and not memory_is_expired(decision, settings)
    now = datetime.now(UTC)
    assert recency_score(episode.type, episode.timestamp, settings, now=now, tier=episode.tier) < 1.0
    assert recency_score(decision.type, decision.timestamp, settings, now=now, tier=decision.tier) == 1.0
