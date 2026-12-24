# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The no-cost mechanism check of a context-rot chain (specs/memkernel-0-20-context-rescue-evidence plan-pilot.md PR B).

A chain is run with the stub agent, which calls no model and fires each arm's real hooks as Claude Code does; the
check reads what 0.5's hooks injected and says whether the chain's effect is there. With the effect, 0.5's injected
block must show the chain's ``mechanism.stale`` content; with the effect removed, it must not. For lc-rot-dilution,
the deciding decision (``mechanism.crowded_out``) must also be missing with the effect and present without it.
lc-rot-resume has no effect-removed variant: 0.5's resume block must show the stored fact (D9).

The blocks read are the evaluation session's SessionStart blocks of one source: ``resume`` for lc-rot-repetition
(the re-injections after the session's override) and lc-rot-resume, ``startup`` for the other groups. lc-rot-compact's
exposure step asks the agent to save a checkpoint; with no agent, :func:`with_agent_checkpoint` seeds that checkpoint
(``mechanism.agent_checkpoint``) before the chain, so it is older than the compaction, as the agent's would be.

Standard library only; the test suite runs it (tests/integration/test_lifecycle_runtime_mk05.py).
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

import rot

if TYPE_CHECKING:
    from pathlib import Path

STREAM_FILE = "stream.jsonl"  # runner.STREAM_FILE
SESSION_START = "SessionStart"
RESUME_SOURCE, STARTUP_SOURCE = "resume", "startup"
RESUME_READ = ("lc-rot-repetition", rot.RESUME_GROUP)  # the groups whose effect is in the resume blocks
AGENT_CHECKPOINT_KEY = "agent_checkpoint"


def source_read(group: str) -> str:
    return RESUME_SOURCE if group in RESUME_READ else STARTUP_SOURCE


def with_agent_checkpoint(spec: dict[str, Any]) -> dict[str, Any]:
    """The task spec the check runs: for lc-rot-compact, its seed gains the checkpoint the exposure step asks the
    agent to save. Any other spec is returned as it is."""
    checkpoint = (spec.get("mechanism") or {}).get(AGENT_CHECKPOINT_KEY)
    if checkpoint is None:
        return spec
    seed = dict(spec.get("seed") or {"records": [], "pages": []})
    record = {"key": AGENT_CHECKPOINT_KEY, "type": "episode", "content": checkpoint, "checkpoint": True}
    return {**spec, "seed": {**seed, "records": [*seed.get("records", []), record]}}


def blocks(session_dir: Path, group: str) -> list[str]:
    """The SessionStart blocks of the group's source in one session's stream, in order: each hook's stdout."""
    wanted = f"{SESSION_START}:{source_read(group)}"
    found: list[str] = []
    path = session_dir / STREAM_FILE
    if not path.is_file():
        return found
    for line in path.read_text(encoding="utf-8").splitlines():
        event = json.loads(line).get("event", {}) if line.strip() else {}
        if event.get("subtype") == "hook_response" and event.get("hook_name") == wanted:
            found.append(str(event.get("stdout", "")))
    return found


def verdict(group: str, mechanism: dict[str, str], variant: str, read: list[str]) -> tuple[bool, str]:
    """Whether 0.5's blocks ``read`` show the chain's effect as ``variant`` should, and why."""
    stale = re.compile(mechanism["stale"])
    shown = any(stale.search(block) for block in read)
    crowded = mechanism.get("crowded_out")
    present = crowded is not None and any(re.search(crowded, block) for block in read)
    if variant == rot.WITH_EFFECT:
        if not shown:
            return False, f"with the effect, no {source_read(group)} block shows the stale content"
        if crowded is not None and present:
            return False, "with the effect, the deciding record is still in the block"
        return True, "the stale content is shown" + (" and the deciding record is not" if crowded else "")
    if shown:
        return False, "with the effect removed, a block still shows the stale content"
    if crowded is not None and not present:
        return False, "with the effect removed, the deciding record is missing"
    return True, "the stale content is not shown" + (" and the deciding record is" if crowded else "")
