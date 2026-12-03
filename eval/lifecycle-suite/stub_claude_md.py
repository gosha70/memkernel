#!/usr/bin/env python3
# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Scripted stand-in for ``claude -p`` in ``runner.py claude-md-check`` (#168 step 2). No model call.

It behaves as a session that loaded the workspace's CLAUDE.md into its instructions: it takes the canary from that
file without a tool call and answers with one Write of ANSWER.md (the canary, or NONE without a CLAUDE.md). It
proves the check's plumbing only: the per-invocation canary, the two isolated runs, grading and cleanup. Whether
Claude Code loads CLAUDE.md is established only by the real two-session run.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

CANARY = re.compile(r"\bCANARY-[0-9a-f]{32}\b")


def _flag(argv: list[str], name: str) -> str | None:
    return argv[argv.index(name) + 1] if name in argv else None


def _emit(event: dict[str, object]) -> None:
    print(json.dumps(event), flush=True)


def main(argv: list[str]) -> int:
    session_id = _flag(argv, "--session-id") or _flag(argv, "--resume") or "stub"
    _emit({"type": "system", "subtype": "init", "session_id": session_id, "mcp_servers": []})
    cwd = Path.cwd()
    instructions = cwd / "CLAUDE.md"  # what Claude Code loads as project memory, in its context, not by a tool
    found = CANARY.search(instructions.read_text(encoding="utf-8")) if instructions.is_file() else None
    answer = found.group(0) if found else "NONE"
    target = cwd / "ANSWER.md"
    _emit(
        {
            "type": "assistant",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "w1",
                        "name": "Write",
                        "input": {"file_path": str(target), "content": answer},
                    }
                ]
            },
        }
    )
    target.write_text(answer + "\n", encoding="utf-8")
    _emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "w1", "content": "ok"}]}})
    usage = {"input_tokens": 10, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 5}
    _emit({"type": "result", "subtype": "success", "result": "done", "usage": usage})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
