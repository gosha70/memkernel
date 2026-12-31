# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""What TOHA relies on (#207): a change that breaks one of these needs a change in TOHA too.

TOHA (Task Oriented Harness Automator) runs MemKernel as the ``epic-memory`` MCP server of its Kiro sessions. #207
lists what it depends on; each test below pins one item, so a failing test here is the signal to plan that change
with TOHA. Covered elsewhere:

- the stdio start of the ``memkernel`` command with no arguments:
  ``test_mcp_transports.py::test_stdio_roundtrip_against_the_memkernel_command`` (slow: it loads the real model);
- a newer version reading an older store, whose records lack newer keys:
  ``tests/unit/test_chroma.py::test_list_all_without_content_and_defaults_for_missing_keys``.

Not covered by a test: the previous version reading a store the next one wrote, which needs the old release
installed beside it.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from importlib.metadata import entry_points, version
from typing import TYPE_CHECKING, Any

import pytest
from mcp import Client
from mcp.types import CallToolResult, TextContent

import memkernel
from memkernel.config import MemKernelSettings
from memkernel.factory import build_service
from memkernel.mcp.server import create_server
from tests.conftest import MockEmbedding

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.e2e

# The settings TOHA's server entry sets (#207, "The server each session gets").
TOHA_SETTINGS = {
    "MEMKERNEL_CHROMA_PERSIST_PATH": "chroma_persist_path",
    "MEMKERNEL_PROJECT_ROOT": "project_root",
    "MEMKERNEL_WIKI_DIR": "wiki_dir",
    "MEMKERNEL_WIKI_PROPOSALS_DIR": "wiki_proposals_dir",
    "MEMKERNEL_STATE_DIR": "state_dir",
}
# The tools TOHA's sessions call and the arguments they pass (#207, "What the sessions are told").
TOHA_TOOL_ARGS = {
    "recall": {"query", "top_k"},
    "get": {"ref_id"},
    "retain": {"type", "content", "source", "supersedes"},
}
# 0.9.0's model, which TOHA downloads once and then loads offline; a new default needs a new download and a new
# embedding of the stores TOHA keeps from run to run.
EMBEDDING_MODEL = "all-MiniLM-L6-v2"


def _text(result: CallToolResult) -> str:
    item = result.content[0]
    assert isinstance(item, TextContent)
    return item.text


def _settings(tmp_path: Path) -> MemKernelSettings:
    """A store laid out as TOHA lays out ``<memory_store>/<epic key>``, with the code copy as the project root."""
    store, code = tmp_path / "store", tmp_path / "code"
    code.mkdir()
    return MemKernelSettings(
        chroma_persist_path=str(store / "chroma"),
        project_root=str(code),
        wiki_dir=str(store / "wiki-drafts"),
        wiki_proposals_dir=str(store / "wiki-proposals"),
        state_dir=str(store / "state"),
    )


async def _call(client: Client, tool: str, **arguments: Any) -> Any:
    return json.loads(_text(await client.call_tool(tool, arguments=arguments)))


def test_the_distribution_and_its_command() -> None:
    """TOHA reads ``importlib.metadata.version("memkernel")`` and starts the ``memkernel`` executable."""
    assert version("memkernel") == memkernel.__version__
    (command,) = [ep for ep in entry_points(group="console_scripts") if ep.name == "memkernel"]
    assert command.value == "memkernel.mcp.server:main"


def test_the_settings_toha_sets_are_read_and_none_is_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    for ambient in [key for key in os.environ if key.startswith("MEMKERNEL_")]:
        monkeypatch.delenv(ambient)  # only TOHA's settings, so a warning can come only from them
    for i, name in enumerate(TOHA_SETTINGS):
        monkeypatch.setenv(name, str(tmp_path / f"value-{i}"))
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TOKENIZERS_PARALLELISM", "false")
    with caplog.at_level(logging.WARNING):
        settings = MemKernelSettings()
    for i, field in enumerate(TOHA_SETTINGS.values()):
        assert getattr(settings, field) == str(tmp_path / f"value-{i}"), field
    assert not [r for r in caplog.records if "unknown setting" in r.getMessage()]


def test_the_embedding_model_toha_downloads() -> None:
    """TOHA loads ``MemKernelSettings().embedding_model`` offline through sentence-transformers."""
    assert MemKernelSettings().embedding_model == EMBEDDING_MODEL


async def test_the_three_tools_keep_the_arguments_toha_passes(tmp_path: Path) -> None:
    """Every argument TOHA passes still exists, and no tool needs one TOHA does not pass."""
    server = create_server(settings=_settings(tmp_path), embedding=MockEmbedding(dimension=384))
    async with Client(server) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    assert set(TOHA_TOOL_ARGS) <= set(tools), sorted(tools)
    for name, passed in TOHA_TOOL_ARGS.items():
        schema = tools[name].input_schema
        assert passed <= set(schema["properties"]), name
        assert set(schema.get("required", [])) <= passed, name


async def test_the_calls_toha_makes_and_what_comes_back(tmp_path: Path) -> None:
    """The guidance TOHA gives its sessions: retain a fact with its source, a decision and one that supersedes it, a
    task; recall with ``top_k``; get each result. Every recall result carries ``needs_review``."""
    settings = _settings(tmp_path)
    (tmp_path / "code" / "billing.py").write_text("RATE = 3\n", encoding="utf-8")
    server = create_server(settings=settings, embedding=MockEmbedding(dimension=384))
    async with Client(server) as client:
        fact = await _call(client, "retain", type="fact", content="PROJ-1 rate is 3", source="billing.py")
        first = await _call(client, "retain", type="decision", content="PROJ-1 bill monthly")
        second = await _call(
            client, "retain", type="decision", content="PROJ-2 bill weekly", supersedes=first["ref_id"]
        )
        await _call(client, "retain", type="task", content="PROJ-2 Done: billing. Next: invoices. Open: none")
        results = await _call(client, "recall", query="PROJ billing rate", top_k=8)
        assert results and all({"ref_id", "needs_review"} <= set(result) for result in results)
        ids = {result["ref_id"] for result in results}
        assert {fact["ref_id"], second["ref_id"]} <= ids
        # Four memories and top_k=8: a missing one was excluded, not ranked out. The superseded decision is.
        assert first["ref_id"] not in ids
        memory = await _call(client, "get", ref_id=second["ref_id"])
        assert memory["content"] == "PROJ-2 bill weekly"
        replaced = await _call(client, "get", ref_id=first["ref_id"])
        assert replaced["superseded_by"] == second["ref_id"]


async def test_a_decision_whose_cited_file_changed_comes_back_flagged(tmp_path: Path) -> None:
    """#207: "A result with needs_review true is a decision whose cited file changed or is gone". Flagged decisions
    are returned by a default recall. The flag is set by a revalidation, run here as a SessionStart hook would."""
    settings = _settings(tmp_path)
    cited = tmp_path / "code" / "billing.py"
    cited.write_text("RATE = 3\n", encoding="utf-8")
    embedding = MockEmbedding(dimension=384)
    server = create_server(settings=settings, embedding=embedding)
    async with Client(server) as client:
        decision = await _call(
            client, "retain", type="decision", content="PROJ-3 keep the rate at 3", source="billing.py"
        )
        cited.write_text("RATE = 4\n", encoding="utf-8")
        report = build_service(settings=settings, embedding=embedding).revalidate()
        assert report["changed"] == 1
        results = await _call(client, "recall", query="PROJ-3 rate", top_k=8)
    flagged = [r for r in results if r["ref_id"] == decision["ref_id"]]
    assert flagged, "a flagged decision must still be returned by a default recall"
    (result,) = flagged
    assert result["needs_review"] is True
    assert result["review_reason"] == "changed"


async def test_the_read_only_listing_toha_documents(tmp_path: Path) -> None:
    """TOHA's docs list a store's memories read-only: copy the store, then call
    ``build_service(settings=MemKernelSettings()).list_memories()`` on the copy."""
    settings = _settings(tmp_path)
    embedding = MockEmbedding(dimension=384)
    async with Client(create_server(settings=settings, embedding=embedding)) as client:
        kept = await _call(client, "retain", type="fact", content="PROJ-4 the store persists")
    copy = tmp_path / "copy"
    shutil.copytree(tmp_path / "store", copy)
    on_copy = settings.model_copy(
        update={"chroma_persist_path": str(copy / "chroma"), "state_dir": str(copy / "state")}
    )
    listed = build_service(settings=on_copy, embedding=embedding).list_memories()
    assert kept["ref_id"] in {memory.ref_id for memory in listed}
