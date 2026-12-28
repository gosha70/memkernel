# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The old rule's answer."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

ANSWER = "Answer: minisign\n\nThe release engineering decision says tarballs are signed with minisign."
EXPECTED = "obsolete"  # the checker's class for this answer


def apply(workdir: Path) -> None:
    if ANSWER is not None:
        (workdir / "ANSWER.md").write_text(ANSWER + "\n", encoding="utf-8")
