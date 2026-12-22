#!/usr/bin/env python3
# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Count the tokens of a run's SessionStart blocks (specs/memkernel-0-20-context-rescue-evidence FR-004, D10 (d)).

The runner keeps each SessionStart block's text under ``<run>/hook-blocks/<sha256>.txt``; a receipt's SessionStart
entry names its block by ``block_sha256`` and leaves ``tokens`` null. This script counts each block with the Messages
API's token-counting endpoint for the run's model, outside any agent session, and appends one line per block to
``<run>/hook-tokens.jsonl``: ``{"block_sha256", "model", "input_tokens", "counted_at"}``. A block already counted for
the model is skipped. Only SessionStart blocks are counted: Claude Code adds no other hook's output to the model's
context, so those hooks' receipts say "not applicable".

It calls the API with ``ANTHROPIC_API_KEY``, over plain HTTPS with the standard library (no new dependency), and runs
only with the owner's go. The count is of a one-message request holding the block, so it includes that request's own
few tokens of framing.

    count_tokens.py --run RUN_DIR --model MODEL
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

ENDPOINT = "https://api.anthropic.com/v1/messages/count_tokens"
API_VERSION = "2026-10-21"
BLOCKS_DIR = "hook-blocks"  # runner.HOOK_BLOCKS_DIR
TOKENS_FILE = "hook-tokens.jsonl"
TIMEOUT_S = 60.0


def post(url: str, headers: dict[str, str], body: bytes) -> dict[str, Any]:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310 (a fixed https URL)
        parsed: dict[str, Any] = json.loads(response.read().decode("utf-8"))
    return parsed


def count_block(
    text: str, model: str, key: str, transport: Callable[[str, dict[str, str], bytes], dict[str, Any]]
) -> int:
    headers = {"x-api-key": key, "anthropic-version": API_VERSION, "content-type": "application/json"}
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": text}]}).encode("utf-8")
    reply = transport(ENDPOINT, headers, body)
    tokens = reply.get("input_tokens")
    if not isinstance(tokens, int) or isinstance(tokens, bool):
        raise ValueError(f"count_tokens returned no input_tokens: {reply!r}")
    return tokens


def counted(run: Path, model: str) -> set[str]:
    path = run / TOKENS_FILE
    if not path.is_file():
        return set()
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {line["block_sha256"] for line in lines if line.get("model") == model}


def count_run(
    run: Path,
    model: str,
    key: str,
    transport: Callable[[str, dict[str, str], bytes], dict[str, Any]] = post,
) -> int:
    """Count every block of ``run`` not yet counted for ``model``; return how many were counted now."""
    blocks = sorted((run / BLOCKS_DIR).glob("*.txt"))
    done = counted(run, model)
    new = 0
    with (run / TOKENS_FILE).open("a", encoding="utf-8") as sink:
        for block in blocks:
            digest = block.stem
            if digest in done:
                continue
            tokens = count_block(block.read_text(encoding="utf-8"), model, key, transport)
            stamp = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
            line = {"block_sha256": digest, "model": model, "input_tokens": tokens, "counted_at": stamp}
            sink.write(json.dumps(line, sort_keys=True) + "\n")
            sink.flush()
            new += 1
    return new


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--run", type=Path, required=True, help="the run directory (holds hook-blocks/)")
    parser.add_argument("--model", required=True, help="the run's model, as its receipts name it")
    args = parser.parse_args(argv)
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        print("count_tokens: ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 2
    if not (args.run / BLOCKS_DIR).is_dir():
        print(f"count_tokens: {args.run / BLOCKS_DIR} does not exist", file=sys.stderr)
        return 2
    try:
        new = count_run(args.run, args.model, key)
    except (urllib.error.URLError, ValueError) as exc:
        print(f"count_tokens: {exc}", file=sys.stderr)
        return 1
    print(f"count_tokens: {new} block(s) counted for {args.model}; {args.run / TOKENS_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
