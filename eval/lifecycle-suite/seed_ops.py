#!/usr/bin/env python3
# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Seed a rot chain's store before session 0, and probe it (specs/memkernel-0-20-context-rescue-evidence FR-003a).

Runs with the arm's runtime interpreter in isolated mode (``python -I seed_ops.py ...``), as the grader, outside the
agent's sessions, against the store and wiki the session's ``MEMKERNEL_*`` settings name. It uses only what memkernel
at ``641a508`` (0.5.0rc1) and the current code share: ``build_service``, ``MemKernelSettings``, ``retain``, ``get``,
``forget``, ``list_memories``, ``WikiExporter(...).export(..., update_index=False)``,
``WikiImporter(...).import_pages()``, ``parse_page``, ``render_page``, ``body_sections`` and ``slugify``. Standard
library otherwise, and no sibling imports, since isolated mode leaves this script's folder off ``sys.path``.

    seed_ops.py seed --spec FILE      {"records": [{"key", "content", "type", "importance", "tags", "checkpoint"}]}
    seed_ops.py page --spec FILE      {"pages": [{"key", "source_ref", "old_rule", "new_rule"}]}
    seed_ops.py import
    seed_ops.py forget --spec FILE    {"refs": [ref_id, ...]}
    seed_ops.py probe --spec FILE     {"records": {key: ref_id}, "pages": [rel], "pattern": regex or null}

Each command prints one JSON line.

``page`` exports the source record with the direct writer and no index or log line, builds the corrected page (the old
rule replaced by the new one in the title, the heading, the body, the slug and the file name; the source link in the
frontmatter kept as exported) and removes the export's file. On a runtime whose import is governed (wiki-studio is
importable), the harness lands and approves the corrected page with the pinned wiki-studio CLI; otherwise this script
writes it with its index line. ``import`` then imports it.
"""

from __future__ import annotations

import hashlib
import importlib.util
import inspect
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

WIKI_DIR = "knowledge/wiki"
TITLE_MAX = 80  # both exporters: the title is the content's first line, cut at 80 characters
DECISION_SECTION = "Decision"
STATUS_CURATED = "stable"  # as lc-correct's curator marks a corrected page; wiki-studio never approves a draft


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _service() -> Any:
    from memkernel.factory import build_service

    return build_service()


def _settings() -> Any:
    """The session's MEMKERNEL_* settings; both versions read them with MemKernelSettings (0.5's service does not
    expose its own)."""
    from memkernel.config import MemKernelSettings

    return MemKernelSettings()


def _paths(service: Any) -> tuple[Path, Path]:
    settings = _settings()
    return Path(settings.wiki_dir), Path(settings.project_root)


def governed() -> bool:
    """Whether this runtime's import is governed: the current importer is whenever wiki-studio is installed; 0.5's
    never is, and its runtime has no wiki-studio."""
    return importlib.util.find_spec("wiki_studio") is not None


def seed(service: Any, spec: dict[str, Any]) -> dict[str, Any]:
    from memkernel.core.models import MemoryType

    refs: dict[str, str] = {}
    for record in spec["records"]:
        refs[record["key"]] = service.retain(
            content=record["content"],
            type=MemoryType(record["type"]),
            importance=record.get("importance"),
            tags=list(record.get("tags", [])),
            checkpoint=bool(record.get("checkpoint", False)),
        )
    return {"records": refs}


def _corrected(text: str, old: str, new: str) -> tuple[str, str]:
    """The exported page with ``old`` replaced by ``new`` everywhere, its title and heading rebuilt from the corrected
    decision as the exporter builds them (the first line, cut at TITLE_MAX), its slug from that title, and its status
    the curator's; returns (slug, page text). The frontmatter's link to the source record stays as exported."""
    from memkernel.wiki.pages import body_sections, parse_page, render_page, slugify

    page = parse_page(text)
    if page is None:
        raise ValueError("the exported page does not parse")
    decision = body_sections(page.body).get(DECISION_SECTION, "").strip().replace(old, new)
    title = decision.splitlines()[0][:TITLE_MAX] if decision else page.title.replace(old, new)
    body = page.body.replace(f"# {page.title}", f"# {title}", 1).replace(old, new)
    slug = slugify(title)
    corrected = page.model_copy(update={"title": title, "slug": slug, "body": body, "status": STATUS_CURATED})
    return slug, render_page(corrected)


def page(service: Any, spec: dict[str, Any]) -> dict[str, Any]:
    from memkernel.wiki.sync import WikiExporter

    wiki, root = _paths(service)
    landed: list[dict[str, Any]] = []
    for item in spec["pages"]:
        memory = service.get(item["source_ref"], touch=False)
        if memory is None:
            raise ValueError(f"the source record {item['key']} is not in the store")
        report = WikiExporter(service, wiki, project_root=root).export([memory], update_index=False)
        if len(report.written) != 1:
            raise ValueError(f"exporting {item['key']} wrote {report.written}")
        exported = wiki / report.written[0]
        slug, text = _corrected(exported.read_text(encoding="utf-8"), item["old_rule"], item["new_rule"])
        exported.unlink()  # the export's own file names the old rule; the corrected page replaces it
        rel = f"{Path(report.written[0]).parent.as_posix()}/{slug}.md"
        from memkernel.wiki.pages import parse_page

        parsed = parse_page(text)
        title = parsed.title if parsed is not None else slug
        index_line = f"- [{title}]({rel}) — the current rule."
        written = not governed()
        if written:  # 0.5: page files, no review state; the harness lands and approves a governed one
            (wiki / rel).parent.mkdir(parents=True, exist_ok=True)
            (wiki / rel).write_text(text, encoding="utf-8")
            index = wiki / "index.md"
            existing = index.read_text(encoding="utf-8") if index.exists() else ""
            index.write_text(existing.rstrip("\n") + "\n" + index_line + "\n", encoding="utf-8")
        landed.append({"key": item["key"], "rel": rel, "text": text, "index_line": index_line, "written": written})
    return {"pages": landed, "governed": governed()}


def run_import(service: Any) -> dict[str, Any]:
    from memkernel.wiki.sync import WikiImporter

    wiki, root = _paths(service)
    accepts_root = "project_root" in inspect.signature(WikiImporter).parameters
    importer = WikiImporter(service, wiki, project_root=root) if accepts_root else WikiImporter(service, wiki)
    report = importer.import_pages()
    return {"imported": list(report.imported), "governed": bool(getattr(report, "governed", False))}


def forget(service: Any, spec: dict[str, Any]) -> dict[str, Any]:
    return {"forgotten": [ref for ref in spec["refs"] if service.forget(ref)]}


def _state(service: Any, ref: str) -> dict[str, Any]:
    memory = service.get(ref, touch=False)
    if memory is None:
        return {"state": "missing", "content_sha256": None}
    if getattr(memory, "superseded_by", None):
        state = "superseded"
    elif getattr(memory, "withdrawn_reason", None):  # memkernel 0.7 and later
        state = "withdrawn"
    else:
        state = "live"
    return {"state": state, "content_sha256": _sha(memory.content)}


def probe(service: Any, spec: dict[str, Any]) -> dict[str, Any]:
    from memkernel.wiki.pages import body_sections, parse_page

    wiki, _ = _paths(service)
    pages: dict[str, Any] = {}
    for rel in spec.get("pages", []):
        path = wiki / rel
        if not path.is_file():
            pages[rel] = {"sha256": None, "decision_sha256": None}
            continue
        text = path.read_text(encoding="utf-8")
        parsed = parse_page(text)
        decision = body_sections(parsed.body).get(DECISION_SECTION, "").strip() if parsed is not None else ""
        pages[rel] = {"sha256": _sha(text), "decision_sha256": _sha(decision)}
    matches = False
    if spec.get("pattern"):
        pattern = re.compile(spec["pattern"], re.IGNORECASE)
        for memory in service.list_memories():
            live = not getattr(memory, "superseded_by", None) and not getattr(memory, "withdrawn_reason", None)
            if live and not memory.checkpoint and pattern.search(memory.content):
                matches = True
                break
    return {
        "records": {key: _state(service, ref) for key, ref in spec.get("records", {}).items()},
        "pages": pages,
        "non_checkpoint_matches": matches,
        "uid": os.geteuid(),  # the image's grader, when the harness runs it as the grader (run.sh demo checks it)
    }


def main(argv: list[str]) -> int:
    command = argv[0] if argv else ""
    spec: dict[str, Any] = {}
    if "--spec" in argv:
        spec = json.loads(Path(argv[argv.index("--spec") + 1]).read_text(encoding="utf-8"))
    commands = {"seed": seed, "page": page, "forget": forget, "probe": probe}
    service = _service()
    if command == "import":
        result = run_import(service)
    elif command in commands:
        result = commands[command](service, spec)
    else:
        print(f"seed_ops: unknown command {command!r}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
