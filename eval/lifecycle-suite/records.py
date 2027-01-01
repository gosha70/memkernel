# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Session streams, receipts and their validation (specs/memkernel-0-5 FR-018).

The runner stores each Claude Code ``stream-json`` line wrapped as
``{"ts": <UTC ISO 8601>, "event": <line>}`` under the run root, outside any
checkout. ``summarise`` reduces those lines to what a receipt needs; receipts
carry counts, timestamps and sha256 digests, never content.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA_PATH = Path(__file__).with_name("receipt.schema.json")  # the current version, SCHEMA_VERSION
# Older versions, frozen as files that never change (memkernel-0-20 US2): the reader's acceptance matrix.
SCHEMA_PATHS = {
    2: Path(__file__).with_name("receipt.schema.v2.json"),  # calibration only, the 0.5 groups
    3: Path(__file__).with_name("receipt.schema.v3.json"),  # any phase, the 0.5 groups and lc-correct
    4: Path(__file__).with_name("receipt.schema.v4.json"),  # any phase, every group; one cache_write count
    5: SCHEMA_PATH,  # any phase, every group; cache writes by duration (#216, change 4)
}
# The API refused the run's key: a failure of the environment at any step, never of the arm (FR-015a (c)).
AUTHENTICATION_STATUSES = (401, 403)
AUTHENTICATION_ERROR = "authentication_failed"
SCHEMA_VERSION = 5  # 3: api_errors (FR-018, amended 2026-10-24); 4: hook telemetry and the rot fields (memkernel-0-20);
# 5: cache writes by duration (#216, change 4)
# Committed calibration receipts predate api_errors: the report reads them in its calibration section only.
CALIBRATION_ONLY_SCHEMA_VERSION = 2
API_FAILURE_SUBTYPE = "success"  # the result subtype the CLI gives a turn the API failed
NO_ERROR_KEY = "none"  # api_errors key of an error event that carries neither a status nor an error value
MEMKERNEL_TOOL_PREFIX = "mcp__memkernel__"
CONNECTED_STATUSES = frozenset({"connected", "ready"})
# A receipt's token classes (#216, change 4): from schema 5, cache writes by duration, each priced at its own rate.
# Schemas 2 to 4 hold one LEGACY_CACHE_WRITE count instead, read as 5-minute writes (token_counts).
TOKEN_CLASSES = ("input", "cache_write_5m", "cache_write_1h", "cache_read", "output")
LEGACY_CACHE_WRITE = "cache_write"


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


@dataclass
class ToolUse:
    ts: str
    name: str
    tool_id: str
    input: dict[str, Any]


@dataclass
class StreamSummary:
    """What one session's stream says, independent of who runs it."""

    init_seen: bool = False
    session_id: str = ""
    mcp_status: dict[str, str] = field(default_factory=dict)
    tool_uses: list[ToolUse] = field(default_factory=list)
    tool_results: dict[str, str] = field(default_factory=dict)
    compactions: list[str] = field(default_factory=list)
    result_texts: list[str] = field(default_factory=list)
    tokens: dict[str, int] = field(default_factory=lambda: dict.fromkeys(TOKEN_CLASSES, 0))
    # compact_boundary.pre_tokens summed: an estimate of the compaction calls' input only, which the /compact
    # step's own result reports as 0; never added into ``tokens``
    compaction_tokens_estimate: int = 0
    # compactions whose pre_tokens was missing or not a non-negative integer: their input is not in the estimate
    compaction_estimates_missing: int = 0
    # the API refused the key (a result's api_error_status, or an assistant message's error): see AUTHENTICATION_*
    authentication_failed: bool = False
    # API error events by key (FR-018): a result's api_error_status, else an assistant message's error,
    # else NO_ERROR_KEY.
    # Events, not calls: one refused call appears as an assistant message and as a result, under two keys.
    api_errors: dict[str, int] = field(default_factory=dict)

    @property
    def response(self) -> str:
        return "\n".join(self.result_texts)


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            _content_text(part.get("text", part.get("content", ""))) for part in content if isinstance(part, dict)
        )
    return json.dumps(content, sort_keys=True)


def _pre_tokens(event: dict[str, Any]) -> int | None:
    """compact_boundary.pre_tokens, or None when it is missing or not a non-negative integer: such a compaction is
    counted in compaction_estimates_missing and flagged by the report, so it can never pass as a silent 0."""
    metadata = event.get("compact_metadata")
    value = metadata.get("pre_tokens") if isinstance(metadata, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _count_error(summary: StreamSummary, key: Any) -> None:
    name = str(key) if key not in (None, "") else NO_ERROR_KEY
    summary.api_errors[name] = summary.api_errors.get(name, 0) + 1


def summarise(lines: list[dict[str, Any]], into: StreamSummary | None = None) -> StreamSummary:
    """Fold wrapped stream lines into a summary; call repeatedly for the steps of one session."""
    summary = into or StreamSummary()
    for wrapped in lines:
        ts, event = wrapped.get("ts", ""), wrapped.get("event", {})
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            summary.init_seen = True
            summary.session_id = summary.session_id or str(event.get("session_id", ""))
            for server in event.get("mcp_servers", []) or []:
                summary.mcp_status[str(server.get("name"))] = str(server.get("status"))
        elif kind == "system" and event.get("subtype") == "compact_boundary":
            summary.compactions.append(ts)
            pre_tokens = _pre_tokens(event)
            if pre_tokens is None:
                summary.compaction_estimates_missing += 1
            else:
                summary.compaction_tokens_estimate += pre_tokens
        elif kind == "assistant":
            if event.get("error") == AUTHENTICATION_ERROR:
                summary.authentication_failed = True
            if "error" in event:
                _count_error(summary, event["error"])
            for part in event.get("message", {}).get("content", []) or []:
                if isinstance(part, dict) and part.get("type") == "tool_use":
                    summary.tool_uses.append(
                        ToolUse(
                            ts=ts,
                            name=str(part.get("name")),
                            tool_id=str(part.get("id")),
                            input=part.get("input") or {},
                        )
                    )
        elif kind == "user":
            for part in event.get("message", {}).get("content", []) or []:
                if isinstance(part, dict) and part.get("type") == "tool_result":
                    summary.tool_results[str(part.get("tool_use_id"))] = _content_text(part.get("content"))
        elif kind == "result":
            if event.get("api_error_status") in AUTHENTICATION_STATUSES:
                summary.authentication_failed = True
            # An API failure ends the turn as a "success" result flagged is_error; error_max_turns and
            # error_during_execution are the agent's own failures, scored like any other (FR-015a).
            api_failure = (
                event.get("is_error") is True and event.get("subtype", API_FAILURE_SUBTYPE) == API_FAILURE_SUBTYPE
            )
            if event.get("api_error_status") is not None or api_failure:
                _count_error(summary, event.get("api_error_status"))
            summary.result_texts.append(str(event.get("result") or ""))
            usage = event.get("usage") or {}
            summary.tokens["input"] += int(usage.get("input_tokens", 0) or 0)
            # cache_creation_input_tokens is every cache write the API billed: usage.cache_creation names the 1-hour
            # ones, and the rest are 5-minute writes (all of them when it is missing or empty), so none is dropped
            written = int(usage.get("cache_creation_input_tokens", 0) or 0)
            by_duration = usage.get("cache_creation")
            hour = int(by_duration.get("ephemeral_1h_input_tokens", 0) or 0) if isinstance(by_duration, dict) else 0
            summary.tokens["cache_write_1h"] += hour
            summary.tokens["cache_write_5m"] += written - hour
            summary.tokens["cache_read"] += int(usage.get("cache_read_input_tokens", 0) or 0)
            summary.tokens["output"] += int(usage.get("output_tokens", 0) or 0)
    return summary


def token_counts(receipt: dict[str, Any]) -> dict[str, int]:
    """A receipt's tokens by TOKEN_CLASSES, at any schema version: an earlier receipt's one LEGACY_CACHE_WRITE count
    is all 5-minute writes, priced at the 5-minute rate (#216, change 4)."""
    tokens = receipt["tokens"]
    if LEGACY_CACHE_WRITE in tokens:
        tokens = {**tokens, "cache_write_5m": tokens[LEGACY_CACHE_WRITE], "cache_write_1h": 0}
    return {cls: int(tokens[cls]) for cls in TOKEN_CLASSES}


def tool_counts(summary: StreamSummary) -> dict[str, int]:
    counts: dict[str, int] = {}
    for use in summary.tool_uses:
        counts[use.name] = counts.get(use.name, 0) + 1
    return dict(sorted(counts.items()))


def tool_payload_digest(summary: StreamSummary) -> str:
    payload = [
        {"name": use.name, "input": use.input, "result": summary.tool_results.get(use.tool_id, "")}
        for use in summary.tool_uses
    ]
    return sha256_text(json.dumps(payload, sort_keys=True))


def render_transcript(prompts: list[str], summary: StreamSummary) -> str:
    """Markdown rendering of a finished session for the fs_grep arm's grep directory."""
    lines = ["# Earlier session", ""]
    for prompt in prompts:
        lines += ["## Request", "", prompt, ""]
    for use in summary.tool_uses:
        lines += [f"## Tool call: {use.name}", "", "```json", json.dumps(use.input, sort_keys=True), "```", ""]
        result = summary.tool_results.get(use.tool_id)
        if result:
            lines += ["Result:", "", "```", result, "```", ""]
    if summary.response:
        lines += ["## Response", "", summary.response, ""]
    return "\n".join(lines)


def load_schema(version: int = SCHEMA_VERSION) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(SCHEMA_PATHS[version].read_text(encoding="utf-8"))
    return loaded


def listed_test_arms(schema: dict[str, Any] | None = None) -> list[str]:
    """The test-only arms schema 4 names: their receipts validate only as test-only demo receipts."""
    return list((schema or load_schema())["testArms"])


_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "boolean": (bool,),
    "object": (dict,),
    "array": (list,),
    "null": (type(None),),
}


def _type_ok(value: Any, declared: str | list[str]) -> bool:
    names = [declared] if isinstance(declared, str) else declared
    for name in names:
        if name == "integer" and isinstance(value, bool):
            continue
        if isinstance(value, _TYPES[name]):
            return True
    return False


def _validate(value: Any, schema: dict[str, Any], path: str, errors: list[str]) -> None:
    if "type" in schema and not _type_ok(value, schema["type"]):
        errors.append(f"{path}: expected {schema['type']}, got {type(value).__name__}")
        return
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in {schema['enum']}")
    if "minimum" in schema and isinstance(value, int | float) and value < schema["minimum"]:
        errors.append(f"{path}: {value!r} is below the minimum {schema['minimum']}")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: missing {key}")
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            if key in props:
                _validate(item, props[key], f"{path}.{key}", errors)
            elif extra is False:
                errors.append(f"{path}: unexpected key {key}")
            elif isinstance(extra, dict):
                _validate(item, extra, f"{path}.{key}", errors)
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            _validate(item, schema["items"], f"{path}[{index}]", errors)


def _test_only_rule(schema: dict[str, Any], receipt: dict[str, Any]) -> dict[str, Any]:
    """Schema 4 as it applies to ``receipt`` (memkernel-0-20 US2): a test-only receipt (``test_only`` true) must name
    a test arm and be a demo receipt; every other receipt must be ``test_only`` false and name a production arm."""
    if "testArms" not in schema:
        return schema
    applied: dict[str, Any] = json.loads(json.dumps(schema))
    props = applied["properties"]
    if receipt.get("test_only") is True:
        props["arm"] = {"type": "string", "enum": list(schema["testArms"])}
        props["phase"] = {"type": "string", "enum": ["demo"]}
    else:
        props["test_only"] = {"type": "boolean", "enum": [False]}
    return applied


def validate_receipt(receipt: dict[str, Any], schema: dict[str, Any] | None = None) -> list[str]:
    """Return the schema violations of ``receipt`` against the current version (or ``schema``); empty means valid."""
    errors: list[str] = []
    _validate(receipt, _test_only_rule(schema or load_schema(), receipt), "receipt", errors)
    return errors


def calibration_only_schema() -> dict[str, Any]:
    """Version CALIBRATION_ONLY_SCHEMA_VERSION, frozen: version 3 without api_errors, for calibration only."""
    return load_schema(CALIBRATION_ONLY_SCHEMA_VERSION)


def validate_report_receipt(receipt: dict[str, Any]) -> list[str]:
    """What a report accepts (FR-018; memkernel-0-20 US2): each receipt against the frozen schema of its own version
    (2: calibration only, the 0.5 groups; 3: the 0.5 groups and lc-correct; 4 and 5: every group), and never a test-only
    receipt, so a test arm's run is never read as evidence."""
    version = receipt.get("schema_version")
    if version not in SCHEMA_PATHS:
        return [f"receipt: schema_version {version!r} is not one of {sorted(SCHEMA_PATHS)}"]
    if version == CALIBRATION_ONLY_SCHEMA_VERSION and receipt.get("phase") != "calibration":
        return [
            f"receipt: schema_version {CALIBRATION_ONLY_SCHEMA_VERSION} is accepted for calibration only, "
            f"not phase {receipt.get('phase')!r}"
        ]
    if receipt.get("test_only") is True:
        return [f"receipt: {receipt.get('arm')!r} is a test-only arm; no report accepts its receipts"]
    return validate_receipt(receipt, load_schema(version))


def read_receipts(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
