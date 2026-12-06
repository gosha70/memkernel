# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""TTL and decay policies for each MemoryType / MemoryTier.

A record's stored tier decides its retention window and its ranking decay (memkernel-0-19-experience-library D9); a
caller without a record passes no tier and gets its type's (``TYPE_TIER``). Every record is still written in its
type's tier, so the two agree for every record today.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from memkernel.core.models import MemoryTier, MemoryType, tier_of

if TYPE_CHECKING:
    from memkernel.config import MemKernelSettings


def get_ttl_days(
    memory_type: MemoryType, settings: MemKernelSettings, *, tier: MemoryTier | None = None
) -> float | None:
    """Return the base TTL in days for a record of ``memory_type`` in ``tier`` (default: the type's), or None for no
    expiry.

    A long-term record never expires. A short-term or working record reads its type's base TTL from settings. One of a
    type with no retention setting has no retention window: it never expires by tier and the purge never deletes it;
    deleting data is never the fallback (memkernel-0-19-experience-library D9, plan US1).
    """
    tier = tier if tier is not None else tier_of(memory_type)
    if tier == MemoryTier.LONG_TERM:
        return None
    if memory_type == MemoryType.EPISODE:
        return float(settings.episode_ttl_days)
    if memory_type == MemoryType.OBSERVATION:
        return float(settings.observation_ttl_days)
    if memory_type == MemoryType.TASK:
        return settings.task_ttl_hours / 24.0
    if memory_type == MemoryType.LESSON:
        return float(settings.lesson_ttl_days)
    return None


def get_half_life_days(
    memory_type: MemoryType, settings: MemKernelSettings, *, tier: MemoryTier | None = None
) -> float | None:
    """Return the recency half-life (days) used for recall scoring for a record in ``tier`` (default: the type's), or
    None for no recency decay."""
    tier = tier if tier is not None else tier_of(memory_type)
    if tier == MemoryTier.WORKING:
        return settings.task_ttl_hours / 24.0 / 2.0
    if tier == MemoryTier.SHORT_TERM:
        return float(settings.recency_half_life_days)
    return None
