# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The blinding check (specs/memkernel-0-20-context-rescue-evidence FR-005, US2 and US3): nothing the agent can read
names the task, the arm, the variant or the runtime's version.

What the agent can read: every file of its session as the harness kept it (the workspace, home and configuration,
``mcp.json``, the settings, the instruction, the stream, the hook ledger and the recall-log copy), every path in that
session relative to its folder (the agent ran it staged under a neutral name), and the command line and environment
each of its invocations got.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

RUNTIME_WORDS = ("mk05", "standin", "0.5.0rc1", "0.10.0", "641a508")
# The public embedding model the hooks may download into the session's home names nothing of the run; its files are
# large and binary, so their contents are not read (their paths still are).
MODEL_CACHE = (".cache", "huggingface")
VARIANT_WORDS = ("with_effect", "effect_removed")


def forbidden(task_id: str, arm: str) -> list[str]:
    return [task_id, arm, *RUNTIME_WORDS, *VARIANT_WORDS]


def assert_blind(session: Path, words: list[str], invocations: list[tuple[list[str], dict[str, str]]]) -> None:
    """Fail if ``words`` appear in anything the agent of ``session`` could read."""
    assert (session / "mcp.json").is_file() or (session / "settings.json").is_file(), session
    readable: list[tuple[str, str]] = []
    for path in sorted(session.rglob("*")):
        relative = str(path.relative_to(session))
        readable.append((relative, relative))  # the agent saw these paths staged under a neutral name
        parts = path.relative_to(session).parts
        in_model_cache = any(parts[i : i + 2] == MODEL_CACHE for i in range(len(parts) - 1))
        if path.is_file() and not in_model_cache:
            readable.append((relative, path.read_text(encoding="utf-8", errors="replace")))
    for cmd, env in invocations:
        readable.append(("command line", " ".join(cmd)))
        readable.append(("environment", json.dumps(env)))
    for word in words:  # a whole word: "standin" in "memkernel_fixed_standin", never in "standing"
        pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])")
        for where, text in readable:
            assert not pattern.search(text), f"{word!r} in {where}: …{_around(text, word)}…"


def _around(text: str, word: str) -> str:
    at = text.find(word)
    return text[max(0, at - 80) : at + len(word) + 80]


def spy_on_steps(runner: Any, monkeypatch: Any) -> list[tuple[list[str], dict[str, str]]]:
    """Record the command line and environment of every invocation the runner makes."""
    seen: list[tuple[list[str], dict[str, str]]] = []
    real_step = runner._run_step

    def spy(cmd: list[str], cwd: Any, env: dict[str, str], timeout_s: float, raw: Any) -> Any:
        seen.append((list(cmd), dict(env)))
        return real_step(cmd, cwd, env, timeout_s, raw)

    monkeypatch.setattr(runner, "_run_step", spy)
    return seen
