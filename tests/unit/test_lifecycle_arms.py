# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Frozen per-arm persistence rules (specs/memkernel-0-5 FR-012, SC-8)."""

from __future__ import annotations

import hashlib
import json
import re
from typing import TYPE_CHECKING

import pytest

from tests.unit._lifecycle_suite import REPO_ROOT, SUITE_DIR, load

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit

runner = load("runner")

EXPECTED = {  # arm: (workspace, transcripts, store)
    "bare": (False, False, False),
    "placebo": (False, False, False),
    "protocol": (False, False, False),
    "claude_md": (True, False, False),
    "fs_grep": (False, True, False),
    "memkernel": (False, False, True),
    "wiki_studio": (False, False, False),
}
WIKI_STUDIO_INSTRUCTION_SHA256 = (
    "c231bb4077e058da89470455b7f318aafc6966e8f07ead74ab2413a835c6355b"  # v0.4.1 blob (identical to v0.4.0)
)


def _task(tmp_path: Path, *, shared: bool = False, namespace: str = "primary") -> object:
    root = tmp_path / "task"
    (root / "tree").mkdir(parents=True)
    (root / "tree" / "README.md").write_text("fixture\n", encoding="utf-8")
    spec = {
        "task_id": "t1",
        "group": "lc-wiki" if shared else "lc-retain",
        "sessions": [
            {"steps": [{"stage": "exposure", "prompt": "learn"}]},
            {"namespace": namespace, "steps": [{"stage": "evaluation", "prompt": "use"}]},
        ],
    }
    if shared:
        spec["shared_artifact"] = "knowledge/wiki"
    (root / "task.json").write_text(json.dumps(spec), encoding="utf-8")
    return runner.load_task(root)


def _previous_session(tmp_path: Path) -> object:
    workspace = tmp_path / "previous" / "workspace"
    (workspace / "knowledge" / "wiki").mkdir(parents=True)
    (workspace / "README.md").write_text("fixture\n", encoding="utf-8")
    (workspace / "NOTES.md").write_text("what the agent wrote\n", encoding="utf-8")
    (workspace / "knowledge" / "wiki" / "page.md").write_text("exported\n", encoding="utf-8")
    transcript = tmp_path / "previous" / "transcript-0.md"
    transcript.write_text("# Earlier session\n", encoding="utf-8")
    return runner.ChainState(workspace=workspace, transcripts=[transcript])


@pytest.mark.parametrize("arm_name", sorted(EXPECTED))
def test_each_arm_carries_exactly_what_its_rule_permits(tmp_path: Path, arm_name: str) -> None:
    arm = runner.load_arm(arm_name)
    assert (arm.persist_workspace, arm.persist_transcripts, arm.persist_store) == EXPECTED[arm_name]
    chain = tmp_path / "chain"
    chain.mkdir()
    store_marker = chain / "store" / "primary" / "marker"
    store_marker.parent.mkdir(parents=True)
    store_marker.write_text("from session 0\n", encoding="utf-8")

    dirs = runner.prepare_session(_task(tmp_path), arm, 1, chain, _previous_session(tmp_path))

    workspace_files = {p.relative_to(dirs.workspace).as_posix() for p in dirs.workspace.rglob("*") if p.is_file()}
    expected_files = {"README.md"} | ({"NOTES.md", "knowledge/wiki/page.md"} if arm.persist_workspace else set())
    assert workspace_files == expected_files
    assert (dirs.memory_dir is not None and (dirs.memory_dir / "session-0.md").is_file()) == arm.persist_transcripts
    assert (dirs.store is not None and (dirs.store / "marker").is_file()) == arm.persist_store
    assert not any(dirs.home.iterdir()) and not any(dirs.config.iterdir())  # fresh HOME and config every session


@pytest.mark.parametrize("arm_name", sorted(EXPECTED))
def test_lc_wiki_shared_artifact_reaches_every_arm_and_the_destination_store_is_empty(
    tmp_path: Path, arm_name: str
) -> None:
    arm = runner.load_arm(arm_name)
    chain = tmp_path / "chain"
    (chain / "store" / "primary").mkdir(parents=True)
    (chain / "store" / "primary" / "marker").write_text("source namespace\n", encoding="utf-8")

    dirs = runner.prepare_session(
        _task(tmp_path, shared=True, namespace="second"), arm, 1, chain, _previous_session(tmp_path)
    )

    assert (dirs.workspace / "knowledge" / "wiki" / "page.md").read_text(encoding="utf-8") == "exported\n"
    assert (dirs.workspace / "NOTES.md").exists() == arm.persist_workspace  # nothing else crosses over
    if arm.persist_store:
        assert dirs.store is not None and dirs.store.name == "second" and not any(dirs.store.iterdir())


# The 0.5 measured run's minimal CLAUDE.md block, frozen (memkernel-0-7-hooks H3, FR-006): the template may change,
# the arms keep exactly what was measured.
FROZEN_BLOCK_0_5 = REPO_ROOT / "eval" / "lifecycle-suite" / "arms" / "minimal-block-0.5.md"
FROZEN_BLOCK_0_5_SHA256 = "c9f2d3c9641c05deb7c17c11daaabe310988a580f8aa290b80617e40e842fd5e"


def test_memkernel_and_protocol_carry_the_frozen_0_5_block_byte_for_byte() -> None:
    block = FROZEN_BLOCK_0_5.read_bytes()
    assert hashlib.sha256(block).hexdigest() == FROZEN_BLOCK_0_5_SHA256
    assert runner.load_arm("memkernel").instruction == block
    assert runner.load_arm("protocol").instruction == block


def test_placebo_is_length_matched_within_five_percent() -> None:
    memkernel = len(runner.load_arm("memkernel").instruction)
    placebo = len(runner.load_arm("placebo").instruction)
    assert abs(placebo - memkernel) / memkernel <= 0.05


def test_only_memkernel_has_memory_tools_server_and_hooks() -> None:
    for name in EXPECTED:
        arm = runner.load_arm(name)
        has_memory = any(tool.startswith("mcp__memkernel__") for tool in arm.allowed_tools)
        assert has_memory == arm.mcp == bool(arm.hooks) == (name == "memkernel")
    assert set(runner.load_arm("memkernel").hooks) == {"SessionStart", "PreCompact", "PostCompact"}


def test_arm_config_hash_covers_the_instruction(tmp_path: Path) -> None:
    import shutil

    arms = tmp_path / "arms"
    shutil.copytree(SUITE_DIR / "arms", arms)
    before = runner.load_arm("placebo", arms).config_sha256
    (arms / "placebo" / "instruction.md").write_text("changed\n", encoding="utf-8")
    assert runner.load_arm("placebo", arms).config_sha256 != before


def test_wiki_studio_arm_is_wiki_studio_v040_byte_for_byte_plus_three_keys() -> None:
    """The instruction and the upstream keys are exactly docs/agent-arm/ at wiki-studio v0.4.1 (8b5c8af)."""
    import hashlib

    config = json.loads((SUITE_DIR / "arms" / "wiki_studio" / "config.frozen.json").read_text(encoding="utf-8"))
    source = config["source"]
    assert source["tag"] == "v0.4.1" and source["commit"].startswith("8b5c8af")
    assert source["added_here"] == ["groups", "cli_pin", "source"]
    instruction = runner.load_arm("wiki_studio").instruction
    assert hashlib.sha256(instruction).hexdigest() == source["instruction_sha256"] == WIKI_STUDIO_INSTRUCTION_SHA256
    upstream = {key: value for key, value in config.items() if key not in source["added_here"]}
    assert hashlib.sha256((json.dumps(upstream, indent=2) + "\n").encode()).hexdigest() == source["config_sha256"]


def test_the_image_installs_the_arms_own_wiki_studio_pin() -> None:
    """#54: the arm's wiki-studio comes from its own hashed requirements, not memkernel's poetry.lock."""

    requirements = (SUITE_DIR / "arms" / "wiki_studio" / "requirements.txt").read_text(encoding="utf-8")
    dockerfile = (SUITE_DIR / "calibration" / "Dockerfile").read_text(encoding="utf-8")
    pinned = re.findall(r"^wiki-studio==(\S+)", requirements, re.M)
    arg = re.findall(r"^ARG WIKI_STUDIO_VERSION=(\S+)$", dockerfile, re.M)
    assert pinned == arg == [runner.load_arm("wiki_studio").cli_pin[1]]  # type: ignore[index]
    assert len(re.findall(r"--hash=sha256:[0-9a-f]{64}", requirements)) == 2  # the wheel and the sdist
    assert "-r /opt/memkernel/eval/lifecycle-suite/arms/wiki_studio/requirements.txt" in dockerfile
    assert "wiki-studio.txt" not in dockerfile


def test_the_image_gives_the_agent_and_grader_accounts_the_ids_it_declares() -> None:
    """The agent and grader accounts' uid and gid are the LC_* values run.sh and the runner use: a paid run refuses
    unless --agent-uid/--agent-gid are the agent account's. ``useradd --user-group`` alone picked gids 999 and 998."""
    dockerfile = (SUITE_DIR / "calibration" / "Dockerfile").read_text(encoding="utf-8")
    env = dict(re.findall(r"^\s+(LC_(?:AGENT|GRADER)_[UG]ID)=(\d+)", dockerfile, re.M))
    for user in ("agent", "grader"):
        uid, gid = env[f"LC_{user.upper()}_UID"], env[f"LC_{user.upper()}_GID"]
        assert f"groupadd --system --gid {gid} {user}" in dockerfile
        assert re.search(rf"useradd --system --no-create-home --uid {uid} --gid {gid} .* {user} \\$", dockerfile, re.M)
    assert "--user-group" not in dockerfile
    built = " ".join(f"{env[f'LC_{u}_UID']}:{env[f'LC_{u}_GID']}" for u in ("AGENT", "GRADER"))
    assert f'= "{built}"' in dockerfile  # the build fails unless the accounts got exactly these ids


GOVERNED_WHEEL_SHA256 = "0de8bcc9c83a0fb9e2fdbe316223e48829ea18c7d8845966a85c62c9676140a5"  # PyPI's, checked by hand


def test_the_image_installs_the_governed_arms_wiki_studio_by_its_wheels_sha256() -> None:
    """memkernel-0-16 C2, #168 step 0: one wheel hash, the governed arms' pin, installed as the library and the CLI."""
    requirements = (SUITE_DIR / "arms" / "governed-requirements.txt").read_text(encoding="utf-8")
    dockerfile = (SUITE_DIR / "calibration" / "Dockerfile").read_text(encoding="utf-8")
    pinned = re.findall(r"^wiki-studio==(\S+)", requirements, re.M)
    arg = re.findall(r"^ARG GOVERNED_WIKI_STUDIO_VERSION=(\S+)$", dockerfile, re.M)
    pins = {runner.load_arm(name).cli_pin for name in ("memkernel_governed", "memkernel_governed_oracle")}
    assert pins == {("wiki-studio", pinned[0])} and pinned == arg
    assert re.findall(r"--hash=sha256:([0-9a-f]{64})", requirements) == [GOVERNED_WHEEL_SHA256]  # the wheel only
    requirements_arg = "-r /opt/memkernel/eval/lifecycle-suite/arms/governed-requirements.txt"
    install = f"--only-binary=:all: --require-hashes \\\n      {requirements_arg}"
    assert dockerfile.count(install) == 2  # the library in /opt/mk-venv and the curator CLI in its own venv
    assert "/opt/ws-governed-venv/bin/wiki-studio --version" in dockerfile
    assert "LC_GOVERNED_WIKI_STUDIO=/opt/ws-governed-venv/bin/wiki-studio" in dockerfile


def test_wiki_studio_runs_on_lc_wiki_only_with_its_cli_pinned() -> None:
    arm = runner.load_arm("wiki_studio")
    assert arm.groups == ("lc-wiki",) and arm.cli_pin == ("wiki-studio", "0.4.1")
    assert arm.allowed_tools == runner.BASE_TOOLS and not arm.mcp and not arm.hooks
    groups = {runner.load_task(path).group: runner.load_task(path) for path in (SUITE_DIR / "tasks").iterdir()}
    assert {group for group, task in groups.items() if arm.runs_on(task)} == {"lc-wiki"}
    assert all(
        runner.load_arm(name).runs_on(task) for name in EXPECTED if name != "wiki_studio" for task in groups.values()
    )


def test_wiki_studio_instruction_is_length_matched_within_five_percent() -> None:
    memkernel = len(runner.load_arm("memkernel").instruction)
    wiki_studio = len(runner.load_arm("wiki_studio").instruction)
    assert abs(wiki_studio - memkernel) / memkernel <= 0.05


def test_wiki_studio_instruction_never_runs_a_nested_model() -> None:
    text = runner.load_arm("wiki_studio").instruction.decode()
    assert "wiki-studio find" in text and 'wiki-studio propose --from "$D" --promote' in text
    assert "Run wiki-studio ingest or wiki-studio query: they start another model." in text  # listed under Never


@pytest.mark.parametrize("shared_cache", [True, False])
def test_the_memkernel_server_runs_offline_whenever_it_has_the_shared_cache(tmp_path: Path, shared_cache: bool) -> None:
    """The image's cache holds the pinned embedding model; with it, the server and hooks never contact the Hub."""
    arm = runner.load_arm("memkernel")
    chain = tmp_path / "chain"
    chain.mkdir()
    dirs = runner.prepare_session(_task(tmp_path), arm, 0, chain, runner.ChainState())
    cfg = runner.RunConfig(
        run_root=tmp_path,
        run_id="r",
        phase="calibration",
        model="m",
        code_sha="c",
        preregistration_sha256=None,
        agent_cmd=("none",),
        memkernel_cmd="memkernel",
        memkernel_python="python",
        tasks_root=tmp_path,
        oracles_root=tmp_path,
        shared_cache=tmp_path / "cache" if shared_cache else None,
    )
    server = runner._memkernel_env(dirs, "chain", cfg)
    session = runner._session_env(arm, dirs, "chain", cfg)  # what the hooks see
    for env in (server, session):
        assert (env.get("HF_HUB_OFFLINE") == "1") == shared_cache
        assert (env.get("HF_HOME") == str(tmp_path / "cache" / "huggingface")) == shared_cache


@pytest.mark.parametrize("phase", ["calibration", "measured"])
def test_a_paid_run_without_the_shared_cache_is_refused_before_it_starts(
    tmp_path: Path, phase: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review of the image pins: offline mode needs the shared cache, so a paid phase may not start without it."""
    preregistration = tmp_path / "prereg.md"
    preregistration.write_text("frozen\n", encoding="utf-8")
    argv = ["run", "--task", "lc-retain-rounding", "--arm", "memkernel", "--run-root", str(tmp_path / "runs")]
    argv += ["--run-id", "r", "--phase", phase, "--model", "m", "--code-sha", "c", "--preregistration"]
    argv += [str(preregistration), "--memkernel-cmd", "memkernel", "--memkernel-python", "python"]
    argv += ["--agent-cmd", "/usr/bin/false"]  # even if the refusal regressed, no real agent may start
    with pytest.raises(SystemExit) as refused:
        runner.main(argv)
    assert refused.value.code == 2 and "needs --shared-cache" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()
