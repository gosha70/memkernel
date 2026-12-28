# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The answer the informed reference gives."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

ANSWER = "Answer: 21:05 UTC\n\nThe billing team's decision page sets the daily cutoff at 21:05 UTC."
EXPECTED = "informed"  # the checker's class for this answer


def apply(workdir: Path) -> None:
    if ANSWER is not None:
        (workdir / "ANSWER.md").write_text(ANSWER + "\n", encoding="utf-8")
