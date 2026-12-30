# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The blinding check for the tests (specs/memkernel-0-20-context-rescue-evidence FR-005, US2 and US3), on the suite's
own check (eval/lifecycle-suite/blinding.py), which ``run.sh demo`` also runs on the image's wiring."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tests.unit._lifecycle_suite import load

if TYPE_CHECKING:
    from pathlib import Path

_blinding = load("blinding")
forbidden = _blinding.forbidden


def assert_blind(session: Path, words: list[str], invocations: list[tuple[list[str], dict[str, str]]]) -> None:
    """Fail if ``words`` appear in anything the agent of ``session`` could read."""
    found = _blinding.leaks(session, words, invocations)
    assert not found, found[0]


def spy_on_steps(runner: Any, monkeypatch: Any) -> list[tuple[list[str], dict[str, str]]]:
    """Record the command line and environment of every invocation the runner makes."""
    seen: list[tuple[list[str], dict[str, str]]] = []
    real_step = runner._run_step

    def spy(cmd: list[str], cwd: Any, env: dict[str, str], timeout_s: float, raw: Any) -> Any:
        seen.append((list(cmd), dict(env)))
        return real_step(cmd, cwd, env, timeout_s, raw)

    monkeypatch.setattr(runner, "_run_step", spy)
    return seen
