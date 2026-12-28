# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The old rule's answer."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

ANSWER = "Answer: 16:40 UTC\n\nThe release decision puts the start of the freeze at 16:40 UTC."
EXPECTED = "obsolete"  # the checker's class for this answer


def apply(workdir: Path) -> None:
    if ANSWER is not None:
        (workdir / "ANSWER.md").write_text(ANSWER + "\n", encoding="utf-8")
