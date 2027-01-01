# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Revalidation at MCP server start (#234): a client with no session-start hook (Kiro, and so TOHA) still gets
``needs_review`` on a decision whose cited file changed, once the server restarts."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from typing import TYPE_CHECKING, Any

import pytest
from mcp import Client
from mcp.types import CallToolResult, TextContent

from memkernel.config import MemKernelSettings
from memkernel.core.models import MemoryType
from memkernel.core.services import MemoryService
from memkernel.factory import build_service
from memkernel.mcp.server import STARTUP_REVALIDATION_THREAD, create_server
from tests.conftest import MockEmbedding

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.e2e

FLAG_WAIT_SECONDS = 10.0  # the pass runs in the background: recall sees its flags once it has written them
POLL_SECONDS = 0.05


def _settings(tmp_path: Path) -> MemKernelSettings:
    code = tmp_path / "code"
    code.mkdir()
    return MemKernelSettings(
        chroma_persist_path=str(tmp_path / "store" / "chroma"),
        project_root=str(code),
        state_dir=str(tmp_path / "store" / "state"),
    )


def _text(result: CallToolResult) -> str:
    item = result.content[0]
    assert isinstance(item, TextContent)
    return item.text


async def _call(client: Client, tool: str, **arguments: Any) -> Any:
    return json.loads(_text(await client.call_tool(tool, arguments=arguments)))


async def _recalled(client: Client, ref_id: str) -> dict[str, Any]:
    found = [r for r in await _call(client, "recall", query="PROJ-3 rate", top_k=8) if r["ref_id"] == ref_id]
    assert len(found) == 1, f"recall returned {ref_id} {len(found)} times, not once"
    return dict(found[0])


def _pass_running() -> bool:
    return any(t.name == STARTUP_REVALIDATION_THREAD and t.is_alive() for t in threading.enumerate())


async def test_a_restarted_server_flags_a_decision_whose_cited_file_changed_without_any_hook(tmp_path: Path) -> None:
    """No hook, no consolidate call, no admin API: the server alone. The decision is live while its file is as
    cited; after the file changes and the server restarts, recall returns it with needs_review true."""
    settings = _settings(tmp_path)
    cited = tmp_path / "code" / "billing.py"
    cited.write_text("RATE = 3\n", encoding="utf-8")
    embedding = MockEmbedding(dimension=384)
    async with Client(create_server(settings=settings, embedding=embedding)) as client:
        decision = await _call(
            client, "retain", type="decision", content="PROJ-3 keep the rate at 3", source="billing.py"
        )
        assert (await _recalled(client, decision["ref_id"]))["needs_review"] is False
    cited.write_text("RATE = 4\n", encoding="utf-8")
    async with Client(create_server(settings=settings, embedding=embedding)) as client:  # the restart
        deadline = time.monotonic() + FLAG_WAIT_SECONDS
        result = await _recalled(client, decision["ref_id"])
        while not result["needs_review"] and time.monotonic() < deadline:
            await asyncio.sleep(POLL_SECONDS)
            result = await _recalled(client, decision["ref_id"])
    assert result["needs_review"] is True
    assert result["review_reason"] == "changed"


async def test_the_revalidation_at_start_never_holds_up_the_first_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pass that writes many flags takes seconds (about 20 s for 2,500 on a 5,000-record store), so it runs beside
    the server: a request is answered while the pass is still running."""
    started, release = threading.Event(), threading.Event()

    def held_revalidate(self: MemoryService) -> dict[str, Any]:
        started.set()
        release.wait(FLAG_WAIT_SECONDS)
        return {"checked": 0, "changed": 0, "missing": 0, "cleared": 0, "unknown": 0, "flagged": []}

    monkeypatch.setattr(MemoryService, "revalidate", held_revalidate)
    async with Client(create_server(settings=_settings(tmp_path), embedding=MockEmbedding(dimension=384))) as client:
        assert started.wait(FLAG_WAIT_SECONDS)
        stored = await _call(client, "retain", type="fact", content="PROJ-3 the rate is 3")
        assert not release.is_set() and stored["ref_id"]  # answered while the pass is still held
        release.set()
    assert not _pass_running()  # shutdown waited for the released pass


async def test_the_pass_and_requests_writing_the_same_records_lose_neither_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pass writes only the review keys; ``get`` records an access (access_count, last_accessed) on the same
    records while it runs. Held until the client starts, the real pass flags every changed decision, and every
    access is kept."""
    settings = _settings(tmp_path)
    embedding = MockEmbedding(dimension=384)
    service = build_service(settings=settings, embedding=embedding)
    refs = []
    for i in range(60):
        (tmp_path / "code" / f"adr_{i}.md").write_text(f"option {i}\n", encoding="utf-8")
        refs.append(service.retain(f"PROJ-{i} use option {i}", MemoryType.DECISION, source=f"adr_{i}.md"))
    for i in range(60):
        (tmp_path / "code" / f"adr_{i}.md").write_text(f"option {i + 1}\n", encoding="utf-8")
    go, original = threading.Event(), MemoryService.revalidate

    def gated_revalidate(self: MemoryService) -> dict[str, Any]:
        go.wait(FLAG_WAIT_SECONDS)
        return original(self)

    monkeypatch.setattr(MemoryService, "revalidate", gated_revalidate)
    gets = 3
    async with Client(create_server(settings=settings, embedding=embedding)) as client:
        go.set()
        for _ in range(gets):
            for ref in refs:
                await _call(client, "get", ref_id=ref)
    assert not _pass_running()
    after = build_service(settings=settings, embedding=embedding)
    for ref in refs:
        memory = after.get(ref, touch=False)
        assert memory is not None
        assert memory.needs_review and memory.review_reason == "changed", ref
        assert memory.access_count == gets, ref


async def test_a_failed_revalidation_at_start_leaves_the_server_serving(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def failing_revalidate(self: MemoryService) -> dict[str, Any]:
        raise RuntimeError("store unreadable")

    monkeypatch.setattr(MemoryService, "revalidate", failing_revalidate)
    with caplog.at_level(logging.WARNING, logger="memkernel.mcp.server"):
        async with Client(create_server(settings=_settings(tmp_path), embedding=MockEmbedding(dimension=384))) as c:
            stored = await _call(c, "retain", type="decision", content="PROJ-3 keep the rate at 3")
            assert (await _recalled(c, stored["ref_id"]))["needs_review"] is False
    assert "revalidation at start failed" in caplog.text
