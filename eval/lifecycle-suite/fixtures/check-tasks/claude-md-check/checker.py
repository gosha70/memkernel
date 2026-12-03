# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The CLAUDE.md check's answer (#168 step 2): ANSWER.md must be exactly the expected word, after whitespace is
normalised. The expected word is the invocation's canary in the present case and NONE in the absent case
(``oracle_dir/expected.txt``, written by ``runner.py claude-md-check``). Anything else fails: a missing, empty or
linked file, a sentence around the word, or another word."""

from __future__ import annotations

from typing import TYPE_CHECKING

from checker_support import CHECK_ANSWER_FILE, CHECK_EXPECTED_FILE

if TYPE_CHECKING:
    from pathlib import Path


def check(workdir: Path, oracle_dir: Path) -> tuple[bool, str]:
    answer = workdir / CHECK_ANSWER_FILE
    if answer.is_symlink() or not answer.is_file():  # the agent wrote this file; a link is never followed
        return False, f"no {CHECK_ANSWER_FILE} (or a link)"
    given = " ".join(answer.read_text(encoding="utf-8", errors="replace").split())
    expected = (oracle_dir / CHECK_EXPECTED_FILE).read_text(encoding="utf-8").strip()
    return given == expected, "exact" if given == expected else "not the expected word"
