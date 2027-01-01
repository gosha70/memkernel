---
feature_id: memkernel-0-20-context-rescue-evidence
spec_mode: full
status: draft
date: 2026-12-20
collaboration_mode: single
origin:
  issue: gosha70/memkernel#170
  urls:
    - https://github.com/gosha70/memkernel/issues/170
    - https://github.com/gosha70/memkernel/issues/59
  transcripts:
    - specs/memkernel-0-20-context-rescue-evidence/origin/2026-12-19-issue-170.md
  origin_claim: |
    #170, #59's Phase 4: new lifecycle-suite tasks and a `memkernel_fixed` arm (memkernel 0.10.0, the released
    package, with its hook templates; the owner, 2026-11-27), measuring the rescue and each of #59's five
    context-rot effects, in a new measured run with its own calibration and preregistration. The arm runs beside the
    0.5 memkernel arm's configuration, so the rescue is measured as a difference. Also hook time and injected tokens
    per block, and the repetition left after Phase 1. One preregistration covers all five effects; the calibration
    decides which effects' tasks are measured. Tasks, arms, endpoints, model, run counts, prices and spend limit are
    approved by the owner before any paid run. This plan covers D6 step 2 only: the no-spend harness build.
---

# Plan: the no-spend harness build for #170 (D6 step 2)

Status: **draft, 2026-12-20, seventh revision; brought in line with tasks.md on 2026-12-22.** Built in #202, #203, #204 and #206 (US1–US4); the 0.5 runtime's folder is neutral (`/opt/rt-a`), and the 0.10 runtime's is open until its arm is added (tasks.md, US1). The spec is `spec.md`
(its decisions D1–D10 are recorded there, with D10's amendment (d) in PR #199). The owner decided P1–P5 and approved
G1's pricing method on 2026-12-20 (below); G1 approves the method only, not prices, an allowance, a limit or any paid
run. This plan covers D6 step 2 only: the harness changes, tested with the stub agent and
with real stores. It writes no real task chains (the pilot's chains are D6 step 3), builds no image, and spends
nothing.

## Scope

In: per-arm runtimes and their pins, the production `memkernel_05` arm and a test-only stand-in for
`memkernel_fixed` (FR-001, FR-002), the rot task model with its variants and exclusion rules (FR-003), seeding
(FR-003a), hook time and tokens (FR-004), repetition (FR-005), qualification (FR-006), estimate and report (FR-008),
and the stub-agent support that SC-1 to SC-4 need.

Out: the production `memkernel_fixed` arm (it is added with the frozen 0.10.0 wheel, P1 as amended by spec D11), real task chains, the image,
the pilot, the calibration, the preregistration and the measured run; any change to memkernel's own code or
settings; any change to the published runs' receipts or reports.

## Findings that shape the build (checked on `main` at `1b7223f`)

- **The runner has one memkernel per run.** `RunConfig` holds one `memkernel_cmd`, one `memkernel_python` and one
  `hooks_dir`, and `_write_wiring` builds every arm's MCP server and hooks from them (`runner.py:303-328`,
  `:409-448`). Two versions in one run need a runtime per arm.
- **`HOOK_SCRIPTS` has no `SessionEnd`** (`runner.py:69-73`), so no arm can wire it today.
- **`memkernel_ops.py` imports current-only names** (`WITHDRAWN_DEPRECATED`, the 0.7 importer), so it cannot run
  under 0.5's interpreter. 0.5 does have `retain(content, type, ..., importance, tags, supersedes)`, `forget`,
  `list_memories`, `WikiExporter` and `WikiImporter.import_pages` (`641a508`), so a helper limited to those works with
  both versions.
- **Receipts are written at schema 3, and the reader also accepts schema 2 for calibration only**
  (`records.py:24-26`, `calibration_only_schema`, `validate_report_receipt`). The 0.5 calibration's committed receipts
  (`calibration/receipts-20261024T033046Z.jsonl`) are schema 2; the 0.5 and lc-correct measured runs, and the
  lc-correct calibration, are schema 3. FR-004's new fields need schema 4, and the reader must keep both older paths.
- **The MCP command is independent of the interpreter.** `--memkernel-cmd` and `--memkernel-python` are separate
  flags (`runner.py:1974`, `calibration/run.sh:170`). Both versions can run the server as
  `python -m memkernel.mcp.server` (`if __name__ == "__main__"` in `mcp/server.py`, at `641a508` and on `main`), so the
  command can be derived from the checked interpreter. Plain `python -m` puts the working directory first on
  `sys.path`, so a `memkernel` package in the workspace would shadow the installed one; isolated mode (`-I`) does not.
- **A seeded record's id and its exported page are not known before seeding.** Both versions make `ref_id` with
  `uuid4` (`services.py`), and the exporter writes the id and the current date into the page (`sources`,
  `last_reviewed`, `wiki/sync.py`).
- **The hooks can load a checkout instead of the installed package.** Every hook script, at `641a508` and on `main`,
  puts `../../src` (relative to itself) first on `sys.path` when that directory exists (`templates/hooks/*.py`), and
  isolated mode does not stop an explicit `sys.path.insert`.
- **The current image pins CPU torch by version only.** It drops torch, triton and the CUDA packages from the
  exported requirements and installs `torch==<version>` from the PyTorch CPU index without a hash
  (`calibration/Dockerfile`). `641a508`'s lock pins torch 2.14.1 and 18 `nvidia-*` packages.
- **lc-correct scores chains over valid pairs.** `chain_verdicts` (`report.py:500`) compares an arm with the control
  over a chain's valid pairs (same chain and run, both trials scored): it wins the chain when it passes more often,
  loses when less often, and ties otherwise.
- **Helpers already run as the grader.** `_as_grader` runs a helper as the image's unprivileged grader, `_helpers_own`
  hands it the roots it needs, kills its surviving processes afterwards and hands the roots back, and each call has
  `HELPER_TIMEOUT_S` (300 s) (`runner.py:334-367`, `:469-495`).
- **Experiment settings and harness settings share the `MEMKERNEL_` prefix.** `_memkernel_env` sets the project id,
  storage paths, wiki paths and mode (`runner.py:386-406`); memkernel also reads `MEMKERNEL_RUN_ID`, `_AGENT_ID` and
  `_TASK_ID` for correlation. An arm must not be able to set any of those.
- **Only SessionStart's output reaches the model** (README, the hooks table): Claude Code discards PreCompact's,
  PostCompact's and SessionEnd's stdout. So FR-004's tokens are counted for SessionStart blocks; the other hooks get
  time and characters, and tokens as "not applicable" (D10 (d), accepted by the owner on 2026-12-20).
- **The pilot and the calibration need no 0.10.0.** FR-006's three conditions run the informed reference and
  `memkernel_05` only; only the measured run needs 0.10.0.
- **The `informed` arm is frozen to lc-correct** (`groups: ["lc-correct"]`); editing it would change its
  `arm_config_sha256`, which the lc-correct receipts record. The rot groups need their own informed arm.
- **`estimate.py` prices by a method the owner approved per task set** (lc-correct: 0.5's measured `lc-wiki` chains
  as the proxy, `CORRECT_COST_GROUP` and `CORRECT_COST_PROXY`). No receipts exist yet for any rot group, so no
  estimator could be built for them until G1 named the method (approved on 2026-12-20, below).

## Design

### 1. Runtimes, pins and arms (FR-001, FR-002; PR 1)

- `RunConfig` gains `runtimes: dict[str, Runtime]`. A named `Runtime` is a Python interpreter and a hooks directory
  only, installed under a neutral folder name (for example `/opt/rt-a`, `/opt/rt-b`) that names neither the version
  nor the arm, since its paths appear in `mcp.json` and the settings. Everything it runs uses that interpreter in
  isolated mode: the MCP server as
  `[python, "-I", "-m", "memkernel.mcp.server"]`, each hook as `[python, "-I", <hook script>]`, and `seed_ops.py` as
  `[python, "-I", <script>]`. Isolated mode leaves the working directory, the script's directory, `PYTHONPATH` and the
  user site out of `sys.path`, so neither a substituted executable nor a `memkernel` package in the workspace can run
  in place of the checked installation (a test plants one). The existing `--memkernel-cmd` and `--memkernel-python`
  stay as the `current` runtime, so every existing arm behaves as before, with unchanged `arm_config_sha256` (a test
  pins them).
- An arm's config may name a `runtime` (default `current`) and an `env` block limited to **experiment-owned keys**:
  `MEMKERNEL_RECALL_LOG` and `MEMKERNEL_CAPTURE`, each `"0"` or `"1"`. Every other key is refused when the arm loads.
  Reserved to the harness, and set only by it: `MEMKERNEL_PROJECT_ID`, `MEMKERNEL_CHROMA_PERSIST_PATH`,
  `MEMKERNEL_STATE_DIR`, `MEMKERNEL_PROJECT_ROOT`, `MEMKERNEL_WIKI_DIR`, `MEMKERNEL_WIKI_MODE`,
  `MEMKERNEL_WIKI_PROPOSALS_DIR`, `MEMKERNEL_RUN_ID`, `MEMKERNEL_AGENT_ID`, `MEMKERNEL_TASK_ID`, `HOME`,
  `CLAUDE_CONFIG_DIR`, `HF_HOME` and `HF_HUB_OFFLINE`. `_write_wiring`, `_session_env`, the hooks and the helpers take
  the arm's runtime.
- `HOOK_SCRIPTS` gains `SessionEnd: session-end.py`.
- **Pins, checked at installation and again at preflight.** A production arm that names a runtime other than
  `current` carries a `pin` block with these fields; the arm is immutable once committed, so the pin is too:
  - `version`: the memkernel version the distribution reports;
  - `source`: either `{"kind": "wheel", "sha256": ...}`, or `{"kind": "source_archive", "commit": ...,
    "archive_sha256": ..., "lock_sha256": ...}` (the archive of that commit's tree, and that commit's `poetry.lock`);
  - `requirements`: the committed, hashed requirements files the runtime is installed from, each with its sha256;
  - `hooks`: the tag or commit the hook scripts come from, and each script's sha256.

  Any mismatch refuses the run.
  - *Installation (the image PR, P3):* the runtime's venv is installed with `pip install --require-hashes` from those
    files, and memkernel itself as the pinned wheel or the pinned source archive. The build refuses if a file's sha256
    is not its pin's, or the archive's is not `archive_sha256`. The image keeps the files beside the venv.
  - *The 0.5 requirements are committed* with the arm (PR 1), exported from `641a508`'s `poetry.lock` (whose sha256 is
    `lock_sha256`) with every distribution's hashes, without torch, triton and the `nvidia-*` and `cuda-*` packages, as
    the current image does. **CPU torch** is pinned in its own committed file: `torch==2.14.1` (the lock's version)
    with the sha256 of the PyTorch CPU index's CPython 3.11 wheel for each platform that installs it (Linux x86_64 for
    CI, Linux aarch64 for the VM image; both use Python 3.11), installed from that index in its own `pip install --require-hashes` call, so no other
    torch build can be installed.
  - *Preflight (before a paid phase's first session, as `check_library_pin` checks wiki-studio):* the interpreter,
    run with `-I`, reports a `sys.prefix` equal to the runtime's venv, and `importlib.metadata` reports `version` for a
    distribution whose location is inside that venv (a venv's interpreter can resolve to the base Python, so the
    resolved interpreter path is not compared); each kept requirements file's sha256 matches `requirements`; each hook
    script's sha256 matches `hooks`. **Hooks load the installed memkernel:** a pinned runtime's hooks directory is
    refused if `../../src` exists beside it, and preflight imports memkernel as a hook does (the runtime's interpreter,
    `-I`, from the hooks directory) and checks that `memkernel.__file__` is inside the distribution's location. **`RECORD`:** every row that has a hash must match it; a row without a hash is
    allowed only for `RECORD` itself and for `.pyc` files under `__pycache__/`, which installers may list unhashed;
    any other unhashed row refuses, and so does a listed file that is missing.
- **`arms/memkernel_05/` (production, immutable once committed):** the frozen `memkernel` arm's instruction and tools,
  `runtime: mk05`, the three hooks, and its pin: `version` `0.5.0rc1`; `source` a source archive of `641a508` with
  `archive_sha256` and `lock_sha256`; `requirements` (the 0.5 file and the CPU torch file); `hooks` at `641a508` with
  its three scripts' sha256. The hashes are computed in PR 1 from the commit itself, and a test recomputes them; every
  CI job that runs that test checks out the full history (`fetch-depth: 0`), so `641a508` is present.
- **No production `memkernel_fixed` yet (P1).** A test-only stand-in, `tests/fixtures/lc-rot/arms/memkernel_fixed_standin/`,
  runs the current checkout with the four hooks, the recall log on and capture off. It is marked `test_only`. It is
  reachable only from the test suite, through an internal keyword parameter of the runner's functions, the arms
  folder. No CLI command, flag, phase or environment variable sets it: `runner.py run`, `demo` and every other command
  load arms from `eval/lifecycle-suite/arms/` only and refuse a `test_only` arm, and a paid phase refuses one however
  it was loaded; there is no `test` phase. Confinement tests: the parameter appears in no command's argument parser or
  `--help`; no environment variable reaches it; a `test_only` arm or an out-of-tree arm is refused through every CLI
  path; and a production arm loaded through the arms folder still gets the pin checks. (The second internal
  parameter, the test schedule, comes with the slots in §3.) The production `arms/memkernel_fixed/` is added in its
  own PR after the freeze (spec D11, 2026-12-30), with the frozen wheel's sha256 and the freeze commit's hook hashes;
  it is not waiting for 0.10.0 to be published, which now comes after the report.
- **The schema guard, until PR 2.** Schema 3 lists neither `memkernel_05` nor the stand-in, so neither could write a
  valid receipt. `run` refuses any arm the receipt schema does not list, after the paid-phase and pin checks and
  before anything is created. PR 2 removes the guard for each arm schema 4 lists (§2).
- `runner.py run` gains `--runtime NAME=PYTHON,HOOKS_DIR` (repeatable), so the image can name the `mk05`
  interpreter; there is no command part, it selects interpreters for production arms only, and a paid phase still
  checks each arm's pin.
- **The 0.5 CI job (P2):** a dedicated job, on Python 3.11 with the full history checked out, installs `641a508`
  into a venv from the committed 0.5 requirements file and CPU torch file with `install_runtime_mk05.sh`, and runs an
  exact smoke test, with no receipts: the install's hash checks, the interpreter reports `0.5.0rc1`,
  `memkernel_05`'s pin check passes, 0.5's MCP server started as the runner starts it (`-I -m memkernel.mcp.server`)
  completes an MCP `initialize`, and 0.5's `session-start.py` runs with `-I` from the runtime's hooks folder on an
  empty store. The venv and the embedding model are cached between runs, and the job logs its peak disk use. The
  default test job is unchanged. (The stub chain with `memkernel_05` and the stand-in side by side is PR 2's, §2.)

### 2. Hook telemetry, schema 4, tokens and repetition (FR-004, FR-005; PR 2)

- `hook_ledger.py` records `duration_ms` and `stdout_chars` for each hook run.
- The runner reads SessionStart's `hook_started` and `hook_response` events from `stream.jsonl` (harness timestamps)
  and records, per SessionStart, `duration_ms`, `stdout_chars`, its `source` and `"from": "stream"`; the other hooks'
  entries come from the ledger with `"from": "ledger"`. It saves each SessionStart stdout beside the receipts.
- **Schema 4:** the receipt's `hooks` entries gain those fields, and receipts gain `slot`, `exclusion`,
  `seed_intention_sha256`, `seed_realized_sha256` and `repetition`, and allow `stage` `seed` for a pre-session
  failure receipt (§3). The runner writes schema 4 only. The reader's acceptance is a fixed matrix,
  and the v2 and v3 schemas are frozen as files that never change:

  | Version | Phases | Groups |
  |---|---|---|
  | 2 | calibration only | the 0.5 groups (as today) |
  | 3 | any | the 0.5 groups and lc-correct |
  | 4 | any | every group; required for the rot groups |

  Tests validate every committed receipts file at its version, and regenerate the published 0.5 and lc-correct
  reports and the lc-correct calibration's `calibrated.json` byte for byte.
- **The new arms in schema 4.** Schema 4 lists the new arms, and PR 1's schema guard is removed for each arm it lists.
  PR 2 also decides, and tests, how the test-only stand-in's receipts validate without any real run accepting them.
- **The stub chain side by side (moved from PR 1):** one stub chain with `memkernel_05` and the stand-in, each on its
  own runtime with its real hooks, in the 0.5 CI job, its receipts valid under schema 4.
- **Tokens:** a post-run script, `count_tokens.py`, counts the saved SessionStart blocks with the Messages API's
  `count_tokens` endpoint for the run's model, over plain HTTPS (no new dependency). It needs the API key, so it runs
  only with the owner's go; tests use a fake transport.
- **Repetition:** an arm with the recall log on gets an opaque `MEMKERNEL_RUN_ID` (random, one per session) in each
  session's `mcp.json` env, and the harness keeps the mapping from that id to the chain and session in the chain's
  own folder, which the agent cannot read; the hooks already log the Claude session id. A test checks that nothing
  the agent can read (its workspace, home, configuration, `mcp.json` and the settings, including every path in them,
  the instruction and the environment) names the task, the arm, the variant or the runtime's version. After each session the runner copies the recall log
  out of the chain's state directory into the session's folder, and `repetition.py` counts, per session, the
  `ref_id`s shown more than once, by block, split before and after the stream's `compact_boundary` (compared by
  `time`). MCP lines are matched by `run_id`; lines without one are counted apart. The counts go into the receipt;
  the log stays in the run folder, since it holds query text, and a test fails if any `recall.jsonl` is under
  `eval/lifecycle-suite/results/`.

### 3. Task conditions, variants, seeding, exclusions and qualification (FR-003, FR-003a, FR-006; PR 3)

- **Task model.** Four groups, `lc-rot-compact`, `lc-rot-distractor`, `lc-rot-repetition` and `lc-rot-dilution`, plus
  D9's `lc-rot-resume` (descriptive). A rot task's `task.json` adds:
  - `rot`: the effect, the code change the spec names, and the mechanism, as text the report quotes;
  - `variants.effect_removed`: the overrides for the effect-removed condition, applied by the runner: drop a step
    (the compaction), merge steps into one (no resume), or, for the distractor group, seed, export and import as
    usual and then delete the source memory, so the page's rule is the only one in the store;
  - `seed`: the records and pages to seed before session 0;
  - `reference`: the brief the informed reference receives;
  - `exclusion`: the group's rule, `non_checkpoint_fact` (with the fact's pattern) or `seed_record_gone` (with the
    seeded record's key).
- **The test schedule (moved from PR 1).** A second internal keyword parameter of the runner's functions, beside the
  arms folder, replaces the phase's slot table (below) for one call from the test suite. No CLI command, flag, phase or
  environment variable sets it. Confinement tests: it appears in no argument parser or `--help`; no environment
  variable reaches it; and a test schedule naming production arms still gets the pin checks.
- **Slots.** A run is scheduled as explicit `(arm, variant)` slots, not as arms plus a global variant. The variants
  are `with_effect` (the task as written) and `effect_removed` (its overrides). `runner.py run` takes
  `--slot ARM:VARIANT` (repeatable); the chain id carries the slot (`<task>.<arm>.<variant>.r<n>`), and so does the
  receipt (`slot`). The allowed slots are fixed per phase and group, and any other slot is refused (only the internal
  test schedule above can replace this table, from the test suite):

  | Phase | Measured rot groups | D9 `lc-rot-resume` |
  |---|---|---|
  | calibration (and the pilot) | `informed_rot:with_effect`, `memkernel_05:with_effect`, `memkernel_05:effect_removed` | `informed_rot:with_effect`, `memkernel_05:with_effect` |
  | measured | `memkernel_fixed:with_effect`, `memkernel_05:with_effect`, `bare:with_effect`, `claude_md:with_effect` | the same four |

  **Effect present:** an `lc-rot-compact:with_effect` trial is invalid unless session 0 recorded a compaction (its
  stream's `compact_boundary`), as `lc-compact` already requires. An `lc-rot-repetition:with_effect` trial, for every
  arm, is valid only if a step after the session's first and before its evaluation step has an `init` event with the
  same session id as the first step's: Claude Code's own record, which also catches a resume that silently started a
  new session. An arm that wires SessionStart must also show a SessionStart with `source: resume` before the evaluation
  step. (The owner's rule, 2026-12-22: arms without hooks report no SessionStart, so a SessionStart alone could not
  decide it for them.)

  **Completeness:** `qualify.py` and `report.py` refuse a phase's receipts unless every `(chain, slot, run)` the
  phase's schedule names is present exactly once, as either all of its session receipts, each recorded once, or one
  pre-session failure receipt and no session receipt (below).
- `arms/informed_rot/` is `bare` plus the task's `reference` brief, calibration only, for the rot groups; lc-correct's
  `informed` is not touched (hash test).
- **Seeding.** A new helper, `seed_ops.py`, uses only the API both versions share and runs with the arm's runtime
  interpreter, outside the agent's sessions, **as the grader**, like `memkernel_ops.py`: through `_as_grader`, inside
  `_helpers_own` for the store, its state directory and the workspace wiki, with `HELPER_TIMEOUT_S` per call; surviving
  grader processes are killed and the roots handed back to the harness even when a call fails. Its commands:
  - `seed`: retain the task's records (content, type, importance, tags), returning their `ref_id`s by key;
  - `page`: export a seeded record to a wiki page and replace the old rule with the task's corrected rule
    everywhere it appears: the title, the heading, the body, the slug and file name, the index line and `log.md` (the
    frontmatter that links the page to its source stays as exported: `memkernel_ref` and `memory_type` at
    `641a508`; on the current code also `memkernel_sha256` and `memkernel_hash_scheme`, which #164's link checks),
    and import it. On a runtime with governed import, the page is first approved with the governed arms' pinned
    wiki-studio CLI, as their curator does; `mk05` imports page files without governance. After the import, the
    export's proposal archives are removed from the workspace, and the approval record is kept;
  - `probe`: report each seeded record's state (live, superseded, withdrawn, missing) with its content hash, each
    seeded page's sha256, and whether a live memory other than a checkpoint matches a pattern.

  **Two seed manifests,** both written by the harness into the chain's own folder, outside every root the grader is
  handed:
  1. **The intention manifest,** written before seeding and never changed: each record's key, type, importance, tags
     and content sha256, and for each page its source record's key and the sha256 of its intended decision text.
  2. **The realized manifest,** written after seeding from the helpers' output: each record's returned `ref_id`, and
     each page's path and final file sha256 (which includes the generated id and date). For the distractor's
     `effect_removed`, both manifests say the source memory is deleted, and `probe` must find it missing.

  Before session 0 the harness runs `probe` and checks it against both: every record live with the intention's
  content hash and the realized `ref_id`; every page with the realized file sha256, and its decision text with the
  intention's sha256. The receipt records both hashes, `seed_intention_sha256` and `seed_realized_sha256`; the
  intention's is the one the preregistration can fix in advance, since it is the same for every run of a chain.

  **Pre-session failures** have their own receipt. If a seed call fails or times out (`seed_failed`) or the check
  fails (`seed_mismatch`), the harness writes one schema-4 receipt for the `(chain, slot, run)` with `position` 0,
  `stage` `seed`, `valid` false, `invalid_reason` the failure, and the manifests' hashes so far, then cleans up. It is
  written before any cleanup, so a later failure cannot lose it. Completeness counts it in place of the chain's
  session receipts; qualification counts it as an invalid trial of its slot; the report lists it under invalid with
  its reason. If the harness is interrupted after seeding and before either the failure receipt or session 0's
  receipt is written, the run has no record of that `(chain, slot, run)`, and completeness refuses the phase.

  `claude_md` gets the same records as `CLAUDE.md` lines (both rules in the distractor group); `bare` and
  `informed_rot` get none.
- **Exclusions.** After each memkernel-arm session the runner calls `probe` and records `exclusion`
  (`{"excluded": bool, "reason": ...}`). Excluded trials are graded and kept; the analysis counts them apart. A probe
  that cannot run makes the session invalid (`exclusion_probe_failed`, in schema 4), not excluded, and its error is
  kept in the session's folder.
- **Scoring.** The primary comparison scores chains as `chain_verdicts` does: over a chain's valid pairs of
  `memkernel_fixed` and `memkernel_05` (same chain and run, both trials scored), the chain is won, lost or tied by
  which passes more often. A trial excluded in either arm removes that pair.
- **Qualification for the measured rot groups (FR-006).** Per chain, at least one valid trial in each calibration
  slot; every valid `informed_rot:with_effect` and `memkernel_05:effect_removed` trial passes; `memkernel_05:with_effect`
  fails most of its valid trials. Excluded trials are not valid. Each failure has its reason. A qualified chain enters
  the Holm family's group.
- **Eligibility for D9's `lc-rot-resume` (descriptive, outside Holm).** 0.5 is expected to pass here, so the rule is
  separate: per chain, at least one valid trial in each of its two calibration slots; every valid
  `informed_rot:with_effect` trial passes; `memkernel_05:with_effect` passes most of its valid trials, so there is
  something for 0.10 to lose. Eligible chains are reported descriptively and never enter the Holm family.
- lc-correct's rule is unchanged.
- **Test chains:** one small chain per group under `tests/fixtures/lc-rot/` (P4), not under
  `eval/lifecycle-suite/tasks/`.

### 4. Estimate, report and the end-to-end stub run (FR-008, SC-1, SC-5; PR 4)

- **`estimate.py` implements G1's approved method** (below), with its refusals. A complete pilot `(group, condition)`
  mean is the mean over that condition's full-length pilot chains (every session recorded); a chain cut short by an
  invalid session or a seed failure is left out. A condition with no full-length chain has no usable mean: the
  calibration's estimate then refuses, and the measured run's falls back as for an arm the pilot did not run (owner,
  2026-12-22).
- `report.py` gains, for the rot groups: the per-group primary table (`memkernel_fixed` against `memkernel_05`, chain
  verdicts over valid pairs as above, sign test, Holm across the groups measured), the exclusions, the hook table (per arm, group and event: median and total
  time, characters, and SessionStart tokens when counted, "not applicable" for the other hooks) and the repetition
  table. The lc-correct and 0.5 reports are unchanged. A measured rot run's report requires `--preregistration` and
  takes `model`, `tasks`, `alpha` and `min_qualified_chains` (D5) from its block, as lc-correct's does; a group is
  measured when it has at least that many preregistered chains, and `lc-rot-resume` is always descriptive (owner,
  2026-12-22).
- **The end-to-end stub run (SC-1):** every fixture group with `memkernel_05`, the stand-in, `bare`, `claude_md` and
  `informed_rot`, each memkernel arm on its own runtime, scheduled through the internal test schedule (the
  measured slots with the stand-in in `memkernel_fixed`'s place, plus the calibration slots), in the 0.5 CI job;
  receipts carry the schema 4 fields; the report renders from them. The report's CLI still refuses test-only
  receipts (PR 2's rule): the test calls the report's rendering function on the stub receipts, with the stand-in named
  as the treatment through an internal test-only keyword, as `test_schedule` is (owner, 2026-12-22).

## Test strategy

- **Unit:**
  - runtimes and arm loading: every existing arm's hash unchanged; `SessionEnd`; the MCP command derived from the
    interpreter and run with `-I`; `env` accepting only `MEMKERNEL_RECALL_LOG` and `MEMKERNEL_CAPTURE` with `"0"`/`"1"`, and refusing
    each reserved key; `test_only` and out-of-tree arms refused by every CLI command;
  - pins: each preflight mismatch (version, distribution not from the venv, a `RECORD` hash,
    an unhashed `RECORD` row other than `RECORD` and `__pycache__/*.pyc`, a missing listed file, a requirements
    file's hash, a hook hash, `sys.prefix` or the distribution's location outside the venv, a hooks directory with
    `../../src`, a hook importing memkernel from outside the distribution) refuses;
  - slots: each allowed slot per phase and group, every other slot refused, each override changing only what it
    names, completeness refusing a missing or duplicated `(chain, slot, run)`, and the two effect-present validity
    rules (no compaction, no resume before evaluation);
  - scoring: pairs removed by an exclusion in either arm; verdicts matching `chain_verdicts` on the same pairs;
  - blinding: nothing the agent can read, including the paths in `mcp.json` and the settings, names the task, arm,
    variant or runtime version, and the run id mapping stays in the harness's folder;
  - telemetry: the stream parser, the ledger's new fields; schemas: the v2/v3/v4 matrix, each disallowed combination
    refused;
  - `repetition.py` on a fixture log (SC-3); qualification with each failure reason (SC-2) and D9's eligibility rule
    with its own reasons; `count_tokens.py` with a fake transport; the report's new tables;
  - reproduction: every committed receipts file validated at its version, the published 0.5 and lc-correct reports
    and the lc-correct `calibrated.json` regenerated byte for byte.
- **Integration (real stores):** `seed_ops.py` under the current interpreter and under the `641a508` venv: seed, page,
  probe, each state of `probe`; after `page`, no old-rule text anywhere in the workspace, hidden folders included,
  nor in the next session-start block, and the approval record still present; the distractor's `effect_removed` with
  the source missing; the two manifests (a changed record or page gives a `seed_mismatch` receipt); a seed
  timeout gives a `seed_failed` receipt; an interruption after seeding leaves the phase refused by completeness;
  a `memkernel` package planted in the workspace does not shadow the runtime's;
  a helper that hangs is killed at the timeout and the roots come back to the harness; on Linux with the grader user,
  the helper runs as the grader.
- **0.5 CI job:** PR 1's smoke test (install, version, pin check, MCP `initialize`, session-start hook), PR 2's stub
  chain side by side, each later PR's two-version tests, and PR 4's end-to-end stub run.
- **Gates:** ruff, mypy, the fast suite, coverage ≥ 80% (SC-4).

## Decisions (owner, 2026-12-20)

- **P1 No empty production pin.** A test-only stand-in until 0.10.0 exists; the production `memkernel_fixed` arm is
  added only with its wheel's sha256 and its hooks' tag and hashes. Production arms stay immutable.
  *Amended by spec D11 (2026-12-30):* "0.10.0 exists" means the frozen wheel, built from the freeze commit, with its
  sha256 pinned; the hooks come from the freeze commit, not from a `v0.10.0` tag. A new freeze (a defect the measured
  run found, D11 2027-01-01) means a new arm with the new wheel's sha256, since production arms stay immutable.
- **P2 A dedicated CI job for 0.5.** The exact-`641a508` smoke test is in PR 1; the job caches its venv and the
  model, and logs peak disk use.
- **P3 A separate image PR.** The pilot image may contain only the 0.5 runtime. The final calibration and the
  measured run should preferably share one final image with both pinned runtimes.
  **Departure (owner, 2026-12-28):** the calibration's image is built now with the 0.5 runtime only, after US11
  merges, not as the one final image. The calibration runs only `informed_rot` and `memkernel_05`, and what must
  match between the calibration and the measured run is pinned: the 0.5 runtime's files, Claude Code 2.1.288, the
  model and the chains.
- **P4 Test chains under `tests/fixtures/lc-rot/`.**
- **P5 Four PRs:**
  1. runtimes, executable and artifact pinning, the test arms, the schema guard, and the 0.5 CI job (US1);
  2. hook telemetry, schema 4 with the new arms, token tooling, repetition, and the stub chain side by side (US2);
  3. task conditions, variants, the test schedule, seeding, exclusions and qualification (US3);
  4. estimate, report and the end-to-end stub run (US4).

## G1 The pricing method (approved by the owner, 2026-12-20)

This approves the method only, not prices, an allowance, a limit or any paid run.

- **Repricing.** The committed receipts' token classes (input, cache write, cache read, output, and each compaction
  estimate) are repriced with the price vector approved for the paid phase being estimated.
- **The pilot's proxy:** the largest arm-specific mean chain cost among the 150 measured 0.5 `lc-compact` chains
  (`results/measured-20261027T002737Z/receipts.jsonl`), each chain including its compaction estimate priced as
  input. At the 0.5 preregistration's prices (2026-10-26) it is $0.237997 per chain, computed unrounded (`placebo`;
  the six arms' means run from $0.227163 to $0.237997).
- **The calibration:** each complete pilot `(group, condition)` mean.
- **Measured arms the pilot did not run:** the largest complete pilot-condition mean for that group. If a group has no
  usable pilot mean, the largest across all complete pilot groups; if none exists, the estimator refuses.
- **Then** the approved invalid-trial allowance, then the existing 30% preflight margin (`PREFLIGHT_MARGIN`).

## Risks

- **0.5 under the current harness:** `641a508` needs mcp 1.x and Python ≥ 3.11; its own venv isolates it, but its
  hooks run with the harness's ledger (Python 3.11+). Checked by the 0.5 CI job.
- **CI disk:** the 0.5 job installs torch and a model; it logs peak disk use so a limit shows before it fails.
- **Seeding through two APIs:** if a record cannot be expressed the same way in both versions, the chain is not
  comparable; `seed_ops.py` refuses a record kind one version lacks, so such a chain fails at build time, not in a
  paid run.
- **Variants that change more than the effect:** each override is applied by the runner, not hand-written, and a test
  checks the effect-removed chain differs from the original only by that override.
- **The ledger's limit** stays: hook times other than SessionStart's are the agent's own report (FR-004).
