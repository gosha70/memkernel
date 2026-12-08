"""E2E tests: MCP client round-trip in process (mcp.Client on the server object)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from mcp import Client
from mcp.types import CallToolResult, TextContent

from memkernel.config import MemKernelSettings
from memkernel.mcp.server import create_server
from tests.conftest import MockEmbedding


def _text(result: CallToolResult) -> str:
    """Extract text from the first content block of a tool result."""
    item = result.content[0]
    assert isinstance(item, TextContent)
    return item.text


def _test_settings() -> MemKernelSettings:
    """Settings for E2E tests — ephemeral ChromaDB, unique project."""
    import uuid

    return MemKernelSettings(
        project_id=f"e2e_{uuid.uuid4().hex[:8]}",
        chroma_persist_path="",  # empty string triggers EphemeralClient in ChromaVectorStore
    )


@pytest.mark.e2e
async def test_in_process_roundtrip_retain_recall_get_forget() -> None:
    """Full MCP round-trip: retain → recall → get → forget → recall (empty)."""
    settings = _test_settings()
    mock_emb = MockEmbedding(dimension=384)
    server = create_server(settings=settings, embedding=mock_emb)

    async with Client(server) as client:
        # 1. Retain a decision
        result = await client.call_tool(
            "retain",
            arguments={
                "content": "We decided to use PostgreSQL for the user database",
                "type": "decision",
                "session_id": "session-1",
            },
        )
        retain_response = json.loads(_text(result))
        ref_id = retain_response["ref_id"]
        assert ref_id

        # 2. Recall by query
        result = await client.call_tool(
            "recall",
            arguments={"query": "database decision", "top_k": 5},
        )
        recall_response = json.loads(_text(result))
        assert len(recall_response) >= 1
        first = recall_response[0]
        assert first["ref_id"] == ref_id
        assert "preview" in first
        assert "score" in first
        assert "token_count" in first
        assert "type" in first
        assert "timestamp" in first
        # ArtifactRef must NOT contain checkpoint (FR-003)
        assert "checkpoint" not in first

        # 3. Get full content
        result = await client.call_tool("get", arguments={"ref_id": ref_id})
        get_response = json.loads(_text(result))
        assert get_response["content"] == "We decided to use PostgreSQL for the user database"
        assert get_response["type"] == "decision"
        assert get_response["session_id"] == "session-1"

        # 4. Forget
        result = await client.call_tool("forget", arguments={"ref_id": ref_id})
        forget_response = json.loads(_text(result))
        assert forget_response["deleted"] is True

        # 5. Recall should return empty
        result = await client.call_tool(
            "recall",
            arguments={"query": "database decision", "top_k": 5},
        )
        recall_after = json.loads(_text(result))
        assert len(recall_after) == 0


@pytest.mark.e2e
async def test_dedup_same_content_same_type_returns_same_ref_id() -> None:
    """Retaining identical content+type returns the same ref_id (ADR-5)."""
    settings = _test_settings()
    mock_emb = MockEmbedding(dimension=384)
    server = create_server(settings=settings, embedding=mock_emb)

    async with Client(server) as client:
        content = "Always use snake_case for Python function names"

        r1 = await client.call_tool(
            "retain",
            arguments={"content": content, "type": "convention", "session_id": "s1"},
        )
        ref_id_1 = json.loads(_text(r1))["ref_id"]

        r2 = await client.call_tool(
            "retain",
            arguments={"content": content, "type": "convention", "session_id": "s2"},
        )
        ref_id_2 = json.loads(_text(r2))["ref_id"]

        assert ref_id_1 == ref_id_2

        # session_id should be updated to s2
        result = await client.call_tool("get", arguments={"ref_id": ref_id_1})
        memory = json.loads(_text(result))
        assert memory["session_id"] == "s2"


@pytest.mark.e2e
async def test_dedup_same_content_different_type_creates_new_memory() -> None:
    """Same content with different type creates a separate memory (ADR-5 widened key)."""
    settings = _test_settings()
    mock_emb = MockEmbedding(dimension=384)
    server = create_server(settings=settings, embedding=mock_emb)

    async with Client(server) as client:
        content = "The auth service uses JWT tokens"

        r1 = await client.call_tool(
            "retain",
            arguments={"content": content, "type": "decision"},
        )
        ref_id_1 = json.loads(_text(r1))["ref_id"]

        r2 = await client.call_tool(
            "retain",
            arguments={"content": content, "type": "episode"},
        )
        ref_id_2 = json.loads(_text(r2))["ref_id"]

        assert ref_id_1 != ref_id_2


@pytest.mark.e2e
async def test_recall_with_type_filter() -> None:
    """Recall with type filter returns only matching type."""
    settings = _test_settings()
    mock_emb = MockEmbedding(dimension=384)
    server = create_server(settings=settings, embedding=mock_emb)

    async with Client(server) as client:
        await client.call_tool(
            "retain",
            arguments={"content": "Use React for frontend", "type": "decision"},
        )
        await client.call_tool(
            "retain",
            arguments={"content": "Sprint planning every Monday", "type": "episode"},
        )

        result = await client.call_tool(
            "recall",
            arguments={"query": "React frontend planning", "type": "decision"},
        )
        refs = json.loads(_text(result))
        assert all(r["type"] == "decision" for r in refs)


@pytest.mark.e2e
async def test_get_not_found() -> None:
    """Get with non-existent ref_id returns error."""
    settings = _test_settings()
    mock_emb = MockEmbedding(dimension=384)
    server = create_server(settings=settings, embedding=mock_emb)

    async with Client(server) as client:
        result = await client.call_tool("get", arguments={"ref_id": "nonexistent-id"})
        response = json.loads(_text(result))
        assert response["error"] == "not_found"


@pytest.mark.e2e
async def test_checkpoint_roundtrip_simulated_compaction() -> None:
    """US4: retain decisions + checkpoint → recall recovers both after compaction.

    Scenario:
      1. Pre-compaction session: store two architectural decisions.
      2. Pre-compaction: store a checkpoint snapshot (type=episode, checkpoint=True)
         summarising the session state.
      3. Context compaction occurs (simulated — no MCP action required; the server
         retains all memories while the client context is cleared).
      4. Post-compaction session: recall(checkpoint_only=True) returns ONLY the
         checkpoint snapshot, most recent first.
      5. Unrestricted recall returns decisions AND the checkpoint.
    """
    settings = _test_settings()
    mock_emb = MockEmbedding(dimension=384)
    server = create_server(settings=settings, embedding=mock_emb)

    async with Client(server) as client:
        pre_session = "pre-compaction"

        # 1. Store decisions before compaction
        r = await client.call_tool(
            "retain",
            arguments={
                "content": "Use PostgreSQL as the primary data store",
                "type": "decision",
                "session_id": pre_session,
            },
        )
        decision_ref_1 = json.loads(_text(r))["ref_id"]

        r = await client.call_tool(
            "retain",
            arguments={
                "content": "Authentication uses short-lived JWTs with refresh tokens",
                "type": "decision",
                "session_id": pre_session,
            },
        )
        decision_ref_2 = json.loads(_text(r))["ref_id"]

        # 2. Store checkpoint snapshot (type=episode, checkpoint=True)
        checkpoint_content = (
            "SESSION CHECKPOINT\n"
            "Decisions made: PostgreSQL for storage, JWT auth with refresh tokens.\n"
            "Next: implement the user service."
        )
        r = await client.call_tool(
            "retain",
            arguments={
                "content": checkpoint_content,
                "type": "episode",
                "checkpoint": True,
                "session_id": pre_session,
            },
        )
        checkpoint_ref = json.loads(_text(r))["ref_id"]

        # 3. Context compaction happens here (simulated — server state unchanged).
        #    A new session begins; no session_id filter on recovery calls.

        # 4. checkpoint_only=True must return ONLY the checkpoint, not decisions.
        #    No session_id filter — checkpoints are retrieved across sessions;
        #    that is precisely what makes them useful after compaction.
        r = await client.call_tool(
            "recall",
            arguments={
                "query": "session state decisions",
                "checkpoint_only": True,
                "top_k": 10,
            },
        )
        checkpoint_results = json.loads(_text(r))
        checkpoint_ids = {ref["ref_id"] for ref in checkpoint_results}
        assert checkpoint_ref in checkpoint_ids, "checkpoint not recovered after compaction"
        assert decision_ref_1 not in checkpoint_ids, "checkpoint_only leaked a non-checkpoint decision"
        assert decision_ref_2 not in checkpoint_ids, "checkpoint_only leaked a non-checkpoint decision"

        # 5. Unrestricted recall must surface decisions and checkpoint
        r = await client.call_tool(
            "recall",
            arguments={"query": "PostgreSQL JWT auth session decisions", "top_k": 10},
        )
        all_results = json.loads(_text(r))
        all_ids = {ref["ref_id"] for ref in all_results}
        assert decision_ref_1 in all_ids, "decision 1 missing after compaction"
        assert decision_ref_2 in all_ids, "decision 2 missing after compaction"
        assert checkpoint_ref in all_ids, "checkpoint missing from unrestricted recall"


@pytest.mark.e2e
async def test_tool_count_under_10() -> None:
    """FR-013: Total MCP tool count must be under 10."""
    settings = _test_settings()
    mock_emb = MockEmbedding(dimension=384)
    server = create_server(settings=settings, embedding=mock_emb)

    async with Client(server) as client:
        tools = await client.list_tools()
        tool_names = [t.name for t in tools.tools]
        assert len(tool_names) < 10
        assert set(tool_names) == {
            "retain",
            "recall",
            "get",
            "forget",
            "promote",
            "consolidate",
            "ask",
            "wiki_export",
            "wiki_import",
        }


@pytest.mark.e2e
async def test_tiered_memory_roundtrip_promote_consolidate() -> None:
    """Short-term observation -> consolidate lists it -> promote to long-term fact -> tier filter."""
    settings = _test_settings()
    server = create_server(settings=settings, embedding=MockEmbedding(dimension=384))

    async with Client(server) as client:
        result = await client.call_tool(
            "retain",
            arguments={"content": "pytest needs MEMKERNEL_PROJECT_ID set", "type": "observation", "tags": ["ci"]},
        )
        obs_ref = json.loads(_text(result))["ref_id"]

        result = await client.call_tool("get", arguments={"ref_id": obs_ref})
        assert json.loads(_text(result))["tier"] == "short_term"

        result = await client.call_tool("consolidate", arguments={})
        report = json.loads(_text(result))
        assert report["purged"] == 0
        assert [c["ref_id"] for c in report["candidates"]] == [obs_ref]

        result = await client.call_tool(
            "promote",
            arguments={"ref_id": obs_ref, "type": "fact", "content": "CI sets MEMKERNEL_PROJECT_ID for pytest."},
        )
        promoted = json.loads(_text(result))
        assert promoted["promoted_from"] == obs_ref

        result = await client.call_tool("recall", arguments={"query": "MEMKERNEL_PROJECT_ID", "tier": "long_term"})
        refs = json.loads(_text(result))
        assert [r["ref_id"] for r in refs] == [promoted["ref_id"]]
        assert refs[0]["tier"] == "long_term"

        result = await client.call_tool("consolidate", arguments={})
        assert json.loads(_text(result))["candidates"] == []


@pytest.mark.e2e
async def test_wiki_export_reports_an_uncertain_outcome(tmp_path: object, monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-008/FR-009: an uncertain outcome carries gate_error, uncertain_outcome and proposal, and no written page."""
    from memkernel.wiki.sync import ExportReport, WikiExporter

    uncertain = ExportReport(
        skipped=1,
        gate_error="wiki-studio failed during its commit: index.md",
        proposal="memkernel-export-x",
        uncertain_outcome="wiki-studio's outcome is uncertain: memkernel's pages may be on disk (decisions/a.md)",
    )
    monkeypatch.setattr(WikiExporter, "export", lambda self: uncertain)
    settings = MemKernelSettings(
        project_id=f"e2e_{__import__('uuid').uuid4().hex[:8]}",
        chroma_persist_path="",
        wiki_dir=f"{tmp_path}/wiki",
        project_root=str(tmp_path),
    )
    server = create_server(settings=settings, embedding=MockEmbedding(dimension=384))

    async with Client(server) as client:
        export = json.loads(_text(await client.call_tool("wiki_export", arguments={})))

    assert export["written"] == [] and export["gate_error"] == uncertain.gate_error
    assert export["uncertain_outcome"] == uncertain.uncertain_outcome and export["proposal"] == "memkernel-export-x"
    assert "archive_hint" not in export and "receipt_error" not in export


@pytest.mark.e2e
async def test_wiki_export_import_roundtrip(tmp_path: object) -> None:
    """wiki_export compiles long-term memories to pages; wiki_import indexes curated pages."""
    from pathlib import Path

    wiki_dir = Path(str(tmp_path)) / "wiki"
    settings = MemKernelSettings(
        project_id=f"e2e_{__import__('uuid').uuid4().hex[:8]}",
        chroma_persist_path="",
        wiki_dir=str(wiki_dir),
        project_root=str(tmp_path),  # the gate's proposals default to <project_root>/.memkernel/wiki-proposals
    )
    server = create_server(settings=settings, embedding=MockEmbedding(dimension=384))

    async with Client(server) as client:
        decision = json.loads(
            _text(
                await client.call_tool(
                    "retain", arguments={"content": "Use arq for background jobs", "type": "decision"}
                )
            )
        )["ref_id"]
        await client.call_tool("retain", arguments={"content": "ran tests", "type": "episode"})

        result = await client.call_tool("wiki_export", arguments={})
        export = json.loads(_text(result))
        assert export["written"] == ["decisions/use-arq-for-background-jobs.md"]
        assert (wiki_dir / "index.md").is_file() and (wiki_dir / "log.md").is_file()
        assert "lint" in export  # wiki-studio findings with the extra, null + lint_hint without it
        if export["lint"] is None:
            assert export["lint_hint"]
        else:
            assert export["lint"]["violations"] == []
            assert export["proposal"].startswith("memkernel-export-")  # the gate's receipt keys (FR-008)
            assert export["submission_digest"] and export["archived_dir"]
            assert "archive_hint" not in export and "receipt_error" not in export
            assert "uncertain_outcome" not in export

        # Curate the draft, then import it: recall must return the curated page version.
        page = wiki_dir / "decisions/use-arq-for-background-jobs.md"
        page.write_text(page.read_text().replace("status: draft", "status: stable"))
        if export["lint"] is not None:  # with the extra the import is governed: the curator approves the page
            import wiki_studio.api as studio
            from wiki_studio.paths import WikiPaths

            studio.approve(
                ["decisions/use-arq-for-background-jobs.md"],
                WikiPaths.for_root(Path(str(tmp_path)), wiki_dir=wiki_dir),
                by="curator",
            )
        result = await client.call_tool("wiki_import", arguments={"wiki_dir": str(wiki_dir)})
        imported = json.loads(_text(result))
        assert imported["imported"] == ["decisions/use-arq-for-background-jobs.md"]
        assert imported["governed"] is (export["lint"] is not None)  # approved-only with the extra (FR-011)
        assert "import_error" not in imported
        if imported["governed"]:  # memkernel-0-18 FR-005: the approved page's memory is linked to its source
            assert imported["linked"] == [{"page": "decisions/use-arq-for-background-jobs.md", "ref_id": decision}]
        else:  # D6: only the governed import links
            assert "linked" not in imported
        assert "unlinked" not in imported

        result = await client.call_tool("recall", arguments={"query": "arq background jobs", "tier": "long_term"})
        refs = json.loads(_text(result))
        if imported["governed"]:  # the page is shown, not its source beside it
            assert decision not in [r["ref_id"] for r in refs]
        result = await client.call_tool("get", arguments={"ref_id": refs[0]["ref_id"]})
        top = json.loads(_text(result))
        assert "wiki" in top["tags"]
        assert top["importance"] == 0.9

        # Second export must not re-emit the page that now exists.
        result = await client.call_tool("wiki_export", arguments={})
        assert json.loads(_text(result))["written"] == []


@pytest.mark.e2e
async def test_wiki_tools_require_a_directory() -> None:
    """Without MEMKERNEL_WIKI_DIR and without wiki_dir the wiki tools report an error."""
    server = create_server(settings=_test_settings(), embedding=MockEmbedding(dimension=384))
    async with Client(server) as client:
        result = await client.call_tool("wiki_export", arguments={})
        assert result.is_error
        assert "No wiki directory: pass wiki_dir or set MEMKERNEL_WIKI_DIR" in _text(result)


@pytest.mark.e2e
async def test_document_roundtrip_retain_ask_recall() -> None:
    """US1/US2: retain(type=document) -> ask -> recall(tier=long_term) through the MCP client."""
    marker = "the escape hatch is spelled QUETZALCOATL-7741"
    rows = [f"line {i}: filler prose about nothing in particular" for i in range(300)]
    rows[200] = marker
    body = "\n".join(rows)
    settings = _test_settings()
    server = create_server(settings=settings, embedding=MockEmbedding(dimension=384))

    async with Client(server) as client:
        result = await client.call_tool(
            "retain", arguments={"content": body, "type": "document", "source": "specs/escape.md"}
        )
        ref_id = json.loads(_text(result))["ref_id"]

        # get() returns the summary, never the body
        result = await client.call_tool("get", arguments={"ref_id": ref_id})
        summary = json.loads(_text(result))
        assert summary["type"] == "document"
        assert len(summary["content"]) <= settings.document_summary_chars + 200
        assert marker not in summary["content"]
        assert "chunk_refs" not in summary

        # ask() consults the body through the local reasoner
        result = await client.call_tool(
            "ask", arguments={"ref_id": ref_id, "question": "how is the escape hatch spelled QUETZALCOATL-7741"}
        )
        answer = json.loads(_text(result))
        assert answer["mode"] == "rag"
        assert any(marker in c for c in answer["citations"])
        assert set(answer) == {"answer", "mode", "citations", "usage"}

        result = await client.call_tool("ask", arguments={"ref_id": "missing", "question": "?"})
        assert json.loads(_text(result))["error"] == "not_found"

        result = await client.call_tool("ask", arguments={"ref_id": ref_id, "question": "?", "mode": "hybrid"})
        assert result.is_error and "unknown ask mode 'hybrid'" in _text(result)

        # recall by a phrase deep in the document returns the document once, no chunk records
        result = await client.call_tool("recall", arguments={"query": "QUETZALCOATL-7741", "tier": "long_term"})
        refs = json.loads(_text(result))
        assert [r["ref_id"] for r in refs] == [ref_id]


@pytest.mark.e2e
async def test_code_reretain_supersedes_previous_snapshot() -> None:
    """US1 (0.4): re-retaining a changed file replaces the old snapshot in recall; the old record survives, hidden."""
    settings = _test_settings()
    server = create_server(settings=settings, embedding=MockEmbedding(dimension=384))
    v1 = "def shared():\n    return 1\n\ndef only_v1():\n    return 'OLDMARKER-7731'\n"
    v2 = "def shared():\n    return 1\n\ndef only_v2():\n    return 'NEWMARKER-9902'\n"

    async with Client(server) as client:
        r = await client.call_tool("retain", arguments={"content": v1, "type": "code", "source": "src/app.py"})
        old = json.loads(_text(r))["ref_id"]
        r = await client.call_tool("retain", arguments={"content": v1, "type": "code", "source": "src/app.py"})
        assert json.loads(_text(r))["ref_id"] == old  # identical content, same path: same record
        r = await client.call_tool("retain", arguments={"content": v2, "type": "code", "source": "src/app.py"})
        new = json.loads(_text(r))["ref_id"]
        assert new != old

        r = await client.call_tool("recall", arguments={"query": "OLDMARKER-7731", "top_k": 5})
        assert old not in {x["ref_id"] for x in json.loads(_text(r))}
        r = await client.call_tool("recall", arguments={"query": "NEWMARKER-9902", "type": "code", "top_k": 5})
        hits = [x["ref_id"] for x in json.loads(_text(r))]
        assert hits and all(h == new or h.startswith(f"{new}-chunk-") for h in hits)

        r = await client.call_tool("get", arguments={"ref_id": old})
        old_record = json.loads(_text(r))
        assert old_record["content"] == v1 and old_record["superseded_by"] == new
        r = await client.call_tool("get", arguments={"ref_id": new})
        assert json.loads(_text(r))["supersedes"] == old


@pytest.mark.e2e
async def test_status_resource_carries_health_summary() -> None:
    """US3 (0.4): memory://status reports the quick health summary; the tool set stays at nine."""
    settings = _test_settings()
    server = create_server(settings=settings, embedding=MockEmbedding(dimension=384))
    async with Client(server) as client:
        await client.call_tool("retain", arguments={"content": "Use arq", "type": "decision", "supersedes": "ghost"})
        resource = await client.read_resource("memory://status")
        payload = json.loads(resource.contents[0].text)  # type: ignore[union-attr]
        assert payload["status"] == "ok"
        assert payload["health"]["dangling_links"] == 1
        assert set(payload["health"]) >= {
            "orphans",
            "stale_sources",
            "needs_review",
            "expired_present",
            "near_duplicates",
        }
        r = await client.call_tool("consolidate", arguments={})
        assert json.loads(_text(r))["health"]["dangling_links"] == 1
        tools = await client.list_tools()
        assert len(tools.tools) == 9


@pytest.mark.e2e
async def test_recall_order_newest_through_the_mcp_tool() -> None:
    """memkernel-0-7-hooks FR-005: the latest checkpoint by time; misuse is refused with a clear error."""
    settings = MemKernelSettings(project_id=f"e2e_{__import__('uuid').uuid4().hex[:8]}", chroma_persist_path="")
    server = create_server(settings=settings, embedding=MockEmbedding(dimension=384))

    async with Client(server) as client:
        await client.call_tool(
            "retain", arguments={"content": "SESSION CHECKPOINT old", "type": "episode", "checkpoint": True}
        )
        latest = json.loads(
            _text(
                await client.call_tool(
                    "retain", arguments={"content": "SESSION CHECKPOINT new", "type": "episode", "checkpoint": True}
                )
            )
        )
        newest = json.loads(
            _text(
                await client.call_tool(
                    "recall", arguments={"query": "x", "checkpoint_only": True, "order": "newest", "top_k": 1}
                )
            )
        )
        refused = await client.call_tool("recall", arguments={"query": "x", "order": "newest"})

    assert [r["ref_id"] for r in newest] == [latest["ref_id"]]
    assert refused.is_error and "only for checkpoint_only" in _text(refused)


@pytest.mark.e2e
async def test_wiki_import_reports_ambiguous_pages_and_adopts_on_request(tmp_path: object) -> None:
    """memkernel-0-7-wiki-scope FR-004 through MCP: a pre-0.7 memory is listed under "ambiguous" until the
    owner adopts it with adopt_legacy; reserved identity tags are refused by retain."""
    from pathlib import Path

    from memkernel.wiki import sync

    wiki_dir = Path(str(tmp_path)) / "wiki"
    (wiki_dir / "decisions").mkdir(parents=True)
    rel = "decisions/pg.md"
    (wiki_dir / rel).write_text(
        "---\npage_type: decision\nslug: pg\ntitle: Use Postgres\nstatus: stable\n---\n\nBody.\n"
    )
    settings = MemKernelSettings(
        project_id=f"e2e_{__import__('uuid').uuid4().hex[:8]}",
        chroma_persist_path="",
        wiki_dir=str(wiki_dir),
        project_root=str(tmp_path),
    )
    server = create_server(settings=settings, embedding=MockEmbedding(dimension=384))
    real = sync.gate_available
    sync.gate_available = lambda: None  # type: ignore[assignment]  # the ungoverned path, wiki-studio or not
    try:
        async with Client(server) as client:
            refused = await client.call_tool(
                "retain", arguments={"content": "x", "type": "fact", "tags": ["wiki-id:abc"]}
            )
            assert refused.is_error and "reserved" in _text(refused)
            old = json.loads(
                _text(
                    await client.call_tool(
                        "retain",
                        arguments={"content": "an 0.6 import", "type": "decision", "source": rel, "tags": ["wiki"]},
                    )
                )
            )["ref_id"]

            first = json.loads(_text(await client.call_tool("wiki_import", arguments={})))
            assert first["imported"] == [] and first["ambiguous"] == [
                {"path": rel, "ref_ids": [old], "reason": "legacy owner unproven"}
            ]
            second = json.loads(_text(await client.call_tool("wiki_import", arguments={"adopt_legacy": True})))
            assert second["imported"] == [rel] and "ambiguous" not in second
    finally:
        sync.gate_available = real


@pytest.mark.e2e
async def test_a_lesson_through_mcp_retain_and_get() -> None:
    """memkernel-0-19-experience-library D3: a lesson is a memory of type lesson with one ``lesson`` object; a memory
    that is not a lesson has no ``lesson`` key in ``get``, as before."""
    server = create_server(settings=_test_settings(), embedding=MockEmbedding(dimension=384))
    lesson = {
        "component": "guardrail",
        "decision": "rejected",
        "applicability": "general",
        "schema_version": "1",
        "confidence": 0.4,
        "evidence": ["trace:run-1, step 2"],
        "evidence_schemas": {"haa-trace": "2"},
    }
    async with Client(server) as client:
        args = {"content": "Block writes to vendor/.", "type": "lesson", "lesson": lesson}
        ref_id = json.loads(_text(await client.call_tool("retain", arguments=args)))["ref_id"]
        again = json.loads(_text(await client.call_tool("retain", arguments=args)))["ref_id"]
        assert again == ref_id

        got = json.loads(_text(await client.call_tool("get", arguments={"ref_id": ref_id})))
        assert got["type"] == "lesson"
        assert {k: got["lesson"][k] for k in lesson} == lesson
        assert got["lesson"]["created_at"]

        refused = await client.call_tool("retain", arguments={"content": "x", "type": "lesson"})
        assert refused.is_error and "go together" in _text(refused)
        bad = await client.call_tool(
            "retain", arguments={**args, "lesson": {**lesson, "decision": "approved"}, "content": "y"}
        )
        assert bad.is_error and "is not one of" in _text(bad)

        fact = json.loads(_text(await client.call_tool("retain", arguments={"content": "z", "type": "fact"})))
        got_fact = json.loads(_text(await client.call_tool("get", arguments={"ref_id": fact["ref_id"]})))
        assert "lesson" not in got_fact


@pytest.mark.e2e
async def test_mcp_recall_returns_lessons_only_when_asked() -> None:
    """memkernel-0-19-experience-library FR-003, FR-011: a plain recall returns no lesson; lesson_filter returns the
    matching lessons, each with its fields; a result that is not a lesson has no ``lesson`` key."""
    server = create_server(settings=_test_settings(), embedding=MockEmbedding(dimension=384))
    base = {"decision": "accepted", "applicability": "general", "schema_version": "1"}
    async with Client(server) as client:
        kept: dict[str, Any] = {
            "content": "Refuse edits to generated files.",
            "type": "lesson",
            "lesson": {**base, "component": "guardrail", "confidence": 0.9},
        }
        other: dict[str, Any] = {
            "content": "Refuse edits to lock files.",
            "type": "lesson",
            "lesson": {**base, "component": "guardrail", "confidence": 0.2},
        }
        lesson_ref = json.loads(_text(await client.call_tool("retain", arguments=kept)))["ref_id"]
        await client.call_tool("retain", arguments=other)
        fact = {"content": "Refuse edits to generated files, says the README.", "type": "fact"}
        fact_ref = json.loads(_text(await client.call_tool("retain", arguments=fact)))["ref_id"]

        plain = json.loads(_text(await client.call_tool("recall", arguments={"query": "refuse edits", "top_k": 10})))
        assert [r["ref_id"] for r in plain] == [fact_ref] and "lesson" not in plain[0]

        args = {"query": "refuse edits", "lesson_filter": {"component": "guardrail", "min_confidence": 0.5}}
        found = json.loads(_text(await client.call_tool("recall", arguments=args)))
        assert [r["ref_id"] for r in found] == [lesson_ref] and found[0]["lesson"]["confidence"] == 0.9

        bad = await client.call_tool("recall", arguments={"query": "x", "lesson_filter": {"confidence": 1}})
        assert bad.is_error and "unknown keys" in _text(bad)
        checkpoint = await client.call_tool("retain", arguments={**kept, "checkpoint": True})
        assert checkpoint.is_error and "never a checkpoint" in _text(checkpoint)


@pytest.mark.e2e
async def test_mcp_consolidate_reports_lessons_only_when_asked() -> None:
    """memkernel-0-19-experience-library FR-004, FR-005: the lesson report is under consolidate(lessons=true) only."""
    server = create_server(settings=_test_settings(), embedding=MockEmbedding(dimension=384))
    lesson = {"component": "guardrail", "decision": "accepted", "applicability": "general", "schema_version": "1"}
    async with Client(server) as client:
        args = {
            "content": "Refuse edits to generated files.",
            "type": "lesson",
            "lesson": {**lesson, "confidence": 0.9},
        }
        ref_id = json.loads(_text(await client.call_tool("retain", arguments=args)))["ref_id"]
        plain = json.loads(_text(await client.call_tool("consolidate", arguments={})))
        assert not [key for key in plain if key.startswith("lesson")]
        report = json.loads(_text(await client.call_tool("consolidate", arguments={"lessons": True})))
        assert [c["ref_id"] for c in report["lesson_candidates"]] == [ref_id]
        assert report["lesson_overlaps"] == [] and report["lesson_overlaps_truncated"] is False
        assert report["lesson_purge_soon"] == []
