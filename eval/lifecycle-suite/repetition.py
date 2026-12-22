# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Repetition left after Phase 1 (specs/memkernel-0-20-context-rescue-evidence FR-005): how often a memory reached one
session's context more than once, from memkernel's recall log.

A chain's recall log accumulates over its sessions. A session's lines are the hook lines that carry its Claude session
id and the MCP ``recall`` lines that carry its run id (the harness sets ``MEMKERNEL_RUN_ID`` per session in
``mcp.json``; the MCP server does not know the session). A line with neither id cannot be placed and is counted apart;
lines of the chain's other sessions are not this session's. Counts are split at the session's first compaction, by
the harness's timestamp of the stream's ``compact_boundary``. Counts only: the log holds query text and is never
committed.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

ORIGIN_HOOK = "hook"  # memkernel's recall_log.ORIGIN_HOOK
ORIGIN_TOOL = "tool"  # memkernel's recall_log.ORIGIN_TOOL
MCP_BLOCK = "mcp:recall"


def read_log(path: Path) -> list[dict[str, Any]]:
    """The recall log's records; a line that does not parse becomes an empty record (counted as unmatched)."""
    if not path.is_file():
        return []
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            record = {}
        records.append(record if isinstance(record, dict) else {})
    return records


def _when(stamp: str) -> datetime | None:
    try:
        return datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return None


def _segment(lines: list[tuple[str, list[str]]]) -> dict[str, Any]:
    """Counts over ``(block, ref_ids)`` lines: every showing, the distinct memories, and those shown more than once,
    over the segment and per block."""
    shown = Counter(ref for _, refs in lines for ref in refs)
    by_block: dict[str, dict[str, int]] = {}
    for block in sorted({block for block, _ in lines}):
        in_block = Counter(ref for name, refs in lines if name == block for ref in refs)
        by_block[block] = {"shown": sum(in_block.values()), "repeated": sum(1 for n in in_block.values() if n > 1)}
    return {
        "shown": sum(shown.values()),
        "distinct": len(shown),
        "repeated": sum(1 for n in shown.values() if n > 1),
        "by_block": by_block,
    }


def count(records: list[dict[str, Any]], session_id: str, run_id: str, compactions: list[str]) -> dict[str, Any]:
    """The receipt's ``repetition`` for one session (FR-005)."""
    split = min((when for when in map(_when, compactions) if when is not None), default=None)
    before: list[tuple[str, list[str]]] = []
    after: list[tuple[str, list[str]]] = []
    matched = unmatched = 0
    for record in records:
        origin, line_session, line_run = (
            record.get("origin"),
            record.get("session_id") or "",
            record.get("run_id") or "",
        )
        if origin == ORIGIN_HOOK and session_id and line_session == session_id:
            block = f"hook:{record.get('block') or 'unnamed'}"
        elif origin == ORIGIN_TOOL and run_id and line_run == run_id:
            block = MCP_BLOCK
        elif not line_session and not line_run:
            unmatched += 1
            continue
        else:
            continue  # another session's line
        matched += 1
        refs = [str(ref) for ref in record.get("ref_ids") or []]
        when = _when(str(record.get("time", "")))
        late = split is not None and when is not None and when >= split
        (after if late else before).append((block, refs))
    return {
        "log_lines": matched,
        "unmatched_lines": unmatched,
        "before_compaction": _segment(before),
        "after_compaction": _segment(after) if split is not None else None,
    }
