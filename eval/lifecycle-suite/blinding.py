# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The blinding check (specs/memkernel-0-20-context-rescue-evidence FR-005, plan.md §1): nothing in the agent's session
names the task, the arm, the variant or the runtime's version.

What the agent can read: every file of its session as the harness kept it (the workspace, home and configuration,
``mcp.json``, the settings, the instruction, the stream, the hook ledger and the recall-log copy), every path in that
session relative to its folder (the agent ran it staged under a neutral name), and the command line and environment
each of its invocations got. The settings name each hook's command with its runtime's paths, and ``/compact`` prints
those commands to the agent, so a runtime installed under a folder named for its version or arm fails here.

The test suite runs it on the stub runs (tests/unit/_blinding.py), and ``run.sh demo`` on the image's own wiring
(runner.mk05_demo). It reads the session, not the runtime folders: each venv's ``dist-info`` names its version, which
an agent that searches the filesystem can still find (a disclosure, tasks.md US1). Standard library only.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable

RUNTIME_WORDS = ("mk05", "standin", "0.5.0rc1", "0.10.0", "641a508")
# The public embedding model the hooks may download into the session's home names nothing of the run; its files are
# large and binary, so their contents are not read (their paths still are).
MODEL_CACHE = (".cache", "huggingface")
VARIANT_WORDS = ("with_effect", "effect_removed")
CONTEXT_CHARS = 80
SHORT_SHA = 7
ARMS_DIR = Path(__file__).resolve().parent / "arms"  # runner.ARMS_DIR
ARM_CONFIG = "config.frozen.json"


def forbidden(task_id: str, arm: str, arms_dir: Path = ARMS_DIR) -> list[str]:
    """The words that unblind a session of ``task_id`` in ``arm``: these, the runtime words, the variants, and every
    production arm's pin (``pin_words``), so an arm added later is covered without editing this list. Refuses an arms
    folder with no pinned arm, which would leave only the fixed words."""
    if not (pins := pin_words(arms_dir)):
        raise ValueError(f"{arms_dir}: no pinned arm, so no runtime version or commit to check for")
    return list(dict.fromkeys([task_id, arm, *RUNTIME_WORDS, *VARIANT_WORDS, *pins]))


def pin_words(arms_dir: Path = ARMS_DIR) -> list[str]:
    """Each pinned arm's version, and its source's and hooks' commits in full and short."""
    words: list[str] = []
    for config in sorted(arms_dir.glob(f"*/{ARM_CONFIG}")):
        pin: dict[str, Any] = json.loads(config.read_text(encoding="utf-8")).get("pin") or {}
        commits = [(pin.get("source") or {}).get("commit"), (pin.get("hooks") or {}).get("ref")]
        words += [w for w in (pin.get("version"), *commits) if w]
        words += [c[:SHORT_SHA] for c in commits if c]
    return words


def leaks(session: Path, words: list[str], invocations: Iterable[tuple[list[str], dict[str, str]]] = ()) -> list[str]:
    """Each place one of ``words`` appears in what the agent of ``session`` could read, with its context; empty when
    the session is blind. A session with neither ``mcp.json`` nor the settings is reported (nothing to check), and so
    is each file that cannot be read: what is not read is not shown blind. A symlink's target text is checked; a
    symlinked folder is not descended into (the files there are not the session's)."""
    if not ((session / "mcp.json").is_file() or (session / "settings.json").is_file()):
        return [f"{session}: no mcp.json or settings.json, so no wiring to check"]
    readable: list[tuple[str, str]] = []
    unread: list[str] = []
    for path in sorted(session.rglob("*")):
        relative = str(path.relative_to(session))
        readable.append((relative, relative))  # the agent saw these paths staged under a neutral name
        parts = path.relative_to(session).parts
        in_model_cache = any(parts[i : i + 2] == MODEL_CACHE for i in range(len(parts) - 1))
        if path.is_symlink():  # its target is what the agent reads; the file it points to is not the session's
            readable.append((relative, os.readlink(path)))
            continue
        if not path.is_file() or in_model_cache:
            continue
        try:
            readable.append((relative, path.read_text(encoding="utf-8", errors="replace")))
        except OSError as exc:
            unread.append(f"{relative}: not read ({exc.strerror or exc})")
    for cmd, env in invocations:
        readable.append(("command line", " ".join(cmd)))
        readable.append(("environment", json.dumps(env)))
    found: list[str] = list(unread)
    for word in words:  # a whole word: "standin" in "memkernel_fixed_standin", never in "standing"
        pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])")
        for where, text in readable:
            if match := pattern.search(text):
                found.append(f"{word!r} in {where}: …{_around(text, match.start(), match.end())}…")
    return found


def _around(text: str, start: int, end: int) -> str:
    return text[max(0, start - CONTEXT_CHARS) : end + CONTEXT_CHARS]
