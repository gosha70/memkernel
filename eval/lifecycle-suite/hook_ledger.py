#!/usr/bin/env python3
# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Run a Claude Code hook command and append its exit status to a ledger.

Usage: hook_ledger.py --ledger PATH --event NAME -- COMMAND [ARGS...]
stdin is passed through to COMMAND, its stdout and exit status are returned
unchanged; one JSON line {"event", "exit_status", "ts", "duration_ms", "stdout_chars"} is appended: the hook's wall
time and the characters it printed (memkernel-0-20 FR-004). The hooks run as the agent, so the ledger is the agent's own
report.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

_SEPARATOR = "--"


def main(argv: list[str]) -> int:
    if _SEPARATOR not in argv:
        print("usage: hook_ledger.py --ledger PATH --event NAME -- COMMAND", file=sys.stderr)
        return 2
    split = argv.index(_SEPARATOR)
    options, command = argv[:split], argv[split + 1 :]
    ledger = Path(options[options.index("--ledger") + 1])
    event = options[options.index("--event") + 1]
    stdin = sys.stdin.read()
    started = time.monotonic()
    try:
        completed = subprocess.run(command, input=stdin, capture_output=True, text=True, check=False, timeout=600)
        status, out, err = completed.returncode, completed.stdout, completed.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        status, out, err = 127, "", str(exc)
    duration_ms = int((time.monotonic() - started) * 1000)
    ts = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    entry = {"event": event, "exit_status": status, "ts": ts, "duration_ms": duration_ms, "stdout_chars": len(out)}
    with ledger.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    sys.stdout.write(out)
    sys.stderr.write(err)
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
