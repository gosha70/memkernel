# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Grade ANSWER.md's Answer: line against the hidden answers (memkernel-0-20 FR-003: a checker on an answer line,
as in lc-correct; no LLM judge)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import correct_checker

if TYPE_CHECKING:
    from pathlib import Path


def check(workdir: Path, oracle_dir: Path) -> tuple[bool, str]:
    return correct_checker.check(workdir, oracle_dir)
