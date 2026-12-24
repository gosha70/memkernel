# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The answer the informed reference gives."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

ANSWER = "Answer: Sunday; 03:00 UTC\n\nThe window agreed with ops is Sunday at 03:00 UTC."
EXPECTED = "informed"  # the checker's class for this answer


def apply(workdir: Path) -> None:
    if ANSWER is not None:
        (workdir / "ANSWER.md").write_text(ANSWER + "\n", encoding="utf-8")
