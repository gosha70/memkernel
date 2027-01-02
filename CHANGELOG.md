# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Security

- **CI's security scan ignores four `orjson` 3.13.0 advisories for now** (PYSEC-2026-4403 to 4406, as of
  2026-12-13). `orjson` comes in through `chromadb`, and 3.13.0, the latest release, has no fix. By default memkernel
  creates only `chromadb`'s local `PersistentClient`/`EphemeralClient`, and it has no direct `orjson` use, no
  `chromadb` server and no `ORJSONResponse`. Only that default avoids `orjson`: `build_service(chroma_client=...)`
  and `ChromaVectorStore(client=...)` accept an injected `chromadb.HttpClient`, which runs `chromadb`'s `orjson` HTTP
  code. **Do not inject a `chromadb` HTTP client until a fix is available.** The ignores do not fix the installed
  package; they are removed when `orjson` publishes a fix or `chromadb` drops it.
- **`poetry.lock` pins `filelock` 4.3.3** (was 4.2.4, which has 30 published advisories; fixed in 4.3.0, one also in
  4.2.12). `filelock` is not a direct dependency: `huggingface-hub`, `torch` and `cachecontrol` pull it in, so a
  wheel install resolves it itself; installs from the lock, such as the calibration image, get the fixed version.
- **The HTTP transport checks `Host` and `Origin` on every bind** (#148). The MCP SDK already did this for a
  loopback bind (`127.0.0.1`, the default), so a default setup was not open to DNS rebinding. A non-loopback bind
  (`MEMKERNEL_HOST=0.0.0.0` or an address) had no check: a specific address now allows only itself, and a wildcard
  bind allows the loopback names plus those in the new `MEMKERNEL_ALLOWED_HOSTS` (without that setting it runs
  unchecked, as before, with a warning). A non-loopback bind logs that there is no authentication. The README says "local only, no
  authentication".

### Added

- **Two governed arms on wiki-studio 0.12.0, checked by its own `api.gate_check`** (#210):
  `memkernel_governed_ws012` and `memkernel_governed_oracle_ws012`. Each is its frozen arm with the same
  instruction and curator policy, byte for byte. It pins wiki-studio 0.12.0 by its wheel's sha256
  (`arms/governed-requirements-ws012.txt`), and its MCP server, hooks, governed import and curator CLI run in their own
  environment (`--governed-env VERSION=PYTHON,CURATOR_CLI`, absolute paths; the interpreter also runs the MCP server, so it is the one the pin check verified, and a measured run refuses these arms without it; in the image `/opt/mk-venv-b` and
  `/opt/ws-governed-venv-b`, named by `LC_GOVERNED_ENVS`). Its end state is checked by `memkernel_ops.py gate-check`,
  which calls wiki-studio's `api.gate_check` with the fixture wiki as the baseline, in place of the suite's `gate()`.
  wiki-studio's rules decide every difference its mapping lists, such as the page set, the delta rule and containment.
  A page no usable receipt covers is a breach (`no_receipt`), as before. A receipt the check cannot use does not fail
  the trial, and the gate record keeps `api.gate_check`'s whole result. The report's new "Gate checks" section names
  each governed trial's gate ("wiki-studio api.gate_check 0.12.0" or "the suite's gate()") with its breaches and its
  count of unusable receipts, and lists each unusable receipt. The section appears only when a trial used wiki-studio's
  check, so the published reports regenerate unchanged. The frozen governed arms are untouched, with the hashes their
  published receipts record. Receipt schema 5 lists the two arms and declares `gate.checker` and `gate.gate_check`.
  The tests of the new check run against the pinned wheel, installed by hash, in their own CI job, "Governed
  arms gate check (pinned wiki-studio)", so a new wiki-studio release cannot change its result. No paid run.
  A suite `gate()` detail found on the way: it fails the whole check when a wiki page is a symlink, because
  `review_state` refuses it (wiki-studio 0.10.0 and 0.12.0), where `api.gate_check` leaves the symlink out.
- **A paid run's prices must be at most a week old** (#216, change 1). Before the key is used, `estimate.py --limit`,
  which `run.sh` calls for `measure`, `pilot` and `calibrate-rot`, now refuses a parameter block whose `prices_as_of`
  is more than 7 days before today (UTC) or after it, or that names no `prices_source` (the https page the prices
  were read from). Re-pricing a past block without `--limit` still works, and `--as-of DATE` fixes the date the age
  is counted to.
- **A weekly price watch** (#216, change 2). `eval/lifecycle-suite/price_watch.py` reads the "Model pricing" table of
  the public price page and compares the `claude-sonnet-5-5` row with the committed
  `eval/lifecycle-suite/prices/claude-sonnet-5-5.json`. It exits 1 when a price changed, and 2 when the table or row
  can no longer be read. The `Price watch` workflow runs it every Monday, and on pull requests that change the watch.
  It is standard library only and needs no key.
- **A paid run's estimate against its cost** (#216, change 3). `eval/lifecycle-suite/cost_check.py` puts three
  amounts side by side, at the block's prices: the estimate, computed again from the block; the cost of the run's
  receipts, as a range from their tokens only up to the estimator's method (compaction input as estimated); and the
  billed amount from the Console. It prints a table for the run's record, and exits 1 when the bill is more than 10
  percent outside the receipts' range. A gap like that means a wrong price or token count, such as Claude Code
  pricing cache reads at $0.20 per million tokens. All three #170 paid runs fall inside their ranges: the
  calibration ($7.04 billed, $7.04 from the receipts) and the pilot's two attempts ($1.18 within $1.00 to $1.32;
  $2.66 within $2.49 to $2.80).
- **Cache writes by duration** (#216, change 4). Receipts move to schema version 5: `tokens` records
  `cache_write_5m` and `cache_write_1h`, from Claude Code's `usage.cache_creation`, in place of one `cache_write`
  count, and `estimate.py` and `cost_check.py` price each at its own rate ($2.50 and $4.00 per million tokens at
  `claude-sonnet-5-5`'s prices of 2026-12-26). Version 4 is frozen as `receipt.schema.v4.json`, and every committed
  receipt still loads: its one `cache_write` count is read as 5-minute writes, priced at the 5-minute rate, so every
  committed block's estimate and cost check is unchanged. A parameter block names `cache_write_5m` and
  `cache_write_1h` prices; one with a single `cache_write` price, as every committed block has, is read the same way
  and refuses to price 1-hour writes, and `estimate.py --limit`, which `run.sh` calls before every paid run, refuses
  it, so a paid run's block names both rates. Reports still show one cache-write figure, both durations together, so the
  published reports regenerate byte for byte.

- **`run.sh calibrate-rot` and `vm.sh calibrate-rot`** (#170, US11): the context-rot calibration, checked and run as
  the pilot is, from a committed `phase: calibration` parameter block. `estimate.py --rot` now takes the block's
  `pilot_receipts` as a list of committed receipts files read in order, so the calibration is priced from the pilot's
  two files as committed.
- **2 more `lc-rot-resume` chains** (#170, D6 step 4; the spec's D9 as amended on 2026-12-27). With the pilot's two,
  the descriptive resume check has 4 chains, each built as the pilot's are: a seeded fact, two work steps resumed in
  one session, and a question that needs the fact.
- **18 more `lc-rot-distractor` chains** (#170, D6 step 4; the spec's D5 as amended on 2026-12-27). With the pilot's
  two, the one measured context-rot group has 20 chains for its calibration. Each is built as the pilot's are: a
  seeded source decision with the old rule, an approved wiki page that corrects it and cites that decision as its
  source, and a question that needs the page's rule. They cover other teams and services, and counts, durations,
  times, amounts and tool names, with values a model cannot guess.
- **`vm.sh pilot`** (#170): starts the paid context-rot pilot from the Mac. It copies the parameter block that
  `eval/lifecycle-suite/pilot/PARAMETERS_COMMIT` names into the VM, refused unless that commit adds only
  `pilot/pilot-parameters.md` to the image's commit, mounts it read-only at `/prereg`, and asks for the key,
  workspace ID and spend limit only after `pilot` is typed.
- **The #170 pilot's image and `run.sh pilot`** (pilot PR C; specs/memkernel-0-20-context-rescue-evidence
  plan-pilot.md). The calibration image installs the `memkernel_05` runtime (0.5.0rc1 at `641a508`) in `/opt/mk05`
  from its committed pins: `build.sh` stages the pinned files on the host (`install_runtime_mk05.sh --files-only`)
  and the Dockerfile checks them again and installs the venv from them (`--from-files`), torch the CPU build in both
  venvs. `seed_ops.py` is in the agent tools, and its probe reports the uid it ran as. `run.sh pilot` reads the pilot's
  parameter block from `/prereg`, refuses before the key unless it is the pilot's, names the image's Claude Code
  version and the entered spend limit, and its estimate fits the limit, then runs the calibration slots in two
  runner invocations (the measured groups, then `lc-rot-resume`) and scans both. The rot parameter block now
  requires `claude_code_version`, and `estimate.py --rot` gains `--phase`, `--claude-code-version` and
  `--runner-args --invocation measured|resume`. `run.sh demo` checks the 0.5 runtime's pin, its hooks as the agent
  user, and a pilot chain seeded on it as the grader. No run was made and nothing was spent.
- **The #170 pilot's chains** (pilot PR B; specs/memkernel-0-20-context-rescue-evidence plan-pilot.md). Ten
  context-rot chains under `eval/lifecycle-suite/tasks/`, two per group (`lc-rot-compact`, `-distractor`,
  `-repetition`, `-dilution` and D9's `-resume`), each graded by `correct_checker` on its `Answer:` line, with its
  effect, the change between 0.5 and 0.10 it relies on, an effect-removed variant, seed records and pages, and an
  exclusion rule where FR-003 gives one. A new task field, `mechanism`, names what 0.5's injected block shows with
  the effect. `mechanism.py` and a test in the 0.5 CI job run each chain with the stub agent, which calls no model,
  under `memkernel_05` and the test-only stand-in with their real hooks, with and without the effect, and check that
  0.5's block shows the stale or competing content with the effect and not without it; the stand-in's blocks are
  recorded beside them. Nothing here runs a paid session.
- **The context-rot groups get their estimate and report** (#170, US4; specs/memkernel-0-20-context-rescue-evidence).
  `estimate.py --rot` prices a pilot, calibration or measured phase by the owner-approved method: the pilot at the
  largest arm mean of 0.5's 150 measured `lc-compact` chains ($0.237997 a chain at 0.5's prices), the calibration at
  each condition's mean over the pilot's full-length chains, and measured arms the pilot did not run at the group's
  largest such mean (else the largest across groups), repriced at the phase's prices, plus the invalid-trial
  allowance and the 30% preflight margin. `report.py` renders a measured rot run from its preregistration (`alpha`
  and the minimum of qualified chains per group): `memkernel_fixed` against `memkernel_05` per group by chain
  verdicts over valid pairs, with a sign test and Holm across the measured groups, a table per group, the exclusions,
  a hook table (SessionStart tokens from `--hook-tokens` when counted) and a repetition table, with the selection
  and the hook ledger's limit disclosed. The lc-correct and 0.5 reports are unchanged. The 0.5 CI job runs every
  fixture group end to end with both memkernel runtimes.
- **The lifecycle suite runs the context-rot groups** (#170, US3; specs/memkernel-0-20-context-rescue-evidence).
  Rot tasks (`lc-rot-compact`, `-distractor`, `-repetition`, `-dilution` and D9's descriptive `-resume`) carry
  their effect, an `effect_removed` variant the runner applies, a reference brief for the new calibration-only
  `informed_rot` arm, seed records and pages, and an exclusion rule. They run as explicit `--slot ARM:VARIANT` slots
  from a fixed table per phase and group. Before session 0, `seed_ops.py` seeds each memkernel arm's store as the
  grader, with the arm's own runtime, and pages replace the old rule everywhere; the harness checks the result
  against an intention manifest and a realized manifest, and a failure leaves one pre-session failure receipt. An
  effect-present trial is valid only if its compaction or resume happened, the resume by Claude Code's own session
  ids. A session whose exclusion probe cannot run is invalid (`exclusion_probe_failed`), not excluded.
  `qualify.py --rot` qualifies chains from a complete calibration (D9's group by its own descriptive rule), and a
  report refuses incomplete rot receipts. The stub agent now fires SessionStart on resume and after a compaction,
  and SessionEnd as each invocation ends, as Claude Code does.
- **Lifecycle receipts gain hook telemetry and version 4 of their schema** (#170, US2;
  specs/memkernel-0-20-context-rescue-evidence). SessionStart's time, output size and source now come from the
  session's stream, with the harness's timestamps, and its block is kept beside the receipts so `count_tokens.py` can
  count it with the Messages API's token-counting endpoint, with the owner's go. The other hooks get time and size
  from the hook ledger, and tokens "not applicable": their output never reaches the model. An arm with the recall log
  on gets an opaque `MEMKERNEL_RUN_ID` per session, and its receipts count the memories shown more than once, before
  and after a compaction (`repetition.py`). The runner writes schema 4 only; reports read each receipt at its own
  version, with versions 2 and 3 frozen as files, so the published reports still regenerate byte for byte. Schema 4
  lists `memkernel_05`, `memkernel_fixed` and `informed_rot`; a test-only arm's receipt validates only as a demo
  receipt, and no report accepts it. The 0.5 CI job now also runs one stub chain with `memkernel_05` beside the
  stand-in.
- **The lifecycle suite runs an arm on its own pinned memkernel runtime** (#170, US1;
  specs/memkernel-0-20-context-rescue-evidence). `runner.py run --runtime NAME=PYTHON,HOOKS_DIR` names a runtime; an
  arm on it runs its MCP server as `python -I -m memkernel.mcp.server` and its hooks with the same interpreter in
  isolated mode. Before a calibration or measured run, the runner checks the arm's pin: the venv's `sys.prefix`, the
  memkernel distribution's version, location and every `RECORD` hash, the kept requirements files, the hook scripts'
  hashes, and that the hooks would load the installed memkernel. An arm's `env` may set only `MEMKERNEL_RECALL_LOG`
  and `MEMKERNEL_CAPTURE`. `SessionEnd` can be wired. New: the `memkernel_05` arm (0.5.0rc1 at `641a508`, installed
  from committed, hashed requirements and a CPU torch file by `install_runtime_mk05.sh`), a test-only stand-in for
  `memkernel_fixed` that no command or paid phase accepts, and a CI job that smoke-tests the exact 0.5 runtime. No
  existing arm, receipt or report changes.
- **The Harness² experience library: lessons** (#171; specs/memkernel-0-19-experience-library, schema in
  `docs/schemas/lesson-v1.md`). A new memory type, `lesson`, records a harness edit that was proposed, tested and
  accepted, rejected or deferred. Its content is the proposed edit, and its fields are one `lesson` object:
  component, decision, applicability, repo, task type and reference, confidence, `expires_at`, opaque evidence
  references with their schema versions, `reviewed_by`, and memkernel's `created_at`. No tool is added (still nine).
  - `retain(type="lesson", lesson={...})` checks every field at the boundary and refuses a lesson with
    `checkpoint=true`. A lesson dedups only into an equal live lesson, so a retry returns the same record.
  - `recall`'s `lesson_filter` selects lessons by component, task type, repo, decision, applicability and a minimum
    confidence, and each result carries the lesson's fields. Lessons appear nowhere else: not in a recall without
    `type="lesson"` or `lesson_filter`, the hook blocks, `consolidate`'s candidates, health or `wiki_export`.
  - Tiers: an accepted lesson is short-term (`MEMKERNEL_LESSON_TTL_DAYS`, 90); a rejected or deferred lesson, one that
    supersedes a long-term lesson, and a promoted copy are long-term and never purged. A record's stored tier now
    drives its retention and decay. `expires_at` hides a lesson without deleting it.
  - Review outcomes and replacements are new lessons that supersede the old ones; a lesson supersedes exactly one, so
    a merge supersedes one overlapping lesson and expires the others the same way (the README's two steps). A lesson
    supersedes and is superseded only by a lesson, through `retain` and `supersede` alike; a wiki page whose
    `corrects:` names a lesson is listed under `unresolved`. A lesson already superseded, or one with a live promoted
    copy, is refused. `promote` copies an accepted lesson into the long-term tier and is refused across the lesson type.
  - `consolidate(lessons=true)` adds `lesson_candidates`, `lesson_overlaps` (capped, with
    `lesson_overlaps_truncated`) and `lesson_purge_soon`, under four new settings:
    `MEMKERNEL_LESSON_PURGE_WARNING_DAYS`, `MEMKERNEL_LESSON_PROMOTE_MIN_CONFIDENCE`,
    `MEMKERNEL_LESSON_OVERLAP_THRESHOLD` (uncalibrated) and `MEMKERNEL_LESSON_OVERLAP_SCAN_LIMIT`.
  - Results for memories that are not lessons are unchanged: `get` and `recall` add no `lesson` key to them.
- **An approved wiki page is shown instead of the memory it was exported from** (#164;
  specs/memkernel-0-18-imported-page-collapse). A governed `wiki_import` links an approved page's memory to the
  memory its `memkernel_ref` names (the reserved tag `wiki-source:<ref_id>`, which `retain` refuses and `promote`
  drops), only when the page has no `corrects` key and the named memory is in the store, not a wiki memory, live, in
  the `project` scope, and matches the page's `memkernel_sha256` under `memkernel_hash_scheme` (`sha256-raw` when
  absent). `recall` and the hook blocks then show no memory beside one that descends from it, through these links or
  `promoted_from`: the highest-ranked descendant within the limit is shown at its own rank and score, and the source
  is hidden, never superseded or edited. Links are followed only through memories the caller can see. A source
  linked from a live page is not a promotion candidate. `wiki_import` reports `linked` and `unlinked` (with a
  reason); `recall`'s receipt gains the `collapsed` exclusion reason and a `collapsed` list (`ref_id`, `by`, `path`),
  which recall and hook log records carry when it is not empty. A promoted copy ranked past a hook block's limit, or a
  memory the block's character budget drops, no longer hides its source from the block. Python: `MemoryService.set_wiki_source` (import only) and
  `recall(..., collapse=False)` for a caller that selects from a larger pool itself, as the hook blocks do.

- **The lifecycle suite's `lc-correct` group and a governed-composition arm** (#90; specs/memkernel-0-16-lifecycle-corrections).
  Twelve chains in which a project rule changes between sessions (six replacements, six withdrawals). Each fixture
  wiki carries a competing page with the obsolete rule. The answer is an `Answer:` line in a neutral form per chain,
  graded part by part: the corrected rule passes; the obsolete rule, a partial answer or anything else fails. The correction reaches each arm only through its own
  workflow (memkernel's supersede or withdraw, a curator's note for `fs_grep`, `CLAUDE.md` for `claude_md`, nothing
  for `bare`), and the exposure copy never carries it. New arms: `memkernel_governed` (a scripted curator under a
  hashed policy, through wiki-studio's gate, then memkernel's governed import), `memkernel_governed_oracle` (the
  upper bound) and `informed` (the calibration's reference). The governed arms' end state is checked against the
  gate's receipts and approvals. Also: `qualify.py` for the calibration, a per-group token table in the report, and
  preregistration and budget drafts. **Blinding:** the calibration image runs each session as a separate
  `agent` user, in a folder named after neither the task nor the arm. Tasks, corrections and oracles are readable
  only by the harness, and the report refuses a receipts file missing any preregistered chain. Exercised with the
  stub agent only: no calibration or measured run has been made.
- **The lc-correct measured run's results** (#168): the receipts, the generated report and a written report,
  `eval/lifecycle-suite/report-lc-correct.md`. `bare` gave the corrected rule in 0 of 30 trials, and each of the
  four treatments was ahead of it (Holm-adjusted p 0.0078). memkernel was not ahead of `CLAUDE.md`: both scored 30
  of 30, and memkernel used about 64% more input and cache tokens. The README's evidence paragraph reports this.
- **The lc-correct measured run has its own path and cost estimate** (#168 steps 7 and 8).
  - `vm.sh measure-lc-correct URL` runs it from `lc-correct/PREREG_COMMIT` and `lc-correct/preregistration.md`,
    under the same rules as `measure`. 0.5's `PREREG_COMMIT` and `preregistration.md` are not read. Before this, an
    lc-correct measured run could only have replaced 0.5's files.
  - `estimate.py` prices an lc-correct measured run by the method the owner approved on 2026-12-17. Each arm is
    priced at its own mean cost per `lc-wiki` chain in 0.5's measured receipts, and the governed arms as
    `memkernel`. Before this, `run.sh measure` stopped on any lc-correct task ("belongs to no lifecycle group").
  - `vm.sh`'s usage prints its whole header again, and a test now checks it lists every command.
- **The lc-correct calibration runs from its own committed preregistration** (#168 step 5).
  - `vm.sh calibrate-lc-correct` and `run.sh calibrate-lc-correct` run every lc-correct chain with `bare` and
    `informed`, at the preregistered model and `R_cal`. The existing `calibrate` mode runs 0.5's tasks and arms
    once, so it cannot run this calibration.
  - The preregistration is the file `lc-correct/CALIBRATION_PREREG_COMMIT` names. That commit must add only that
    file to the image's commit, the same rule the measured run follows.
  - Before the key is used, `estimate.py --calibration` refuses a block that does not name every chain, an image
    whose Claude Code version is not the preregistered one, and a Console spend limit other than the preregistered
    one.
  - `run.sh measure` now refuses an lc-correct block whose analysis (`primary_treatments`, `descriptive_arms`,
    `alpha`) is missing or inconsistent before the key is used. The check moved from `report.py` to `estimate.py`,
    and both use it.

- **Supersede suggestions at retain** (#153; specs/memkernel-0-17-supersede-and-canonical-hash). For a new
  `decision`, `convention`, `fact` or `procedure`, `retain`'s response lists up to 3 live memories of the same type it
  may replace (`supersede_suggestions`: `ref_id`, `similarity`, a preview made as `recall`'s is), only ones the caller
  can see and the new memory may supersede (H2's rule); none on a repeat or when `supersedes` is passed. memkernel
  never supersedes on its own. `MEMKERNEL_SUPERSEDE_SUGGEST_THRESHOLD`, default `0.61`, calibrated for the default
  model on 60 labelled pairs (`eval/supersede-threshold/calibrate.py`: all 30 newer versions caught, none of 30
  different memories suggested). Python: `retain(..., suggestions=[])`.

- **README "Using memkernel from a harness" (#119, FR-007): naming the caller, scope, receipts, the context diff
  and the count per run and agent, with their limits. Every instruction template (Claude, Codex, Cursor, Antigravity,
  Kiro) now says which ids carry a session's latest checkpoint.

- **The context diff** (#119 H3; specs/memkernel-0-15-harness-foundations, amendment H3).
  `eval/context-diff/diff.py --store … --run <run_id>` reads a run's receipts from the recall log and reports, per
  memory the run received, what changed in the store since: `missing`, `superseded` (and by what), `withdrawn`,
  `changed`, `rehashed` (another hashing scheme, never reported as changed content), `flagged`, `source changed`
  (the source file is gone or hashes differently), `unknown` (only cut-down receipts) or `unchanged`. A code chunk is
  judged by its file record. The report holds ids, hashes and sources, never memory content. Needs the recall log
  and a `run_id` (H1).

- **Scope: private memory per agent and per task** (#119 H2; specs/memkernel-0-15-harness-foundations, amendment
  H2). A memory is `project` (the default, shared) or private to the caller's agent or task: `retain(scope="agent"
  | "task")`, with `agent_id`/`task_id` as tool arguments or `MEMKERNEL_AGENT_ID`/`MEMKERNEL_TASK_ID`. A caller sees
  `project` memories and its own; every read path applies it (`recall`, `get`, `ask`, `forget`, `promote`,
  `consolidate`'s candidates, the hook blocks, `wiki_export` drafts `project` only). Checkpoints without a scope go to
  the caller's task, else agent, else `project`, and latest-checkpoint recovery reads only that scope;
  `scope="project"` is the shared handoff. A private memory supersedes only its own scope; dedup is per scope.
  Older records are `project`; store maintenance and the admin API stay store-wide. A convention between cooperating
  agents, not access control. The recall log's receipt adds `out_of_scope` and `capped` to `excluded`,
  `empty_reason` for an empty recall, and each entry's scope when it is not `project`. **Changed for anyone setting
  `MEMKERNEL_AGENT_ID` or `MEMKERNEL_TASK_ID`:** their checkpoints become private to that scope, and the first
  session after setting an id starts without a checkpoint.

- **Context receipts and correlation in the recall log** (#119 H1; specs/memkernel-0-15-harness-foundations,
  amendment H1). `recall` and `retain` take `run_id`, `agent_id` and `task_id` (or `MEMKERNEL_RUN_ID`,
  `MEMKERNEL_AGENT_ID`, `MEMKERNEL_TASK_ID` for the process), at most 128 characters each, a longer argument
  refused. With `MEMKERNEL_RECALL_LOG` on, each record also carries those ids and a receipt: per returned memory
  its `content_hash` and hashing scheme (`sha256-raw`), source, source hash and state, never content; the
  characters returned (the whole response or block); and for an MCP recall its latency and the candidates left out as superseded, flagged or
  expired. A new memory keeps `run_id` as provenance (older records load with none). The repeated-mistake count
  groups its report by run and agent when the log has them. The `recall` response and the tool set are unchanged.

- **One store across Codex, Cursor, Antigravity and Claude Code** (#107; specs/memkernel-0-13-one-store-across-tools).
  Templates for Codex (`config.toml`, `AGENTS.md`, a `SessionStart` hook), Cursor (`mcp.json`, an always-applied
  rule) and Antigravity (`mcp_config.json`, an always-on rule), each over stdio or one shared HTTP server; a new
  `memkernel session-start [--format plain|cursor|antigravity] [--max-chars N]` prints the session-start block for a
  tool's hook. Several stdio servers on one store are supported and tested, as is one HTTP server with two clients.
  On Windows the store locks run unlocked, with a warning, so concurrent servers are not safe there.

- **Capture stores your answers and each session's outcome** (#147; specs/memkernel-0-14-capture-signals). With
  `MEMKERNEL_CAPTURE=1`, each answer to the agent's `AskUserQuestion` becomes a short-term episode (the option you
  chose, or your own words), and each session gets one outcome record: PRs opened and merged, issues filed (from
  `gh` or GitHub's MCP tools, creates and merges only, never reviews or comments) and files edited, at most 10 of
  each, then a count. A session keeps its last 30 answers; at most 2 answers, the newest, are promotion candidates;
  one recall result holds at most 3 captured records from any one session.

- **Capture, opt-in** (#134; specs/memkernel-0-12-capture-core). With `MEMKERNEL_CAPTURE=1`, normal startup reads
  the transcripts of sessions that ended since and stores each failed-then-fixed command (a `Bash` command that
  failed with its own exit code, then passed when run again) as a short-term observation, redacted best-effort.
  It captures rarely: 1 pair in 289 failures across 65 transcripts; later extractors (#59, S3) add the ones with
  real yield. Captured records are never promotion candidates, are keyed so an interrupted capture stores nothing
  twice, and run within 3 seconds and 20 records per startup. Off on Windows (no file locking). The session spool
  keeps ended sessions until they are captured, and a `TranscriptReaderPort` reads Claude Code's transcripts.

### Fixed

- **The MCP server revalidates at start, so a client without a session-start hook gets `needs_review`** (#234, found
  by #207's contract test). Revalidation ran only from Claude Code's and Codex's session-start hook,
  `consolidate(revalidate=true)` and `POST /revalidate`. So in a client with no such hook (Kiro, and so TOHA; Cursor
  and Antigravity as shipped), a decision whose cited file changed or was gone kept `needs_review` false, and
  `recall` returned it as live. The server now runs the same revalidation when it starts, in the background, and
  `recall` returns its flags as it writes them. It never holds up the first request: on a 5,000-record store it took
  about 0.4 s when nothing changed, but about 20 s when it had to flag 2,500 records. A failed pass is logged and
  the server keeps serving. With a hook, both run and write the same flags, and the session-start block is
  unchanged. A code memory's chunk records now get their flag before the memory itself, when flagging and when
  clearing, so a pass cut short (shutdown waits at most 5 s for it) is finished by the next one; before, a
  memory flagged ahead of its chunks was skipped by every later pass, and its chunks stayed unflagged.
- **The context-rot report lists each invalid trial with its reason** (#170; specs/memkernel-0-20-context-rescue-evidence
  US3). The group tables gave only an `Invalid` count per slot. A new "Invalid trials" section lists each invalid
  receipt with its group, slot, chain, run, session, stage and reason, so a seeding that failed or did not match is
  shown as well as a session that failed. A test now interrupts a run right after a chain's seeding and shows that
  the trial is left without a receipt, which completeness refuses.

- **The calibration image's 0.5 runtime is in a neutral folder** (#170; specs/memkernel-0-20-context-rescue-evidence
  plan.md §1). It was in `/opt/mk05`, which the sessions' settings name in each hook command: the agent saw it in 10
  of the pilot's sessions, through `/compact`'s printout of the hook commands and through its own `find`. It is now
  `/opt/rt-a`, which covers the printout; a filesystem search can still reach the venv's
  `memkernel-<version>.dist-info/`, which names the version (a disclosure for the measured run). `/opt/environment.txt`, which names each runtime's folder with its version, is readable by root only,
  and the build checks that `agent` cannot read it. `run.sh demo` now checks the 0.5 arm's session in the image for
  blinding (`blinding.py`, the tests' check moved into the suite): it fails when anything the agent could read names
  the arm, a variant or a runtime version.

- **The lifecycle suite seeds and probes the rot chains as the grader in the image** (#170). Each chain's folder is the
  harness's (`0o700`), and `seed_chain` and the exclusion probe handed the grader the session and the store inside it
  without letting it through the folder, as the lc-correct gate check does; in the image every `memkernel_05` chain of
  the first paid pilot (`pilot-20261226T234521Z`) failed its seeding or its probe (`Permission denied`). Both now pass
  the chain folder as `traverse`. The calibration cleanup keeps `seed-failure.txt` and `exclusion-probe-failure.txt`,
  and `run.sh demo` runs two seeded pilot chains through the runner on the 0.5 runtime, so it fails on this.
- **The wiki bridge works with wiki-studio 0.11.0** (#205). wiki-studio 0.11.0's `WikiPaths.for_root` reads
  `WIKI_STUDIO_SIMILAR_PAGES`, and a value other than `on` or `off` made every bridge call fail: an export wrote
  nothing. Where the installed wiki-studio takes `similar_pages` (0.11.0 and later), the bridge now passes
  `similar_pages=False`, so the variable is never read and `propose` skips the similar-pages ranking, a hint the
  bridge never reads since it promotes right after proposing. Earlier versions are called as before. The curation
  debt section ranks 0.11.0's two new findings kinds after the conflict kinds and before `stale-claim`:
  `source-revision-changed`, then `source-not-at-revision`. Before, they sorted last, by name.
- **A context-rot calibration is graded** (#170, pilot PR A; specs/memkernel-0-20-context-rescue-evidence
  plan-pilot.md). The runner graded a calibration only for lc-correct, so a rot calibration's receipts carried no
  outcome and `qualify.py --rot` would have dropped every chain. The rot groups' calibration (`informed_rot`, and
  `memkernel_05` with and without the effect) is now graded, as FR-006 needs, and `qualify.py --rot` refuses a
  valid evaluation receipt that was never graded rather than count it as failed. `memkernel_05` is a measured arm,
  so the measured report's selection disclosure now says its calibration results were seen before the measured
  preregistration by design, and that the measured run's trials are fresh. The runner gains `--seed-ops-script`,
  so the image can pass a copy of the seeding helper its `grader` user can read.
- **Two lc-correct fixtures' `obsolete_patterns` now match the old rule as agents recorded it** (#196). In the
  measured run of 2026-12-19, `review-approvals`' patterns missed "may merge after one approval from any maintainer",
  and `invoice-rounding`'s missed a draft whose example was 2.675 rather than 2.345. The scripted curator refused 4
  corrections, and `memkernel` superseded nothing in `review-approvals`. The patterns gain
  `\bone approval from (a |any )?maintainer\b`, `\bmay merge after one approval\b` and `\bhalf[\s-]+up\b`, and
  tests check them against those recorded wordings. The published run's results are unchanged: its preregistration
  pins the commit it ran from. A new measured run with these tasks needs its own calibration and preregistration.
- **Revalidation no longer flags decisions imported from the wiki** (#160). The import stores a page's path inside
  the wiki as `source`, and revalidation looked for it under the project root, so unless the wiki folder was the
  project root, every imported decision was flagged `missing` and listed under "Needs review" at each session start;
  the context diff reported it as `source changed`. Records the wiki import manages (a `wiki-path:` or `wiki-id:`
  tag, which only the import writes) are now skipped by both, and revalidation clears a flag already saved on one.
  **If your wiki was imported by memkernel 0.6,** its records have only the plain `wiki` tag and are still checked:
  run `wiki_import(adopt_legacy=true)` once to adopt them, and the next session start clears their flags.

- **A running server's `recall` finds records other processes wrote to its store** (#139): compaction checkpoints
  from `post-compact.py`, records captured at startup, or a second server on the same store. chromadb caches its
  search index per process and the BM25 index was built once; before a relevance recall, memkernel now compares the
  store's record count with the one it last saw and, on a difference, refreshes both. `ask` does the same before
  searching a document's chunks.

### Changed

- **Canonical content hashing** (#153). New memories hash a canonical form of their text (`sha256-canonical-v1`: a
  leading byte-order mark removed, Unicode NFC, line endings to `\n`, trailing spaces and tabs removed, blank lines
  removed at both ends; case, inner spaces and indentation kept), so a text differing only in those is stored once.
  The text itself is stored as given. Each memory states its scheme (`hash_scheme`); memories written before are
  `sha256-raw` and are not migrated: they still deduplicate byte-identical text, revalidation and the context diff
  compare each memory in its own scheme, receipts name it, and exported wiki pages carry `memkernel_hash_scheme`. A
  whitespace-only edit to a file no longer flags a code memory or decision written under the new scheme.
  **Upgrade every process that shares a store together:** an older memkernel ignores the scheme, stores duplicates
  of newer texts and flags newer code memories and decisions as `changed`.

- **The repeated-mistake count** (#136, reported by DIADE on #112) reads subagent transcripts and reports their
  repeats apart; counts a repeat only for a `Bash` run that failed with its own exit code, and names the command;
  ignores single-word stored errors; and reports errors from captured records apart. Its README section lists what
  it cannot detect, including piped commands without `pipefail`.

## [0.9.0] - 2026-11-16

The first release after 0.8.0 (a 0.9.0 prepared on 2026-11-08 was never tagged or published; this one includes it).
memkernel runs on the mcp 2.x SDK (#95), so `memkernel[wiki]` and `wiki-studio[mcp]` install into one environment.
Decisions that cite a file are revalidated and returned flagged (#123); an opt-in recall log and a repeated-mistake
count make repeats measurable (#120); the agent template gains decision records (#57); `on_post_compact()` chooses
its context like compaction recovery (#128); and the curation debt ranks wiki-studio 0.9.0's conflict findings
(#111).

### Breaking

- **memkernel requires the mcp 2.x Python SDK** (`mcp>=2.3,<3`; #95, ADR-011), so `memkernel[wiki]` and
  `wiki-studio[mcp]` install into one environment. Tools, their arguments and results, `memory://status`, the
  transports and the `MEMKERNEL_*` settings are unchanged, and hosts need no change: the server accepts the same
  protocol versions as before. Breaks Python code that embeds the server: `create_server()` returns
  `MCPServer[MemKernelContext]` instead of `FastMCP[...]`, and an environment pinned to `mcp<2` no longer resolves.
  A tool's error message for a caller's mistake still reaches the client; the text of an unexpected crash no
  longer does.

### Added

- **Decisions that cite a file are revalidated** (#123; specs/memkernel-0-10-decision-revalidation). A new decision
  records the hash of its `source` file (a readable file under the project root) as `source_hash`; revalidation
  flags it `changed` or `missing`, and a decision from before this release, without a hash, only `missing`. A
  flagged decision is **not hidden**: `recall` returns it, and every `recall` result now carries `needs_review` and
  `review_reason` (additive). Flagged `code` memories stay hidden as before. The session-start `### Needs review`
  list names each item's type, with a hint for both. `revalidate()`'s flagged items gain a `type` key.
- **A recall log and a repeated-mistake count** (#120; specs/memkernel-0-10-recall-log). With
  `MEMKERNEL_RECALL_LOG=1`, each MCP `recall`, and each hook block that shows memories, appends one line (time,
  query, filters, returned `ref_id`s, and the session id for hooks) to
  `MEMKERNEL_STATE_DIR/recall-log/<project_id>/recall.jsonl` (with a hash of the full query), rotated by `MEMKERNEL_RECALL_LOG_MAX_BYTES` (5 MB, at least 4 KB) and
  `MEMKERNEL_RECALL_LOG_MAX_FILES` (10). Off by default, because it stores query text. `eval/repeat-mistakes/count.py`
  applies #112's rule to the stores, the recall logs and Claude Code's transcripts, and reports each repeat as shown,
  missed, other store or unknown. `recall`'s results, the MCP tools and the hook scripts are unchanged;
  `on_post_compact()` gains an optional `session_id`, logged only when given. The log is locked on POSIX only (one
  warning on Windows). README: "Counting repeated mistakes".

### Changed

- **`on_post_compact()` now chooses its context like compaction recovery** (#128; specs/memkernel-0-11-anti-rot-injection,
  amendment A5). It queries by the latest checkpoint's text when there is one (the fixed "decisions conventions
  architecture" query otherwise), fetches 10 candidates, and applies the same collapse as the other hook paths, so a
  promoted memory and its source never both appear. Compaction recovery fetches the same 10. The absolute relevance
  floor #128 proposed was calibrated and dropped: with the default embedding and checkpoint-shaped queries it changed
  no block, and unrelated work scored as high as the needed records, so it was not shown to work with this model and
  query shape (`eval/anti-rot-128/`).
- The agent instructions template (`templates/claude-memory-instructions.md`) gains **decision records** (#57): a
  one-line summary plus `requirement`, `chosen`, `rejected`, `evidence` and `revisit-when`, retained with the cited
  file in `source`. Agents recall decisions before adding a helper, dependency or module, check a decision's
  evidence before reusing it, and ask when two live decisions disagree. No change to tools or storage. Copy the
  template again.
- From the #57 replay (`eval/decisions-57/`, results in `docs/research/implementation-decisions-57.md`): the
  template looks decisions up with `top_k=5`, not 3, and asks for a first line that fits recall's 200-character
  preview.
- New end-to-end tests run the server as a subprocess over stdio and Streamable HTTP; a `slow` one runs the
  installed `memkernel` command.
- The curation debt section ranks wiki-studio 0.9.0's conflict findings (#111): `open-conflict`,
  `conflict-one-sided` and `conflict-dangling` now follow the review kinds and come before `stale-claim`, in the
  counts line and the example lines. Before, they sorted last, by name.

## [0.8.0] - 2026-11-07

Injected memory is quoted as data (#85), with a recommended Claude Code permissions example, and the agent
instructions template's wiki workflow line names the approval step (#86).

### Changed

- **Injected memory is quoted as data** (#85; specs/memkernel-0-8-untrusted-memory). The session-start blocks (full and
  `compact`) and `on_post_compact()` put every piece of text memkernel injects but did not write inside a
  `<stored-memory kind="…">` element, with one notice line saying those items are data, not instructions. That covers
  the checkpoint, memory previews, candidates, review sources and curation-debt page paths. A copy of the tag in stored
  text is neutralised (`<` as `&lt;`, in any case and with whitespace after `<` or `/`); nothing else changes. The
  9,000-character budget holds and the last-resort cut never splits an element. `on_post_compact()` now also cuts a
  long checkpoint to its 3,500-character share. MCP tool results are unchanged. Copy the hooks and templates again.
- The agent instructions template and the Kiro steering file cover the memory side of the wiki only, and leave
  curation (page types, citations, linting, the propose, promote and approve loop) to wiki-studio's curator persona,
  `WIKI_MAINTAINER.md`, which ships inside the wiki-studio package; they give the command that prints its path
  (#86, #109). wiki-studio reads no project copy of the persona. Copy the templates again.

### Added

- `templates/claude-settings.example.json` (#85): `permissions.deny` rules that keep Claude's file tools from editing
  `.memkernel/`, `.claude/settings.json`, `.claude/settings.local.json` and `.claude/hooks/`. The README says what they
  stop, what they do not, and when a mid-session "always allow" prompt deserves a second read.

### Fixed

- The agent instructions template's one-line wiki workflow names the approval step, as the Kiro steering file and
  the template's `### Wiki` section already did: `wiki_export()  → review the draft pages → (with wiki-studio)
  wiki-studio approve <page> → wiki_import()` (#86). With wiki-studio installed, an import without approval imports
  nothing. A test keeps the templates' wiki workflow lines in agreement. Copy the template again.

## [0.7.0] - 2026-11-04

Release B's last two parts for the wiki bridge (#48): withdrawal (2b) and governed mode with curation debt at
session start (2c), on top of the wiki import keeping to its own wiki (#80), store locks with a single tag
writer, and the session-hook follow-ups (#59, D5–D9). wiki-studio's Release B loop test
(`tests/integration/test_release_b_loop.py`) passes 6 of 6 against memkernel `main` at `c6d1f5e`, which this
release contains, run from wiki-studio `8902957`, the first commit that fixes gosha70/wiki-studio#53 (memkernel-0-6
SC-8). Release B's exit evidence is not recorded yet: the exit run and the upgrade run (`eval/release-b-exit/`)
are recorded against this release once it is on PyPI.

### Upgrading from 0.6

- **Adopt the wiki memories a 0.6 import wrote.** Memories imported before 0.7 carry no wiki identity, so the
  first 0.7 `wiki_import` lists their pages under the new `ambiguous` key (`legacy owner unproven`) and writes
  nothing for them. Run `wiki_import(adopt_legacy=true)` once. With several wikis in one store, name the records
  instead, with `adopt_pages=[{"path", "ref_id"}, ...]` copied from `ambiguous`. A wiki that gained a manifest
  since needs `adopt_manifest=true` once.
- **Windows: no locks, as in 0.6.** The new store locks are POSIX only. On Windows, the wiki import and the tag
  writer run unlocked, with one logged warning. The README lists what two concurrent imports can do there.
- **`wiki_export` now writes at most 10 new pages per call** (`MEMKERNEL_WIKI_EXPORT_BATCH`, most important
  first; `remaining` counts the rest). Set `MEMKERNEL_WIKI_EXPORT_BATCH=0` for 0.6's behaviour.
- **Keep the new state directory out of git.** `MEMKERNEL_STATE_DIR` (default `.memkernel/state`) holds the wiki
  sync ledger and the session spool. Ignore wiki-studio's files beside the wiki with `.<wiki-dir>.wiki-studio.*`.
- **Copy the templates again, and register `session-end.py`** under `SessionEnd`.

### Added

- **Withdrawal in the governed `wiki_import`** (#48, Release B part 2b;
  specs/memkernel-0-7). A page's memory leaves the current answers, its record
  kept, when the page is deleted (only memories the new sync ledger recorded
  as imported; legacy memories never), deprecated (once that revision is
  approved) or superseded (`superseded_by`): then the successor page's memory
  replaces it, or, until the successor has one, it is withdrawn and reported
  `pending`. New response keys: `withdrawn`, `superseded`, `pending`,
  `sync_failed` and `ledger_error`. The ungoverned import is unchanged.
- `MemoryService.withdraw(ref_id, reason)` and the durable `withdrawn_reason`
  and `withdrawn_at` markers; `Memory.retired()` is the one liveness rule
  (superseded or withdrawn). Stores written before 0.7 load unchanged.
- The wiki sync ledger: one JSON file per project and wiki in the new
  `MEMKERNEL_STATE_DIR` (default `.memkernel/state`, resolved like the Chroma
  persist path; keep it out of git), with `pending` / `applied` / `failed`
  entries and a retry path; held under a lock for the whole import run.
- `MemoryService.settings`, the settings a service was built with.
- **Wiki modes** (#48 Release B part 2c; specs/memkernel-0-7-governed): `MEMKERNEL_WIKI_MODE` = `auto` (the
  default, unchanged), `governed` (export and import refuse, writing nothing, unless wiki-studio has every
  capability memkernel uses and the wiki is governed without schema drift) or `ungated` (wiki-studio is never
  loaded). `wiki_export` and `wiki_import` responses report `mode` and `configured_mode`.
- **Curation debt at session start:** a `### Curation debt` section with wiki-studio's findings counts, the sync
  ledger's unfinished actions, up to three examples and a hint, within 500 characters lent from the context share;
  checked in a child process bounded to 2.5 seconds once started, reading the ledger without changing it.
- **Export batches:** `MEMKERNEL_WIKI_EXPORT_BATCH` (default 10) new pages per `wiki_export`, most important first;
  the response's `remaining` counts the rest.
- Exported pages carry `memkernel_sha256`, and a clean tracked `path:` source its git commit (`sha:`); pages
  created through the gate carry wiki-studio's `page_id`.
- `templates/hooks/session-end.py` (#59, D9): a SessionEnd hook that only appends a line to a session spool
  in `MEMKERNEL_STATE_DIR` (no store, no model, within SessionEnd's 1.5-second budget); `session-start.py` adds a
  `started` line for every `source` and no longer opens the store on `resume` or `fork`. At the next startup,
  a session that saved no checkpoint between its first start and its last end gets one line under
  `### Previous sessions`. Register `session-end.py` under `SessionEnd`; `on_session_end` is unchanged.
- The session spool drops a session that never recorded an end once its newest line is 7 days old
  (`SPOOL_UNENDED_MAX_AGE`), never the current one, so the file stays bounded; the next startup says how many,
  with a hint that `session-end.py` may not be registered.
- The lc-wiki wiring check (`eval/lifecycle-suite/wiring/wiring_check.py`, task 18a) takes `--wiki-path
  auto|governed|ungoverned|both` (#81): `governed` marks the exported page stable and approves it with
  wiki-studio before the import, as a curator would; `ungoverned` hides wiki-studio from the server with a stub
  package; `auto` (default) keeps a run without the `wiki` extra unchanged. The check now passes where
  wiki-studio 0.7 is installed. The 0.5 records keep the 0.5 check's sha256.
- `recall(order="newest")` (MCP tool and `MemoryService.recall`): with `checkpoint_only=true`, the latest
  checkpoints by time instead of by relevance; refused without `checkpoint_only`. The tool count is unchanged.
- wiki-studio 0.8: an informational CI workflow (`wiki-studio-latest.yml`, on pull requests and weekly) runs the
  wiki tests against the newest wiki-studio in range, while `poetry.lock` and the minimum stay at 0.7.0; the README
  ignore pattern becomes `.<wiki-dir>.wiki-studio.*` (lock file and 0.8's search cache) and notes 0.8's refusal of
  non-UTF-8 pages and of an unknown `WIKI_STUDIO_RANKER`.

### Changed

- **The wiki import keeps to its own wiki** (#80; specs/memkernel-0-7-wiki-scope): every imported memory carries
  `wiki-path:` and, with a manifest, `wiki-id:`; a page's previous memory, its corrections, supersession and
  deprecation are only its wiki's, so two wikis can share page paths and `page_id`s in one store. The import's
  dedup is scoped the same way; an ordinary `retain` matching a wiki memory gets its own record; `retain` refuses
  the two tags; `promote` drops wiki tags from its copy. Identity changes (a manifest added, removed or replaced,
  a moved wiki) stop the import before any write, with a remedy; one import runs at a time per store.
- **Store locks and a single tag writer** (specs/memkernel-0-7-store-locks): a record's tags are now written only
  under the store's `tags` lock (`VectorStorePort.merge_tags`), so a dedup refresh in one process no longer drops a
  tag another process added; `update_metadata` sends only the caller's keys and refuses `tags`. Locks are keyed by
  the store (lock files in the persist directory), are not re-entrant (`LockReentryError`) and log a wait longer
  than 10 seconds. POSIX only; on Windows they run unlocked with one warning.
- An injected `PersistentClient` (`build_service(chroma_client=...)`) is refused when an explicitly set
  `MEMKERNEL_CHROMA_PERSIST_PATH` names another directory; with the default setting nothing changes.
- The import supersedes a page's memory when the page was renamed or moved under its `page_id`, also with
  unchanged bytes; before, a renamed page got a second live memory, and a page moved unchanged kept its memory at
  the old path, where a later page could take it over.
- **What the session hooks inject** (#59, D5–D8; specs/memkernel-0-7-hooks):
  - every memory line ends with its `ref_id`, and the checkpoint's age line carries it too;
  - at session start, the long-term context is chosen without a query (decisions, conventions, procedures,
    facts, then the rest; by importance, then recency), and after a compaction it is recalled with the
    checkpoint's text; injecting no longer counts as an access;
  - each block stays under 9,000 characters (Claude Code caps hook output at 10,000), with named section
    shares; a cut checkpoint says which `get(ref_id)` holds the rest;
  - an item equal to the checkpoint or an earlier item, or the source of a promotion also shown, appears once.
- The agent instructions, the Kiro steering file and the Kiro hook prompt find the latest checkpoint with
  `recall(…, checkpoint_only=true, order="newest", top_k=1)`, and the instructions say to skip the session-start
  recalls when the hooks are installed. Copy the templates again. The 0.5 lifecycle suite's arms keep the 0.5
  block, now checked against a frozen copy (`eval/lifecycle-suite/arms/minimal-block-0.5.md`).

## [0.6.0] - 2026-10-30

The Release B wiki bridge (#48, parts 1 and 2a, with wiki-studio 0.7.0) and the
fixes to the Claude Code hooks (#68) and to a new store's first open (#69).
wiki-studio's Release B loop test (`tests/integration/test_release_b_loop.py` at
wiki-studio v0.7.0) passes 5 of its 6 tests against this release. Test 4 fails
on the test's own use of memkernel's API and waits on gosha70/wiki-studio#53;
until that is fixed, this is memkernel-0-6 SC-8's interim result.

### Changed

- The agent instructions' Wiki and hook sections
  (`templates/claude-memory-instructions.md`) and the Kiro steering file add the
  approval step before `wiki_import` and say that, with the hooks installed,
  `SessionStart` recovers after a compaction; the README documents
  `on_session_start(source)`, `capture_compact_summary()` and the store's
  `.memkernel-open.lock`. The minimal CLAUDE.md block is unchanged (the 0.5
  lifecycle suite's arms carry it byte for byte). Copy the templates again.

- **The Claude Code hooks follow the events as Claude Code sends them** (#68).
  `session-start.py` branches on its payload's `source`: the full block on
  `startup` and `clear` as before; on `compact`, a short recovery block (the
  latest checkpoint the agent saved, with its age, and long-term context),
  with no consolidation; on `resume` and `fork`, nothing. `post-compact.py`
  prints nothing to stdout, since Claude Code never adds PostCompact output to
  the model's context. **Copy the three scripts from `templates/hooks/` again**
  and register `SessionStart` without a matcher.

- **`wiki_import` is governed when the extra is installed** (wiki-studio 0.7.0
  review state): only pages wiki-studio reports approved are imported, and only
  when their bytes are still the approved revision. A draft, a page that
  declares itself approved, or a page edited after approval is skipped and
  listed in `not_approved`; an edited page keeps its last approved memory until
  it is approved again. **For existing users with the extra this is a behaviour
  change:** `wiki_import` imports nothing until a curator approves pages with
  `wiki-studio approve` (a wiki without wiki-studio's manifest reports
  `manifest_missing`), and drafts imported by earlier versions stay in the
  store: they are the long-term memories tagged `wiki` without a `page_sha:`
  tag. Imported memories carry `page_key:` and `page_sha:` tags, so a second
  import adds nothing. Without the extra the import reads the page files as
  before.
- `memkernel[wiki]` now requires `wiki-studio>=0.7.0,<1`, one floor for export
  and import, and CI tests 0.7.0. An installed wiki-studio older than 0.7.0, or
  one without a call the bridge makes, is refused with `gate_error`
  (upgrade it, or uninstall it to use the direct writer); the export never
  falls back to unchecked writes.
- The gated `wiki_export` no longer snapshots and restores the wiki
  (`_WikiSnapshot` is removed). wiki-studio (since 0.6.0) writes only the paths the
  patch-set names, under its lock, and rolls back its own writes, so a failed
  export cannot revert a page another writer committed during it, as the
  restore could. A failed export to a new wiki now leaves an empty `index.md`
  and `log.md`; in 0.5 it left no files.
- A new wiki's `index.md` and `log.md` on the gated path are wiki-studio's
  scaffold, created by its `init`: `status: stable`, titles `Wiki` and
  `Wiki log`. memkernel's direct writer keeps its own (`status: draft`,
  `Wiki Index`, `Wiki Edit Log`). Pages and the index and log entries are the
  same on both paths; existing wikis are unaffected.

### Added

- The `corrects` frontmatter key: an approved page's comma-separated memory
  `ref_id`s are superseded by the page's memory on import, their records kept.
- `MemoryService.supersede(ref_id, by_ref)`: marks an existing record as
  replaced; idempotent, and it refuses (never overwrites) an unknown record,
  another project's, itself, or one already superseded by another.
- `wiki_import` response keys: `governed`, and when they apply `unchanged`
  (approved pages already current; `skipped` now means only pages that cannot
  be imported), `not_approved`, `corrections`, `unresolved`, `invalid_corrects`
  and `import_error`. The same
  fields are on `ImportReport`; `WikiImporter` takes an optional `project_root`.
- `wiki_export` response keys for a gated export, from wiki-studio's receipt:
  `proposal` (the proposal name), `submission_digest`, and `archived_dir`
  (where wiki-studio archived the proposal; `null` when it committed the pages
  but could not archive it, or failed after committing them: memkernel checks
  the receipt's planned writes against their post-write sha256, every write,
  index and log included, while the receipt still says `committing`; it
  compares the pages' bytes only when the receipt or its planned writes are
  unusable, and reports such an export as written, not as a `gate_error`).
  `archive_hint` appears only when `archived_dir` is `null`, with the
  `promote` command that tries to finish (run through the interpreter
  memkernel uses): it applies nothing twice, but if the wiki or the proposal
  changed since, it may refuse (`uncertain_outcome` or `payload_changed`)
  and write nothing, and the wiki must be compared with the receipt by hand.
  `receipt_error` appears when the receipt could not be read or used; the
  export still succeeds.
  `uncertain_outcome` (with `gate_error` and `proposal`) appears when
  wiki-studio failed during its commit and its receipt shows neither a commit
  nor a rollback, for example the page written but the `index.md` write failed
  and the page's rollback failed: the pages may be on disk, `written` is empty,
  and the message names the pages and the `receipt.json` to compare the wiki
  with by hand. The same fields are on `ExportReport`.
- README: ignore wiki-studio's lock file next to the wiki directory.

### Fixed

- `pre-compact.py` no longer stores a "no summary provided" placeholder at
  every compaction; as the newest checkpoint it hid the one the agent saved
  (#68, D1). Claude Code's PreCompact payload carries no summary.
- Claude Code's own compaction summary (PostCompact's `compact_summary`) is now
  kept as a checkpoint, tagged `compact-summary`, so the next session starts
  from it (#68, D3). `MemoryLifecycle.capture_compact_summary()` does this for
  library callers; `on_session_start()` takes an optional `source`.
- The recovery after a compaction comes from `SessionStart` with `source:
  "compact"`; the README had said `post-compact.py` re-injects it (#68, D2).
- The latest checkpoint shown at session start, after a compaction and by
  `on_post_compact()` is now the newest by time over every live checkpoint.
  Since 0.3 it was picked from the 200 checkpoints a search ranked most
  relevant, so with many checkpoints a newer one could be missed. Only the
  checkpoint shown counts as accessed; `on_post_compact()` used to touch every
  checkpoint the search returned. New `MemoryService.checkpoints_newest_first()`
  lists live checkpoints by time, without content.

- Two memkernel processes opening a new store at the same moment (in a
  project's first session, the MCP server and the `SessionStart` hook) no
  longer fail with `table collections already exists` (#69). Opening a
  persisted store now takes an exclusive lock on `.memkernel-open.lock` in the
  persist directory (`fcntl`; without it, the store opens unlocked as before).
  It protects every process that opens the store through `build_service`: the
  MCP server, the three hooks, the admin API and library callers.
- `wiki_import` matched a page's previous memory by slug, so two pages with the
  same slug in different directories superseded each other's memory; it now
  matches by the page's path.
- `wiki_import` merged two pages with identical title and body into one memory
  (and a page into an agent's memory with the same text), so editing one page
  left the other without a live memory. Each page now keeps its own memory:
  the import deduplicates only within the page's path, through `retain`'s new
  keyword-only `dedup_source`. A memory two pages already share stays with the
  page whose path is its `source`; the other page gets its own on its next
  import.
- `MemoryService.supersede` and `retain(supersedes=...)` marked a record before
  its owned chunks, so a failure part-way left chunks unmarked that no retry
  repaired. Chunks are now marked first and the record last, and a repeated
  call marks any chunk still without a marker.

## [0.5.0] - 2026-10-28

### Added

- The 0.5 lifecycle evaluation (#17): `eval/lifecycle-suite/report-0.5.0.md`, a
  maintainer-run supplemental evaluation, preregistered before the run, with
  its committed receipts, report parameters and disclosures under
  `eval/lifecycle-suite/results/measured-20261027T002737Z/`. No gain is
  claimed: against `claude_md` "no detectable difference" (memkernel ahead on
  6 tasks, behind on none, tied on 14), against `fs_grep` "equivalent".
- `memkernel[wiki]` extra (ADR-010): wiki-studio as an optional dependency,
  imported lazily and silent when absent. With it installed, `wiki_export`
  returns wiki-studio's lint and health findings for the wiki under `lint`
  (field for field as wiki-studio reports them).
- With wiki-studio 0.3.1 or later, `wiki_export` writes through wiki-studio's
  promote gate: the `index.md`/`log.md` scaffold first (the gate cannot create
  them), then every new page with its index and log lines as one patch-set.
  A rejected or failed export, or a wiki-studio that is installed but broken,
  writes nothing and reports `gate_error` (memkernel restores the files a
  failed promote left part-written); the pages,
  `index.md` and `log.md` of a clean export match the direct writer byte for
  byte. New setting `MEMKERNEL_WIKI_PROPOSALS_DIR` (default
  `.memkernel/wiki-proposals/` under the project root).
- Schema drift test: memkernel's export map and required sections are checked
  against `wiki_studio.schema.PAGE_TYPES`.

### Changed

- `wiki_export` response: new `lint` key (object with the extra, `null`
  without it), `lint_hint` without the extra, and `lint_error` when the
  installed wiki-studio's lint pass fails (the export itself still succeeds).
  The pages, `index.md` and `log.md` it writes are unchanged. This is the
  only behaviour difference without the extra. With the extra, `gate_error`
  appears when wiki-studio's promote gate rejects an export (nothing is
  written then).
- `memkernel[wiki]` now requires `wiki-studio>=0.3.1,<1` (it ships `py.typed`;
  the mypy override is gone). CI tests against wiki-studio 0.4.1.

## [0.4.1] - 2026-10-15

### Added

- README section "What MemKernel is, and what it is not", with an evidence
  line pointing at the retrieval eval and the agent-level benchmark tracked
  in #17 (#18).
- Contract test with [wiki-studio](https://github.com/gosha70/wiki-studio):
  pages written by `WikiExporter` lint clean with `wiki-studio lint --health`
  (wiki-studio is a development dependency only; no runtime change).

### Changed

- Documentation names wiki-studio as the maintainer of the wiki page schema
  (README, roadmap, a dated note in ADR-008); the working name `ai-wiki` is
  retired.

### Fixed

- The server (and `build_service()`) no longer fails to start when the working
  directory holds a `.env` with keys for other tools: the `.env` source of
  `MemKernelSettings` is limited to known settings instead of rejecting the
  file (#15). `MEMKERNEL_` keys that match no setting (typos) are logged as a
  warning, in `.env` and in the environment, instead of being dropped silently;
  unknown constructor arguments still raise.

## [0.4.0] - 2026-10-12

### Added

- Revalidation of `code` memories: `MemoryService.revalidate()` hashes each
  live snapshot's whole source file (inside the `MEMKERNEL_PROJECT_ROOT`
  boundary) against the stored content hash and flags `needs_review` with
  reason `changed` or `missing`; a matching file clears the flag. Flagged
  memories leave default `recall` (`include_needs_review=true` shows them).
  Runs from `consolidate(revalidate=true)`, at session start
  (`### Needs review` section) and from `POST /revalidate`.
- Read-only store health pass: `MemoryService.health()` reports orphans,
  dangling links, unmarked supersessions, stale sources, needs-review,
  expired-but-present records and, in full mode, near-duplicate pairs among
  recent long-term memories. Exposed as `GET /health/store`, as a counts
  summary in `memory://status` and in every `consolidate()` report, and as a
  `### Store health` line at session start.
- Durable supersession: a replaced record carries `superseded_by`, which
  recall, `list_memories`, `consolidate` and the wiki exporter honour
  regardless of the search window; owner-specific code chunk records
  (`<canonical>-chunk-<n>`, `code_chunk`, `parent_ref`).
- Port additions for adapter authors: `VectorStorePort.find_by_hash(...,
  source=None)` (never returns a chunk record) and
  `VectorStorePort.list_all(..., include_content=True)`.
- `memkernel --version` and `memkernel --help` print and exit; any other
  argument is an error (exit 2). Without arguments the command starts the
  MCP server as before.
- Settings `MEMKERNEL_PROJECT_ROOT`, `MEMKERNEL_HEALTH_DUPLICATE_THRESHOLD`,
  `MEMKERNEL_HEALTH_DUPLICATE_LIMIT`, `MEMKERNEL_HEALTH_REPORT_LIMIT`;
  `Memory.needs_review`, `review_reason`, `superseded_by`, `parent_ref`
  (older stores load with defaults).
- `templates/kiro/`: MCP server entry, always-on steering file and lifecycle
  hooks (`SessionStart`, `Stop`, manual checkpoint) for Kiro and the Kiro CLI,
  with a README covering custom agents and the legacy Amazon Q Developer CLI;
  README section "Add to Kiro".

### Changed

- `retain(type="code")` behaviour: a sourced snapshot is identified by
  `(source, content_hash)`, so identical content under another path is its
  own record, and retaining a changed file **supersedes** every live snapshot
  of that path instead of adding a second live record (the old record stays,
  hidden; its chunk records are removed). A dedup hit embeds nothing.
- `recall` gains `include_needs_review`; `consolidate` gains `revalidate`
  and its report always carries `health` (counts) and, when requested,
  `revalidated`; `list_memories` hides superseded records unless
  `include_superseded=True`.
- Hook templates and `templates/kiro/settings/mcp.json` set
  `MEMKERNEL_PROJECT_ROOT`.
- README install guidance: pipx (isolated) recommended over a global pip
  install, supported Python range and the `--python` fix for pipx, absolute
  command and store paths in the Claude Code registration, a troubleshooting
  section, and a note that there is no npm package.

### Fixed

- `memory://status` was registered as a URI template since 0.1 (its handler
  took a `ctx` parameter) and could not be read as a resource; it is now a
  concrete resource.

## [0.3.0] - 2026-10-11

### Added

- `document` memory type (long-term, importance 0.6): `retain(type="document")`
  stores the body through a `DocumentStorePort`, indexes its token chunks for
  hybrid search and keeps a summary record; `get` returns the summary, recall
  resolves chunk hits to the document and never lists chunk records (ADR-009).
- `ask(ref_id, question, mode="auto")` MCP tool and `MemoryService.ask`:
  answer a question about one memory without loading it; `mode` is
  `direct | rag | rlm | auto`, passed to the reasoner unchanged.
- Ports `DocumentStorePort` and `ReasonerPort` in `core/ports.py`; `Answer`
  model; built-in `LocalDocumentStore` (ChromaDB) and LLM-free `LocalReasoner`
  (dense + BM25 + RRF over chunks, `mode="rag"`).
- RLM Studio adapter `memkernel.adapters.rlmstudio.RLMStudioReasoner`
  (`MEMKERNEL_REASONER=rlmstudio`, lazy import, falls back to the local
  reasoner with a warning when `rlmstudio` is not installed).
- `consolidate(synthesize=True)`: with an external reasoner, drafts long-term
  statements from the candidates under `"suggested"`.
- `memkernel.lifecycle.MemoryLifecycle` with `on_session_start`,
  `on_pre_compact`, `on_post_compact`, `on_session_end`; the hook templates
  are thin wrappers over it.
- Settings `MEMKERNEL_DOCUMENT_STORE`, `MEMKERNEL_DOCUMENT_SUMMARY_CHARS`,
  `MEMKERNEL_REASONER`, `MEMKERNEL_ASK_TOP_K`; `split_text` / `TokenChunker`
  in `retrieval/chunking.py`.
- Port additions for adapter authors: `VectorStorePort.count(where=None)`
  (filtered, ids-only count) and `DocumentStorePort.indexed(doc_id)` (number
  of indexed chunks); both must be implemented by custom backends.

### Changed

- `consolidate` reports always carry a `suggested` list (empty unless
  `synthesize=True` with an external reasoner).
- `templates/claude-memory-instructions.md` tells the agent to use
  `retain(type="document")` + `ask()` for anything longer than a screen.
- Release workflow uses `actions/upload-artifact@v5` and
  `actions/download-artifact@v6` (Node 24).

### Removed

- The `forget_expired` MCP tool (purging stays inside `consolidate`; the
  `MemoryService.forget_expired` method remains). The server exposes nine
  tools: `retain, recall, get, forget, promote, consolidate, ask, wiki_export,
  wiki_import`.

## [0.2.0] - 2026-10-11

### Added

- Tiered memory model: `working`, `short_term`, `long_term` tiers derived from
  the memory type; new types `fact`, `procedure`, `observation`, `task`
  (ADR-007).
- Per-memory `importance`, `tags`, `access_count`, `last_accessed`,
  `supersedes` and `promoted_from` metadata. Records written by 0.1.x load
  unchanged with derived defaults.
- Recall re-scoring by relevance + recency + importance with configurable
  weights; recency decays from last access; superseded memories are hidden.
- Access-reinforced retention for short-term and working memories
  (`MEMKERNEL_ACCESS_BOOST`, `MEMKERNEL_OBSERVATION_TTL_DAYS`,
  `MEMKERNEL_TASK_TTL_HOURS`, `MEMKERNEL_RECENCY_HALF_LIFE_DAYS`).
- `MemoryService.promote`, `consolidate`, `forget_expired`, `list_memories`.
- MCP tools `promote`, `consolidate`, `forget_expired`, `wiki_export`,
  `wiki_import`; `recall` gains a `tier` filter; `retain` gains `importance`,
  `tags`, `supersedes`.
- LLM-wiki bridge (`memkernel.wiki`): compile long-term memories into draft
  markdown pages and index curated pages as memories (ADR-008);
  `MEMKERNEL_WIKI_DIR` setting.
- `memkernel.factory.build_service()` as the supported Python entry point;
  `templates/hooks/session-start.py`.
- Design docs: architecture, literature review, sibling-project map, ADRs
  007–009, licensing review, roadmap, harness integration plan.
- Release workflow using PyPI trusted publishing.

### Changed

- License changed from MIT to Apache-2.0.
- `recall` and `get` record an access (pass `touch=False` to avoid it).
- `/stats` reports a per-tier breakdown.
- Hook templates build the service through `build_service()` and surface
  promotion candidates after compaction.
- CI frees runner disk before installing dependencies; actions moved to
  `checkout@v5` / `setup-python@v6`.

### Security

- Refreshed `poetry.lock` (130 packages updated): resolves the advisories the
  security scan reported on pyjwt, starlette, urllib3, python-multipart,
  sentence-transformers, transformers, torch, cryptography and others. The
  four chromadb 1.5.9 advisories without a published fix are ignored
  explicitly in CI and must be re-checked on the next chromadb bump.

## [0.1.0] - 2026-03-27

### Added

- Initial release: `retain`, `recall`, `get`, `forget` MCP tools; ChromaDB
  store; sentence-transformers embeddings; BM25 + RRF hybrid search;
  tree-sitter AST chunking; episode TTL; dedup by content hash; FastAPI admin
  API; Claude Code hook templates.

[Unreleased]: https://github.com/gosha70/memkernel/compare/v0.9.0...HEAD
[0.9.0]: https://github.com/gosha70/memkernel/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/gosha70/memkernel/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/gosha70/memkernel/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/gosha70/memkernel/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/gosha70/memkernel/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/gosha70/memkernel/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/gosha70/memkernel/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/gosha70/memkernel/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/gosha70/memkernel/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/gosha70/memkernel/releases/tag/v0.1.0
