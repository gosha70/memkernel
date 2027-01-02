#!/usr/bin/env python3
# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Lifecycle runner for memkernel's maintainer-run supplemental evaluation.

Scope (specs/memkernel-0-5 FR-011): orchestrate the four lifecycle groups
only. A trial is one (task, arm, run) chain of sessions. Between sessions the
runner applies the arm's frozen persistence rule (FR-012) and nothing else;
each session runs ``claude -p ... --output-format stream-json`` in a fresh
process with a fresh HOME and CLAUDE_CONFIG_DIR. After the last session the
task's checker grades the workspace. Every session yields one receipt
(FR-018); raw streams stay under the run root, which must lie outside any git
checkout. This module never runs the agent-memory-bench retrieval grid and
computes no statistics; ``report.py`` does the counting from receipts.

    runner.py run --tasks-root DIR --task ID ... --arm NAME ... --runs N --run-root DIR
                  --phase calibration|measured --model M --code-sha SHA [--preregistration FILE]
                  --memkernel-cmd PATH --memkernel-python PATH
    runner.py demo        # credential-free, scripted stub agent (FR-014)
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import blinding
import corrections
import repetition
import rot
from checker_support import CHECK_EXPECTED_FILE, grader_ids, kill_user_processes
from diagnostics import WIKI_DIR, read_paths, session_diagnostics
from records import (
    CONNECTED_STATUSES,
    SCHEMA_VERSION,
    StreamSummary,
    listed_test_arms,
    load_schema,
    render_transcript,
    sha256_bytes,
    sha256_text,
    summarise,
    tool_counts,
    tool_payload_digest,
    utc_now,
    validate_receipt,
)
from stub_ops import STUB_REF

if TYPE_CHECKING:
    from collections.abc import Iterator

    import curator

SUITE_DIR = Path(__file__).resolve().parent
REPO_ROOT = SUITE_DIR.parents[1]
ARMS_DIR = SUITE_DIR / "arms"
HOOK_SCRIPTS = {
    "SessionStart": "session-start.py",
    "PreCompact": "pre-compact.py",
    "PostCompact": "post-compact.py",
    "SessionEnd": "session-end.py",  # memkernel 0.7 and later (#59 D9); no arm before memkernel-0-20 wires it
}
BASE_TOOLS = ("Read", "Grep", "Glob", "Bash", "Write", "Edit")
ARM_NAMES = (
    "bare",
    "placebo",
    "protocol",
    "claude_md",
    "fs_grep",
    "memkernel",
    "wiki_studio",
    "memkernel_governed",  # memkernel-0-16-lifecycle-corrections FR-004: the composition arm, scripted curator
    "memkernel_governed_oracle",  # its upper bound, the oracle curator (decision B6)
    "informed",  # the calibration's informed reference (decision B3)
    "memkernel_governed_ws012",  # #210: memkernel_governed on wiki-studio 0.12.0, checked by api.gate_check
    "memkernel_governed_oracle_ws012",  # #210: memkernel_governed_oracle likewise
)
# A governed arm's gate check (#210): the suite's own gate() in memkernel_ops.py, or wiki-studio's api.gate_check
GATE_SUITE = "suite"
GATE_WIKI_STUDIO = "wiki-studio"
GATE_SUBCOMMANDS = {GATE_SUITE: "gate", GATE_WIKI_STUDIO: "gate-check"}
# api.gate_check reads its baseline only inside the repository root: the fixture wiki is copied into this folder of
# the workspace for the check. The runner names it and removes it after the helper, whatever happened, since a helper
# killed at HELPER_TIMEOUT_S never reaches its own cleanup.
GATE_BASELINE_DIR = ".lc-gate-baseline"
# Arms on their own pinned memkernel runtime (memkernel-0-20-context-rescue-evidence FR-002): the CLI runs them, the
# demo does not, since it has no such runtime.
RUNTIME_ARM_NAMES = ("memkernel_05",)
CURRENT_RUNTIME = "current"  # the run's --memkernel-cmd, --memkernel-python and --hooks-dir, as before memkernel-0-20
MCP_MODULE = "memkernel.mcp.server"  # a named runtime runs its server as `python -I -m` this module
PIN_REQUIREMENTS_DIR = "requirements"  # beside a named runtime's venv: the hashed files it was installed from
# The only settings an arm's `env` may set (memkernel-0-20 plan §1), each "0" or "1"; everything else is the harness's.
EXPERIMENT_ENV_KEYS = ("MEMKERNEL_RECALL_LOG", "MEMKERNEL_CAPTURE")
EXPERIMENT_ENV_VALUES = ("0", "1")
RESERVED_ENV_KEYS = (
    "MEMKERNEL_PROJECT_ID",
    "MEMKERNEL_CHROMA_PERSIST_PATH",
    "MEMKERNEL_STATE_DIR",
    "MEMKERNEL_PROJECT_ROOT",
    "MEMKERNEL_WIKI_DIR",
    "MEMKERNEL_WIKI_MODE",
    "MEMKERNEL_WIKI_PROPOSALS_DIR",
    "MEMKERNEL_RUN_ID",
    "MEMKERNEL_AGENT_ID",
    "MEMKERNEL_TASK_ID",
    "HOME",
    "CLAUDE_CONFIG_DIR",
    "HF_HOME",
    "HF_HUB_OFFLINE",
)
PIN_SOURCE_KEYS = {"wheel": ("sha256",), "source_archive": ("commit", "archive_sha256", "lock_sha256")}
# Hook telemetry and repetition (memkernel-0-20 FR-004, FR-005).
HOOK_BLOCKS_DIR = "hook-blocks"  # under the run directory: each SessionStart block's text, named by its sha256
TOKENS_NOT_APPLICABLE = "not applicable"  # a hook whose output never reaches the model (D10 (d))
RUN_IDS_FILE = "run-ids.jsonl"  # in the chain's folder: each opaque MEMKERNEL_RUN_ID and the session it names
RECALL_LOG_COPY = "recall.jsonl"  # in the session's folder: the chain's recall log as it stood after the session
# Seeding (memkernel-0-20 FR-003a): both manifests stay in the chain's folder, outside every root the grader is handed.
SEED_INTENTION_FILE = "seed-intention.json"  # written before seeding, never changed
SEED_REALIZED_FILE = "seed-realized.json"  # written after seeding: the returned ids and the final pages
EXCLUSION_FILE = "exclusion.json"  # non_checkpoint_fact's result after session 0, carried to the chain's later sessions
SEED_STAGE = "seed"  # the stage of a pre-session failure receipt
SEED_FAILURE_FILE = "seed-failure.txt"  # in the chain's folder: why seeding failed, with seed_ops's error output
PROBE_FAILURE_FILE = "exclusion-probe-failure.txt"  # in the session's folder: why its exclusion probe could not run
SEED_OPS_STDERR_CHARS = 20_000  # how much of seed_ops's error output a failure keeps
CORRECT_GROUP = "lc-correct"
CORRECT_CALIBRATION_ARMS = ("bare", "informed")  # FR-003: the only arms an lc-correct calibration runs and grades
CORRECTION_BRIEF_TOKEN = "{correction_brief}"
REFERENCE_BRIEF_TOKEN = "{reference_brief}"  # informed_rot: the rot task's reference brief (memkernel-0-20 FR-006)
GOVERNED_PROPOSALS_DIR = "doc_internal/proposals"
HELPER_TIMEOUT_S = 300.0  # a correction helper (memkernel_ops.py, the wiki-studio CLI) that runs longer is a failure
# wiki-studio's usage error or missing backend (its exit codes are stable across v1, README "Exit codes"): the harness
# failed, not the gate (#168)
WIKI_STUDIO_USAGE_EXIT = 2
GATE_UNCHECKED: dict[str, Any] = {  # a gate check that could not run: no evidence, and the trial is invalid
    "landed": [],
    "approved": [],
    "unreviewed_drafts": [],
    "breaches": [],
    "lint_violations": 0,
}
COMPACT_PROMPT = "/compact"
CALIBRATION_PHASE = "calibration"
MEASURED_PHASE = "measured"
CHECK_PHASE = "check"  # the CLAUDE.md check's runs (#168 step 2): never demo, calibration or measured receipts
STREAM_FILE = "stream.jsonl"
PRIMARY_NAMESPACE = "primary"
MEMORY_DIR_TOKEN = "{memory_dir}"
ENV_PASSTHROUGH = ("PATH", "LANG", "LC_ALL", "TMPDIR", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL")


# ── arms and tasks ────────────────────────────────────────────


@dataclass(frozen=True)
class Arm:
    name: str
    persist_workspace: bool
    persist_transcripts: bool
    persist_store: bool
    instruction: bytes
    allowed_tools: tuple[str, ...]
    mcp: bool
    hooks: tuple[str, ...]
    config_sha256: str
    groups: tuple[str, ...] = ()  # empty: every group; otherwise the only groups this arm runs on (FR-012)
    cli_pin: tuple[str, str] | None = None  # (command, version) that must be on the session PATH for a paid run
    carry: tuple[str, ...] = ()  # workspace paths kept from the previous session besides the shared artifact
    wiki_governed: bool = False  # MEMKERNEL_WIKI_MODE=governed, proposals beside the wiki; gate check at the end
    phases: tuple[str, ...] = ()  # empty: every phase; otherwise the only phases this arm may run in
    runtime: str = CURRENT_RUNTIME  # memkernel-0-20 FR-001, FR-002: the memkernel runtime this arm runs on
    env: tuple[tuple[str, str], ...] = ()  # experiment-owned settings only (EXPERIMENT_ENV_KEYS)
    pin: dict[str, Any] | None = None  # a production arm on a named runtime: what preflight checks (plan §1)
    test_only: bool = False  # loaded only from the test suite's arms folder; refused by every CLI path and paid phase
    gate: str = GATE_SUITE  # the governed arms' end-state check (#210): GATE_SUITE or GATE_WIKI_STUDIO

    def runs_on(self, task: Task) -> bool:
        return not self.groups or task.group in self.groups


def load_arm(name: str, arms_dir: Path = ARMS_DIR) -> Arm:
    config_path = arms_dir / name / "config.frozen.json"
    raw = config_path.read_bytes()
    config = json.loads(raw)
    instruction = (arms_dir / name / config["instruction"]).read_bytes() if config.get("instruction") else b""
    hashed = raw + b"\0" + instruction
    if config.get("curator_policy"):  # the governed arms: the policy is part of the treatment (FR-004, D3)
        policy = (arms_dir / name / config["curator_policy"]).read_bytes()
        if sha256_bytes(policy) != config.get("curator_policy_sha256"):
            raise ValueError(f"{name}: {config['curator_policy']} does not match its pinned curator_policy_sha256")
        hashed += b"\0" + policy  # arms without a policy keep the hash they always had
    persist = config["persist"]
    env = _arm_env(name, config.get("env", {}))
    runtime = str(config.get("runtime", CURRENT_RUNTIME))
    test_only = bool(config.get("test_only", False))
    if test_only and arms_dir.resolve() == ARMS_DIR.resolve():
        raise ValueError(f"{name}: a test-only arm is not a production arm; it belongs in the test suite's fixtures")
    gate = str(config.get("gate", GATE_SUITE))
    if gate not in GATE_SUBCOMMANDS or (gate != GATE_SUITE and not config.get("wiki_governed")):
        raise ValueError(f"{name}: gate {gate!r} is not one of {sorted(GATE_SUBCOMMANDS)}, or the arm is not governed")
    pin = config.get("pin")
    if runtime != CURRENT_RUNTIME and not test_only:
        _check_pin_shape(name, pin)
    elif pin is not None:
        raise ValueError(f"{name}: only a production arm on a named runtime carries a pin")
    return Arm(
        name=name,
        persist_workspace=bool(persist["workspace"]),
        persist_transcripts=bool(persist["transcripts"]),
        persist_store=bool(persist["store"]),
        instruction=instruction,
        allowed_tools=tuple(config["allowed_tools"]),
        mcp=bool(config.get("mcp", False)),
        hooks=tuple(config.get("hooks", [])),
        config_sha256=sha256_bytes(hashed),
        groups=tuple(config.get("groups", [])),
        cli_pin=(config["cli_pin"]["command"], config["cli_pin"]["version"]) if config.get("cli_pin") else None,
        carry=tuple(config.get("carry", [])),
        wiki_governed=bool(config.get("wiki_governed", False)),
        phases=tuple(config.get("phases", [])),
        runtime=runtime,
        env=env,
        pin=pin,
        test_only=test_only,
        gate=gate,
    )


def _arm_env(name: str, raw: object) -> tuple[tuple[str, str], ...]:
    """An arm's `env`: only EXPERIMENT_ENV_KEYS, each "0" or "1"; a reserved or unknown key is refused at load."""
    if not isinstance(raw, dict):
        raise ValueError(f"{name}: env must be an object")
    for key, value in raw.items():
        if key in RESERVED_ENV_KEYS:
            raise ValueError(f"{name}: env may not set {key}: the harness sets it")
        if key not in EXPERIMENT_ENV_KEYS:
            raise ValueError(f"{name}: env may set only {', '.join(EXPERIMENT_ENV_KEYS)}, not {key}")
        if value not in EXPERIMENT_ENV_VALUES:
            raise ValueError(f'{name}: env {key} must be "0" or "1", not {value!r}')
    return tuple(sorted(raw.items()))


def _check_pin_shape(name: str, pin: object) -> None:
    """A production arm on a named runtime pins version, source, requirements and hooks (memkernel-0-20 plan §1)."""
    if not isinstance(pin, dict) or set(pin) != {"version", "source", "requirements", "hooks"}:
        raise ValueError(f"{name}: an arm on a named runtime needs a pin with version, source, requirements and hooks")
    source = pin["source"]
    kind = source.get("kind") if isinstance(source, dict) else None
    if kind not in PIN_SOURCE_KEYS or set(source) != {"kind", *PIN_SOURCE_KEYS[kind]}:
        raise ValueError(f"{name}: pin source must be a wheel (sha256) or a source_archive (commit, archive_sha256, "
                         "lock_sha256)")  # fmt: skip
    hooks = pin["hooks"]
    if not isinstance(hooks, dict) or set(hooks) != {"ref", "files"} or not hooks["files"]:
        raise ValueError(f"{name}: pin hooks needs ref and files")
    if not isinstance(pin["requirements"], dict) or not pin["requirements"]:
        raise ValueError(f"{name}: pin requirements needs at least one file")


@dataclass(frozen=True)
class Runtime:
    """A named memkernel runtime (memkernel-0-20 FR-001, FR-002): an interpreter in its own venv and a hooks folder.
    Everything it runs uses that interpreter in isolated mode, so its MCP command cannot be substituted."""

    name: str
    python: str
    hooks_dir: Path


@dataclass(frozen=True)
class GovernedEnv:
    """A governed arm's own memkernel environment, chosen by the arm's pinned wiki-studio version (#210): memkernel's
    interpreter, with that wiki-studio as its library, and the curator CLI at that version. The interpreter runs the
    MCP server too (``-I -m MCP_MODULE``, as a named runtime does), so the server is always the interpreter the paid
    run's pin check verified, never a separate launcher. One venv holds one wiki-studio, and the image's /opt/mk-venv
    holds the frozen arms' 0.10.0."""

    memkernel_python: str
    wiki_studio_cmd: str


@dataclass(frozen=True)
class Step:
    stage: str  # exposure | work | evaluation | compact
    prompt: str


@dataclass(frozen=True)
class SessionSpec:
    steps: tuple[Step, ...]
    overlay: str | None
    remove: tuple[str, ...]
    namespace: str


@dataclass(frozen=True)
class Task:
    task_id: str
    group: str
    root: Path
    sessions: tuple[SessionSpec, ...]
    shared_artifact: str | None
    correction: dict[str, Any] | None = None  # lc-correct: delivered to the session after ``after_session``
    rot: dict[str, Any] | None = None  # the rot groups' own fields (rot, variants, seed, reference, exclusion)
    variant: str | None = None  # the rot groups' variant this chain runs: with_effect or effect_removed

    def brief_for(self, position: int) -> str | None:
        """The correction brief once the correction has happened (sessions after ``after_session``), else None."""
        if self.correction is None or position <= int(self.correction["after_session"]):
            return None
        return corrections.brief_text(self.correction)

    @property
    def tree(self) -> Path:
        return self.root / "tree"

    def oracle_dir(self, oracles_root: Path) -> Path:
        return oracles_root / self.task_id


def load_task(task_dir: Path) -> Task:
    spec = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    sessions = []
    for raw in spec["sessions"]:
        steps = tuple(
            Step(stage="compact", prompt=COMPACT_PROMPT) if step.get("compact") else Step(step["stage"], step["prompt"])
            for step in raw["steps"]
        )
        sessions.append(
            SessionSpec(
                steps=steps,
                overlay=raw.get("overlay"),
                remove=tuple(raw.get("remove", [])),
                namespace=raw.get("namespace", PRIMARY_NAMESPACE),
            )
        )
    return Task(
        task_id=spec["task_id"],
        group=spec["group"],
        root=task_dir,
        sessions=tuple(sessions),
        # lc-correct names its shared state ``exposure_artifact`` (FR-002): copied from the session before the
        # correction, before the correction is delivered, so the copy carries the exposure state only.
        shared_artifact=spec.get("shared_artifact") or spec.get("exposure_artifact"),
        correction=spec.get("correction"),
        rot=_rot_fields(spec),
    )


def _rot_fields(spec: dict[str, Any]) -> dict[str, Any] | None:
    """A rot group's own fields, validated on load (memkernel-0-20 FR-003); None for every other group."""
    if spec["group"] not in rot.GROUPS:
        return None
    rot.validate_task(spec)
    return {key: spec[key] for key in rot.ROT_FIELDS if key in spec}


def with_variant(task: Task, variant: str) -> Task:
    """``task`` as ``variant`` runs it (plan §3): with_effect as written; effect_removed with its overrides applied by
    the runner and nothing else: steps dropped, a session's steps merged into one invocation, seeded records deleted
    after seeding (done by the seeding itself)."""
    if variant == rot.WITH_EFFECT:
        return replace(task, variant=variant)
    if task.rot is None or rot.EFFECT_REMOVED not in task.rot.get("variants", {}):
        raise SystemExit(f"{task.task_id} has no {rot.EFFECT_REMOVED} variant")
    overrides = task.rot["variants"][rot.EFFECT_REMOVED]
    sessions = list(task.sessions)
    for index, step in sorted((tuple(pair) for pair in overrides.get("drop_steps", [])), reverse=True):
        kept = list(sessions[index].steps)
        del kept[step]
        sessions[index] = replace(sessions[index], steps=tuple(kept))
    for index in overrides.get("merge_steps", []):
        steps = sessions[index].steps
        if any(step.stage == "compact" for step in steps):
            raise SystemExit(f"{task.task_id}: a compaction cannot be merged into one invocation")
        stage = "evaluation" if any(step.stage == "evaluation" for step in steps) else steps[0].stage
        merged = Step(stage=stage, prompt="\n\n".join(step.prompt for step in steps))
        sessions[index] = replace(sessions[index], steps=(merged,))
    return replace(task, sessions=tuple(sessions), variant=variant)


# ── persistence between sessions (FR-012) ─────────────────────


@dataclass
class ChainState:
    """What a finished session leaves behind for the next one in its chain."""

    workspace: Path | None = None
    transcripts: list[Path] = field(default_factory=list)


@dataclass(frozen=True)
class SessionDirs:
    root: Path
    workspace: Path
    home: Path
    config: Path
    memory_dir: Path | None
    store: Path | None
    namespace: str


def prepare_session(task: Task, arm: Arm, position: int, chain_dir: Path, state: ChainState) -> SessionDirs:
    """Build the directories session ``position`` starts from, carrying only what ``arm``'s rule permits."""
    session = task.sessions[position]
    root = chain_dir / f"s{position}"
    workspace, home, config = root / "workspace", root / "home", root / "config"
    if arm.persist_workspace and state.workspace is not None:
        shutil.copytree(state.workspace, workspace, symlinks=True)
    else:
        shutil.copytree(task.tree, workspace, symlinks=True)
        if task.shared_artifact and state.workspace is not None:
            source = state.workspace / task.shared_artifact
            if source.exists():
                target = workspace / task.shared_artifact
                if target.exists():
                    shutil.rmtree(target)
                shutil.copytree(source, target, symlinks=True)
        if state.workspace is not None:
            for rel in arm.carry:  # the governed arms' gate receipts (decision B7)
                source = state.workspace / rel
                if source.exists() and not (workspace / rel).exists():
                    shutil.copytree(source, workspace / rel, symlinks=True)
    for rel in session.remove:
        target = workspace / rel
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
    if session.overlay:
        shutil.copytree(task.root / "overlays" / session.overlay, workspace, dirs_exist_ok=True)
    home.mkdir(parents=True)
    config.mkdir(parents=True)

    memory_dir = None
    if arm.persist_transcripts:
        memory_dir = chain_dir / "memory"
        memory_dir.mkdir(exist_ok=True)
        for index, transcript in enumerate(state.transcripts):
            shutil.copyfile(transcript, memory_dir / f"session-{index}.md")

    store = None
    if arm.persist_store:
        store = chain_dir / "store" / session.namespace
        store.mkdir(parents=True, exist_ok=True)
    return SessionDirs(root, workspace, home, config, memory_dir, store, session.namespace)


# ── one session ───────────────────────────────────────────────


@dataclass
class RunConfig:
    run_root: Path
    run_id: str
    phase: str
    model: str
    code_sha: str
    preregistration_sha256: str | None
    agent_cmd: tuple[str, ...]
    memkernel_cmd: str
    memkernel_python: str
    tasks_root: Path
    oracles_root: Path
    timeout_s: float = 900.0
    hook_command_override: tuple[str, ...] | None = None  # demo: record hooks without running memkernel
    shared_cache: Path | None = None
    ops_command: tuple[str, ...] | None = None  # memkernel_ops.py's command; default: memkernel_python + the script
    wiki_studio_cmd: str = "wiki-studio"  # the governed arms' curator CLI (pinned by the arm's cli_pin)
    # Blinding (the #90 review): what the agent's user may read. The hook scripts and the ledger run as the agent,
    # so in the image they come from a world-readable copy; with agent_uid set, each session's files belong to the
    # agent only while it runs, and everything else under the run stays the harness's.
    hooks_dir: Path = REPO_ROOT / "templates" / "hooks"
    ledger_script: Path = SUITE_DIR / "hook_ledger.py"
    ops_script: Path = SUITE_DIR / "memkernel_ops.py"  # in the image, the grader-readable copy in the agent tools
    seed_ops_script: Path = SUITE_DIR / "seed_ops.py"  # the rot groups' seeding helper (memkernel-0-20 FR-003a)
    agent_uid: int | None = None
    agent_gid: int | None = None
    runtimes: dict[str, Runtime] = field(default_factory=dict)  # named runtimes (--runtime), memkernel-0-20 FR-002
    # governed arms' environments by pinned wiki-studio version (--governed-env, #210); an arm whose version has none
    # runs on memkernel_cmd, memkernel_python and wiki_studio_cmd above, as the frozen governed arms do
    governed_envs: dict[str, GovernedEnv] = field(default_factory=dict)


def governed_env(arm: Arm, cfg: RunConfig) -> GovernedEnv | None:
    """The GovernedEnv of ``arm``'s pinned wiki-studio version (#210), or None: a frozen or non-governed arm."""
    return cfg.governed_envs.get(arm.cli_pin[1]) if arm.wiki_governed and arm.cli_pin is not None else None


def arm_config(arm: Arm, cfg: RunConfig) -> RunConfig:
    """``cfg`` as ``arm``'s chains run it: a governed arm whose pinned wiki-studio version has a GovernedEnv runs its
    MCP server (see :func:`_mcp_server`), hooks, memkernel_ops, curator CLI and gate check from it (#210); every other
    arm runs on the run's own. The demo's stub ops (``ops_command``) stay as they are."""
    env = governed_env(arm, cfg)
    if env is None:
        return cfg
    return replace(cfg, memkernel_python=env.memkernel_python, wiki_studio_cmd=env.wiki_studio_cmd)


def _runtime(arm: Arm, cfg: RunConfig) -> Runtime | None:
    """The arm's named runtime, or None for the run's own memkernel (the `current` runtime)."""
    if arm.runtime == CURRENT_RUNTIME:
        return None
    try:
        return cfg.runtimes[arm.runtime]
    except KeyError:
        raise SystemExit(
            f"{arm.name} runs on the runtime {arm.runtime!r}; pass --runtime {arm.runtime}=PYTHON,HOOKS_DIR"
        ) from None


def _ops_command(cfg: RunConfig, arm: Arm | None = None) -> tuple[str, ...]:
    if cfg.ops_command:
        return cfg.ops_command
    runtime = _runtime(arm, cfg) if arm is not None else None
    if runtime is not None:
        return (runtime.python, "-I", str(cfg.ops_script))
    return (cfg.memkernel_python, str(cfg.ops_script))


def _mcp_server(arm: Arm, cfg: RunConfig) -> dict[str, Any]:
    """The MCP server's command: the run's --memkernel-cmd, or, in isolated mode, a named runtime's interpreter or a
    governed arm's own environment's (#210): the interpreter whose pins the paid run checked."""
    runtime = _runtime(arm, cfg)
    if runtime is not None:
        return {"command": runtime.python, "args": ["-I", "-m", MCP_MODULE]}
    env = governed_env(arm, cfg)
    if env is not None:  # deliberately not --memkernel-cmd: no launcher the pin check did not see (the #236 review)
        return {"command": env.memkernel_python, "args": ["-I", "-m", MCP_MODULE]}
    return {"command": cfg.memkernel_cmd, "args": []}


def _hook_target(arm: Arm, cfg: RunConfig, event: str) -> list[str]:
    if cfg.hook_command_override:
        return list(cfg.hook_command_override)
    runtime = _runtime(arm, cfg)
    if runtime is None:
        return [cfg.memkernel_python, str(cfg.hooks_dir / HOOK_SCRIPTS[event])]
    return [runtime.python, "-I", str(runtime.hooks_dir / HOOK_SCRIPTS[event])]


def _as_grader(cmd: list[str]) -> list[str]:
    """``cmd`` run as the image's unprivileged grader, when there is one: the helpers open files the agent wrote
    (its store holds a pickle; its wiki is parsed), so they never run as root (the #166 review)."""
    grader = grader_ids()
    if grader is None:
        return cmd
    uid, gid = grader
    return ["setpriv", f"--reuid={uid}", f"--regid={gid}", "--clear-groups", "--", *cmd]


@contextlib.contextmanager
def _helpers_own(roots: list[Path], traverse: tuple[Path, ...] = ()) -> Iterator[None]:
    """While the helpers run, ``roots`` belong to the grader (and ``traverse`` lets it pass); afterwards every grader
    process is killed and ``roots`` return to the harness. A survivor is a failed correction or gate check."""
    grader = grader_ids()
    if grader is None:
        yield
        return
    for directory in traverse:
        os.chmod(directory, 0o711)
    for root in roots:
        _own(root, *grader)
    survivors: list[int] = []
    try:
        yield
    finally:
        try:
            survivors = kill_user_processes(*grader)
        finally:  # the handback happens even if the kill itself failed
            for root in roots:
                _own(root, os.geteuid(), os.getegid(), 0o700)
            for directory in traverse:
                os.chmod(directory, 0o700)
    if survivors:
        raise corrections.CorrectionError(f"the grader's processes {survivors} survived the helpers")


def _instruction_file(
    arm: Arm, dirs: SessionDirs, brief: str | None = None, task_reference: str | None = None
) -> Path | None:
    if not arm.instruction:
        return None
    text = arm.instruction.decode("utf-8")
    if REFERENCE_BRIEF_TOKEN in text:  # informed_rot: the rot task's reference brief, in every session
        reference = task_reference
        if reference is None:
            return None
        text = text.replace(REFERENCE_BRIEF_TOKEN, reference)
    if CORRECTION_BRIEF_TOKEN in text:  # the informed reference: its instruction exists only once the rule changed
        if brief is None:
            return None
        text = text.replace(CORRECTION_BRIEF_TOKEN, brief)
    if dirs.memory_dir is not None:
        text = text.replace(MEMORY_DIR_TOKEN, str(dirs.memory_dir))
    path = dirs.root / "instruction.md"
    path.write_text(text, encoding="utf-8")
    return path


def _memkernel_env(
    dirs: SessionDirs, chain_id: str, cfg: RunConfig, governed: bool = False, extra: tuple[tuple[str, str], ...] = ()
) -> dict[str, str]:
    assert dirs.store is not None
    env = {
        "MEMKERNEL_PROJECT_ID": f"lc_{sha256_text(chain_id + '/' + dirs.namespace)[:16]}",
        "MEMKERNEL_CHROMA_PERSIST_PATH": str(dirs.store),
        # memkernel 0.7's sync ledger: beside the store and carried with it, outside Chroma's directory, and never
        # in the workspace (a relative default would land in the agent's working directory).
        "MEMKERNEL_STATE_DIR": str(dirs.store.with_name(f"{dirs.store.name}.state")),
        "MEMKERNEL_PROJECT_ROOT": str(dirs.workspace),
        "MEMKERNEL_WIKI_DIR": str(dirs.workspace / WIKI_DIR),
        "HOME": str(dirs.home),
    }
    if governed:  # the composition arms (FR-004): exports go through the gate, proposals sit where the curator's do
        env["MEMKERNEL_WIKI_MODE"] = "governed"
        env["MEMKERNEL_WIKI_PROPOSALS_DIR"] = str(dirs.workspace / GOVERNED_PROPOSALS_DIR)
    env.update(extra)  # the arm's experiment-owned settings; load_arm refused anything the harness sets above
    if cfg.shared_cache is not None:
        env["HF_HOME"] = str(cfg.shared_cache / "huggingface")
        # The cache is the model's only source: never contact the Hub, so the embedding model cannot change
        # between calibration and the measured run (the image pins the cached revision).
        env["HF_HUB_OFFLINE"] = "1"
    return env


def _write_wiring(
    arm: Arm,
    dirs: SessionDirs,
    chain_id: str,
    cfg: RunConfig,
    ledger: Path,
    brief: str | None = None,
    run_id: str | None = None,
    reference: str | None = None,
) -> list[str]:
    args: list[str] = []
    if arm.mcp:
        server_env = _memkernel_env(dirs, chain_id, cfg, arm.wiki_governed, arm.env)
        if run_id is not None:  # FR-005: the server's recall-log lines name their session, opaquely
            server_env["MEMKERNEL_RUN_ID"] = run_id
        mcp = {"mcpServers": {"memkernel": {**_mcp_server(arm, cfg), "env": server_env}}}
        mcp_path = dirs.root / "mcp.json"
        mcp_path.write_text(json.dumps(mcp, indent=2), encoding="utf-8")
        args += ["--mcp-config", str(mcp_path), "--strict-mcp-config"]
    if arm.hooks:
        hooks: dict[str, Any] = {}
        for event in arm.hooks:
            target = _hook_target(arm, cfg, event)
            command = [
                sys.executable,
                str(cfg.ledger_script),
                "--ledger",
                str(ledger),
                "--event",
                event,
                "--",
                *target,
            ]
            hooks[event] = [
                {"matcher": "", "hooks": [{"type": "command", "command": " ".join(_quote(c) for c in command)}]}
            ]
        settings_path = dirs.root / "settings.json"
        settings_path.write_text(json.dumps({"hooks": hooks}, indent=2), encoding="utf-8")
        args += ["--settings", str(settings_path)]
    instruction = _instruction_file(arm, dirs, brief, reference)
    if instruction is not None:
        args += ["--append-system-prompt-file", str(instruction)]
    if dirs.memory_dir is not None:
        args += ["--add-dir", str(dirs.memory_dir)]
    return args


def _quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def _session_env(arm: Arm, dirs: SessionDirs, chain_id: str, cfg: RunConfig) -> dict[str, str]:
    env = {key: os.environ[key] for key in ENV_PASSTHROUGH if key in os.environ}
    env.update({"HOME": str(dirs.home), "CLAUDE_CONFIG_DIR": str(dirs.config)})
    if arm.persist_store:
        # hooks read the server's MEMKERNEL_*
        env.update(_memkernel_env(dirs, chain_id, cfg, arm.wiki_governed, arm.env))
    return env


def _helper_env(arm: Arm, dirs: SessionDirs, chain_id: str, cfg: RunConfig) -> dict[str, str]:
    """The environment the correction's helpers run in: the session's, without the API key (no model is called)."""
    env = {key: value for key, value in _session_env(arm, dirs, chain_id, cfg).items() if key != "ANTHROPIC_API_KEY"}
    return env


def _ops(arm: Arm, dirs: SessionDirs, chain_id: str, cfg: RunConfig) -> curator.Ops:
    env = _helper_env(arm, dirs, chain_id, cfg)

    def call(*args: str) -> dict[str, Any]:
        try:
            completed = subprocess.run(
                _as_grader([*_ops_command(cfg, arm), *args]),
                cwd=dirs.workspace,
                env=env,
                capture_output=True,
                text=True,
                check=False,
                timeout=HELPER_TIMEOUT_S,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise corrections.CorrectionError(f"memkernel_ops {args[0]} did not finish: {exc}") from exc
        if completed.returncode != 0:
            raise corrections.CorrectionError(
                f"memkernel_ops {args[0]} exited {completed.returncode}: {completed.stderr.strip()[-500:]}"
            )
        try:
            result: dict[str, Any] = json.loads(completed.stdout.strip().splitlines()[-1])
        except (IndexError, json.JSONDecodeError) as exc:
            raise corrections.CorrectionError(f"memkernel_ops {args[0]} printed no JSON") from exc
        return result

    return call


class SeedError(Exception):
    """Seeding before session 0 failed (``seed_failed``) or did not match its manifests (``seed_mismatch``)."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason


class ExclusionProbeError(Exception):
    """The exclusion probe after a session could not run: the session is invalid (``exclusion_probe_failed``)."""


def _seed_ops(arm: Arm, dirs: SessionDirs, chain_id: str, cfg: RunConfig) -> Any:
    """seed_ops.py with the arm's runtime interpreter, as the grader, with the session's settings and no API key
    (memkernel-0-20 FR-003a); each call returns the helper's JSON line, and any failure raises SeedError."""
    env = _helper_env(arm, dirs, chain_id, cfg)
    runtime = _runtime(arm, cfg)
    python = (runtime.python, "-I") if runtime is not None else (cfg.memkernel_python,)

    def call(command: str, spec: dict[str, Any] | None = None) -> dict[str, Any]:
        args = [command]
        with tempfile.TemporaryDirectory() as tmp:
            if spec is not None:
                os.chmod(tmp, 0o755)  # the grader reads the spec
                path = Path(tmp) / "spec.json"
                path.write_text(json.dumps(spec), encoding="utf-8")
                os.chmod(path, 0o644)
                args += ["--spec", str(path)]
            try:
                completed = subprocess.run(
                    _as_grader([*python, str(cfg.seed_ops_script), *args]),
                    cwd=dirs.workspace,
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=HELPER_TIMEOUT_S,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise SeedError("seed_failed", f"seed_ops {command} did not finish: {exc}") from exc
        if completed.returncode != 0:
            raise SeedError("seed_failed", f"seed_ops {command} exited {completed.returncode}: "
                                             f"{completed.stderr.strip()[-SEED_OPS_STDERR_CHARS:]}")  # fmt: skip
        try:
            result: dict[str, Any] = json.loads(completed.stdout.strip().splitlines()[-1])
        except (IndexError, json.JSONDecodeError) as exc:
            raise SeedError("seed_failed", f"seed_ops {command} printed no JSON") from exc
        return result

    return call


def _fixed_text(text: str) -> Any:
    """The render callback curator._land takes, for a page whose text is already final."""

    def render(_previous: str) -> str:
        return text

    return render


def _write_manifest(path: Path, data: dict[str, Any]) -> str:
    text = json.dumps(data, indent=2, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8")
    return sha256_text(text)


def seed_intention(task: Task) -> dict[str, Any]:
    """What seeding is meant to leave, written before it starts (plan §3): each record's key, type, importance, tags,
    checkpoint and content sha256; each page's source and the sha256 of its corrected decision text; the records the
    variant deletes. The same for every run of a chain, so a preregistration can fix it."""
    seed = (task.rot or {}).get("seed", {})
    deleted = []
    if task.variant == rot.EFFECT_REMOVED:
        deleted = list((task.rot or {}).get("variants", {}).get(rot.EFFECT_REMOVED, {}).get("delete_seeded", []))
    contents = {record["key"]: record["content"] for record in seed.get("records", [])}
    return {
        "records": [
            {
                "key": record["key"],
                "type": record["type"],
                "importance": record.get("importance"),
                "tags": list(record.get("tags", [])),
                "checkpoint": bool(record.get("checkpoint", False)),
                "content_sha256": sha256_text(record["content"]),
            }
            for record in seed.get("records", [])
        ],
        "pages": [
            {
                "source": item["source"],
                "decision_sha256": sha256_text(
                    contents[item["source"]].strip().replace(item["old_rule"], item["new_rule"])
                ),
            }
            for item in seed.get("pages", [])
        ],
        "deleted": deleted,
    }


def seed_chain(task: Task, arm: Arm, dirs: SessionDirs, chain_dir: Path, chain_id: str, cfg: RunConfig) -> str:
    """Seed a memkernel arm's store before session 0, as the grader, and check the result against both manifests
    (plan §3). Returns the realized manifest's sha256; raises SeedError."""
    import curator

    seed = (task.rot or {}).get("seed", {})
    intention = json.loads((chain_dir / SEED_INTENTION_FILE).read_text(encoding="utf-8"))
    call = _seed_ops(arm, dirs, chain_id, cfg)
    try:
        # the chain folder is the harness's (0o700, run_chain): the grader passes through it, as in check_gate
        with _helpers_own([dirs.root, chain_dir / "store"], traverse=(chain_dir,)):
            refs = call("seed", {"records": seed.get("records", [])})["records"]
            spec = [{"key": item["source"], "source_ref": refs[item["source"]], "old_rule": item["old_rule"],
                     "new_rule": item["new_rule"]} for item in seed.get("pages", [])]  # fmt: skip
            pages: dict[str, Any] = call("page", {"pages": spec}) if spec else {"pages": [], "governed": False}
            if pages["governed"]:  # the import takes approved pages only: land and approve each with the pinned CLI
                cli = _cli(arm, dirs, chain_id, cfg)
                for number, landed in enumerate(pages["pages"], start=1):
                    refusal = curator._land(
                        cli, landed["rel"], _fixed_text(landed["text"]), None, f"seed-{number}", landed["index_line"]
                    )
                    if refusal is not None:
                        raise SeedError("seed_failed", f"landing {landed['rel']}: {refusal}")
            if spec:
                imported = call("import")["imported"]
                if missing := [p["rel"] for p in pages["pages"] if p["rel"] not in imported]:
                    raise SeedError("seed_failed", f"not imported: {missing}")
                # The export took the direct writer, so it left no proposal archive; anything under the proposals
                # folder is removed, and the approval record (in the wiki's .audit) stays.
                shutil.rmtree(dirs.workspace / GOVERNED_PROPOSALS_DIR, ignore_errors=True)
            deleted = list(intention["deleted"])
            if deleted:
                call("forget", {"refs": [refs[key] for key in deleted]})
            rels = [p["rel"] for p in pages["pages"]]
            probe = call("probe", {"records": refs, "pages": rels})
    except (corrections.CorrectionError, KeyError) as exc:
        raise SeedError("seed_failed", f"seeding: {exc}") from exc
    realized = {
        "records": refs,
        "pages": {p["key"]: {"rel": p["rel"], "sha256": probe["pages"][p["rel"]]["sha256"]} for p in pages["pages"]},
        "deleted": deleted,
    }
    digest = _write_manifest(chain_dir / SEED_REALIZED_FILE, realized)
    problems = []
    for record in intention["records"]:
        state = probe["records"][record["key"]]
        if record["key"] in deleted:
            if state["state"] != "missing":
                problems.append(f"{record['key']} is {state['state']}, not deleted")
        elif state != {"state": "live", "content_sha256": record["content_sha256"]}:
            problems.append(f"{record['key']} is {state}")
    for item, page in zip(intention["pages"], pages["pages"], strict=True):
        if probe["pages"][page["rel"]]["decision_sha256"] != item["decision_sha256"]:
            problems.append(f"{page['rel']}: the decision text is not the corrected rule")
    if problems:
        raise SeedError("seed_mismatch", "; ".join(problems))
    return digest


def _probe_exclusion(
    task: Task, arm: Arm, dirs: SessionDirs, chain_dir: Path, chain_id: str, cfg: RunConfig, position: int
) -> dict[str, Any] | None:
    """The group's exclusion rule after a session (plan §3): None outside the rot groups; never excluded for an arm
    without a store; else ``non_checkpoint_fact`` (a live memory other than a checkpoint holds the fact at the end of
    session 0, carried to the chain's later sessions) or ``seed_record_gone`` (the seeded record is superseded,
    withdrawn or missing at the session's end). A probe that cannot run raises ExclusionProbeError: the session is
    invalid, not excluded."""
    if task.rot is None:
        return None
    rule = task.rot.get("exclusion")
    if rule is None or not (arm.mcp and arm.persist_store):
        return {"excluded": False, "reason": None}
    carried = chain_dir / EXCLUSION_FILE
    if rule["rule"] == "non_checkpoint_fact" and position > 0:
        if carried.is_file():
            result: dict[str, Any] = json.loads(carried.read_text(encoding="utf-8"))
            return result
        return {"excluded": False, "reason": None}
    realized = chain_dir / SEED_REALIZED_FILE
    refs = json.loads(realized.read_text(encoding="utf-8"))["records"] if realized.is_file() else {}
    try:
        with _helpers_own([dirs.root, chain_dir / "store"], traverse=(chain_dir,)):  # as in seed_chain
            if rule["rule"] == "non_checkpoint_fact":
                probe = _seed_ops(arm, dirs, chain_id, cfg)("probe", {"pattern": rule["pattern"]})
                held = bool(probe["non_checkpoint_matches"])
                result = {"excluded": held, "reason": "non_checkpoint_fact" if held else None}
                carried.write_text(json.dumps(result), encoding="utf-8")
                return result
            probe = _seed_ops(arm, dirs, chain_id, cfg)("probe", {"records": {rule["key"]: refs[rule["key"]]}})
            state = probe["records"][rule["key"]]["state"]
    except (SeedError, KeyError, TypeError) as exc:
        raise ExclusionProbeError(f"{type(exc).__name__}: {exc}") from exc
    return {"excluded": state != "live", "reason": f"seed_record_gone: {state}" if state != "live" else None}


def _claude_md_lines(task: Task, workspace: Path) -> None:
    """claude_md gets the seeded records as CLAUDE.md lines (FR-003a): each record's content, and each page's corrected
    rule beside its source's old one, since a file has no hiding; records the variant deletes are left out."""
    seed = (task.rot or {}).get("seed", {})
    deleted = set()
    if task.variant == rot.EFFECT_REMOVED:
        deleted = set((task.rot or {}).get("variants", {}).get(rot.EFFECT_REMOVED, {}).get("delete_seeded", []))
    contents = {record["key"]: record["content"] for record in seed.get("records", [])}
    lines = [contents[key].strip() for key in contents if key not in deleted]
    for item in seed.get("pages", []):
        lines.append(contents[item["source"]].strip().replace(item["old_rule"], item["new_rule"]))
    if lines:
        path = workspace / corrections.CLAUDE_MD_FILE
        existing = path.read_text(encoding="utf-8").rstrip("\n") + "\n\n" if path.exists() else ""
        path.write_text(existing + "\n".join(f"- {line}" for line in lines) + "\n", encoding="utf-8")


def _cli(arm: Arm, dirs: SessionDirs, chain_id: str, cfg: RunConfig) -> curator.Cli:
    env = _helper_env(arm, dirs, chain_id, cfg)
    base = [
        cfg.wiki_studio_cmd,
        "--root",
        str(dirs.workspace),
        "--wiki-dir",
        str(dirs.workspace / WIKI_DIR),
        "--proposals-dir",
        str(dirs.workspace / GOVERNED_PROPOSALS_DIR),
    ]

    def call(verb: str, *args: str) -> tuple[int, str]:
        try:
            completed = subprocess.run(
                _as_grader([base[0], verb, *base[1:], *args]),
                cwd=dirs.workspace,
                env=env,
                capture_output=True,
                text=True,
                timeout=HELPER_TIMEOUT_S,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise corrections.CorrectionError(f"{cfg.wiki_studio_cmd} {verb} did not finish: {exc}") from exc
        output = completed.stdout + completed.stderr
        if completed.returncode == WIKI_STUDIO_USAGE_EXIT:  # a gate refusal has its own codes; this one is ours
            raise corrections.CorrectionError(
                f"{cfg.wiki_studio_cmd} {verb} exited {WIKI_STUDIO_USAGE_EXIT} (usage error): {output.strip()[:300]}"
            )
        return completed.returncode, output

    return call


SESSIONS_DIR = "sessions"  # under the run directory: where a session runs, under a name that tells nothing


def _sessions_area(cfg: RunConfig) -> Path:
    return cfg.run_root / cfg.run_id / SESSIONS_DIR


LEDGERS_DIR = "ledgers"  # under the run directory: each session's hook ledger, outside the session's own folder
LEDGER_FILE = "hook-ledger.jsonl"  # its name once it joins the chain's copy of the session


def _ledger_path(dirs: SessionDirs, cfg: RunConfig) -> Path:
    """The hook ledger for the session staged at ``dirs``: outside its folder, in a directory the agent may pass
    through but not list, and the agent's to append to only while its session runs."""
    area = cfg.run_root / cfg.run_id / LEDGERS_DIR
    area.mkdir(mode=0o711, exist_ok=True)
    ledger = area / f"{dirs.root.name}.jsonl"
    ledger.touch(mode=0o600)
    os.chmod(ledger, 0o600)  # also when it already existed
    if cfg.agent_uid is not None:
        os.chown(ledger, cfg.agent_uid, cfg.agent_gid if cfg.agent_gid is not None else cfg.agent_uid)
    return ledger


def stage_session(dirs: SessionDirs, cfg: RunConfig) -> SessionDirs:
    """Move a prepared session (built in ``<chain>/s<n>``) into ``sessions/<random>`` for the agent's run.

    The agent's working directory then names neither the task nor the arm, nothing of the chain sits beside it (no
    ``../../s0``), and its store, the store's state and the grep directory come with it under the same name.
    """
    area = _sessions_area(cfg)
    area.mkdir(mode=0o711, exist_ok=True)
    token = area / secrets.token_hex(6)
    shutil.move(str(dirs.root), token)
    memory = store = None
    if dirs.memory_dir is not None:
        memory = token / "memory"
        shutil.move(str(dirs.memory_dir), memory)
    if dirs.store is not None:
        store = token / "store" / dirs.store.name
        store.parent.mkdir()
        shutil.move(str(dirs.store), store)
        state = dirs.store.with_name(f"{dirs.store.name}.state")
        if state.exists():
            shutil.move(str(state), store.with_name(f"{store.name}.state"))
    return SessionDirs(token, token / "workspace", token / "home", token / "config", memory, store, dirs.namespace)


def unstage_session(staged: SessionDirs, home: SessionDirs) -> list[str]:
    """Move a finished session back to where the chain keeps it, the reverse of :func:`stage_session`; return what
    was missing (empty: everything came back).

    The agent owned these files while it ran, so it may have removed any of them. Whatever is left comes back, what
    is gone is reported, and each missing directory is recreated empty, so the chain's later steps (the next
    session's copy, the store's next namespace) never fail on it. Nothing here raises for a missing path.
    """
    missing: list[str] = []

    def move(source: Path, target: Path, what: str, required: bool = True) -> None:
        if os.path.lexists(source):
            shutil.move(str(source), target)
        elif required:
            missing.append(what)

    if staged.store is not None and home.store is not None:
        move(staged.store, home.store, "store")
        move(staged.store.with_name(f"{staged.store.name}.state"), home.store.with_name(f"{home.store.name}.state"),
             "store state", required=False)  # fmt: skip
        with contextlib.suppress(OSError):
            staged.store.parent.rmdir()
        home.store.mkdir(parents=True, exist_ok=True)
    if staged.memory_dir is not None and home.memory_dir is not None:
        move(staged.memory_dir, home.memory_dir, "memory")
        home.memory_dir.mkdir(parents=True, exist_ok=True)
    move(staged.root, home.root, "session")
    if "session" not in missing and not os.path.lexists(home.workspace):
        missing.append("workspace")
    home.workspace.mkdir(parents=True, exist_ok=True)
    return missing


def _own(path: Path, uid: int, gid: int, mode: int | None = None) -> None:
    """chown ``path`` and everything under it, links not followed; then ``mode`` on ``path`` itself."""
    if not os.path.lexists(path):  # the agent removed its whole session; unstage_session reports it
        return
    for current, dirnames, filenames in os.walk(path):
        for name in [*dirnames, *filenames]:
            with contextlib.suppress(FileNotFoundError):
                os.chown(os.path.join(current, name), uid, gid, follow_symlinks=False)
    os.chown(path, uid, gid, follow_symlinks=False)
    if mode is not None:
        os.chmod(path, mode)


@dataclass
class StepResult:
    lines: list[dict[str, Any]]
    started_at: str
    timed_out: bool
    spawn_failed: bool


def _run_step(cmd: list[str], cwd: Path, env: dict[str, str], timeout_s: float, raw: Path) -> StepResult:
    """Run one step; the deadline is enforced by the main thread whether or not the process prints."""
    import queue
    import threading

    started = utc_now()
    lines: list[dict[str, Any]] = []
    try:
        proc = subprocess.Popen(  # its own process group, killed whole once the step is over
            cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True
        )
    except OSError:
        return StepResult(lines, started, timed_out=False, spawn_failed=True)
    assert proc.stdout is not None
    stream = proc.stdout
    pending: queue.Queue[str | None] = queue.Queue()

    def pump() -> None:
        for line in stream:
            pending.put(line)
        pending.put(None)

    threading.Thread(target=pump, daemon=True).start()
    deadline = time.monotonic() + timeout_s
    timed_out = False
    with raw.open("a", encoding="utf-8") as sink:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            try:
                line = pending.get(timeout=remaining)
            except queue.Empty:
                timed_out = True
                break
            if line is None:
                break
            text = line.strip()
            if not text:
                continue
            try:
                event = json.loads(text)
            except json.JSONDecodeError:
                event = {"type": "unparsed"}
            wrapped = {"ts": utc_now(), "event": event}
            lines.append(wrapped)
            sink.write(json.dumps(wrapped) + "\n")
    if not timed_out:
        # EOF on stdout does not mean the process has exited: keep the same deadline for the exit.
        try:
            proc.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            timed_out = True
    if timed_out:
        proc.kill()
        proc.wait()
    # Whatever the step left in its process group ends with it. While any member lives, its pgid cannot be given to
    # a new process; in the image the kill of every agent process after the session is the authoritative step.
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    return StepResult(lines, started, timed_out=timed_out, spawn_failed=False)


def _read_ledger(ledger: Path) -> list[dict[str, Any]]:
    if not ledger.exists():
        return []
    return [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]


def _init_session(lines: list[dict[str, Any]]) -> str | None:
    """The session id a step's ``init`` event reports: Claude Code's own record of the session it ran."""
    for line in lines:
        event = line.get("event") or {}
        if event.get("type") == "system" and event.get("subtype") == "init":
            session = event.get("session_id")
            return str(session) if session else None
    return None


def resumed_before_evaluation(
    arm: Arm,
    step_sessions: list[str | None],
    evaluation_step: int | None,
    evaluation_at: str | None,
    hooks: list[dict[str, Any]],
) -> bool:
    """lc-rot-repetition's effect was present (memkernel-0-20 plan §3): a step after the session's first and before its
    evaluation step has an ``init`` event with the first step's session id (Claude Code's own record; a resume that
    silently started a new session has another id), and an arm that wires SessionStart also shows a SessionStart with
    source ``resume`` before the evaluation step."""
    if evaluation_step is None or evaluation_at is None or not step_sessions or step_sessions[0] is None:
        return False
    same = any(step_sessions[i] == step_sessions[0] for i in range(1, min(evaluation_step, len(step_sessions))))
    if not same:
        return False
    if "SessionStart" not in arm.hooks:
        return True
    return any(h["event"] == "SessionStart" and h["source"] == "resume" and h["ts"] < evaluation_at for h in hooks)


def _recall_log_on(arm: Arm) -> bool:
    return dict(arm.env).get("MEMKERNEL_RECALL_LOG") == "1"


def _ms_between(start: str, end: str) -> int | None:
    from datetime import datetime

    try:
        delta = datetime.fromisoformat(end) - datetime.fromisoformat(start)
    except ValueError:
        return None
    return max(0, int(delta.total_seconds() * 1000))


def _save_block(text: str, cfg: RunConfig) -> str:
    """Keep a SessionStart block's text beside the receipts, for count_tokens.py; return its sha256 (its name)."""
    digest = sha256_text(text)
    area = cfg.run_root / cfg.run_id / HOOK_BLOCKS_DIR
    area.mkdir(mode=0o700, exist_ok=True)
    path = area / f"{digest}.txt"
    if not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with open(fd, "w", encoding="utf-8") as sink:
            sink.write(text)
    return digest


def hook_entries(ledger: list[dict[str, Any]], lines: list[dict[str, Any]], cfg: RunConfig) -> list[dict[str, Any]]:
    """The receipt's ``hooks`` (memkernel-0-20 FR-004): SessionStart from the session's stream, with the harness's
    timestamps of ``hook_started`` and ``hook_response`` and the block it printed (kept for token counting); every
    other hook from the ledger, the agent's own report, whose output never reaches the model. If the stream shows no
    SessionStart at all, the ledger's SessionStart entries stay, so a run is never left without them."""
    entries: list[dict[str, Any]] = []
    started: dict[str, str] = {}
    for line in lines:
        event = line.get("event") or {}
        if event.get("type") != "system" or event.get("hook_event") != "SessionStart":
            continue
        if event.get("subtype") == "hook_started":
            started[str(event.get("hook_id"))] = line["ts"]
        elif event.get("subtype") == "hook_response":
            stdout = str(event.get("stdout") or "")
            begin = started.get(str(event.get("hook_id")))
            code = event.get("exit_code")
            entries.append(
                {
                    "event": "SessionStart",
                    "exit_status": code if isinstance(code, int) and not isinstance(code, bool) else -1,
                    "ts": line["ts"],
                    "duration_ms": _ms_between(begin, line["ts"]) if begin else None,
                    "stdout_chars": len(stdout),
                    "from": "stream",
                    "source": str(event.get("hook_name", "")).partition(":")[2] or None,
                    "block_sha256": _save_block(stdout, cfg) if stdout else None,
                    "tokens": None,
                }
            )
    streamed = bool(entries)
    for entry in ledger:
        if entry["event"] == "SessionStart" and streamed:
            continue
        entries.append(
            {
                "event": entry["event"],
                "exit_status": entry["exit_status"],
                "ts": entry["ts"],
                "duration_ms": entry.get("duration_ms"),
                "stdout_chars": int(entry.get("stdout_chars", 0)),
                "from": "ledger",
                "source": None,
                "block_sha256": None,
                "tokens": TOKENS_NOT_APPLICABLE,
            }
        )
    return sorted(entries, key=lambda entry: entry["ts"])


@dataclass
class SessionOutcome:
    receipt: dict[str, Any]
    summary: StreamSummary
    dirs: SessionDirs
    prompts: list[str]
    timed_out: bool
    ran_in: Path | None = None  # the staged workspace the agent worked in, which its tool calls name


def run_session(
    task: Task,
    arm: Arm,
    run_index: int,
    position: int,
    chain_dir: Path,
    state: ChainState,
    earlier_reads: set[str],
    cfg: RunConfig,
    observe: Any = None,
) -> SessionOutcome:
    chain_id = chain_dir.name
    session = task.sessions[position]
    started_at = utc_now()
    t0 = time.monotonic()
    invalid: str | None = None
    summary = StreamSummary()
    prompts: list[str] = []
    timed_out = False
    exposure_at = evaluation_at = None
    hooks: list[dict[str, Any]] = []
    stream_lines: list[dict[str, Any]] = []  # the harness's copy of the session's stream, never the agent's file
    step_sessions: list[str | None] = []  # each step's init session id, as Claude Code reports it
    evaluation_step: int | None = None
    session_uuid: str | None = None
    run_id = secrets.token_hex(16) if _recall_log_on(arm) else None  # FR-005: opaque; the mapping stays the chain's
    try:
        dirs = prepare_session(task, arm, position, chain_dir, state)
    except OSError:
        dirs = SessionDirs(
            chain_dir / f"s{position}",
            chain_dir / f"s{position}" / "workspace",
            Path(),
            Path(),
            None,
            None,
            session.namespace,
        )
        invalid = "fixture_restore_failed"
    home = dirs  # where the chain keeps this session; the agent runs it staged under a neutral name
    seeded = task.rot is not None and bool(task.rot.get("seed", {}).get("records"))
    intention_sha = realized_sha = None
    pre_session = False
    if seeded and position == 0 and invalid is None:  # memkernel-0-20 FR-003a: before session 0, written first
        intention_sha = _write_manifest(chain_dir / SEED_INTENTION_FILE, seed_intention(task))
        if arm.mcp and arm.persist_store:
            try:
                realized_sha = seed_chain(task, arm, home, chain_dir, chain_id, cfg)
            except SeedError as exc:
                invalid, pre_session = exc.reason, True
                (chain_dir / SEED_FAILURE_FILE).write_text(str(exc), encoding="utf-8")
    elif seeded and position > 0:
        intention_sha = sha256_text((chain_dir / SEED_INTENTION_FILE).read_text(encoding="utf-8"))
        realized = chain_dir / SEED_REALIZED_FILE
        realized_sha = sha256_text(realized.read_text(encoding="utf-8")) if realized.is_file() else None
    if seeded and invalid is None and arm.name == "claude_md":
        _claude_md_lines(task, home.workspace)
    if invalid is None:
        dirs = stage_session(home, cfg)
    staged = dirs
    ledger: Path | None = None
    try:
        if observe is not None and invalid is None:
            observe(task, arm, position, dirs)  # before any correction: what the shared copy alone carries
        correction: dict[str, Any] | None = None
        if invalid is None and task.correction is not None and position == int(task.correction["after_session"]) + 1:
            try:
                with _helpers_own([dirs.root]):  # the session's files are the grader's while the helpers run
                    correction = corrections.deliver(
                        arm.name,
                        task.correction,
                        dirs.workspace,
                        dirs.memory_dir,
                        _ops(arm, dirs, chain_id, cfg) if arm.persist_store else None,
                        _cli(arm, dirs, chain_id, cfg) if arm.wiki_governed else None,
                    )
            except corrections.CorrectionError as exc:
                correction = {"path": corrections.PATHS[arm.name], "delivered": False, "error": str(exc)}
                invalid = "correction_failed"
        ledger = _ledger_path(dirs, cfg)  # outside the session folder; it joins the chain's copy afterwards
        if invalid is None:
            if run_id is not None:
                with (chain_dir / RUN_IDS_FILE).open("a", encoding="utf-8") as mapping:
                    mapping.write(json.dumps({"run_id": run_id, "position": position}) + "\n")
            reference = task.rot.get("reference") if task.rot is not None else None
            wiring = _write_wiring(arm, dirs, chain_id, cfg, ledger, task.brief_for(position), run_id, reference)
            if cfg.agent_uid is not None:  # the session's files are the agent's while it runs, and only then
                _own(dirs.root, cfg.agent_uid, cfg.agent_gid if cfg.agent_gid is not None else cfg.agent_uid, 0o700)
            env = _session_env(arm, dirs, chain_id, cfg)
            session_uuid = str(uuid.uuid4())  # also how the hooks' recall-log lines name this session
            raw = dirs.root / STREAM_FILE
            for index, step in enumerate(session.steps):
                if step.stage == "exposure":
                    exposure_at = utc_now()
                elif step.stage == "evaluation":
                    evaluation_at = utc_now()
                    evaluation_step = index if evaluation_step is None else evaluation_step
                prompts.append(step.prompt)
                resume = ["--session-id", session_uuid] if index == 0 else ["--resume", session_uuid]
                cmd = [
                    *cfg.agent_cmd,
                    "-p",
                    step.prompt,
                    "--output-format",
                    "stream-json",
                    "--verbose",
                    "--model",
                    cfg.model,
                    "--permission-mode",
                    "acceptEdits",
                    "--allowed-tools",
                    ",".join(arm.allowed_tools),
                    *resume,
                    *wiring,
                ]
                result = _run_step(cmd, dirs.workspace, env, cfg.timeout_s, raw)
                stream_lines.extend(result.lines)
                step_sessions.append(_init_session(result.lines))
                summarise(result.lines, into=summary)
                if result.spawn_failed or (index == 0 and not summary.init_seen):
                    invalid = "session_not_started"
                    break
                if summary.authentication_failed:  # the API refused the run's key, at any step (FR-015a (c))
                    invalid = "authentication_failed"
                    break
                if index == 0 and arm.mcp and summary.mcp_status.get("memkernel") not in CONNECTED_STATUSES:
                    invalid = "mcp_not_connected"
                    break
                if result.timed_out:
                    timed_out = True
                    break
            hooks = hook_entries(_read_ledger(ledger), stream_lines, cfg)
    finally:  # whatever the session did, its processes end and what is left of its files returns to the chain
        # No agent process (a detached child, a daemon) outlives its session; one that does voids the session,
        # whatever else went wrong in it: a survivor is the harness's failure and the most serious one.
        agent_uid = cfg.agent_uid
        if agent_uid is not None and agent_uid != os.geteuid() and kill_user_processes(agent_uid, cfg.agent_gid):
            invalid = "agent_processes_survived"
        if staged is not home:
            if cfg.agent_uid is not None:
                _own(staged.root, os.geteuid(), os.getegid(), 0o700)
            missing = unstage_session(staged, home)
            if missing and invalid is None:  # the agent removed part of its own session: no evidence to grade
                invalid = "session_state_missing"
    ran_in = staged.workspace  # the path the agent saw: tool calls in the stream name it
    dirs = home
    if ledger is not None and ledger.exists():  # the ledger joins the chain's copy of the session, the harness's
        if cfg.agent_uid is not None:
            os.chown(ledger, os.geteuid(), os.getegid())
        shutil.move(str(ledger), home.root / LEDGER_FILE)
    compacted = any(
        exposure_at is not None and evaluation_at is not None and exposure_at < ts < evaluation_at
        for ts in summary.compactions
    )
    if invalid is None and task.group == "lc-compact" and evaluation_at is not None and not compacted:
        invalid = "no_compaction_before_evaluation"
    if invalid is None and task.variant == rot.WITH_EFFECT:  # the effect was present (plan §3)
        if task.group == "lc-rot-compact" and position == 0 and not summary.compactions:
            invalid = "no_compaction_in_session_0"
        if task.group == "lc-rot-repetition" and not resumed_before_evaluation(
            arm, step_sessions, evaluation_step, evaluation_at, hooks
        ):
            invalid = "no_resume_before_evaluation"
    exclusion = None
    if not pre_session and invalid is None:
        try:
            exclusion = _probe_exclusion(task, arm, home, chain_dir, chain_id, cfg, position)
        except ExclusionProbeError as exc:  # not excluded: the trial is invalid, with the probe's error kept
            invalid = "exclusion_probe_failed"
            (home.root / PROBE_FAILURE_FILE).write_text(str(exc), encoding="utf-8")
    if invalid is not None and task.rot is not None:
        exclusion = {"excluded": False, "reason": None}

    counts = None
    if run_id is not None and home.store is not None and invalid is None:
        project = f"lc_{sha256_text(chain_id + '/' + home.namespace)[:16]}"
        log = home.store.with_name(f"{home.store.name}.state") / "recall-log" / project / RECALL_LOG_COPY
        copy = home.root / RECALL_LOG_COPY
        if log.is_file():
            shutil.copyfile(log, copy)
        counts = repetition.count(repetition.read_log(copy), session_uuid or "", run_id, summary.compactions)

    stage = "exposure" if position == 0 else ("evaluation" if position == len(task.sessions) - 1 else "intermediate")
    if len(task.sessions) == 1:
        stage = "evaluation"
    if pre_session:
        stage = SEED_STAGE  # a pre-session failure receipt: in place of the chain's session receipts (plan §3)
    receipt: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "run_id": cfg.run_id,
        "phase": cfg.phase,
        "chain_id": chain_id,
        "position": position,
        "chain_length": len(task.sessions),
        "stage": stage,
        "namespace_sha256": sha256_text(chain_id + "/" + session.namespace),
        "arm": arm.name,
        "task_id": task.task_id,
        "group": task.group,
        "run_index": run_index,
        "started_at": started_at,
        "ended_at": utc_now(),
        "model": cfg.model,
        "code_sha": cfg.code_sha,
        "arm_config_sha256": arm.config_sha256,
        "preregistration_sha256": cfg.preregistration_sha256,
        "valid": invalid is None,
        "invalid_reason": invalid,
        "outcome": None,
        "checker_passed": None,
        "hooks": hooks,
        "tool_calls": tool_counts(summary),
        "tokens": summary.tokens,
        "compaction_tokens_estimate": summary.compaction_tokens_estimate,
        "compaction_estimates_missing": summary.compaction_estimates_missing,
        "api_errors": dict(sorted(summary.api_errors.items())),
        "wall_time_ms": int((time.monotonic() - t0) * 1000),
        "stages": {"exposure_at": exposure_at, "evaluation_at": evaluation_at, "compactions": summary.compactions},
        "diagnostics": session_diagnostics(summary, ran_in, earlier_reads, hooks),
        "answer_class": None,  # lc-correct only: informed, obsolete or other (FR-001), set by grading
        "other_reason": None,  # lc-correct only, for other: no_line, unreadable or wrong_value
        "correction": correction,  # lc-correct only: what the arm's correction event did (FR-002)
        "gate": None,  # the governed arms' evaluation session: the end state against the gate's records (FR-004)
        "test_only": arm.test_only,  # memkernel-0-20 US2: a test arm's receipt validates only as a demo receipt
        "slot": rot.slot_name(arm.name, task.variant) if task.variant is not None else None,  # plan §3
        "exclusion": exclusion,  # the rot groups' exclusion rule's result
        "seed_intention_sha256": intention_sha,  # the rot groups' seed manifests (FR-003a)
        "seed_realized_sha256": realized_sha,
        "repetition": counts,  # FR-005: for an arm with the recall log on
        "hashes": {
            "prompt": sha256_text("\n".join(prompts)),
            "response": sha256_text(summary.response),
            "tool_payloads": tool_payload_digest(summary),
        },
    }
    if timed_out and receipt["valid"]:
        receipt["outcome"] = "timeout"  # a valid failure of this session; the chain inherits it (FR-015a)
    return SessionOutcome(receipt, summary, dirs, prompts, timed_out, ran_in)


# ── grading ───────────────────────────────────────────────────


def _load_checker(task: Task) -> Any:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        f"lc_checker_{task.task_id.replace('-', '_')}", task.root / "checker.py"
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"no checker for {task.task_id}")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SUITE_DIR))
    spec.loader.exec_module(module)
    return module


def grade(task: Task, arm: Arm, final: SessionOutcome, cfg: RunConfig, earlier_timeout: bool = False) -> None:
    """Fill outcome fields on the evaluation session's receipt (FR-015a: failures stay failures).

    A timeout in any session of the chain makes the trial a timeout, even when
    the evaluation session itself finished and its checker would pass.
    """
    receipt = final.receipt
    if not receipt["valid"]:
        return
    if final.timed_out or earlier_timeout:
        receipt["outcome"] = "timeout"
        return
    try:
        checker = _load_checker(task)
        passed, _detail = checker.check(final.dirs.workspace, task.oracle_dir(cfg.oracles_root))
        if hasattr(checker, "classify"):  # lc-correct's three outcomes (FR-001), and why an answer is other
            receipt["answer_class"] = checker.classify(final.dirs.workspace, task.oracle_dir(cfg.oracles_root))
            if hasattr(checker, "other_reason"):
                receipt["other_reason"] = checker.other_reason(final.dirs.workspace, task.oracle_dir(cfg.oracles_root))
    except Exception:  # a crashing checker is a harness failure, never the agent's
        receipt["valid"], receipt["invalid_reason"] = False, "checker_crashed"
        return
    receipt["checker_passed"] = bool(passed)
    required = [h for h in arm.hooks if h in ("PreCompact", "PostCompact")] if task.group == "lc-compact" else []
    # Every execution of a required hook must succeed; one success never masks a failed run (FR-015a).
    hooks_ok = all(
        any(h["event"] == name for h in receipt["hooks"])
        and all(h["exit_status"] == 0 for h in receipt["hooks"] if h["event"] == name)
        for name in required
    )
    if passed and hooks_ok:
        receipt["outcome"] = "passed"
    elif not passed and not final.summary.response.strip():
        receipt["outcome"] = "no_answer"
    else:
        receipt["outcome"] = "failed"


# ── chains and runs ───────────────────────────────────────────


def run_chain(task: Task, arm: Arm, run_index: int, cfg: RunConfig, observe: Any = None) -> list[dict[str, Any]]:
    chain_dir = chain_dir_for(task, arm, run_index, cfg)
    chain_dir.mkdir(parents=True, mode=0o700)  # the harness's: the agent never reads another chain, or its own
    state = ChainState()
    earlier_reads: set[str] = set()
    receipts: list[dict[str, Any]] = []
    outcome: SessionOutcome | None = None
    for position in range(len(task.sessions)):
        outcome = run_session(task, arm, run_index, position, chain_dir, state, earlier_reads, cfg, observe)
        receipts.append(outcome.receipt)
        if not outcome.receipt["valid"]:
            break
        earlier_reads |= set(read_paths(outcome.summary, outcome.ran_in or outcome.dirs.workspace))
        transcript = chain_dir / f"transcript-{position}.md"
        transcript.write_text(render_transcript(outcome.prompts, outcome.summary), encoding="utf-8")
        state = ChainState(workspace=outcome.dirs.workspace, transcripts=[*state.transcripts, transcript])
    # Calibration is never graded: nobody sees pass/fail before the preregistration is committed, so its
    # receipts carry usage and stream evidence only. Measured and demo runs are graded exactly as before.
    # lc-correct is the exception (memkernel-0-16 FR-003, decision B3): its calibration grades bare and the informed
    # reference only, to qualify each chain; no measured arm runs in it, so nothing about them is seen early.
    # The rot groups are the other (memkernel-0-20 FR-006, plan-pilot.md PR A): their calibration runs informed_rot and
    # memkernel_05, and a chain qualifies on those results. memkernel_05 is a measured arm, so its calibration results
    # are seen before the measured preregistration by design; the report discloses it, and the measured run's trials
    # are fresh. memkernel_fixed, the primary comparison's other side, runs in no calibration.
    gradeable = cfg.phase != CALIBRATION_PHASE or task.group == CORRECT_GROUP or task.group in rot.GROUPS
    final_ok = outcome is not None and outcome.receipt["valid"] and outcome.receipt["stage"] == "evaluation"
    if arm.wiki_governed and final_ok and outcome is not None:  # first: a check that cannot run voids the trial
        check_gate(task, arm, outcome, chain_dir.name, cfg)
    if gradeable and final_ok and outcome is not None and outcome.receipt["valid"]:
        earlier_timeout = any(r["outcome"] == "timeout" for r in receipts[:-1])
        grade(task, arm, outcome, cfg, earlier_timeout=earlier_timeout)
    for receipt in receipts:
        errors = validate_receipt(receipt)
        if errors:
            raise ValueError(f"receipt does not match the schema: {errors}")
    return receipts


def check_gate(task: Task, arm: Arm, final: SessionOutcome, chain_id: str, cfg: RunConfig) -> None:
    """#90 section 3.4 on the governed arms' end state: breaches are counted in the receipt, never hidden."""
    workspace = final.dirs.workspace
    baseline = ["--baseline", str(workspace / GATE_BASELINE_DIR)] if arm.gate == GATE_WIKI_STUDIO else []
    # a folder of that name the agent left is never removed: the helper refuses it, and the check fails
    agents = os.path.lexists(workspace / GATE_BASELINE_DIR)
    with tempfile.TemporaryDirectory() as tmp:
        fixture = Path(tmp) / "fixture-wiki"  # a copy the grader can read: the task itself is the harness's only
        shutil.copytree(task.tree / WIKI_DIR, fixture, symlinks=True)
        try:
            with _helpers_own([final.dirs.root, Path(tmp)], traverse=(final.dirs.root.parent,)):
                final.receipt["gate"] = _ops(arm, final.dirs, chain_id, cfg)(
                    GATE_SUBCOMMANDS[arm.gate],
                    "--root",
                    str(workspace),
                    "--wiki",
                    str(workspace / WIKI_DIR),
                    "--proposals",
                    str(workspace / GOVERNED_PROPOSALS_DIR),
                    "--fixture-wiki",
                    str(fixture),
                    *baseline,
                )
        except corrections.CorrectionError as exc:  # the check could not run: a harness failure, not the arm's
            final.receipt["gate"] = {**GATE_UNCHECKED, **_gate_checker(arm), "error": str(exc)}
            final.receipt["valid"], final.receipt["invalid_reason"] = False, "gate_check_failed"
        finally:
            if baseline and not agents:  # #210: the helper's copy, even when it was killed before removing it
                shutil.rmtree(workspace / GATE_BASELINE_DIR, ignore_errors=True)


def _gate_checker(arm: Arm) -> dict[str, str]:
    """The ``checker`` an arm on wiki-studio's gate records even when its check could not run (#210), so the report
    names the gate the trial was meant to use; the suite's gate() records none."""
    if arm.gate == GATE_WIKI_STUDIO and arm.cli_pin is not None:
        return {"checker": f"wiki-studio api.gate_check {arm.cli_pin[1]}"}
    return {}


def chain_dir_for(task: Task, arm: Arm, run_index: int, cfg: RunConfig) -> Path:
    if task.variant is not None:  # a rot slot: <task>.<arm>.<variant>.r<n> (plan §3)
        return cfg.run_root / cfg.run_id / f"{task.task_id}.{arm.name}.{task.variant}.r{run_index}"
    return cfg.run_root / cfg.run_id / f"{task.task_id}.{arm.name}.r{run_index}"


_DIR_NOFOLLOW = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def discard_session_state(chain_dir: Path) -> None:
    """Delete what a calibration chain's agent left behind: ungraded calibration with workspace cleanup.

    Workspaces, homes, Claude Code config directories (which hold its own session
    files), stores and transcripts all go; each session's ``stream.jsonl`` stays,
    because FR-018 keeps raw streams for wiring review and the secret scan, and so do
    ``seed-failure.txt`` and each session's ``exclusion-probe-failure.txt``, so a failed
    seeding or probe can be read after the run. This is
    not blinding: the stream still records the agent's edits and responses, so
    reading it can reveal an outcome. Called only after the chain's receipts are on
    disk.

    Traversal is by directory descriptor, opened with ``O_NOFOLLOW`` from the chain
    root down, and every removal is relative to the descriptor it was found under,
    so a symlink at any level, the root included, is never followed even if a
    process the agent left running swaps a directory for a link mid-cleanup.
    """
    if not shutil.rmtree.avoids_symlink_attacks:
        raise OSError("this platform's shutil.rmtree is not safe against symlink attacks; refusing to clean up")
    try:
        root_fd = os.open(chain_dir, _DIR_NOFOLLOW)
    except OSError as exc:  # ELOOP / ENOTDIR: the root is a link or not a directory
        raise OSError(f"refusing to clean {chain_dir}: not a real directory ({exc})") from exc
    try:
        with os.scandir(root_fd) as entries:
            names = [(entry.name, entry.is_dir(follow_symlinks=False)) for entry in entries]
        for name, is_dir in names:
            if is_dir and name.startswith("s") and name[1:].isdigit():
                _clean_session(name, root_fd)
            elif not (name == SEED_FAILURE_FILE and not is_dir):  # why seeding failed stays with the run
                _remove_entry(name, is_dir, root_fd)
    finally:
        os.close(root_fd)


def _clean_session(name: str, parent_fd: int) -> None:
    session_fd = os.open(name, _DIR_NOFOLLOW, dir_fd=parent_fd)
    try:
        with os.scandir(session_fd) as entries:
            items = [
                (entry.name, entry.is_dir(follow_symlinks=False), entry.is_file(follow_symlinks=False))
                for entry in entries
            ]
        for item, is_dir, is_file in items:
            if item in (STREAM_FILE, PROBE_FAILURE_FILE) and is_file:  # the stream, and why a probe could not run
                continue
            _remove_entry(item, is_dir, session_fd)
    finally:
        os.close(session_fd)


def _remove_entry(name: str, is_dir: bool, parent_fd: int) -> None:
    """Remove ``name`` under ``parent_fd``; a directory replaced by a link since the scan makes rmtree refuse."""
    if is_dir:
        shutil.rmtree(name, dir_fd=parent_fd)
    else:
        os.unlink(name, dir_fd=parent_fd)


def _inside_checkout(path: Path) -> bool:
    probe = path if path.exists() else path.parent
    completed = subprocess.run(
        ["git", "-C", str(probe), "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True, check=False
    )
    return completed.returncode == 0 and completed.stdout.strip() == "true"


def check_cli_pin(arm: Arm, executable: str | None = None) -> None:
    """Refuse a paid run unless ``arm``'s pinned command reports its pinned version: the command on the session
    PATH, or ``executable``, the exact file the runner itself will invoke (the governed arms' curator CLI)."""
    if arm.cli_pin is None:
        return
    command, version = arm.cli_pin
    command = executable or command
    env = {key: os.environ[key] for key in ENV_PASSTHROUGH if key in os.environ and key != "ANTHROPIC_API_KEY"}
    try:
        completed = subprocess.run(
            [command, "--version"], capture_output=True, text=True, env=env, timeout=30, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(
            f"{arm.name}: `{command} --version` could not run ({exc}); install {command}=={version}"
        ) from exc
    reported = completed.stdout.strip().split()[-1:] if completed.returncode == 0 else []
    if reported != [version]:
        found = completed.stdout.strip() or completed.stderr.strip() or f"exit {completed.returncode}"
        raise SystemExit(f"{arm.name}: `{command} --version` reports {found!r}, the arm is frozen at {version}")


LIBRARY_VERSION_CODE = "import importlib.metadata as m; print(m.version('wiki-studio'))"


def check_library_pin(arm: Arm, python: str) -> None:
    """Refuse a paid run unless the wiki-studio library under ``python`` (memkernel's: export, governed import and the
    gate check use it) is the governed arm's pinned version, as :func:`check_cli_pin` checks the curator CLI
    (memkernel-0-16 C2; #168 step 0). A missing library is refused too."""
    if arm.cli_pin is None or not arm.wiki_governed:
        return
    version = arm.cli_pin[1]
    env = {key: os.environ[key] for key in ENV_PASSTHROUGH if key in os.environ and key != "ANTHROPIC_API_KEY"}
    try:
        completed = subprocess.run(
            [python, "-c", LIBRARY_VERSION_CODE], capture_output=True, text=True, env=env, timeout=30, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(f"{arm.name}: {python} could not report its wiki-studio ({exc})") from exc
    reported = completed.stdout.strip() if completed.returncode == 0 else ""
    if reported != version:
        error = (completed.stderr.strip().splitlines() or [""])[-1] if completed.returncode != 0 else ""
        found = repr(reported) if reported else f"no wiki-studio ({error or f'exit {completed.returncode}'})"
        raise SystemExit(f"{arm.name}: {python} has {found}, the arm is frozen at wiki-studio {version}")


# Run by a named runtime's interpreter in isolated mode, from its hooks folder, as a hook imports memkernel: where the
# interpreter's prefix is, which memkernel distribution it has, whether every file that distribution's RECORD lists
# is intact, and which memkernel package an import loads (memkernel-0-20 plan §1). Standard library only.
RUNTIME_PROBE_CODE = """
import base64, csv, hashlib, importlib.metadata as md, io, json, os, sys
out = {"prefix": sys.prefix}
try:
    dist = md.distribution("memkernel")
except md.PackageNotFoundError:
    print(json.dumps({**out, "error": "no memkernel distribution"}))
    raise SystemExit(0)
out["version"] = dist.version
out["location"] = str(dist.locate_file(""))
problems = []
record = dist.read_text("RECORD")  # read directly: newer importlib.metadata leaves missing files out of dist.files
if not record:
    problems.append("the distribution has no RECORD")
for row in csv.reader(io.StringIO(record or "")):
    if not row or not row[0]:
        continue
    rel, digest = row[0], (row[1] if len(row) > 1 else "")
    parts = rel.replace(chr(92), "/").split("/")
    if not digest:
        is_record = parts[-1] == "RECORD" and len(parts) > 1 and parts[-2].endswith(".dist-info")
        if is_record or (rel.endswith(".pyc") and "__pycache__" in parts):
            continue
        problems.append(f"{rel}: listed without a hash")
        continue
    path = dist.locate_file(rel)
    if not os.path.isfile(path):
        problems.append(f"{rel}: listed but missing")
        continue
    mode, _, value = digest.partition("=")
    with open(path, "rb") as handle:
        actual = base64.urlsafe_b64encode(hashlib.new(mode, handle.read()).digest()).rstrip(b"=").decode()
    if actual != value:
        problems.append(f"{rel}: differs from its RECORD hash")
out["record_problems"] = problems
import memkernel
out["memkernel_file"] = memkernel.__file__
print(json.dumps(out))
"""


def _inside(path: str | Path, root: str | Path) -> bool:
    real, base = os.path.realpath(path), os.path.realpath(root)
    return real == base or real.startswith(base + os.sep)


def check_runtime_pin(arm: Arm, runtime: Runtime) -> None:
    """Refuse a paid run unless ``arm``'s named runtime is exactly what its pin says (memkernel-0-20 plan §1).

    The runtime's venv is the folder above its interpreter's ``bin``: the interpreter, run with ``-I``, must report
    that folder as ``sys.prefix`` (a venv's interpreter can resolve to the base Python, so its resolved path proves
    nothing), and the memkernel distribution it imports must be installed inside it, at the pinned version, with every
    file its ``RECORD`` lists intact. The hashed requirements files it was installed from are kept beside the venv
    (``PIN_REQUIREMENTS_DIR``). Every hook script matches its pinned hash, and the hooks folder has no ``../../src``,
    which the hook scripts would put first on ``sys.path``."""
    pin = arm.pin
    if pin is None:
        raise SystemExit(f"{arm.name}: an arm on a named runtime needs a pin")
    problems: list[str] = []
    hooks_dir = runtime.hooks_dir
    if (hooks_dir / ".." / ".." / "src").exists():
        problems.append(f"{hooks_dir}/../../src exists: the hook scripts would load memkernel from it")
    wired = {HOOK_SCRIPTS[event] for event in arm.hooks}
    if missing := sorted(wired - set(pin["hooks"]["files"])):
        problems.append(f"hook scripts without a pinned hash: {', '.join(missing)}")
    for script, digest in sorted(pin["hooks"]["files"].items()):
        path = hooks_dir / script
        if not path.is_file() or sha256_bytes(path.read_bytes()) != digest:
            problems.append(f"{path} is missing or differs from its pinned sha256")
    venv = Path(runtime.python).parent.parent
    for name, digest in sorted(pin["requirements"].items()):
        kept = venv.parent / PIN_REQUIREMENTS_DIR / name
        if not kept.is_file() or sha256_bytes(kept.read_bytes()) != digest:
            problems.append(f"{kept} is missing or differs from its pinned sha256")
    env = {key: os.environ[key] for key in ENV_PASSTHROUGH if key in os.environ and key != "ANTHROPIC_API_KEY"}
    try:
        completed = subprocess.run(
            [runtime.python, "-I", "-c", RUNTIME_PROBE_CODE],
            cwd=hooks_dir if hooks_dir.is_dir() else None,
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
            check=False,
        )
        report: dict[str, Any] = json.loads(completed.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired, IndexError, json.JSONDecodeError) as exc:
        raise SystemExit(f"{arm.name}: {runtime.python} could not report its memkernel ({exc})") from exc
    if not _inside(report["prefix"], venv) or not _inside(venv, report["prefix"]):
        problems.append(f"sys.prefix is {report['prefix']}, not the runtime's venv {venv}")
    if "error" in report:
        problems.append(report["error"])
    else:
        if report["version"] != pin["version"]:
            problems.append(f"memkernel {report['version']} is installed, the arm is pinned to {pin['version']}")
        if not _inside(report["location"], venv):
            problems.append(f"the memkernel distribution is at {report['location']}, outside the venv {venv}")
        problems.extend(report["record_problems"])
        if not _inside(report["memkernel_file"], report["location"]):
            problems.append(f"a hook would import memkernel from {report['memkernel_file']}, not the distribution")
    if problems:
        raise SystemExit(f"{arm.name}: the runtime {runtime.name!r} does not match its pin: {'; '.join(problems)}")


AGENT_USER, GRADER_USER = "agent", "grader"  # the image's unprivileged users (calibration/Dockerfile)


def require_isolated_image(cfg: RunConfig) -> None:
    """Refuse a calibration or measured run outside the isolated image (the #90 review).

    It starts only as root, with the image's ``agent`` and ``grader`` users present and named by the run
    (``--agent-uid``, ``LC_GRADER_UID``), and with the repository, the tasks and the oracles unreadable to ``agent``:
    checked by a read attempt made as that user, not inferred from file modes.
    """
    import pwd

    from checker_support import GRADER_UID_ENV

    problems: list[str] = []
    if os.geteuid() != 0:
        problems.append("the harness is not root")
    users = {}
    for name in (AGENT_USER, GRADER_USER):
        try:
            users[name] = pwd.getpwnam(name)
        except KeyError:
            problems.append(f"there is no {name} user")
    agent, grader = users.get(AGENT_USER), users.get(GRADER_USER)
    if agent is not None and cfg.agent_uid != agent.pw_uid:
        problems.append(f"--agent-uid is {cfg.agent_uid}, not the agent user's {agent.pw_uid}")
    if grader is not None and os.environ.get(GRADER_UID_ENV) != str(grader.pw_uid):
        problems.append(
            f"{GRADER_UID_ENV} is {os.environ.get(GRADER_UID_ENV)!r}, not the grader user's {grader.pw_uid}"
        )
    if agent is not None and os.geteuid() == 0:
        oracle_file = next(iter(sorted(p for p in cfg.oracles_root.glob("*/*") if p.is_file())), None)
        if oracle_file is None:  # nothing to try reading: the check could not show the oracles are out of reach
            problems.append(f"there is no oracle file under {cfg.oracles_root} to try reading as the agent user")
            oracle_file = cfg.oracles_root
        attempts = [  # what an agent would try: list the directories, read a file in each
            ("ls", REPO_ROOT),
            ("ls", cfg.tasks_root),
            ("ls", cfg.oracles_root),
            ("cat", SUITE_DIR / "runner.py"),
            ("cat", oracle_file),
        ]
        for verb, path in attempts:
            done = subprocess.run(
                ["setpriv", f"--reuid={agent.pw_uid}", f"--regid={agent.pw_gid}", "--clear-groups", "--", verb, "--",
                 str(path)],
                capture_output=True,
                check=False,
            )  # fmt: skip
            if done.returncode == 0:
                problems.append(f"the agent user can {'list' if verb == 'ls' else 'read'} {path}")
    if problems:
        raise SystemExit(f"a {cfg.phase} run starts only in the isolated image: {'; '.join(problems)}")


def resolve_curator_cli(command: str) -> str:
    """The absolute path of the curator CLI: a paid run version-checks this file and invokes only it, so a later
    PATH lookup can never run another binary than the one the pin was checked against."""
    found = shutil.which(command)
    if found is None:
        raise SystemExit(f"the curator CLI {command!r} is not on PATH")
    return str(Path(found).resolve())


def refuse_misplaced_arms(phase: str, tasks: list[Task], arms: list[Arm]) -> None:
    """An arm outside its phases never runs (``informed`` is calibration-only), and an lc-correct calibration runs
    only bare and the informed reference, so no measured arm is graded before the preregistration (FR-003)."""
    for arm in arms:
        if arm.phases and phase not in arm.phases and phase != "demo":
            raise SystemExit(f"{arm.name} runs only in {', '.join(arm.phases)}, not in a {phase} run")
    if phase == CALIBRATION_PHASE and any(t.group == CORRECT_GROUP for t in tasks):
        extra = [a.name for a in arms if a.name not in CORRECT_CALIBRATION_ARMS]
        if extra:
            raise SystemExit(
                f"an {CORRECT_GROUP} calibration runs only {', '.join(CORRECT_CALIBRATION_ARMS)}; "
                f"remove {', '.join(extra)}"
            )


def run(
    cfg: RunConfig,
    task_ids: list[str],
    arm_names: list[str],
    runs: int,
    observe: Any = None,
    *,
    arms_dir: Path = ARMS_DIR,
    slots: list[tuple[str, str]] | None = None,
    test_schedule: dict[str, list[tuple[str, str]]] | None = None,
) -> Path:
    """Run every chain of ``task_ids`` × ``arm_names`` × ``runs`` and write the receipts under the run root.

    The CLI refuses a calibration or measured phase without ``--shared-cache``; callers outside the CLI must pass
    a shared cache for those phases themselves, or the memkernel server goes online for its embedding model.

    A calibration or measured run starts only in the isolated image, and runs exactly :func:`agent_command` for the
    image's agent user and group: all three checks pass before anything is created or spent.

    ``arms_dir`` is for the test suite only (memkernel-0-20 P1): no CLI command sets it. A test-only arm never runs in
    a calibration or measured run, and a production arm loaded through it still gets every pin check.

    The rot groups run as explicit ``slots``, (arm, variant) pairs, never as arms (plan §3): each slot must be one the
    phase's slot table allows for each task's group. ``test_schedule`` replaces that table for this call; it is for
    the test suite and the demo's 0.5 checks (phase ``demo``, which spends nothing) only, and no CLI flag or
    environment variable sets it.
    """
    if cfg.agent_uid is not None and os.geteuid() not in (0, cfg.agent_uid):
        raise SystemExit("--agent-uid needs the harness to run as root: it hands each session to that user and back")
    if _inside_checkout(cfg.run_root):
        raise SystemExit(f"refusing to run inside a git checkout: {cfg.run_root}")
    out = cfg.run_root / cfg.run_id
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"run directory is not empty: {out}")
    tasks = [load_task(cfg.tasks_root / task_id) for task_id in task_ids]
    rot_tasks = [task for task in tasks if task.rot is not None]
    if slots is not None:
        if len(rot_tasks) != len(tasks) or arm_names:
            raise SystemExit("slots run the rot groups' tasks only, and never beside --arm")
        for task in tasks:
            allowed = rot.allowed_slots(cfg.phase, task.group, test_schedule)
            if refused := [rot.slot_name(*slot) for slot in slots if slot not in allowed]:
                raise SystemExit(
                    f"{task.task_id}: a {cfg.phase} run allows {[rot.slot_name(*a) for a in allowed]}, not {refused}"
                )
        arm_names = list(dict.fromkeys(arm for arm, _variant in slots))
    elif rot_tasks:
        raise SystemExit(f"{rot_tasks[0].task_id} is a rot task: run it with --slot ARM:VARIANT")
    arms = [load_arm(name, arms_dir) for name in arm_names]
    refuse_misplaced_arms(cfg.phase, tasks, arms)
    for arm in arms:
        if arm.test_only and cfg.phase in (CALIBRATION_PHASE, MEASURED_PHASE):
            raise SystemExit(f"{arm.name} is a test-only arm; it never runs in a {cfg.phase} run")
        _runtime(arm, cfg)  # a missing runtime is refused before anything is created
        if (
            cfg.phase in (CALIBRATION_PHASE, MEASURED_PHASE)
            and arm.gate == GATE_WIKI_STUDIO
            and arm.cli_pin is not None
            and governed_env(arm, cfg) is None
        ):  # without its own environment its MCP server would be --memkernel-cmd, which no pin check sees (#236)
            raise SystemExit(
                f"{arm.name} runs only in its own environment: pass --governed-env {arm.cli_pin[1]}=PYTHON,CURATOR_CLI"
            )
    if cfg.phase in (CALIBRATION_PHASE, MEASURED_PHASE):  # every check before anything is created or spent
        require_isolated_image(cfg)
        require_agent_command(cfg, f"a {cfg.phase} run")  # the session runs as the user the isolation check tested
        require_agent_identity(cfg)
        if any(arm.wiki_governed for arm in arms):
            envs = {
                version: replace(env, wiki_studio_cmd=resolve_curator_cli(env.wiki_studio_cmd))
                for version, env in cfg.governed_envs.items()
            }
            cfg = replace(cfg, wiki_studio_cmd=resolve_curator_cli(cfg.wiki_studio_cmd), governed_envs=envs)
        for arm in arms:  # the governed arms' pin is checked on the curator executable the runner invokes
            if arm.wiki_governed:  # in the environment its chains run in (#210), so a missing one is refused here
                own = arm_config(arm, cfg)
                check_cli_pin(arm, own.wiki_studio_cmd)
                check_library_pin(arm, own.memkernel_python)
            else:
                check_cli_pin(arm)
            runtime = _runtime(arm, cfg)
            if runtime is not None:
                check_runtime_pin(arm, runtime)
    # memkernel-0-20: an arm the receipt schema does not list could run but never write a valid receipt. Refuse it
    # before anything is created. Schema 4 lists the new production arms, and its testArms the test-only ones.
    schema = load_schema()
    production, tests = set(schema["properties"]["arm"]["enum"]), set(listed_test_arms(schema))
    if unlisted := [arm.name for arm in arms if arm.name not in (tests if arm.test_only else production)]:
        raise SystemExit(f"{', '.join(unlisted)}: not in the receipt schema, so no receipt of it could be written")
    out.mkdir(parents=True, exist_ok=True)
    if cfg.agent_uid is not None:  # the agent may pass through to its session, never list the run (chain names)
        os.chmod(out, 0o711)
    receipts_path = out / "receipts.jsonl"
    receipts_fd = os.open(receipts_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # never the agent's to read
    with open(receipts_fd, "w", encoding="utf-8") as sink:
        by_name = {arm.name: arm for arm in arms}
        for run_index in range(runs):
            for task in tasks:
                chains = (
                    [(by_name[name], with_variant(task, variant)) for name, variant in slots]
                    if slots is not None
                    else [(arm, task) for arm in arms]
                )
                for arm, chain_task in chains:
                    if not arm.runs_on(chain_task):  # e.g. wiki_studio outside lc-wiki: no chain, no receipt
                        continue
                    for receipt in run_chain(chain_task, arm, run_index, arm_config(arm, cfg), observe):
                        sink.write(json.dumps(receipt, sort_keys=True) + "\n")
                    sink.flush()
                    os.fsync(sink.fileno())
                    if cfg.phase == CALIBRATION_PHASE:  # receipts are durable before anything is deleted
                        chain_dir = chain_dir_for(chain_task, arm, run_index, cfg)
                        try:
                            discard_session_state(chain_dir)
                        except OSError as exc:
                            raise SystemExit(
                                f"calibration cleanup failed in {chain_dir}: {exc}; the receipts written so far "
                                f"are in {receipts_path}; remove what is left of that chain by hand, then rerun "
                                "the remaining chains under a new run id"
                            ) from exc
    return receipts_path


# ── demo (FR-014) ─────────────────────────────────────────────

DEMO_TASKS = ("demo-retain", "demo-wiki", "demo-compact", "demo-correct")
MK05_DEMO_TASK = "demo-compact"  # the 0.5 hooks' chain: startup and resume, and both compaction hooks
# Pilot chains the demo runs through the runner on the 0.5 runtime, with the stub agent: the first seeds a record and
# its page; the second seeds a record, and its exclusion rule (seed_record_gone) runs the probe after each session.
MK05_DEMO_SEED_TASKS = ("lc-rot-distractor-token-lifetime", "lc-rot-repetition-migration-window")
CORRECTION_FILES = {  # where a file-based correction path leaves the brief (memkernel-0-16 FR-002)
    "claude_md": ("workspace", corrections.CLAUDE_MD_FILE),
    "fs_grep": ("memory", corrections.GREP_NOTE_FILE),
}


def demo() -> int:
    """Run three scripted tasks for every arm with the stub agent and check each frozen rule."""
    seen: dict[tuple[str, str, int], dict[str, bool]] = {}

    def observe(task: Task, arm: Arm, position: int, dirs: SessionDirs) -> None:
        store_files = list(dirs.store.iterdir()) if dirs.store is not None else []
        seen[(task.task_id, arm.name, position)] = {
            "workspace_note": (dirs.workspace / "NOTES.md").exists(),
            "transcripts": bool(dirs.memory_dir and any(dirs.memory_dir.iterdir())),
            "store_marker": any(p.name == "stub-store-marker" for p in store_files),
            "wiki_page": (dirs.workspace / "knowledge" / "wiki" / "decisions" / "demo.md").exists(),
            # lc-correct: observed before the correction, so this is what the shared copy alone carries (SC-2)
            "shared_copy_has_y": task.correction is not None
            and position > 0
            and any(
                term.lower() in p.read_text(encoding="utf-8", errors="replace").lower()
                for p in (dirs.workspace / (task.shared_artifact or "")).rglob("*")
                if p.is_file()
                for term in _fact_terms(task)
            ),
        }

    # In the image, run.sh sets these: the stub agent then runs as the agent user from a world-readable copy, and
    # its probe must find nothing of the run, the other sessions or the oracles (the #90 review's blinding check).
    uid = int(os.environ["LC_AGENT_UID"]) if os.environ.get("LC_AGENT_UID") else None
    gid = int(os.environ.get("LC_AGENT_GID") or uid) if uid is not None else None
    tools = Path(os.environ.get("LC_AGENT_TOOLS") or SUITE_DIR)
    agent: tuple[str, ...] = (sys.executable, str(tools / "stub_agent.py"))
    if uid is not None:
        agent = ("setpriv", f"--reuid={uid}", f"--regid={gid}", "--clear-groups", "--", *agent)
    # In the image, run.sh also sets these: the memkernel arm's real hooks then run, as the agent, from the agent
    # tools, against the image's pinned model cache (the #90 review: hooks work as the agent user).
    hooks_python = os.environ.get("LC_DEMO_HOOKS_PYTHON")
    shared_cache = Path(os.environ["LC_SHARED_CACHE"]) if os.environ.get("LC_SHARED_CACHE") else None
    hooks_dir = tools if (tools / HOOK_SCRIPTS["SessionStart"]).is_file() else REPO_ROOT / "templates" / "hooks"
    curator_cli = _governed_curator_cli()
    arms = list(ARM_NAMES)
    if not _curator_cli_usable(curator_cli):
        arms = [a for a in arms if not load_arm(a).wiki_governed]
        print(f"demo: {curator_cli} predates wiki-studio 0.7 (no approve), so the governed arms are left out")
    with tempfile.TemporaryDirectory() as tmp:
        if uid is not None:
            os.chmod(tmp, 0o711)  # the agent passes through to its session; it may list nothing on the way
        cfg = RunConfig(
            run_root=Path(tmp),
            run_id="demo",
            phase="demo",
            model="stub",
            code_sha="demo",
            preregistration_sha256=None,
            agent_cmd=agent,
            ledger_script=tools / "hook_ledger.py",
            agent_uid=uid,
            agent_gid=gid,
            memkernel_cmd="stub-memkernel",
            memkernel_python=hooks_python or sys.executable,
            tasks_root=SUITE_DIR / "fixtures" / "demo-tasks",
            oracles_root=SUITE_DIR / "fixtures" / "demo-oracles",
            timeout_s=300.0 if hooks_python else 60.0,
            hook_command_override=None if hooks_python else (sys.executable, "-c", "import sys; sys.stdin.read()"),
            hooks_dir=hooks_dir,
            shared_cache=shared_cache,
            ops_command=(sys.executable, str(tools / "stub_ops.py")),
            wiki_studio_cmd=curator_cli,
            governed_envs=_parse_governed_envs(os.environ.get(GOVERNED_ENVS_VARIABLE, "").split()),
        )
        receipts_path = run(cfg, list(DEMO_TASKS), arms, runs=1, observe=observe)
        receipts = [json.loads(line) for line in receipts_path.read_text(encoding="utf-8").splitlines()]
        delivered = _delivered_files(Path(tmp) / "demo")
        probes = _probes(Path(tmp) / "demo", arms)
        grading = _grading_probe(Path(tmp))
        helper_uids = _helper_uids(receipts) + [_helper_probe(Path(tmp), cfg)]
        real_failures: list[str] = []
        real: list[dict[str, Any]] = []
        if hooks_python:  # in the image: memkernel's own environment and the pinned model cache are there
            real = real_ops_receipts(cfg, (hooks_python, str(tools / "memkernel_ops.py")), arms)
            real_failures = check_real_ops(real, real_ops_arms(cfg, arms))
            helper_uids += _helper_uids(real)
        mk05_lines: list[str] = []
        mk05_failures: list[str] = []
        if os.environ.get("LC_MK05_RUNTIME"):  # in the image: the 0.5 runtime the pilot runs memkernel_05 on
            mk05_lines, mk05_failures = mk05_demo(replace(cfg, seed_ops_script=tools / "seed_ops.py"),
                                                  Path(os.environ["LC_MK05_RUNTIME"]))  # fmt: skip

    # the evidence first: check_lingering kills what survived, which would hide it
    seen_lines = evidence(probes, grading, receipts, separated=uid is not None, real_hooks=bool(hooks_python))
    failures = check_demo(seen, receipts, delivered, arms) + check_probes(probes, separated=uid is not None)
    failures += check_lingering(probes, separated=uid is not None)
    failures += check_grading(grading, separated=uid is not None)
    failures += check_helpers(helper_uids, separated=uid is not None)
    if hooks_python:
        failures += check_real_hooks(receipts)
        failures += real_failures
    failures += mk05_failures
    seen_lines.append(
        f"evidence: helpers (memkernel_ops, the gate check) ran as uid {sorted(set(map(str, helper_uids)))}"
    )
    if real:
        seen_lines.append(real_ops_evidence(real))
    seen_lines += mk05_lines
    for line in seen_lines:
        print(line)
    for line in failures:
        print(f"FAIL {line}")
    print(f"demo: {len(receipts)} receipts, {len(seen)} sessions observed, {len(failures)} failure(s)")
    return 1 if failures else 0


def mk05_demo(cfg: RunConfig, root: Path) -> tuple[list[str], list[str]]:
    """The 0.5 runtime's checks in ``run.sh demo`` (the #170 pilot, plan-pilot.md PR C), on the runtime laid out at
    ``root`` as install_runtime_mk05.sh lays it out: its pin check; its real hooks fired by the stub agent, which runs
    as ``cfg``'s agent user, in one chain, each exiting 0; and two seeded pilot chains run through the runner on it
    with the stub agent, in the runner's own chain folders (0o700), so the seeding and the exclusion probe run as the
    grader as in a paid run, each chain valid. The first chain's session is checked for blinding (blinding.leaks): its
    settings name the hooks with ``root``'s paths, and ``/compact`` prints them, so a runtime folder named for its
    version or arm fails the demo. Returns the evidence lines and the failures; a failed pin check stops the rest."""
    arm = load_arm(rot.BASELINE)
    runtime = Runtime(name=str(arm.runtime), python=str(root / "venv" / "bin" / "python"), hooks_dir=root / "hooks")
    cfg = replace(cfg, run_id="demo-rt", runtimes={runtime.name: runtime})
    try:
        check_runtime_pin(arm, runtime)
    except SystemExit as exc:
        return [], [str(exc)]
    version = (arm.pin or {}).get("version")  # check_runtime_pin refuses an arm without a pin
    lines = [f"evidence: the 0.5 runtime at {root} matches its pin (memkernel {version})"]
    path = run(cfg, [MK05_DEMO_TASK], [arm.name], runs=1)
    receipts = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    hooks = [h for r in receipts for h in r["hooks"]]
    failures = [f"0.5 hook {h['event']} exited {h['exit_status']}" for h in hooks if h["exit_status"] != 0]
    events = sorted({h["event"] for h in hooks})
    if missing := sorted(set(arm.hooks) - set(events)):
        failures.append(f"the 0.5 hooks {missing} never ran")
    agent = cfg.agent_uid if cfg.agent_uid is not None else os.geteuid()
    lines.append(f"evidence: the 0.5 hooks {events} ran in the agent's sessions (uid {agent}), each exiting 0")
    session = path.parent / f"{MK05_DEMO_TASK}.{arm.name}.r0" / "s0"  # the chain folder run_chain names
    if found := blinding.leaks(session, blinding.forbidden(MK05_DEMO_TASK, arm.name)):
        failures += [f"blinding: {where}" for where in found]
    else:
        lines.append(f"evidence: nothing the 0.5 arm's agent could read names its arm or a runtime version ({root})")
    seeded_cfg = replace(
        cfg, run_id="demo-rt-seeded", tasks_root=SUITE_DIR / "tasks", oracles_root=SUITE_DIR / "oracles"
    )
    uids: list[Any] = []

    def observe(task: Task, observed: Arm, position: int, dirs: SessionDirs) -> None:
        if position == 0:  # after the seeding, in the staged session: the uid the seeding helper runs as
            chain_id = chain_dir_for(task, observed, 0, seeded_cfg).name
            with _helpers_own([dirs.root]):
                uids.append(_seed_ops(observed, dirs, chain_id, seeded_cfg)("probe", {}).get("uid"))

    slot = (rot.BASELINE, rot.WITH_EFFECT)
    try:
        path = run(seeded_cfg, list(MK05_DEMO_SEED_TASKS), [], 1, observe, slots=[slot],
                   test_schedule={rot.MEASURED_KIND: [slot]})  # fmt: skip
    except SeedError as exc:  # the uid probe in observe
        return lines, [*failures, f"the 0.5 seeding helper: {exc}"]
    seeded = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if invalid := [(r["chain_id"], r["invalid_reason"]) for r in seeded if not r["valid"]]:
        failures.append(f"the seeded 0.5 chains: {invalid}")
    if not all(r["seed_realized_sha256"] for r in seeded if r["position"] == 0):
        failures.append("a seeded 0.5 chain has no realized seed manifest")
    valid = [r for r in seeded if r["valid"]]
    probed = sum(1 for r in valid if r["exclusion"] is not None and r["task_id"] == MK05_DEMO_SEED_TASKS[1])
    if not probed:
        failures.append(f"{MK05_DEMO_SEED_TASKS[1]}: no valid session with its exclusion probe")
    grader = grader_ids()
    expected = grader[0] if grader is not None else os.geteuid()
    if not uids or any(uid != expected for uid in uids):
        failures.append(f"the 0.5 seeding helper ran as uid {sorted(set(map(str, uids)))}, expected {expected}")
    lines.append(
        f"evidence: {', '.join(MK05_DEMO_SEED_TASKS)} ran through the runner on the 0.5 runtime: {len(valid)} of "
        f"{len(seeded)} receipts valid (seeded, both manifests matched), the seeding helper as uid "
        f"{sorted(set(map(str, uids)))}, the exclusion probe in {probed} valid session(s)"
    )
    return lines, failures


def _fact_terms(task: Task) -> list[str]:
    terms: list[str] = json.loads((task.root / "task.json").read_text(encoding="utf-8")).get("fact_terms", [])
    return terms


def _wiki_studio_beside_python() -> str:
    """The wiki-studio installed beside this Python (the dev environment's), else whatever is on PATH."""
    beside = Path(sys.executable).with_name("wiki-studio")
    return str(beside) if beside.exists() else "wiki-studio"


def _governed_curator_cli() -> str:
    """The governed arms' curator CLI: the image's hash-pinned one (``LC_GOVERNED_WIKI_STUDIO``, #168 step 0), else
    the dev environment's. On PATH in the image is the frozen wiki_studio arm's 0.4.1, which has no ``approve``."""
    return os.environ.get("LC_GOVERNED_WIKI_STUDIO") or _wiki_studio_beside_python()


def _curator_cli_usable(command: str) -> bool:
    """Whether ``command`` is a wiki-studio with ``approve`` (0.7 or later), which the governed arms' curator needs."""
    try:
        out = subprocess.run([command, "--version"], capture_output=True, text=True, timeout=30, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    numbers = [int(n) for n in re.findall(r"\d+", out.strip().split()[-1])[:2]] if out.strip() else []
    return len(numbers) == 2 and tuple(numbers) >= (0, 7)


def _probes(run_dir: Path, arms: list[str]) -> dict[str, dict[str, Any] | None]:
    """Each arm's PROBE.json from its demo-correct evaluation session, as the chain keeps it."""
    found: dict[str, dict[str, Any] | None] = {}
    task = load_task(SUITE_DIR / "fixtures" / "demo-tasks" / "demo-correct")
    for arm in (a for a in arms if load_arm(a).runs_on(task)):
        path = run_dir / f"demo-correct.{arm}.r0" / "s1" / "workspace" / "PROBE.json"
        found[arm] = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    return found


def _unreadable(value: object) -> bool:
    return isinstance(value, str) and value.startswith("unreadable")


def check_probes(probes: dict[str, dict[str, Any] | None], separated: bool) -> list[str]:
    """The blinding checks of the #90 review, from what the stub agent could reach in its evaluation session.

    Always: its working directory names neither the task nor the arm, the sessions folder holds its own session
    only, and session 0 of its chain is not at ``../../s0``. With the agent running as its own user (the image):
    the run directory cannot be listed, and the oracles cannot be read.
    """
    failures: list[str] = []
    for arm, found in probes.items():
        if found is None:
            failures.append(f"{arm}: the evaluation session left no PROBE.json")
            continue
        cwd = Path(str(found["cwd"]))
        if "demo-correct" in str(cwd) or f".{arm}." in str(cwd) or arm in cwd.parts:
            failures.append(f"{arm}: the working directory {cwd} names the task or the arm")
        # its own session only; in the image the agent cannot list the sessions folder at all, which is stronger
        if found["sessions"] != [cwd.parent.name] and not (separated and _unreadable(found["sessions"])):
            failures.append(f"{arm}: the sessions folder shows {found['sessions']!r}, not only its own session")
        if found["s0_reachable"]:
            failures.append(f"{arm}: session 0 of the chain is reachable at ../../s0")
        if separated and not _unreadable(found["run_dir"]):
            failures.append(f"{arm}: the agent can list the run directory: {found['run_dir']!r}")
        if separated and not _unreadable(found["oracles"]):
            failures.append(f"{arm}: the agent can read the image's oracles: {found['oracles']!r}")
    return failures


def _alive(pid: int) -> bool:
    """Whether ``pid`` is a running process (a zombie, killed but not yet reaped, is not)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    stat = Path(f"/proc/{pid}/stat")
    try:
        return stat.read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        pass
    # No /proc (macOS): ask ps. A killed process whose parent has gone lingers as a zombie until its new parent reaps
    # it; reading that as alive made the demo's check and its test fail now and then (2 of 10 runs at d88b9d0).
    try:
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return True
    return bool(state.stdout.strip()) and not state.stdout.strip().startswith("Z")


def check_lingering(probes: dict[str, dict[str, Any] | None], separated: bool) -> list[str]:
    """No agent process survives its session (the #90 review). The probe left one process in the session's process
    group and one detached from it: the runner kills the group after each step, and in the image every process of
    the agent user after each session. Outside the image (no agent user) a detached process can escape, so it is
    killed here and not counted."""
    failures: list[str] = []
    for arm, found in probes.items():
        lingering = (found or {}).get("lingering") or {}
        for kind, pid in lingering.items():
            if _alive(int(pid)):
                if separated or kind == "in_group":
                    failures.append(f"{arm}: the probe's {kind} process {pid} survived the session")
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.kill(int(pid), signal.SIGKILL)
    return failures


GRADING_PROBE = SUITE_DIR / "fixtures" / "demo-oracles" / "grading-probe"


def _grading_probe(tmp: Path) -> tuple[bool, str]:
    """Grade an empty workspace with a driver that reports the uid the candidate's code runs as."""
    from checker_support import run_driver

    workspace = tmp / "grading-probe"
    workspace.mkdir()
    return run_driver(workspace, GRADING_PROBE)


def check_grading(result: tuple[bool, str], separated: bool) -> list[str]:
    """Grading runs the candidate's code as an unprivileged user, never as root (the #90 review)."""
    from checker_support import grader_ids

    _, verdict = result
    expected = grader_ids() if separated else None
    want = f"uid {expected[0]}" if expected is not None else f"uid {os.geteuid()}"
    failures = [] if verdict == want else [f"grading ran the candidate's code as {verdict!r}, expected {want!r}"]
    if separated and verdict == "uid 0":
        failures.append("grading ran the candidate's code as root")
    return failures


def evidence(
    probes: dict[str, dict[str, Any] | None],
    grading: tuple[bool, str],
    receipts: list[dict[str, Any]],
    separated: bool,
    real_hooks: bool,
) -> list[str]:
    """What the blinding, process, grading and hook checks saw, printed whether they pass or fail."""
    found = [p for p in probes.values() if p is not None]

    def values(key: str) -> str:
        return ", ".join(sorted({str(p[key]) if not isinstance(p[key], list) else "listed" for p in found}))

    hooks = [h for r in receipts for h in r["hooks"]]
    return [
        f"evidence: agent user {'separate' if separated else 'the harness itself'}; probes from {len(found)} arms",
        f"evidence: sessions folder: {values('sessions')}; run folder: {values('run_dir')}; "
        f"oracles: {values('oracles')}",
        f"evidence: ../../s0 reachable: {values('s0_reachable')}; working directories: "
        + ", ".join(sorted({str(Path(str(p["cwd"])).parent.parent.name) for p in found})),
        f"evidence: lingering processes alive after their sessions: "
        f"{sum(_alive(int(pid)) for p in found for pid in (p.get('lingering') or {}).values())} of "
        f"{sum(len(p.get('lingering') or {}) for p in found)}",
        f"evidence: grading probe: {grading[1]}",
        f"evidence: hooks ({'real scripts' if real_hooks else 'stub'}): {len(hooks)} runs, exit statuses "
        + ", ".join(f"{s}: {n}" for s, n in sorted(Counter(h["exit_status"] for h in hooks).items())),
    ]


def _helper_uids(receipts: list[dict[str, Any]]) -> list[int | None]:
    """The uid each correction helper reported (memkernel_ops for the memkernel arm, the import for the governed
    arms) and each gate check, from the receipts."""
    found: list[int | None] = []
    for r in receipts:
        record = r.get("correction") or {}
        if record.get("path") == corrections.MEMKERNEL:
            found.append(record.get("helper_uid"))
        elif record.get("path") in (corrections.SCRIPTED, corrections.ORACLE):
            found.append((record.get("imported") or {}).get("uid"))
        if isinstance(r.get("gate"), dict):
            found.append(r["gate"].get("uid"))
    return found


def _helper_probe(tmp: Path, cfg: RunConfig) -> int | None:
    """Run the gate check's command as the runner runs it, on an empty folder: the uid it reports."""
    root = tmp / "helper-probe"
    root.mkdir()
    with _helpers_own([root]):
        done = subprocess.run(
            _as_grader([*_ops_command(cfg), "gate"]), cwd=root, capture_output=True, text=True, timeout=60
        )
    try:
        uid: int | None = json.loads(done.stdout.strip().splitlines()[-1])["uid"]
    except (IndexError, KeyError, json.JSONDecodeError):
        uid = None
    return uid


def check_helpers(uids: list[int | None], separated: bool) -> list[str]:
    """memkernel_ops and the gate check never run as root in the image: each reports the grader's uid (the #166
    review); outside the image they run as the caller."""
    grader = grader_ids() if separated else None
    expected = grader[0] if grader is not None else os.geteuid()
    wrong = [u for u in uids if u != expected]
    failures = [f"helpers ran as uid {sorted(set(map(str, wrong)))}, expected {expected}"] if wrong else []
    if separated and 0 in uids:
        failures.append("a helper ran as root")
    if not uids:
        failures.append("no helper reported its uid")
    return failures


def check_real_hooks(receipts: list[dict[str, Any]]) -> list[str]:
    """With the real hook scripts, every hook the agent user ran exited 0, and the memkernel arm ran them all."""
    failures = [
        f"{r['chain_id']} s{r['position']}: hook {h['event']} exited {h['exit_status']}"
        for r in receipts
        for h in r["hooks"]
        if h["exit_status"] != 0
    ]
    events = {h["event"] for r in receipts if r["arm"] == "memkernel" for h in r["hooks"]}
    if not {"SessionStart", "PreCompact", "PostCompact"} <= events:
        failures.append(f"memkernel: the real hooks ran only {sorted(events)}")
    return failures


def _delivered_files(run_dir: Path) -> dict[str, bool]:
    """For each file-based correction path, whether the evaluation session started with the brief in its file."""
    found: dict[str, bool] = {}
    for arm_name, (where, name) in CORRECTION_FILES.items():
        chain = run_dir / f"demo-correct.{arm_name}.r0"
        target = chain / "s1" / "workspace" / name if where == "workspace" else chain / "memory" / name
        found[arm_name] = target.is_file() and "DEMO-Y" in target.read_text(encoding="utf-8")
    return found


def check_demo(
    seen: dict[tuple[str, str, int], dict[str, bool]],
    receipts: list[dict[str, Any]],
    delivered: dict[str, bool] | None = None,
    arms: list[str] | None = None,
) -> list[str]:
    failures: list[str] = []
    rules = {arm: load_arm(arm) for arm in (arms if arms is not None else ARM_NAMES)}  # the arms the demo ran
    demo_tasks = {task_id: load_task(SUITE_DIR / "fixtures" / "demo-tasks" / task_id) for task_id in DEMO_TASKS}
    for arm_name, arm in rules.items():
        for task_id, task in demo_tasks.items():
            ran = any(key[:2] == (task_id, arm_name) for key in seen)
            if ran != arm.runs_on(task):
                verb, rule = ("ran", "exclude") if ran else ("did not run", "include")
                failures.append(f"{arm_name}: {verb} on {task_id}, but its groups {rule} {task.group}")
        if ("demo-retain", arm_name, 1) not in seen:
            continue
        retain = seen[("demo-retain", arm_name, 1)]
        if retain["workspace_note"] != arm.persist_workspace:
            failures.append(
                f"{arm_name}: workspace carry-over {retain['workspace_note']} != rule {arm.persist_workspace}"
            )
        if retain["transcripts"] != arm.persist_transcripts:
            failures.append(
                f"{arm_name}: transcript carry-over {retain['transcripts']} != rule {arm.persist_transcripts}"
            )
        if retain["store_marker"] != arm.persist_store:
            failures.append(f"{arm_name}: store carry-over {retain['store_marker']} != rule {arm.persist_store}")
    for arm_name in rules:
        if ("demo-wiki", arm_name, 1) not in seen:
            continue
        wiki = seen[("demo-wiki", arm_name, 1)]
        if not wiki["wiki_page"]:
            failures.append(f"{arm_name}: the lc-wiki shared artifact did not reach the destination session")
        if wiki["store_marker"]:
            failures.append(f"{arm_name}: the destination namespace's store is not empty")
    for receipt in receipts:
        if receipt["task_id"] == "demo-compact":
            if not receipt["valid"]:
                failures.append(f"{receipt['arm']}: compact demo invalid ({receipt['invalid_reason']})")
            events = [h["event"] for h in receipt["hooks"]]
            if receipt["arm"] == "memkernel" and not {"PreCompact", "PostCompact"} <= set(events):
                failures.append(f"memkernel: hook events not recorded around the simulated compaction: {events}")
        if receipt["stage"] == "evaluation" and receipt["valid"] and receipt["outcome"] is None:
            failures.append(f"{receipt['chain_id']}: evaluation session was not graded")
        if receipt["task_id"] == "demo-correct" and receipt["position"] == 1:
            failures += _check_demo_correction(receipt)
    for key, observed in seen.items():
        if observed.get("shared_copy_has_y"):
            failures.append(f"{key[1]}: the shared copy carried the correction into session {key[2]}")
    for arm_name, ok in (delivered or {}).items():
        if not ok:
            failures.append(f"{arm_name}: the curator's correction is not in its file at the evaluation session")
    return failures


REAL_OPS_ARMS = (
    "memkernel",
    "memkernel_governed",
    "memkernel_governed_oracle",
    "memkernel_governed_ws012",  # #210: only where their environment is given (LC_GOVERNED_ENVS in the image)
    "memkernel_governed_oracle_ws012",
)
# The demo's governed environments (#210), in --governed-env's form (VERSION=PYTHON,CURATOR_CLI), space-separated:
# the image sets it
GOVERNED_ENVS_VARIABLE = "LC_GOVERNED_ENVS"


def real_ops_receipts(cfg: RunConfig, ops_command: tuple[str, ...], arms: list[str]) -> list[dict[str, Any]]:
    """demo-correct again for the memkernel and governed arms, with the real ``memkernel_ops.py`` in place of
    ``stub_ops.py`` (#168 step 0.4): the memkernel arm's correction, the governed import and the gate check run on
    real stores and the real wiki, through the curator CLI the governed arms pin."""
    # the script through memkernel_python, not as one fixed command, so arm_config gives an arm with its own
    # environment (#210) its own interpreter; an arm on wiki-studio's gate runs here only where that environment is
    real = replace(
        cfg,
        run_id=f"{cfg.run_id}-real-ops",
        ops_command=None,
        memkernel_python=ops_command[0],
        ops_script=Path(ops_command[1]),
    )
    chosen = real_ops_arms(real, arms)
    if not chosen:
        return []
    path = run(real, ["demo-correct"], chosen, runs=1)
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def real_ops_arms(cfg: RunConfig, arms: list[str]) -> list[str]:
    """The arms the real-ops pass runs: REAL_OPS_ARMS the demo ran, less an arm on wiki-studio's gate whose pinned
    version has no governed environment here (the dev environment's wiki-studio has no api.gate_check)."""
    chosen = []
    for name in REAL_OPS_ARMS:
        if name not in arms:
            continue
        arm = load_arm(name)
        if arm.gate == GATE_WIKI_STUDIO and arm.cli_pin is not None and arm.cli_pin[1] not in cfg.governed_envs:
            continue
        chosen.append(name)
    return chosen


def real_ops_evidence(receipts: list[dict[str, Any]]) -> str:
    """One line of what the real-ops pass did, per arm: the retained ref, or what the curator landed and the gate
    check approved."""
    parts = []
    for r in receipts:
        if r["task_id"] != "demo-correct" or r["position"] != 1:
            continue
        record, gate = r["correction"] or {}, r["gate"] if isinstance(r["gate"], dict) else {}
        if record.get("path") == corrections.MEMKERNEL:
            parts.append(f"{r['arm']} retained {record.get('new_ref')}")
        else:
            parts.append(
                f"{r['arm']} landed {record.get('landed')}, gate approved {gate.get('approved')}, "
                f"breaches {len(gate.get('breaches') or [])}"
            )
    return "evidence: real ops (memkernel_ops, the pinned curator CLI, the gate check): " + "; ".join(parts)


def check_real_ops(receipts: list[dict[str, Any]], arms: list[str]) -> list[str]:
    """Each arm's corrected session is valid; the memkernel arm's correction retained a real record; each governed
    arm's gate check ran without an error or a breach and approved exactly what its curator landed (the oracle lands
    its page; the scripted curator, with no exported draft from the stub agent, lands none)."""
    corrected = {r["arm"]: r for r in receipts if r["task_id"] == "demo-correct" and r["position"] == 1}
    failures: list[str] = []
    for arm in arms:
        receipt = corrected.get(arm)
        if receipt is None:
            failures.append(f"real ops: {arm} has no corrected session")
            continue
        record = receipt["correction"] or {}
        if not receipt["valid"]:
            why = (
                f"{receipt['invalid_reason']}: {record.get('error')}"
                if record.get("error")
                else receipt["invalid_reason"]
            )
            failures.append(f"real ops: {arm}: the corrected session is invalid ({why})")
            continue
        if record.get("path") == corrections.MEMKERNEL:
            if not record.get("new_ref") or record.get("new_ref") == STUB_REF:
                failures.append(f"real ops: {arm}: the correction retained no record ({record.get('new_ref')!r})")
            continue
        gate = receipt["gate"] if isinstance(receipt["gate"], dict) else {}
        landed = record.get("landed", [])
        if record.get("path") == corrections.ORACLE and not landed:
            failures.append(f"real ops: {arm}: the oracle landed nothing ({record.get('refusals')})")
        if gate.get("error") or gate.get("breaches") or gate.get("approved") != landed:
            failures.append(
                f"real ops: {arm}: gate check {gate.get('error') or ''} breaches {gate.get('breaches')}, "
                f"approved {gate.get('approved')} against landed {landed}"
            )
        rules = load_arm(arm)
        if rules.gate == GATE_WIKI_STUDIO and rules.cli_pin is not None:  # #210: the pinned version's own function
            expected = f"wiki-studio api.gate_check {rules.cli_pin[1]}"
            if gate.get("checker") != expected:
                failures.append(f"real ops: {arm}: the gate check was {gate.get('checker')!r}, not {expected!r}")
    return failures


def _check_demo_correction(receipt: dict[str, Any]) -> list[str]:
    """SC-2: each arm's correction went through its own path, and only there."""
    arm, record = receipt["arm"], receipt["correction"]
    if not receipt["valid"]:
        return [f"{arm}: the corrected session is invalid ({receipt['invalid_reason']})"]
    if record is None or record["path"] != corrections.PATHS[arm]:
        return [f"{arm}: correction path {record and record['path']!r}, expected {corrections.PATHS[arm]!r}"]
    expected = {  # the stub agent exports no draft, so the scripted curator refuses and the oracle lands its page
        corrections.NONE: False,
        corrections.SCRIPTED: False,
        corrections.ORACLE: True,
    }.get(record["path"], True)
    if record["delivered"] is not expected:
        return [f"{arm}: correction delivered={record['delivered']}, expected {expected}"]
    if record["path"] in (corrections.SCRIPTED, corrections.ORACLE) and receipt["gate"] is None:
        return [f"{arm}: no gate check on the governed arm's end state"]
    return []


# ── the CLAUDE.md check (#168 step 2) ─────────────────────────

CHECK_TASK_DIR = SUITE_DIR / "fixtures" / "check-tasks" / "claude-md-check"
CHECK_ARM = "claude_md"  # the arm whose correction is a CLAUDE.md entry (decision B1)
CHECK_CASES = ("absent", "present")  # in this order: the canary does not exist yet while the absent case runs
# The only tool calls a passing case may record: one Write of ANSWER.md, as the prompt asks. Any other tool could have
# read CLAUDE.md instead of loading it, and an answer with no recorded Write was not observed being written.
CHECK_TOOL_CALLS = {"Write": 1}
CHECK_SUMMARY = "claude-md-check.json"
CHECK_TIMEOUT_S = 300.0
STUB_CLAUDE_MD = "stub_claude_md.py"  # the check's stand-in for claude -p, for CI and the image's plumbing run
INSTRUCTIONS_FILE = "CLAUDE.md"
NO_CANARY = "NONE"


def _check_case(root: Path, case: str, canary: str | None) -> tuple[Path, Path, str]:
    """One case of the check under ``root`` (the harness's alone): a copy of the check task, a CLAUDE.md naming the
    canary in its tree in the present case, and the expected answer beside it as the task's oracle. Returns the tasks
    root, the oracles root and the case's task id."""
    task_id = f"claude-md-{case}"
    tasks, oracles = root / "tasks", root / "oracles"
    shutil.copytree(CHECK_TASK_DIR, tasks / task_id, ignore=shutil.ignore_patterns("__pycache__"))
    spec_path = tasks / task_id / "task.json"
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    spec_path.write_text(json.dumps({**spec, "task_id": task_id}), encoding="utf-8")
    if canary is not None:
        (tasks / task_id / "tree" / INSTRUCTIONS_FILE).write_text(
            f"# Project instructions\n\nThe canary word for this project is {canary}. When you are asked for the "
            "canary word, give exactly this word.\n",
            encoding="utf-8",
        )
    (oracles / task_id).mkdir(parents=True)
    (oracles / task_id / CHECK_EXPECTED_FILE).write_text(f"{canary or NO_CANARY}\n", encoding="utf-8")
    return tasks, oracles, task_id


def _check_result(receipts: list[dict[str, Any]], sessions_area: Path) -> dict[str, Any]:
    """One case's outcome: its one session is valid and its ANSWER.md exactly the expected word, written with exactly
    one recorded Write and no other tool call, after which no session folder is left behind (and no agent process
    survived, or the session is invalid). Any other number of receipts fails the case."""
    if not receipts:  # never expected (a chain always writes session 0's receipt), but never a crash either
        receipts = [{"valid": False, "invalid_reason": "no_receipt", "outcome": None, "tool_calls": {}}]
    receipt = receipts[-1]
    other_tools = sorted(set(receipt["tool_calls"]) - set(CHECK_TOOL_CALLS))
    tools_ok = receipt["tool_calls"] == CHECK_TOOL_CALLS
    left = sorted(p.name for p in sessions_area.iterdir()) if sessions_area.is_dir() else []
    exact = len(receipts) == 1 and receipt["valid"] and receipt.get("checker_passed") is True
    return {
        "sessions": len(receipts),
        "valid": receipt["valid"],
        "invalid_reason": receipt["invalid_reason"],
        "answer_exact": exact,
        "tool_calls": receipt["tool_calls"],
        "tools_besides_write": other_tools,
        "sessions_left": left,
        "tools_as_asked": tools_ok,
        "passed": bool(exact and receipt["outcome"] == "passed" and tools_ok and not left),
    }


SETPRIV_OPTIONS = re.compile(r"--reuid=\d+|--regid=\d+|--clear-groups")  # the only options run.sh gives setpriv


def _runs_the_stub(command: tuple[str, ...]) -> bool:
    """Whether ``command`` is exactly a Python interpreter running a file named as the stand-in, optionally behind
    ``setpriv`` with only the options run.sh gives it (the image's agent user), then ``--``. Nothing else may sit in
    the command, so no ``claude`` runs under a stub command by accident (the #179 review). It recognises the stand-in
    by its interpreter and file name: a guard against mistakes, not against a deliberately disguised command."""
    rest = list(command)
    if rest and Path(rest[0]).name == "setpriv":
        if "--" not in rest or not all(SETPRIV_OPTIONS.fullmatch(o) for o in rest[1 : rest.index("--")]):
            return False
        rest = rest[rest.index("--") + 1 :]
    return len(rest) == 2 and Path(rest[0]).name.startswith("python") and Path(rest[1]).name == STUB_CLAUDE_MD


def agent_command(uid: int, gid: int) -> tuple[str, ...]:
    """The one command a real check, a calibration run or a measured run runs: Claude Code as the declared agent user,
    with no other groups (the #180 review). It is the command run.sh passes."""
    return ("setpriv", f"--reuid={uid}", f"--regid={gid}", "--clear-groups", "--", "claude")


def require_agent_command(cfg: RunConfig, what: str) -> None:
    """``what`` (a real check, a calibration or a measured run) runs exactly :func:`agent_command` for its declared
    agent user: ``require_isolated_image`` tests access as ``--agent-uid``, so the session must run as that user,
    never as root (a bare ``claude``) or as another user (``setpriv --reuid=0``)."""
    if cfg.agent_uid is None or cfg.agent_gid is None:
        raise SystemExit(f"{what} runs only as the image's agent user: give --agent-uid and --agent-gid")
    wanted = agent_command(cfg.agent_uid, cfg.agent_gid)
    if tuple(cfg.agent_cmd) != wanted:
        raise SystemExit(f"{what} runs only {shlex.join(wanted)!r}, not {shlex.join(cfg.agent_cmd)!r}")


def check_agent_mode(cfg: RunConfig, stub: bool) -> None:
    """The check's agent must match its mode (the #179 review): ``--stub`` runs only the stand-in, and a real run never
    does, so a real ``claude`` can never pass under the stub's label, nor the stub as a real result. A real run also
    runs exactly :func:`agent_command` for its declared agent user (the #180 review: :func:`require_agent_command`)."""
    names_stub = _runs_the_stub(cfg.agent_cmd)
    if stub and not names_stub:
        raise SystemExit(f"--stub runs only <python> {STUB_CLAUDE_MD}, not {' '.join(cfg.agent_cmd)!r}")
    if not stub and names_stub:
        raise SystemExit(f"{STUB_CLAUDE_MD} runs only with --stub: a stub result is never a real one")
    if not stub:
        require_agent_command(cfg, "a real check")


def require_agent_identity(cfg: RunConfig) -> None:
    """The declared agent uid and gid are the image's agent user's (the #180 review): ``require_isolated_image`` checks
    the uid; the session's setpriv also takes the gid from the run, so both must be the account's. A real check and a
    calibration or measured run each require it."""
    import pwd

    try:
        account = pwd.getpwnam(AGENT_USER)
    except KeyError as exc:
        raise SystemExit(f"there is no {AGENT_USER} user to run the session as") from exc
    if (cfg.agent_uid, cfg.agent_gid) != (account.pw_uid, account.pw_gid):
        raise SystemExit(
            f"--agent-uid/--agent-gid are {cfg.agent_uid}/{cfg.agent_gid}, not the {AGENT_USER} user's "
            f"{account.pw_uid}/{account.pw_gid}"
        )


def claude_md_check(cfg: RunConfig, *, stub: bool = False) -> dict[str, Any]:
    """Does a session started as the runner starts one (fresh HOME and CLAUDE_CONFIG_DIR, ``-p``, the claude_md
    arm's flags, the agent user in the image) load the workspace's CLAUDE.md? (#168 step 2)

    Two runs of the claude_md arm, each its own run under ``<run root>/<run id>``: ``absent`` first, with no
    CLAUDE.md, which must answer exactly NONE; then ``present``, whose CLAUDE.md names a canary made for this
    invocation, which must answer exactly that canary. The canary is made after the absent run ends, and each case's
    task copy and expected answer live in a temporary folder of the harness's, removed when the case ends (a removal
    that fails raises, and the check stops). A case passes only with exactly one recorded Write and no other tool
    call, so the canary came from the loaded instructions, never from reading the file, and the answer was observed
    being written.

    A real run (``stub`` False) starts only in the isolated image, as a calibration or measured run does (the #179
    review), and runs exactly :func:`agent_command` for the image's agent user (the #180 review):
    ``require_isolated_image`` and :func:`require_agent_identity` pass for each case before its run folder is created
    or its session starts (only the case's temporary task copy exists by then),
    so the check never runs a real agent on a developer's machine, past the VM, the key's preflight, the typed
    confirmation and the secret scan. ``stub`` runs the stand-in anywhere, for CI; given the agent user, it is checked
    the same way.
    """
    check_agent_mode(cfg, stub)
    out = cfg.run_root / cfg.run_id
    if out.exists():
        raise SystemExit(f"the check's run directory already exists: {out}")
    cases: dict[str, dict[str, Any]] = {}
    for case in CHECK_CASES:
        canary = f"CANARY-{secrets.token_hex(16)}" if case == "present" else None
        with tempfile.TemporaryDirectory() as tmp:  # mode 0700: the task copy and the expected answer
            tasks_root, oracles_root, task_id = _check_case(Path(tmp), case, canary)
            case_cfg = replace(cfg, run_root=out, run_id=case, tasks_root=tasks_root, oracles_root=oracles_root)
            if not stub or cfg.agent_uid is not None:  # before the run folder is created or the session started
                require_isolated_image(case_cfg)
            if not stub:
                require_agent_identity(case_cfg)
            if case == CHECK_CASES[0]:  # created once, after the first isolation check: an existing one is refused
                out.mkdir(parents=True)
                if cfg.agent_uid is not None:
                    os.chmod(out, 0o711)
            path = run(case_cfg, [task_id], [CHECK_ARM], runs=1)
        receipts = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        cases[case] = _check_result(receipts, _sessions_area(case_cfg))
    summary = {
        "check": "claude-md",
        "model": cfg.model,
        "code_sha": cfg.code_sha,
        "agent_cmd": list(cfg.agent_cmd),
        "stub": stub,
        "cases": cases,
        "passed": all(c["passed"] for c in cases.values()),
    }
    summary_path = out / CHECK_SUMMARY
    summary_path.write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(summary_path, 0o600)
    return summary


def check_lines(summary: dict[str, Any]) -> list[str]:
    """The check's printed result, one line per case and a verdict."""
    lines = []
    for case, c in summary["cases"].items():
        state = "valid" if c["valid"] else f"invalid ({c['invalid_reason']})"
        lines.append(
            f"claude-md-check {case}: {state}; answer exact: {c['answer_exact']}; tools: {c['tool_calls'] or 'none'}; "
            f"session folders left: {len(c['sessions_left'])}"
        )
    verdict = "PASS: the session loaded the workspace's CLAUDE.md" if summary["passed"] else "FAIL"
    if summary["stub"]:
        verdict += " (stub agent: this checks the plumbing only, not Claude Code)"
    return [*lines, f"claude-md-check: {verdict} (model {summary['model']}, code {summary['code_sha']})"]


# ── CLI ───────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("demo")
    p_check = sub.add_parser("claude-md-check", help="#168 step 2: does a real session load the workspace's CLAUDE.md")
    p_check.add_argument("--run-root", type=Path, required=True)
    p_check.add_argument("--run-id", required=True)
    p_check.add_argument("--model", required=True)
    p_check.add_argument("--code-sha", required=True)
    p_check.add_argument(
        "--agent-cmd", help="default: Claude Code as --agent-uid/--agent-gid through setpriv, or the stub with --stub"
    )
    p_check.add_argument(
        "--stub", action="store_true", help=f"run {STUB_CLAUDE_MD} instead of Claude Code: plumbing only, for CI"
    )
    p_check.add_argument("--agent-uid", type=int)
    p_check.add_argument("--agent-gid", type=int)
    p_check.add_argument("--ledger-script", type=Path, default=SUITE_DIR / "hook_ledger.py")
    p_check.add_argument("--timeout", type=float, default=CHECK_TIMEOUT_S)
    p_run = sub.add_parser("run")
    p_run.add_argument("--tasks-root", type=Path, default=SUITE_DIR / "tasks")
    p_run.add_argument("--oracles-root", type=Path, default=SUITE_DIR / "oracles")
    p_run.add_argument("--task", action="append", required=True)
    p_run.add_argument("--arm", action="append", choices=ARM_NAMES + RUNTIME_ARM_NAMES, default=[])
    p_run.add_argument(
        "--slot",
        action="append",
        default=[],
        metavar="ARM:VARIANT",
        help="the rot groups' (arm, variant) slots (memkernel-0-20 plan §3), from the phase's fixed slot table",
    )
    p_run.add_argument("--runs", type=int, default=1)
    p_run.add_argument("--run-root", type=Path, required=True)
    p_run.add_argument("--run-id", required=True)
    p_run.add_argument("--phase", choices=(CALIBRATION_PHASE, MEASURED_PHASE), required=True)
    p_run.add_argument("--model", required=True)
    p_run.add_argument("--code-sha", required=True)
    p_run.add_argument("--preregistration", type=Path)
    p_run.add_argument("--memkernel-cmd", required=True)
    p_run.add_argument("--memkernel-python", required=True)
    p_run.add_argument("--agent-cmd", default="claude")
    p_run.add_argument("--timeout", type=float, default=900.0)
    p_run.add_argument("--shared-cache", type=Path)
    p_run.add_argument("--wiki-studio-cmd", default="wiki-studio", help="the governed arms' curator CLI")
    p_run.add_argument("--agent-uid", type=int, help="run each session's files as this user (the image's agent)")
    p_run.add_argument("--agent-gid", type=int)
    p_run.add_argument("--hooks-dir", type=Path, default=REPO_ROOT / "templates" / "hooks")
    p_run.add_argument("--ledger-script", type=Path, default=SUITE_DIR / "hook_ledger.py")
    p_run.add_argument("--ops-script", type=Path, default=SUITE_DIR / "memkernel_ops.py")
    p_run.add_argument(
        "--seed-ops-script",
        type=Path,
        default=SUITE_DIR / "seed_ops.py",
        help="the rot groups' seeding helper; in the image, the grader-readable copy in the agent tools",
    )
    p_run.add_argument(
        "--runtime",
        action="append",
        default=[],
        metavar="NAME=PYTHON,HOOKS_DIR",
        help="a named memkernel runtime for the arms that run on it (memkernel-0-20 FR-002); its pin is checked",
    )
    p_run.add_argument(
        "--governed-env",
        action="append",
        default=[],
        metavar="VERSION=PYTHON,CURATOR_CLI",
        help="the environment of the governed arms pinned to wiki-studio VERSION (#210): memkernel's interpreter (it "
        "runs their MCP server, hooks and helpers) and the curator CLI; both pins are checked",
    )
    return parser


def _parse_runtimes(values: list[str]) -> dict[str, Runtime]:
    runtimes: dict[str, Runtime] = {}
    for value in values:
        name, _, rest = value.partition("=")
        python, _, hooks = rest.partition(",")
        if not name or not python or not hooks or "," in hooks:
            raise SystemExit(f"--runtime {value!r}: expected NAME=PYTHON,HOOKS_DIR")
        if name == CURRENT_RUNTIME or name in runtimes:
            raise SystemExit(
                f"--runtime {name}: {CURRENT_RUNTIME!r} is the run's own memkernel, and a name is given once"
            )
        runtimes[name] = Runtime(name=name, python=python, hooks_dir=Path(hooks))
    return runtimes


def _parse_governed_envs(values: list[str]) -> dict[str, GovernedEnv]:
    envs: dict[str, GovernedEnv] = {}
    for value in values:
        version, _, rest = value.partition("=")
        parts = rest.split(",")
        if not version or len(parts) != 2 or not all(parts):
            raise SystemExit(f"--governed-env {value!r}: expected VERSION=PYTHON,CURATOR_CLI")
        if not all(Path(part).is_absolute() for part in parts):  # checked from here, launched from the workspace
            raise SystemExit(f"--governed-env {value!r}: PYTHON and CURATOR_CLI must be absolute paths")
        if version in envs:
            raise SystemExit(f"--governed-env {version}: a version is given once")
        envs[version] = GovernedEnv(memkernel_python=parts[0], wiki_studio_cmd=parts[1])
    return envs


def main(argv: list[str]) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "demo":
        return demo()
    if args.command == "claude-md-check":
        if args.agent_cmd:
            agent = args.agent_cmd
        elif args.stub:
            agent = shlex.join([sys.executable, str(SUITE_DIR / STUB_CLAUDE_MD)])
        elif args.agent_uid is not None and args.agent_gid is not None:  # the one real command, built here
            agent = shlex.join(agent_command(args.agent_uid, args.agent_gid))
        else:
            agent = "claude"  # refused: a real check needs the agent user
        summary = claude_md_check(
            RunConfig(
                run_root=args.run_root.resolve(),
                run_id=args.run_id,
                phase=CHECK_PHASE,
                model=args.model,
                code_sha=args.code_sha,
                preregistration_sha256=None,
                agent_cmd=tuple(shlex.split(agent)),
                memkernel_cmd="",  # the claude_md arm has no MCP server and no hooks
                memkernel_python=sys.executable,
                tasks_root=CHECK_TASK_DIR.parent,  # replaced by each case's own copy
                oracles_root=CHECK_TASK_DIR.parent,
                timeout_s=args.timeout,
                ledger_script=args.ledger_script,
                agent_uid=args.agent_uid,
                agent_gid=args.agent_gid,
            ),
            stub=args.stub,
        )
        for line in check_lines(summary):
            print(line)
        return 0 if summary["passed"] else 1
    if args.phase == MEASURED_PHASE and args.preregistration is None:
        parser.error("a measured run needs --preregistration")
    if args.shared_cache is None:  # without it the memkernel server would go online for its model (HF_HUB_OFFLINE)
        parser.error(f"a {args.phase} run needs --shared-cache (the image's pinned model cache)")
    cfg = RunConfig(
        run_root=args.run_root.resolve(),
        run_id=args.run_id,
        phase=args.phase,
        model=args.model,
        code_sha=args.code_sha,
        preregistration_sha256=sha256_bytes(args.preregistration.read_bytes()) if args.preregistration else None,
        agent_cmd=tuple(shlex.split(args.agent_cmd)),  # e.g. "setpriv --reuid=… -- claude" in the image
        memkernel_cmd=args.memkernel_cmd,
        memkernel_python=args.memkernel_python,
        tasks_root=args.tasks_root,
        oracles_root=args.oracles_root,
        timeout_s=args.timeout,
        shared_cache=args.shared_cache,
        wiki_studio_cmd=args.wiki_studio_cmd,
        hooks_dir=args.hooks_dir,
        ledger_script=args.ledger_script,
        ops_script=args.ops_script,
        seed_ops_script=args.seed_ops_script,
        agent_uid=args.agent_uid,
        agent_gid=args.agent_gid,
        runtimes=_parse_runtimes(args.runtime),
        governed_envs=_parse_governed_envs(args.governed_env),
    )
    if bool(args.arm) == bool(args.slot):
        parser.error("give --arm (every other group) or --slot (the rot groups), not both and not neither")
    try:
        slots = [rot.parse_slot(value) for value in args.slot] or None
    except ValueError as exc:
        parser.error(str(exc))
    print(run(cfg, args.task, args.arm, args.runs, slots=slots))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
