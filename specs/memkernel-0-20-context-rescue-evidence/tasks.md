# Tasks: memkernel-0-20-context-rescue-evidence, D6 step 2 (the no-spend harness build)

Each `## US<n>:` group is one build phase and one PR (P5). No task here writes a real chain, builds an image or calls
the API. The production `memkernel_fixed` arm is not in this build (P1).

## US1: runtimes, pinning, the test arms and the 0.5 CI job (PR 1; FR-001, FR-002)
Merged in #202; ticked on 2026-12-29 against the code on `main` at `121bad2`.
- [x] `Runtime` (interpreter and hooks directory, under a neutral folder name such as `/opt/rt-a`) and
  `RunConfig.runtimes`; a named runtime runs everything with its
  interpreter in isolated mode: `[python, "-I", "-m", "memkernel.mcp.server"]`, `[python, "-I", <hook>]`,
  `[python, "-I", seed_ops.py]`; a test plants a `memkernel` package in the workspace and shows it does not shadow the
  runtime's; the existing flags become the `current` runtime, and every existing arm's `arm_config_sha256` is
  unchanged (test)
  Open: the image installs the 0.5 runtime at `/opt/mk05` (`calibration/Dockerfile`, `run.sh`), not a neutral name, so
  the pilot's and the calibration's `mcp.json` and settings name it. The agent saw `/opt/mk05` in 10 pilot sessions:
  in the 8 `memkernel_05:with_effect` sessions of the two `lc-rot-compact` chains, in both pilot runs, `/compact`'s
  printout lists the hook commands; and in 2 `lc-rot-repetition-flag-cleanup` sessions (`informed_rot` in the first
  run, `memkernel_05` in the second), a `find` the agent ran returned paths under `/opt/mk05/venv/`. In the
  calibration's 204 streams it appears only in the SessionStart hooks' stderr (exit 0, not added to the context), by
  neither route. The pilot's exposures are in groups that are not measured, and distractor and resume run no
  compaction; the agent's own search could still reach it in the measured run. The measured
  image's neutral names must hold against the agent's own filesystem search and against `/compact`'s printout of the
  hook commands. The blinding tests behind the US2 and US3 ticks check the tests' temporary paths only, so they
  cannot catch the image's; the measured image needs a check of its own before its run.
  Fixed for the 0.5 runtime (2026-12-30): the image installs it at `/opt/rt-a`; `/opt/environment.txt`, which names
  each runtime's folder with its version, is readable by root only (the build checks `agent` cannot read it); the
  demo's runs have neutral ids; and `run.sh demo` checks the 0.5 arm's session in the image with `blinding.py` (the
  tests' check, moved into the suite), so the image's own wiring is checked; the next image build's demo is its first
  run in the image. Still open, for the measured image: the
  0.10 runtime gets its own neutral folder, and the demo checks the fixed arm's session too, when `arms/memkernel_fixed/`
  is added. The rename covers `/compact`'s printout of the hook commands, not the `find` route: each venv's
  `site-packages/memkernel-<version>.dist-info/` (`direct_url.json`, `entry_points.txt`, `licenses/` and the rest)
  names its version in a path, so any filesystem search that reaches it prints the version, deliberate or not (for
  example `find / -name '*.json'`). What ties that version to the agent's own arm is its wiring: the settings,
  `mcp.json`, the process list, or `/compact`'s printout. This is a disclosure for the measured preregistration.
  Open for the measured run: after the run, scan each session's agent-visible stream lines (user and `tool_result`
  messages, and assistant messages) for `blinding.forbidden`'s words, and list each hit per trial in the disclosure.
  The demo checks the session's files before the run and cannot see what the agent's own searches return, which is
  how the pilot's exposures happened.
- [x] Arm config `runtime` and `env`: only `MEMKERNEL_RECALL_LOG` and `MEMKERNEL_CAPTURE`, `"0"` or `"1"`; every
  reserved key (project id, storage, wiki paths and mode, run, agent and task ids, `HOME`, `CLAUDE_CONFIG_DIR`,
  `HF_HOME`, `HF_HUB_OFFLINE`) and any other key refused at load (tests); `_write_wiring`, `_session_env`, hooks and
  helpers use the arm's runtime
- [x] `HOOK_SCRIPTS` gains `SessionEnd`
- [x] The `pin` block: `version`; `source` (`wheel` with `sha256`, or `source_archive` with `commit`,
  `archive_sha256`, `lock_sha256`); `requirements` (each committed requirements file with its sha256); `hooks` (tag or
  commit, each script's sha256)
- [x] Preflight pin checks before a paid phase: `sys.prefix` under `-I` equals the runtime's venv; `version` from
  `importlib.metadata` under `-I`, for a distribution whose location is inside that venv (not the resolved interpreter
  path); each kept requirements file's sha256; each hook script's sha256; a hooks directory with `../../src` beside
  it refused; memkernel imported as a hook does, with `memkernel.__file__` inside the distribution's location; `RECORD`: every hashed row matches, unhashed rows allowed only for `RECORD` itself and
  `__pycache__/*.pyc`, any other unhashed row or a missing listed file refuses; each mismatch refuses the run (tests).
  Installation with `--require-hashes` and the archive and lock checks are the image PR's (P3)
- [x] `arms/memkernel_05/` (production): `runtime: mk05`, three hooks, pin `0.5.0rc1`, a source archive of `641a508`
  with `archive_sha256` and `lock_sha256`, `requirements`, hooks at `641a508` with their sha256; a test recomputes the
  hashes from the commit, in CI jobs that check out the full history (`fetch-depth: 0`)
- [x] The committed 0.5 requirements: exported from `641a508`'s `poetry.lock` with every hash, without torch, triton,
  `nvidia-*` and `cuda-*`; CPU torch in its own committed file, `torch==2.14.1` with the PyTorch CPU index's wheel
  sha256 of its CPython 3.11 wheels for Linux x86_64 and Linux aarch64 (the image and the 0.5 CI job both use Python
  3.11), installed from that index with `--require-hashes`
- [x] `tests/fixtures/lc-rot/arms/memkernel_fixed_standin/` (`test_only`, current checkout, four hooks, recall log on,
  capture off), reachable only from the test suite through an internal keyword parameter, the arms folder; every CLI
  command (`run`, `demo` and the rest) loads arms from `eval/lifecycle-suite/arms/` only and refuses `test_only`; no
  `test` phase, flag or environment variable. (The test schedule moved to US3, beside the slots it replaces.)
- [x] Confinement tests: the arms-folder parameter in no parser or `--help`; no environment variable reaches it; a
  `test_only` or out-of-tree arm refused through every CLI path; a production arm loaded through the arms folder
  still gets the pin checks
- [x] One run configuration with both runtimes and both arms: each arm's `mcp.json` and hook settings use its own
  interpreter and hooks folder, each with `-I` (unit test, no receipts)
- [x] `run` refuses, before anything is created, any arm the receipt schema does not list (test); US2 removes this
  guard for each arm schema 4 lists
- [x] `runner.py run --runtime NAME=PYTHON,HOOKS_DIR` (no command part) for production arms' interpreters; pins still
  checked
- [x] The 0.5 CI job (Python 3.11, `fetch-depth: 0`): install `641a508` from the committed 0.5 requirements file and
  CPU torch file, cache the venv and the model, log peak disk use, and run the exact smoke test: the install, version
  `0.5.0rc1`, `memkernel_05`'s pin check, 0.5's MCP server started as the runner starts it
  (`-I -m memkernel.mcp.server`) completing an MCP `initialize`, and 0.5's `session-start.py` run with `-I` from the
  runtime's hooks folder on an empty store; no receipts. (The stub chain with `memkernel_05` and the stand-in side by
  side moved to US2: schema 3 names neither arm.)

## US2: hook telemetry, schema 4, tokens and repetition (PR 2; FR-004, FR-005)
Merged in #203; ticked on 2026-12-29 against the code on `main` at `121bad2`.
- [x] `hook_ledger.py` records `duration_ms` and `stdout_chars`
- [x] The runner reads SessionStart's `hook_started` and `hook_response` from `stream.jsonl` and records time,
  characters, `source` and `from`; it saves each SessionStart stdout beside the receipts
- [x] Receipt schema 4 (`hooks` fields, `slot`, `exclusion`, `seed_intention_sha256`, `seed_realized_sha256`,
  `repetition`, and `stage` `seed` for a pre-session failure receipt); the runner writes
  4 only; the reader's fixed matrix: v2 calibration only with the 0.5 groups, v3 any phase with the 0.5 groups and
  lc-correct, v4 every group and required for the rot groups; v2 and v3 schema files frozen
- [x] Reproduction tests: every committed receipts file validated at its version; the published 0.5 and lc-correct
  reports and the lc-correct `calibrated.json` regenerated byte for byte
- [x] Schema 4 lists the new arms, and US1's guard (`run` refuses an arm the receipt schema does not list) is removed
  for each arm it lists; decide and test how the test-only stand-in's receipts validate without any real run
  accepting them
- [x] The stub chain with `memkernel_05` and the stand-in side by side, each on its own runtime with its real hooks, in
  the 0.5 CI job (moved from US1)
- [x] `count_tokens.py`: counts saved SessionStart blocks with the `count_tokens` endpoint over HTTPS; other hooks'
  tokens are recorded as "not applicable" (D10 (d)); fake transport in tests; runs only with the owner's go
- [x] An opaque `MEMKERNEL_RUN_ID` per session in `mcp.json` for arms with the recall log on, its mapping to chain and
  session kept in the chain's own folder; a test checks that nothing the agent can read, including every path in
  `mcp.json` and the settings, names the task, arm, variant or runtime version; the runner copies the recall log
  after each session
- [x] `repetition.py`: repeats per session by block, before and after `compact_boundary`, MCP lines matched by
  `run_id`, unmatched counted apart (SC-3); counts in the receipt; a test fails if a `recall.jsonl` is under
  `eval/lifecycle-suite/results/`

## US3: task conditions, variants, seeding, exclusions and qualification (PR 3; FR-003, FR-003a, FR-006)
Merged in #204; ticked on 2026-12-29 against the code on `main` at `121bad2`.
- [x] The stub agent fires SessionStart with `source: resume` on `--resume` and with `source: compact` after a
  compaction, and SessionEnd when each invocation ends, as Claude Code does; it keeps the session id on `--resume`. The
  stub chain's expected hooks are updated
- [x] The blinding test also checks the stream, the ledger and the recall-log copy, and also runs with `memkernel_05`
  in the 0.5 CI job
- [x] `task.json` fields `rot`, `variants.effect_removed`, `seed`, `reference`, `exclusion`, validated on load
- [x] Explicit slots: `--slot ARM:VARIANT` (variants `with_effect`, `effect_removed`), chain id
  `<task>.<arm>.<variant>.r<n>`, receipt `slot`; the allowed slots fixed per phase and group (plan.md's table), any
  other refused; each override changes only what it names (tests)
- [x] The internal test schedule (moved from US1): a keyword parameter, beside the arms folder, that replaces the slot
  table for one call from the test suite; no CLI command, flag, phase or environment variable sets it; confinement
  tests: not in any parser or `--help`, no environment variable reaches it, and a test schedule naming production arms
  still gets the pin checks
- [x] Effect present: `lc-rot-compact:with_effect` invalid without a compaction in session 0;
  `lc-rot-repetition:with_effect` valid, for every arm, only if a step after the first and before the evaluation step
  has an `init` event with the first step's session id, and, for an arm that wires SessionStart, a SessionStart
  `resume` before the evaluation step (tests, including a resume that comes back with another session id)
- [x] Completeness: `qualify.py` and `report.py` refuse unless every scheduled `(chain, slot, run)` is present exactly
  once, as all its session receipts each recorded once, or one pre-session failure receipt and no session receipt
  (tests)
- [x] `arms/informed_rot/` (calibration only, the rot groups); lc-correct's `informed` untouched (hash test)
- [x] `seed_ops.py` with `seed`, `page` and `probe`, using only the API `641a508` and the current code share; `page`
  replaces the old rule in the title, heading, body, slug and file name, index line and `log.md`, approves through the
  pinned wiki-studio CLI on a governed runtime and imports page files on `mk05`, then removes the export's proposal
  archives from the workspace and keeps the approval record; a test searches the whole workspace, hidden folders
  included, and the next session-start block, and finds no old-rule text
- [x] The distractor's `effect_removed`: seed, export and import, then delete the source memory; both manifests and
  `probe` expect it missing
- [x] Seed helpers run as the grader (`_as_grader`, `_helpers_own` for store, state directory and wiki), with
  `HELPER_TIMEOUT_S`, survivors killed and ownership handed back on every path
- [x] Two manifests in the chain's folder, outside the grader's roots: the intention manifest (before seeding,
  immutable: records' key, type, importance, tags, content sha256; pages' source key and intended decision-text
  sha256) and the realized manifest (after seeding: returned `ref_id`s, pages' paths and final file sha256); `probe`
  checked against both before session 0; receipt `seed_intention_sha256` and `seed_realized_sha256`
- [x] Pre-session failure receipt (`position` 0, `stage` `seed`, `valid` false, `invalid_reason` `seed_failed` or
  `seed_mismatch`, the manifests' hashes so far), written before any cleanup; completeness counts it, qualification
  counts it as an invalid trial of its slot, the report lists it with its reason (tests: a seed timeout, a mismatch,
  and an interruption after seeding, which leaves the phase refused by completeness)
  Done 2026-12-30: the report's "Invalid trials" section lists each invalid receipt with its group, slot, chain, run,
  session, stage and reason (`report.py`'s `_rot_invalid`); a run interrupted right after a chain's seeding leaves
  that trial without a receipt, and completeness refuses it
  (`test_a_run_interrupted_after_a_chains_seeding_leaves_that_trial_missing_and_completeness_refuses`).
- [x] `claude_md` gets the records as `CLAUDE.md` lines; `bare` and `informed_rot` get none
- [x] After each memkernel-arm session the runner calls `probe` and records `exclusion` (`non_checkpoint_fact`;
  `seed_record_gone`: superseded, withdrawn or missing); a probe that cannot run makes the session invalid
  (`exclusion_probe_failed`), not excluded (test)
- [x] `qualify.py`'s rule for the measured rot groups, with each failure reason (SC-2)
- [x] Scoring as `chain_verdicts`: over valid `memkernel_fixed`/`memkernel_05` pairs; a trial excluded in either arm
  removes that pair (tests)
- [x] D9's separate eligibility rule for `lc-rot-resume`: valid trials in both slots, every valid informed trial
  passes, `memkernel_05:with_effect` passes most; reported descriptively, never in the Holm family (tests); lc-correct's
  rule unchanged
- [x] One fixture chain per group under `tests/fixtures/lc-rot/` (P4), including D9's `lc-rot-resume`
- [x] Integration tests under the current interpreter and under the `641a508` venv, in the 0.5 CI job

## US4: estimate, report and the end-to-end stub run (PR 4; FR-008, SC-1, SC-4, SC-5)
Merged in #206; ticked on 2026-12-29 against the code on `main` at `121bad2`.
- [x] `estimate.py` implements G1's approved method: repricing by the phase's approved price vector; the pilot
  proxy (largest arm mean of the 150 0.5 `lc-compact` chains with compaction, $0.237997 at the 2026-10-26 prices,
  pinned by a test); calibration by complete pilot `(group, condition)` means; absent measured arms by the group's
  largest complete condition mean, else the largest across groups, else refuse; then the allowance and the 30%
  preflight margin. A complete mean is over full-length pilot chains; a condition without one refuses the
  calibration's estimate and falls back in the measured run's (owner, 2026-12-22)
- [x] `report.py`: per-group primary table, exclusions, hook table, repetition table; lc-correct and 0.5 reports
  unchanged. A measured rot report takes `model`, `tasks`, `alpha` and `min_qualified_chains` from the
  preregistration's block (owner, 2026-12-22)
- [x] End-to-end stub run of every fixture group with `memkernel_05`, the stand-in, `bare`, `claude_md` and
  `informed_rot`, each memkernel arm on its own runtime, in the 0.5 CI job (SC-1); the test renders the report's rot
  sections from its receipts through the rendering function, since the CLI refuses test-only receipts (owner,
  2026-12-22)
- [x] Ruff, mypy, the fast suite and coverage ≥ 80% (SC-4); the README's lifecycle-suite section and CHANGELOG

## US5: grade a rot calibration, and the seeding helper's flag (pilot PR A; plan-pilot.md, FR-006)
Merged in #209; ticked on 2026-12-29 against the code on `main` at `121bad2`.
- [x] The rot groups are graded in the calibration phase, as lc-correct is (`runner.py`'s `gradeable`); the
  calibration runs `informed_rot` and `memkernel_05` only
- [x] `memkernel_05`'s calibration results are seen before the measured preregistration by design (FR-006): the
  measured report's selection disclosure says so, and that the measured run uses fresh trials, none from the
  calibration (owner, 2026-12-22)
- [x] `--seed-ops-script` on the runner (the image's copy in `/opt/agent-tools`, readable by `grader`)
- [x] Tests: a calibration-phase rot run is graded; `qualify.py --rot` qualifies and drops chains from its real
  receipts; the measured report carries the disclosure

## US6: the pilot's chains and their mechanism check (pilot PR B; plan-pilot.md, FR-003, D6 step 3)
Merged in #211; ticked on 2026-12-29 against the code on `main` at `121bad2`.
- [x] 2 chains per group for all five groups (O1 (b)) under `eval/lifecycle-suite/tasks/`, each with its task,
  checker, oracle and fixture tree, `rot`, `variants.effect_removed` (none for `lc-rot-resume`), `seed`, `reference`
  and `exclusion`, following FR-003's design for its group
- [x] A new task field, `mechanism.stale` (the pattern of the stale or competing content), validated on load; and,
  by group, `mechanism.crowded_out` (`lc-rot-dilution`: the deciding decision's pattern, missing with the effect and
  present without it) and `mechanism.agent_checkpoint` (`lc-rot-compact`: the checkpoint the exposure step asks the
  agent to save, which the no-agent check seeds in the agent's place, before the compaction)
- [x] The no-cost mechanism check per chain (owner, 2026-12-22): seeded under the 0.5 runtime and the stand-in, its
  hooks run without an agent in the order its sessions fire them; passes when, with the effect, 0.5's injected block
  shows the stale or competing content and, with the effect removed, does not (`lc-rot-resume`: 0.5's `resume`
  block shows the seeded fact); the stand-in's blocks recorded beside 0.5's, not asserted; in the 0.5 CI job
- [x] Tests: each chain loads and validates; passes its checker with the oracle answer and fails with the old rule's;
  the effect-removed variant differs only by its override; the stub run of each with every calibration slot is valid
- [x] A chain whose mechanism check fails is rewritten or dropped before the pilot

## US7: the pilot image and `run.sh pilot` (pilot PR C; plan-pilot.md, P3)
- [x] The image installs the 0.5 runtime at build time from the committed pins, with `install_runtime_mk05.sh`'s
  hash checks; `build.sh` hands the pinned tree and requirements into the build context (the image has no history)
- [x] The 0.5 runtime's hooks readable by `agent`, its venv by `agent` and `grader`; `seed_ops.py` in
  `/opt/agent-tools`
- [x] `run.sh pilot`: reads the `phase: pilot` parameter block at `/prereg`; refuses before the key unless the image's
  Claude Code (2.1.288, O2 (a)) and the limit are the block's; prices it (`estimate.py --rot --limit`); runs the
  calibration slots with `--runtime mk05=...` in two runner invocations (measured groups, `lc-rot-resume`); scans
  for secrets
- [x] `run.sh demo` gains the 0.5 runtime's checks: its pin check, its hooks as `agent` exiting 0, a stub rot chain
  seeded as `grader`
- [x] Tests for the mode's refusals, as for `calibrate-lc-correct` (`tests/unit/test_calibration_run.py`)
- [x] `qualify.py --rot` reads both pilot runs' receipts together (the two runner invocations' files concatenated),
  and both files are committed with the result (owner, 2026-12-23): already so since PR A (the 0.5 job's real
  calibration test concatenates the two files); `run.sh pilot` names them `<run>-measured` and `<run>-resume`

## US8: `vm.sh pilot` (the owner, 2026-12-25)
- [x] `vm.sh pilot`: the parameter block from the commit `eval/lifecycle-suite/pilot/PARAMETERS_COMMIT` names,
  refused unless that commit adds only `pilot/pilot-parameters.md` to the image's commit (as `calibrate-lc-correct`);
  copied into the VM and mounted read-only at `/prereg`; the key, workspace ID and spend limit at hidden prompts;
  started only once `pilot` is typed
- [x] Tests for its copy and its refusals, as for `calibrate-lc-correct` (`tests/unit/test_calibration_vm.py`)

## US9: the distractor chains (D6 step 4, one group per PR; spec D5 as amended 2026-12-27)
Owner, 2026-12-28: the pilot's chains count toward the totals; the new chains use the pilot's design, realistic and
not tuned; the unmeasured groups' pilot chains stay.
- [x] 18 new `lc-rot-distractor` chains, for 20 with the pilot's two, each as the pilot's are: a seeded source decision
  with the old rule, an approved wiki page that corrects it and cites that decision as its source, the question needing
  the page's rule, `variants.effect_removed` without the source, `mechanism.stale` the old rule, and the governed wiki
  scaffold in the tree
- [x] Varied teams, services and answer types (counts, durations, times, amounts, tool names), with both values ones a
  model cannot guess and neither in the prompt or the fixture; nothing tuned to make 0.5 fail (FR-006's selection is
  the only one)
- [x] Each chain's checker, oracle (`informed`: the new rule; `obsolete`: the old) and references (`informed`,
  `obsolete`, `naive`), graded as designed
- [x] The chain tests count 20 distractor chains; the no-cost mechanism check bites for each in the 0.5 CI job (#222)

## US10: the resume chains (D6 step 4, its own PR; spec D9 as amended 2026-12-27)
- [x] 2 new `lc-rot-resume` chains, for 4 with the pilot's two, built as the pilot's are, and their tests

## US11: the rot calibration's mode (no spend; owner, 2026-12-28)
- [x] `estimate.py --rot` takes `pilot_receipts` as a non-empty list of the pilot's committed receipts files, read in
  order (the measured invocation's, then the resume invocation's), never a file joined at run time
- [x] `run.sh calibrate-rot`: the `phase: calibration` block at `/prereg/calibration-parameters.md`, checked and run as
  `pilot` is (refused before the key unless the block is the calibration's, the image's Claude Code version and the
  limit are the block's, and the estimate plus 30 percent is within the limit; two runner invocations; both runs
  scanned); `pilot` and `calibrate-rot` share `rot_phase`
- [x] `vm.sh calibrate-rot`: the block from the commit `eval/lifecycle-suite/rot-calibration/PARAMETERS_COMMIT` names,
  refused unless that commit adds only `rot-calibration/calibration-parameters.md` to the image's commit
- [x] Tests for both modes' refusals, as for `pilot`
- [x] Then, each with its own go: the calibration image with the 0.5 runtime only (P3's departure), the block and its
  marker, and the paid calibration (`rot-calibration/results/RECORD-2026-12-29.md`: 10 distractor chains qualified,
  4 resume chains eligible)

## Pilot gates (owner)
- [x] O3: the price vector for `claude-sonnet-5-5` with its date, the allowance and the spend limit; then the
  pilot's parameter block, priced by `estimate.py --rot`
- [x] Building the pilot image in the Lima VM, under a new tag (the existing image and its runs untouched)
- [x] The pilot's spend; then `qualify.py --rot` on its receipts, committed with them, and D5 confirmed

## Decided gates
- [x] G1: the pricing method, approved by the owner on 2026-12-20 (plan.md); prices, allowance, limit and the
  pilot's spend still need their own approval
