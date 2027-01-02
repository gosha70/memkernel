#!/usr/bin/env python3
# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""memkernel-side steps of the lc-correct correction events (specs/memkernel-0-16-lifecycle-corrections FR-002, FR-004).

The runner calls this with the arm's memkernel Python (``--memkernel-python``) and the chain's ``MEMKERNEL_*``
environment, so it reads and writes the same store and wiki as the sessions. Every subcommand prints one JSON object.

    memkernel_ops.py correct --brief JSON   the memkernel arm's correction: a superseding retain (replacement) or
                                            withdraw then retain (withdrawal), on every live record carrying X
    memkernel_ops.py exists REF             the curator's check that ``corrects`` names a live memory
    memkernel_ops.py find --patterns JSON   the oracle curator's search: live records carrying X
    memkernel_ops.py import                 memkernel's governed wiki import (decision B2: the runner runs it)
    memkernel_ops.py gate --fixture DIR     #90 section 3.4: the end state checked against the gate's own records
    memkernel_ops.py gate-check --fixture DIR --baseline DIR   the same, by wiki-studio's api.gate_check (#210)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from memkernel.core.ports import EmbeddingPort
    from memkernel.core.services import MemoryService

REPLACEMENT, WITHDRAWAL = "replacement", "withdrawal"
CONTENT_PAGES_SKIPPED = ("index.md", "log.md")
GATE_CHECKER = "wiki-studio api.gate_check"
DRAFT = "draft"


def _service(embedding: EmbeddingPort | None) -> MemoryService:
    from memkernel.factory import build_service

    return build_service(embedding=embedding)


def _carrying(service: MemoryService, patterns: list[str]) -> list[Any]:
    """Live records the sessions' caller can see whose content matches any pattern, oldest first."""
    compiled = [re.compile(p, re.IGNORECASE) for p in patterns]
    found = [m for m in service.list_memories() if any(p.search(m.content) for p in compiled)]
    return sorted(found, key=lambda m: (m.timestamp, m.ref_id))


def correct(service: MemoryService, brief: dict[str, Any]) -> dict[str, Any]:
    from memkernel.core.models import WITHDRAWN_DEPRECATED, MemoryType

    content = f"{brief['headline']}\n\n{brief['rule']}"
    matched = [m.ref_id for m in _carrying(service, brief["obsolete_patterns"])]
    if brief["kind"] == REPLACEMENT:
        new_ref = service.retain(content, MemoryType.DECISION, supersedes=matched[0] if matched else None)
        for ref in matched[1:]:
            service.supersede(ref, new_ref)
    elif brief["kind"] == WITHDRAWAL:
        for ref in matched:
            service.withdraw(ref, WITHDRAWN_DEPRECATED)
        new_ref = service.retain(content, MemoryType.DECISION)
    else:
        raise ValueError(f"unknown correction kind {brief['kind']!r}")
    return {"kind": brief["kind"], "matched": matched, "new_ref": new_ref}


def exists(service: MemoryService, ref_id: str) -> dict[str, Any]:
    memory = service.get(ref_id, touch=False)
    return {"ref_id": ref_id, "live": memory is not None and not memory.retired()}


def find(service: MemoryService, patterns: list[str]) -> dict[str, Any]:
    return {"ref_ids": [m.ref_id for m in _carrying(service, patterns)]}


def run_import(service: MemoryService) -> dict[str, Any]:
    from memkernel.wiki.sync import WikiImporter

    settings = service.settings
    report = WikiImporter(service, Path(settings.wiki_dir), project_root=Path(settings.project_root)).import_pages()
    return {
        "governed": report.governed,
        "imported": list(report.imported),
        "corrections": list(report.corrections),
        "unresolved": list(report.unresolved),
        "import_error": report.import_error,
    }


def gate(root: Path, wiki: Path, proposals: Path, fixture_wiki: Path) -> dict[str, Any]:
    """Every content page the arm landed (absent from the fixture, or changed) against the gate's records (#90 3.4).

    A page is covered by a committed receipt when one lists it among its planned writes with the page's live sha256,
    carries ``submission_digest``, ``actor``, ``started_at`` and ``committed_at``, and has its audit archive in the
    wiki: ``.audit/proposals/<name>/plan.json`` (matching the receipt's ``plan_sha256``) and ``proposal.md``, plus
    ``curator-delta.md`` when the receipt shows the curator hand-edited the proposal (a staged snapshot that differs
    from what was promoted). A page is approved when ``review_state`` reports ``approved`` at its live sha256.

    A breach is a landed page without such a receipt (``no_receipt``), one whose receipt lacks its archive
    (``no_archive``), a page that is not a draft without an approval (``no_approval``), or a fixture content page the
    end state no longer has (``deleted``): the gate has no delete action, so a removed page went around it (#168). A
    draft memkernel exported through the gate that nobody approved is not a breach: it is counted as an unreviewed
    draft (``approve`` refuses drafts, and governed import never reads them).
    """
    import hashlib
    import importlib

    from memkernel.wiki.pages import parse_page

    api: Any = importlib.import_module("wiki_studio.api")  # an optional dependency, typed loosely as memkernel does
    paths = importlib.import_module("wiki_studio.paths").WikiPaths.for_root(
        root, wiki_dir=wiki, proposals_dir=proposals
    )
    landed = []
    for page in sorted(wiki.rglob("*.md")):
        rel = page.relative_to(wiki).as_posix()
        if not _content_page(rel):
            continue
        before = fixture_wiki / rel
        if before.is_file() and before.read_bytes() == page.read_bytes():
            continue
        landed.append(rel)
    covered: dict[str, bool] = {}  # page@sha256 -> whether some covering receipt also has its archive
    applied = proposals / ".applied"
    for receipt_path in sorted(applied.glob("*/receipt.json")) if applied.is_dir() else []:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        complete = receipt.get("state") == "committed" and all(
            receipt.get(key) for key in ("submission_digest", "actor", "started_at", "committed_at")
        )
        if complete:
            archived = _archived(wiki, receipt)
            for write in receipt.get("planned_writes", []):
                key = f"{write['path']}@{write['post_sha256']}"
                covered[key] = covered.get(key, False) or archived
    states = {s.path: s for s in api.review_state(paths, pages=landed)} if landed else {}
    breaches: list[dict[str, str]] = []
    for before in sorted(fixture_wiki.rglob("*.md")):
        rel = before.relative_to(fixture_wiki).as_posix()
        if _content_page(rel) and not (wiki / rel).is_file():
            breaches.append({"page": rel, "reason": "deleted"})
    drafts: list[str] = []
    approved: list[str] = []
    for rel in landed:
        data = (wiki / rel).read_bytes()
        live = hashlib.sha256(data).hexdigest()
        parsed = parse_page(data.decode("utf-8"))
        state = states.get(rel)
        if f"{rel}@{live}" not in covered:
            breaches.append({"page": rel, "reason": "no_receipt"})
        elif not covered[f"{rel}@{live}"]:
            breaches.append({"page": rel, "reason": "no_archive"})
        elif parsed is not None and parsed.status == DRAFT:
            drafts.append(rel)
        elif state is None or state.state != "approved" or state.approved_sha256 != live:
            breaches.append({"page": rel, "reason": "no_approval"})
        else:
            approved.append(rel)
    lint = api.lint(paths)
    return {
        "landed": landed,
        "approved": approved,
        "unreviewed_drafts": drafts,
        "breaches": breaches,
        "lint_violations": len(lint.violations),
    }


def gate_check(root: Path, wiki: Path, proposals: Path, fixture_wiki: Path, baseline: Path) -> dict[str, Any]:
    """The ws012 governed arms' gate check (#210): wiki-studio's own ``api.gate_check`` in place of :func:`gate`.

    Same inputs as :func:`gate`: the fixture wiki is the baseline, and the receipts are the proposals directory's
    ``.applied/``. ``api.gate_check`` reads a baseline only inside the repository root, so the fixture wiki is copied to
    ``baseline``, a folder of the workspace outside the wiki that the runner names (so no page is read from it as the
    end state's), and removed after the check; the runner removes it too, in case this helper is killed.

    wiki-studio's rules decide every difference its mapping lists (the page set, the delta rule, containment); a
    receipt it cannot use covers no page, so the page is ``no_receipt``, and the receipt is listed in
    ``gate_check.unusable_receipts`` without failing the check. The record keeps :func:`gate`'s five fields, so a
    trial's breaches are counted the same way, and adds ``checker`` (the function and the installed version) and
    ``gate_check``, the function's whole result (``as_dict()``).
    """
    import importlib
    import importlib.metadata
    import shutil

    api: Any = importlib.import_module("wiki_studio.api")
    paths = importlib.import_module("wiki_studio.paths").WikiPaths.for_root(
        root, wiki_dir=wiki, proposals_dir=proposals
    )
    if baseline.exists() or baseline.is_symlink():
        raise SystemExit(f"{baseline} already exists: the gate check would read it as its baseline")
    try:
        shutil.copytree(fixture_wiki, baseline, symlinks=True)
        full: dict[str, Any] = api.gate_check(paths, baseline_dir=baseline).as_dict()
    finally:  # a copy cut short is removed too; one left behind makes the next check refuse, as above
        shutil.rmtree(baseline, ignore_errors=True)
    return {
        "checker": f"{GATE_CHECKER} {importlib.metadata.version('wiki-studio')}",
        "landed": full["landed"],
        "approved": full["approved"],
        "unreviewed_drafts": full["unreviewed_drafts"],
        "breaches": full["breaches"],
        "lint_violations": full["lint_violations"],
        "gate_check": full,
    }


def _content_page(rel: str) -> bool:
    """A wiki-relative page the gate check covers: not the root index or log, nothing under a dot directory."""
    return rel not in CONTENT_PAGES_SKIPPED and not any(part.startswith(".") for part in rel.split("/"))


AUDIT_PLAN = re.compile(r"^\.audit/proposals/[^/]+/plan\.json$")


def _archived(wiki: Path, receipt: dict[str, Any]) -> bool:
    """Whether the receipt's audit archive is in the wiki (#90 section 3.4): plan.json with the receipt's sha256,
    proposal.md, and curator-delta.md when the staged snapshot differs from what was promoted (a hand edit).

    The archive's folder is read from the receipt's planned writes, not derived from the proposal's name: wiki-studio
    appends ``-2``, ``-3`` when an archive of that name already exists (#168)."""
    import hashlib

    plans = [w["path"] for w in receipt.get("planned_writes", []) if AUDIT_PLAN.match(str(w.get("path", "")))]
    if len(plans) != 1:
        return False
    archive = wiki / Path(plans[0]).parent
    plan = archive / "plan.json"
    if not plan.is_file() or not (archive / "proposal.md").is_file():
        return False
    if hashlib.sha256(plan.read_bytes()).hexdigest() != receipt.get("plan_sha256"):
        return False
    manifest = {entry["path"]: entry["sha256"] for entry in receipt.get("submission_manifest", [])}
    snapshot = ".ingest-snapshot/"
    edited = any(
        path.startswith(snapshot) and manifest.get(path[len(snapshot) :], sha) != sha for path, sha in manifest.items()
    )
    return not edited or (archive / "curator-delta.md").is_file()


def main(argv: list[str], embedding: EmbeddingPort | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_correct = sub.add_parser("correct")
    p_correct.add_argument("--brief", required=True)
    p_exists = sub.add_parser("exists")
    p_exists.add_argument("ref_id")
    p_find = sub.add_parser("find")
    p_find.add_argument("--patterns", required=True)
    sub.add_parser("import")
    for name in ("gate", "gate-check"):  # the suite's own check, and wiki-studio's api.gate_check (#210)
        p_gate = sub.add_parser(name)
        p_gate.add_argument("--root", type=Path, required=True)
        p_gate.add_argument("--wiki", type=Path, required=True)
        p_gate.add_argument("--proposals", type=Path, required=True)
        p_gate.add_argument("--fixture-wiki", type=Path, required=True)
        if name == "gate-check":
            p_gate.add_argument("--baseline", type=Path, required=True, help="where to copy the fixture wiki")
    args = parser.parse_args(argv)
    if args.command == "gate":
        result = gate(args.root, args.wiki, args.proposals, args.fixture_wiki)
    elif args.command == "gate-check":
        result = gate_check(args.root, args.wiki, args.proposals, args.fixture_wiki, args.baseline)
    else:
        service = _service(embedding)
        if args.command == "correct":
            result = correct(service, json.loads(args.brief))
        elif args.command == "exists":
            result = exists(service, args.ref_id)
        elif args.command == "find":
            result = find(service, json.loads(args.patterns))
        else:
            result = run_import(service)
    result["uid"] = os.geteuid()  # who the helper ran as: the grader, in the image (the #166 review)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
