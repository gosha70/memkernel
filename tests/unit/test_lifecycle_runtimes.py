# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""Per-arm memkernel runtimes, their pins and the test-only stand-in (specs/memkernel-0-20-context-rescue-evidence,
plan §1, US1).

The pin checks run against a real venv holding a small fake memkernel distribution, so every probe the runner makes
runs as it would in the image. The exact 0.5 runtime is tested in tests/integration/test_lifecycle_runtime_mk05.py.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from tests.unit._lifecycle_suite import REPO_ROOT, SUITE_DIR, load

pytestmark = pytest.mark.unit

runner = load("runner")

STANDIN = "memkernel_fixed_standin"
STANDIN_ARMS = REPO_ROOT / "tests" / "fixtures" / "lc-rot" / "arms"
MK05 = "memkernel_05"
MK05_COMMIT = "641a508a2289b2d20775e6d149a0bb47678d1621"
MK05_DIR = SUITE_DIR / "arms" / MK05
LC_CORRECT_RECEIPTS = SUITE_DIR / "results" / "measured-20261219T031351Z" / "receipts.jsonl"


# ── a real venv with a fake memkernel distribution ────────────


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()


def _site_packages(venv: Path) -> Path:
    found = sorted(venv.glob("lib/python*/site-packages")) or sorted(venv.glob("Lib/site-packages"))
    return found[0]


def _install_fake(site: Path, version: str, files: dict[str, str], extra_rows: tuple[str, ...] = ()) -> Path:
    """Write ``files`` (relative to ``site``) and a dist-info whose RECORD hashes them; return the RECORD path."""
    for rel, text in files.items():
        path = site / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    info = site / f"memkernel-{version}.dist-info"
    info.mkdir(parents=True, exist_ok=True)
    metadata = f"Metadata-Version: 2.1\nName: memkernel\nVersion: {version}\n"
    (info / "METADATA").write_text(metadata, encoding="utf-8")
    rows = [f"{rel},sha256={_b64((site / rel).read_bytes())},{len((site / rel).read_bytes())}" for rel in files]
    rows.append(f"{info.name}/METADATA,sha256={_b64(metadata.encode())},{len(metadata)}")
    rows += [*extra_rows, f"{info.name}/RECORD,,"]
    record = info / "RECORD"
    record.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return record


PACKAGE = {
    "memkernel/__init__.py": "",
    "memkernel/mcp/__init__.py": "",
    "memkernel/mcp/server.py": "print('DIST')\n",
}


@pytest.fixture(scope="module")
def base_venv(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One venv for the module (creating it is the slow part); each test copies it."""
    root = tmp_path_factory.mktemp("rt-base")
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(root / "venv")], check=True)
    return root


def _runtime(tmp_path: Path, base_venv: Path, version: str = "0.5.0rc1") -> tuple[Any, Any]:
    """A runtime laid out as the image lays it out: ``<root>/venv``, ``<root>/requirements``, ``<root>/hooks``,
    with ``<root>`` two levels below ``tmp_path``, so ``hooks/../../src`` is ``tmp_path/src`` (absent)."""
    root = tmp_path / "opt" / "rt-a"
    shutil.copytree(base_venv / "venv", root / "venv", symlinks=True)
    _install_fake(_site_packages(root / "venv"), version, PACKAGE)
    (root / "requirements").mkdir()
    (root / "requirements" / "requirements.txt").write_text("pinned==1.0 --hash=sha256:00\n", encoding="utf-8")
    (root / "hooks").mkdir()
    hooks: dict[str, str] = {}
    for event in ("SessionStart", "PreCompact", "PostCompact"):
        script = root / "hooks" / runner.HOOK_SCRIPTS[event]
        script.write_text(f"# {event}\n", encoding="utf-8")
        hooks[script.name] = hashlib.sha256(script.read_bytes()).hexdigest()
    pin = {
        "version": version,
        "source": {"kind": "wheel", "sha256": "00" * 32},
        "requirements": {
            "requirements.txt": hashlib.sha256((root / "requirements" / "requirements.txt").read_bytes()).hexdigest()
        },
        "hooks": {"ref": "v-test", "files": hooks},
    }
    arm = replace(runner.load_arm(MK05), pin=pin)
    runtime = runner.Runtime(name="mk05", python=str(root / "venv" / "bin" / "python"), hooks_dir=root / "hooks")
    return arm, runtime


def test_a_runtime_that_matches_its_pin_passes(tmp_path: Path, base_venv: Path) -> None:
    arm, runtime = _runtime(tmp_path, base_venv)
    runner.check_runtime_pin(arm, runtime)


def _refused(arm: Any, runtime: Any, match: str) -> None:
    with pytest.raises(SystemExit, match=match):
        runner.check_runtime_pin(arm, runtime)


def test_another_memkernel_version_is_refused(tmp_path: Path, base_venv: Path) -> None:
    arm, runtime = _runtime(tmp_path, base_venv)
    _refused(replace(arm, pin={**arm.pin, "version": "0.10.0"}), runtime, r"memkernel 0\.5\.0rc1 is installed")


def test_a_changed_file_is_refused_by_its_record_hash(tmp_path: Path, base_venv: Path) -> None:
    arm, runtime = _runtime(tmp_path, base_venv)
    (_site_packages(Path(runtime.python).parents[1]) / "memkernel" / "__init__.py").write_text("x = 1\n")
    _refused(arm, runtime, r"memkernel/__init__\.py: differs from its RECORD hash")


def test_a_listed_file_that_is_missing_is_refused(tmp_path: Path, base_venv: Path) -> None:
    arm, runtime = _runtime(tmp_path, base_venv)
    (_site_packages(Path(runtime.python).parents[1]) / "memkernel" / "mcp" / "server.py").unlink()
    _refused(arm, runtime, r"memkernel/mcp/server\.py: listed but missing")


def test_an_unhashed_record_row_is_refused_unless_it_is_record_or_a_pycache_file(
    tmp_path: Path, base_venv: Path
) -> None:
    arm, runtime = _runtime(tmp_path, base_venv)
    site = _site_packages(Path(runtime.python).parents[1])
    (site / "memkernel" / "__pycache__").mkdir()
    _install_fake(site, "0.5.0rc1", PACKAGE, extra_rows=("memkernel/__pycache__/__init__.cpython-311.pyc,,",))
    runner.check_runtime_pin(arm, runtime)  # RECORD itself and a .pyc under __pycache__ may be unhashed
    (site / "memkernel" / "data.txt").write_text("data", encoding="utf-8")
    _install_fake(site, "0.5.0rc1", PACKAGE, extra_rows=("memkernel/data.txt,,",))
    _refused(arm, runtime, r"memkernel/data\.txt: listed without a hash")


def test_a_requirements_file_that_differs_from_its_pin_is_refused(tmp_path: Path, base_venv: Path) -> None:
    arm, runtime = _runtime(tmp_path, base_venv)
    (Path(runtime.python).parents[2] / "requirements" / "requirements.txt").write_text("other==2.0\n")
    _refused(arm, runtime, r"requirements\.txt is missing or differs from its pinned sha256")


def test_a_hook_script_that_differs_from_its_pin_is_refused(tmp_path: Path, base_venv: Path) -> None:
    arm, runtime = _runtime(tmp_path, base_venv)
    (runtime.hooks_dir / "pre-compact.py").write_text("# changed\n")
    _refused(arm, runtime, r"pre-compact\.py is missing or differs from its pinned sha256")


def test_a_hooks_folder_with_src_two_levels_up_is_refused(tmp_path: Path, base_venv: Path) -> None:
    arm, runtime = _runtime(tmp_path, base_venv)
    (runtime.hooks_dir / ".." / ".." / "src").mkdir()  # the hook scripts would put it first on sys.path
    _refused(arm, runtime, r"\.\./\.\./src exists")


def test_an_interpreter_outside_the_runtime_venv_is_refused_by_its_prefix(tmp_path: Path, base_venv: Path) -> None:
    """A link to the venv's interpreter from another folder resolves to a real Python, but its sys.prefix is not the
    venv the runtime names: the check compares the prefix, not the resolved path."""
    arm, runtime = _runtime(tmp_path, base_venv)
    elsewhere = tmp_path / "elsewhere" / "venv" / "bin"
    elsewhere.mkdir(parents=True)
    (elsewhere / "python").symlink_to(os.path.realpath(runtime.python))
    requirements = runner.PIN_REQUIREMENTS_DIR  # only the prefix differs from the real runtime
    shutil.copytree(Path(runtime.python).parents[2] / requirements, tmp_path / "elsewhere" / requirements)
    _refused(arm, replace(runtime, python=str(elsewhere / "python")), r"sys\.prefix is .*, not the runtime's venv")


def test_a_distribution_outside_the_venv_is_refused(tmp_path: Path, base_venv: Path) -> None:
    arm, runtime = _runtime(tmp_path, base_venv)
    site = _site_packages(Path(runtime.python).parents[1])
    shutil.rmtree(site / "memkernel")
    for info in site.glob("memkernel-*.dist-info"):
        shutil.rmtree(info)
    outside = tmp_path / "outside"
    _install_fake(outside, "0.5.0rc1", PACKAGE)
    (site / "outside.pth").write_text(str(outside) + "\n", encoding="utf-8")
    _refused(arm, runtime, r"the memkernel distribution is at .*outside, outside the venv")


def test_a_memkernel_package_imported_from_outside_the_distribution_is_refused(tmp_path: Path, base_venv: Path) -> None:
    arm, runtime = _runtime(tmp_path, base_venv)
    site = _site_packages(Path(runtime.python).parents[1])
    shutil.rmtree(site / "memkernel")
    _install_fake(site, "0.5.0rc1", {})  # the dist-info stays in the venv; its package does not
    outside = tmp_path / "outside"
    for rel, text in PACKAGE.items():
        (outside / rel).parent.mkdir(parents=True, exist_ok=True)
        (outside / rel).write_text(text, encoding="utf-8")
    (site / "outside.pth").write_text(str(outside) + "\n", encoding="utf-8")
    _refused(arm, runtime, r"a hook would import memkernel from .*outside")


def test_a_memkernel_package_planted_in_the_workspace_does_not_shadow_the_runtime(
    tmp_path: Path, base_venv: Path
) -> None:
    """The MCP server runs as ``python -I -m``: the working directory is not on sys.path, so the workspace's own
    memkernel never runs in place of the runtime's. Without ``-I`` it would."""
    arm, runtime = _runtime(tmp_path, base_venv)
    workspace = tmp_path / "workspace"
    for rel in PACKAGE:
        (workspace / rel).parent.mkdir(parents=True, exist_ok=True)
        (workspace / rel).write_text("print('SHADOW')\n" if rel.endswith("server.py") else "", encoding="utf-8")
    cfg = _cfg(tmp_path, runtimes={"mk05": runtime})
    server = runner._mcp_server(arm, cfg)
    assert server == {"command": runtime.python, "args": ["-I", "-m", runner.MCP_MODULE]}
    isolated = subprocess.run([server["command"], *server["args"]], cwd=workspace, capture_output=True, text=True)
    assert isolated.stdout.strip() == "DIST"
    plain = subprocess.run([runtime.python, "-m", runner.MCP_MODULE], cwd=workspace, capture_output=True, text=True)
    assert plain.stdout.strip() == "SHADOW"  # the control: what isolated mode prevents


# ── arms, settings and wiring ─────────────────────────────────


def _cfg(tmp_path: Path, phase: str = "demo", **overrides: Any) -> Any:
    values: dict[str, Any] = {
        "run_root": tmp_path / "runs",
        "run_id": phase,
        "phase": phase,
        "model": "stub",
        "code_sha": "c",
        "preregistration_sha256": "p" if phase == "measured" else None,
        "agent_cmd": (sys.executable, str(SUITE_DIR / "stub_agent.py")),
        "memkernel_cmd": "stub-memkernel",
        "memkernel_python": sys.executable,
        "tasks_root": SUITE_DIR / "fixtures" / "demo-tasks",
        "oracles_root": SUITE_DIR / "fixtures" / "demo-oracles",
        "timeout_s": 60.0,
        "hook_command_override": None,
    }
    values.update(overrides)
    return runner.RunConfig(**values)


def _arm_config(tmp_path: Path, name: str, **fields: Any) -> Path:
    arms = tmp_path / "arms"
    (arms / name).mkdir(parents=True, exist_ok=True)
    config = {
        "schema_version": 1,
        "arm": name,
        "persist": {"workspace": False, "transcripts": False, "store": True},
        "allowed_tools": ["Read"],
        "mcp": True,
        "hooks": ["SessionStart"],
        **fields,
    }
    (arms / name / "config.frozen.json").write_text(json.dumps(config), encoding="utf-8")
    return arms


def test_every_existing_arm_keeps_the_hash_its_published_receipts_record() -> None:
    recorded = {}
    for line in LC_CORRECT_RECEIPTS.read_text(encoding="utf-8").splitlines():
        receipt = json.loads(line)
        recorded[receipt["arm"]] = receipt["arm_config_sha256"]
    assert len(recorded) == 6
    for arm, digest in recorded.items():
        assert runner.load_arm(arm).config_sha256 == digest, arm


def test_session_end_is_wired_from_its_template() -> None:
    assert runner.HOOK_SCRIPTS["SessionEnd"] == "session-end.py"
    assert (REPO_ROOT / "templates" / "hooks" / "session-end.py").is_file()


@pytest.mark.parametrize("key", runner.RESERVED_ENV_KEYS)
def test_an_arm_may_not_set_a_reserved_setting(tmp_path: Path, key: str) -> None:
    arms = _arm_config(tmp_path, "a", env={key: "1"})
    with pytest.raises(ValueError, match=f"env may not set {key}: the harness sets it"):
        runner.load_arm("a", arms)


@pytest.mark.parametrize(
    ("env", "match"),
    [
        ({"MEMKERNEL_TOP_K": "1"}, "env may set only MEMKERNEL_RECALL_LOG, MEMKERNEL_CAPTURE, not MEMKERNEL_TOP_K"),
        ({"PYTHONPATH": "/x"}, "not PYTHONPATH"),
        ({"MEMKERNEL_RECALL_LOG": "true"}, r"must be \"0\" or \"1\", not 'true'"),
        ([], "env must be an object"),
    ],
)
def test_an_arm_may_set_only_the_experiment_settings(tmp_path: Path, env: Any, match: str) -> None:
    arms = _arm_config(tmp_path, "a", env=env)
    with pytest.raises(ValueError, match=match):
        runner.load_arm("a", arms)


def test_a_production_arm_on_a_named_runtime_needs_a_complete_pin(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="needs a pin with version, source, requirements and hooks"):
        runner.load_arm("a", _arm_config(tmp_path, "a", runtime="rt"))
    pin = json.loads((MK05_DIR / "config.frozen.json").read_text())["pin"]
    with pytest.raises(ValueError, match="pin source must be a wheel"):
        runner.load_arm("b", _arm_config(tmp_path, "b", runtime="rt", pin={**pin, "source": {"kind": "url"}}))
    with pytest.raises(ValueError, match="only a production arm on a named runtime carries a pin"):
        runner.load_arm("c", _arm_config(tmp_path, "c", pin=pin))


def test_a_test_only_arm_among_the_production_arms_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arms = _arm_config(tmp_path, "t", test_only=True, runtime="standin")
    monkeypatch.setattr(runner, "ARMS_DIR", arms)
    with pytest.raises(ValueError, match="a test-only arm is not a production arm"):
        runner.load_arm("t", arms)


def test_a_named_runtime_wires_its_interpreter_in_isolated_mode_and_the_arm_settings(tmp_path: Path) -> None:
    standin = runner.load_arm(STANDIN, STANDIN_ARMS)
    assert standin.test_only and standin.runtime == "standin" and standin.pin is None
    assert dict(standin.env) == {"MEMKERNEL_RECALL_LOG": "1", "MEMKERNEL_CAPTURE": "0"}
    assert "SessionEnd" in standin.hooks
    runtime = runner.Runtime(name="standin", python="/opt/rt-b/venv/bin/python", hooks_dir=Path("/opt/rt-b/hooks"))
    cfg = _cfg(tmp_path, runtimes={"standin": runtime})
    session = tmp_path / "s0"
    dirs = runner.SessionDirs(
        root=session,
        workspace=session / "workspace",
        home=session / "home",
        config=session / "config",
        memory_dir=None,
        store=session / "store",
        namespace="primary",
    )
    for path in (dirs.workspace, dirs.home, dirs.config):
        path.mkdir(parents=True)
    runner._write_wiring(standin, dirs, "chain", cfg, tmp_path / "ledger.jsonl")
    server = json.loads((session / "mcp.json").read_text())["mcpServers"]["memkernel"]
    assert server["command"] == runtime.python and server["args"] == ["-I", "-m", runner.MCP_MODULE]
    assert server["env"]["MEMKERNEL_RECALL_LOG"] == "1" and server["env"]["MEMKERNEL_CAPTURE"] == "0"
    hooks = json.loads((session / "settings.json").read_text())["hooks"]
    assert set(hooks) == {"SessionStart", "PreCompact", "PostCompact", "SessionEnd"}
    command = hooks["SessionEnd"][0]["hooks"][0]["command"]
    assert shlex.split(command)[-3:] == [runtime.python, "-I", "/opt/rt-b/hooks/session-end.py"]
    env = runner._session_env(standin, dirs, "chain", cfg)
    assert env["MEMKERNEL_RECALL_LOG"] == "1"


def test_one_run_wires_each_arm_to_its_own_runtime_in_isolated_mode(tmp_path: Path) -> None:
    """One run configuration with both runtimes and both arms: each arm's mcp.json and hook settings use its own
    interpreter and hooks folder, each with -I. The stub chain itself comes with schema 4 (PR 2)."""
    arms = tmp_path / "arms"
    shutil.copytree(MK05_DIR, arms / MK05)
    shutil.copytree(STANDIN_ARMS / STANDIN, arms / STANDIN)
    runtimes = {
        "mk05": runner.Runtime("mk05", "/opt/rt-a/venv/bin/python", Path("/opt/rt-a/hooks")),
        "standin": runner.Runtime("standin", "/opt/rt-b/venv/bin/python", Path("/opt/rt-b/hooks")),
    }
    cfg = _cfg(tmp_path, runtimes=runtimes)
    for name, runtime in ((MK05, runtimes["mk05"]), (STANDIN, runtimes["standin"])):
        arm = runner.load_arm(name, arms)
        session = tmp_path / name / "s0"
        dirs = runner.SessionDirs(
            root=session,
            workspace=session / "workspace",
            home=session / "home",
            config=session / "config",
            memory_dir=None,
            store=session / "store",
            namespace="primary",
        )
        for path in (dirs.workspace, dirs.home, dirs.config):
            path.mkdir(parents=True)
        runner._write_wiring(arm, dirs, f"chain-{name}", cfg, tmp_path / f"{name}-ledger.jsonl")
        server = json.loads((session / "mcp.json").read_text())["mcpServers"]["memkernel"]
        assert server["command"] == runtime.python and server["args"] == ["-I", "-m", runner.MCP_MODULE], name
        hooks = json.loads((session / "settings.json").read_text())["hooks"]
        assert set(hooks) == set(arm.hooks), name
        for event, groups in hooks.items():
            command = shlex.split(groups[0]["hooks"][0]["command"])
            expected = [runtime.python, "-I", str(runtime.hooks_dir / runner.HOOK_SCRIPTS[event])]
            assert command[-3:] == expected, (name, event)


def test_an_arm_whose_runtime_was_not_given_is_refused_before_anything_runs(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="pass --runtime standin=PYTHON,HOOKS_DIR"):
        runner.run(_cfg(tmp_path), ["demo-retain"], [STANDIN], runs=1, arms_dir=STANDIN_ARMS)
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize(("name", "fields"), [("unlisted", {}), ("unlisted_test", {"test_only": True, "runtime": "t"})])
def test_an_arm_the_receipt_schema_does_not_list_is_refused_before_anything_is_created(
    tmp_path: Path, name: str, fields: dict[str, Any]
) -> None:
    """Such an arm could run but never write a valid receipt: a production arm must be in schema 4's arm list, a
    test-only arm in its testArms."""
    arms = _arm_config(tmp_path, name, **fields)
    runtimes = {"t": runner.Runtime("t", sys.executable, REPO_ROOT / "templates" / "hooks")}
    with pytest.raises(SystemExit, match=f"{name}: not in the receipt schema"):
        runner.run(_cfg(tmp_path, runtimes=runtimes), ["demo-retain"], [name], runs=1, arms_dir=arms)
    assert not (tmp_path / "runs").exists()


def test_schema_4_lists_the_new_arms_so_the_guard_lets_them_through() -> None:
    schema = load("records").load_schema()
    assert {MK05, "memkernel_fixed", "informed_rot"} <= set(schema["properties"]["arm"]["enum"])
    assert schema["testArms"] == [STANDIN] and STANDIN not in schema["properties"]["arm"]["enum"]


@pytest.mark.parametrize(
    ("value", "match"),
    [
        ("mk05", "expected NAME=PYTHON,HOOKS_DIR"),
        ("mk05=/p", "expected NAME=PYTHON,HOOKS_DIR"),
        ("current=/p,/h", "is the run's own memkernel"),
    ],
)
def test_a_malformed_runtime_flag_is_refused(value: str, match: str) -> None:
    with pytest.raises(SystemExit, match=match):
        runner._parse_runtimes([value])


def test_the_runtime_flag_names_an_interpreter_and_a_hooks_folder() -> None:
    runtimes = runner._parse_runtimes(["mk05=/opt/rt-a/venv/bin/python,/opt/rt-a/hooks"])
    assert runtimes == {"mk05": runner.Runtime("mk05", "/opt/rt-a/venv/bin/python", Path("/opt/rt-a/hooks"))}


# ── the 0.5 arm and its committed pin ─────────────────────────


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, check=True).stdout


def test_memkernel_05_is_the_frozen_memkernel_arm_on_its_own_runtime() -> None:
    mk05, memkernel = runner.load_arm(MK05), runner.load_arm("memkernel")
    assert mk05.runtime == "mk05" and not mk05.test_only and MK05 in runner.RUNTIME_ARM_NAMES
    assert mk05.instruction == memkernel.instruction and mk05.allowed_tools == memkernel.allowed_tools
    assert mk05.hooks == ("SessionStart", "PreCompact", "PostCompact") and mk05.persist_store
    assert MK05 not in runner.ARM_NAMES  # the demo has no 0.5 runtime


def test_memkernel_05_pins_the_0_5_commit_and_the_committed_requirements() -> None:
    """Recomputed from the commit itself: CI jobs that run this check out the full history (fetch-depth: 0)."""
    pin = runner.load_arm(MK05).pin
    assert pin["version"] == "0.5.0rc1"
    source = pin["source"]
    assert source["kind"] == "source_archive" and source["commit"] == MK05_COMMIT
    assert _git("rev-parse", "641a508").decode().strip() == MK05_COMMIT
    assert hashlib.sha256(_git("archive", "--format=tar", MK05_COMMIT)).hexdigest() == source["archive_sha256"]
    assert hashlib.sha256(_git("show", f"{MK05_COMMIT}:poetry.lock")).hexdigest() == source["lock_sha256"]
    assert pin["hooks"]["ref"] == MK05_COMMIT
    for script, digest in pin["hooks"]["files"].items():
        assert hashlib.sha256(_git("show", f"{MK05_COMMIT}:templates/hooks/{script}")).hexdigest() == digest, script
    for name, digest in pin["requirements"].items():
        assert hashlib.sha256((MK05_DIR / name).read_bytes()).hexdigest() == digest, name


def test_the_0_5_requirements_leave_torch_to_its_own_cpu_file() -> None:
    lines = [line for line in (MK05_DIR / "requirements.txt").read_text().splitlines() if line[:1].isalpha()]
    assert lines and not [line for line in lines if line.split("==")[0] in ("torch", "triton")]
    assert not [line for line in lines if line.startswith(("nvidia-", "cuda-"))]
    entries = [e for e in re.split(r"\n(?=\S)", (MK05_DIR / "requirements.txt").read_text()) if e[:1].isalpha()]
    assert len(entries) == len(lines) and all("--hash=sha256:" in entry for entry in entries)
    torch = (MK05_DIR / "requirements-torch-cpu.txt").read_text()
    assert "torch==2.14.1 " in torch and torch.count("--hash=sha256:") == 2
    lock = _git("show", f"{MK05_COMMIT}:poetry.lock").decode()
    assert '[[package]]\nname = "torch"\nversion = "2.14.1"' in lock


# ── confinement: the test-only arm is reachable from the test suite only ─


def test_no_command_offers_an_arms_folder_or_a_test_option() -> None:
    parser = runner.build_parser()
    subparsers = next(a for a in parser._actions if a.dest == "command").choices  # noqa: SLF001
    for name, sub in subparsers.items():
        options = [opt for action in sub._actions for opt in action.option_strings]  # noqa: SLF001
        assert not [opt for opt in options if "dir" in opt and "arm" in opt], name
        assert not [opt for opt in options if "test" in opt], name
        assert "arms_dir" not in sub.format_help() and "arms-dir" not in sub.format_help(), name
    assert "test" not in (runner.CALIBRATION_PHASE, runner.MEASURED_PHASE)


def test_the_cli_refuses_the_test_only_arm_by_name() -> None:
    with pytest.raises(SystemExit) as raised:
        runner.main(["run", "--task", "demo-retain", "--arm", STANDIN, "--run-root", "/tmp/x", "--run-id", "r",
                     "--phase", "calibration", "--model", "m", "--code-sha", "c", "--memkernel-cmd", "m",
                     "--memkernel-python", "p"])  # fmt: skip
    assert raised.value.code == 2  # argparse: not a choice


@pytest.mark.parametrize("variable", ["ARMS_DIR", "LC_ARMS_DIR", "LIFECYCLE_ARMS_DIR", "LC_TEST_ARMS"])
def test_no_environment_variable_reaches_the_arms_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    monkeypatch.setenv(variable, str(STANDIN_ARMS))
    with pytest.raises(FileNotFoundError):
        runner.run(_cfg(tmp_path), ["demo-retain"], [STANDIN], runs=1)


def _paid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "_inside_checkout", lambda path: False)
    monkeypatch.setattr(runner, "require_isolated_image", lambda cfg: None)
    monkeypatch.setattr(runner, "require_agent_command", lambda cfg, what: None)
    monkeypatch.setattr(runner, "require_agent_identity", lambda cfg: None)


@pytest.mark.parametrize("phase", ["calibration", "measured"])
def test_a_test_only_arm_never_runs_in_a_paid_phase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    _paid(monkeypatch)
    runtime = runner.Runtime("standin", sys.executable, REPO_ROOT / "templates" / "hooks")
    cfg = _cfg(tmp_path, phase, runtimes={"standin": runtime})
    with pytest.raises(SystemExit, match="is a test-only arm; it never runs"):
        runner.run(cfg, ["demo-retain"], [STANDIN], runs=1, arms_dir=STANDIN_ARMS)


def test_a_production_arm_loaded_through_the_arms_folder_still_gets_its_pin_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _paid(monkeypatch)
    arms = tmp_path / "arms"
    shutil.copytree(MK05_DIR, arms / MK05)
    checked: list[str] = []
    real = runner.check_runtime_pin

    def spy(arm: Any, runtime: Any) -> None:
        checked.append(arm.name)
        real(arm, runtime)

    monkeypatch.setattr(runner, "check_runtime_pin", spy)
    runtime = runner.Runtime("mk05", str(tmp_path / "no-venv" / "bin" / "python"), tmp_path / "no-hooks")
    cfg = _cfg(tmp_path, "measured", runtimes={"mk05": runtime})
    with pytest.raises(SystemExit, match="does not match its pin|could not report its memkernel"):
        runner.run(cfg, ["demo-retain"], [MK05], runs=1, arms_dir=arms)
    assert checked == [MK05]
    assert not (tmp_path / "runs").exists()
