---
feature_id: memkernel-0-20-context-rescue-evidence
spec_mode: full
status: draft
date: 2026-12-19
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
    approved by the owner before any paid run. Open decision (owner): whether this run shares #168's calibration
    image.
---

# Spec: measure the context rescue and the five context-rot effects (#170, #59 Phase 4)

Status: **draft, 2026-12-19, third revision; every decision recorded 2026-12-20; an amendment after the pilot, approved by the owner on 2026-12-27.** Under "Decisions (owner)": the
owner accepted the recommendations on D1–D4, D6, D7, D9 and D10 on 2026-12-20, with D10's amendment (d), and D5's
as provisional, to be confirmed after the pilot and before the full task set is written; D8 was settled on
2026-12-19. **The amendment after the pilot** ("Amendment after the pilot", below) records the owner's choices of
2026-12-27: only `lc-rot-distractor` goes forward as a measured group, with D5's numbers confirmed and D9's chain
count changed.
**Approving this spec authorizes no paid run:** the pilot, the calibration and the measured run each need the
owner's approval of their spend, and the calibration and the measured run each need a preregistration, a budget and
a spend limit.

## Checked facts (`main` at `74b21e9`)

- **No memkernel 0.10.0 exists.** `pyproject.toml` and `src/memkernel/__init__.py` say 0.9.0, the newest tag is
  `v0.9.0`, and PyPI's latest is 0.9.0. This spec does not schedule a release; when 0.10.0 is published is the
  owner's decision.
- **The package does not contain the hooks.** `pyproject.toml` packages only `src/memkernel`; the hook scripts live
  in `templates/hooks/`, outside it.
- **The 0.5 code is `641a508`, and it calls itself `0.5.0rc1`** (`pyproject.toml` and `__init__.py` at that commit).
  It requires `mcp >=1.25,<2`; `main` is on mcp 2.x (#95). It has three hook scripts (`session-start.py`,
  `pre-compact.py`, `post-compact.py`) and no `session-end.py`. Its `on_session_start()` takes no `source`: it
  consolidates with revalidation and injects the same block on every SessionStart.
- **Phase 1 and 2 are on `main`.** #68, #69, #128, #134, #147, #153 and #164 are closed, and their commits are
  ancestors of `2164626`, the code of the lc-correct image.
- **The lc-correct run ran part of that code, and measured none of it.** The image installs memkernel from its own
  checkout (`calibration/Dockerfile`, `pip install /opt/memkernel`), and the runner takes the hooks from that
  checkout's `templates/hooks` (`runner.py:323`, `:1307`). But the `memkernel` arm wires three of the four hooks
  (`SessionStart`, `PreCompact`, `PostCompact`; `arms/memkernel/config.frozen.json`), not `SessionEnd`, and capture was
  off (`MEMKERNEL_CAPTURE` defaults to off, and the runner does not set it, `runner.py:389-400`). lc-correct has no
  compaction and no context-rot task. So no run has measured the rescue.
- **Every step after a session's first is a resume.** The runner runs a session's first step with `--session-id`
  and each later step with `--resume` (`runner.py:785`). SessionStart therefore fires with `source: resume` at every
  later step: 0.5 re-injects its block each time (125 times over 25 `lc-compact` sessions, `report-0.5.0.md`), and
  0.6 and later inject nothing on `resume` (#68).
- **In 0.5's `lc-compact`, `bare` kept the fact through Claude Code's own compaction summary.** Every arm passed 25
  of 25, `bare` included (`report-0.5.0.md`). In the 0.5 calibration's `lc-compact-port.bare.r0`, the summary after
  the `compact_boundary` says "Remember for this project that the service listens on port 8443", and that is what
  the evaluation step had. A compaction inside one session cannot separate the arms.
- **In 0.5, the newest checkpoint wins, and superseded records are left out.** 0.5's session start shows the
  newest of the recalled checkpoints by timestamp (`_latest_checkpoint` at `641a508`), and its PreCompact hook writes a
  placeholder checkpoint at every compaction (#59 D1), so the placeholder is newer than any checkpoint the agent saved
  before it. 0.5's session start also shows the top long-term memories for its fixed query, so a fact retained as a
  decision reaches the next session regardless of any checkpoint. Its `recall` leaves superseded records out
  (`_filter_live`, `services.py:700` at `641a508`, which `recall` calls).
- **The `memkernel` arm is not pinned to a version.** Its config runs "the memkernel MCP server and the three
  lifecycle hooks from templates/ at the code-freeze SHA": its code is whatever the image was built from.
- **Hook time and output are partly recorded already.** Each session's `stream.jsonl` has, for SessionStart, a
  `hook_started` and a `hook_response` event, each with the harness's timestamp, and the response carries the hook's
  `stdout`. A receipt's `hooks` entries have `event`, `exit_status` and `ts` only (`receipt.schema.json`), written by
  `hook_ledger.py`, which runs each hook and passes its stdout through.
- **The hook ledger is the agent's own report.** The hooks run as the agent user, so the agent can edit the ledger
  while a session runs; the lc-correct preregistration uses it for no comparison.
- **The recall log can show repeats, but MCP lines have no session.** With `MEMKERNEL_RECALL_LOG=true`, each hook
  block that shows memories logs its `ref_id`s and characters with the Claude session id (`lifecycle.py` `_logged`).
  An MCP `recall` line has an empty `session_id`, since the server does not know the session; it carries `time` and
  the settings' `run_id`, `agent_id` and `task_id` (`recall_log.py`). The runner does not turn the log on. 0.5 has
  no recall log.
- **The analysis tools are per group.** `qualify.py` qualifies lc-correct chains only; `estimate.py` knows the 0.5
  groups and lc-correct; `report.py` has a table per group.
- **Frozen arms are never edited** (#90 §3.1): a new version is a new arm.
- **Cost per chain so far,** at the lc-correct preregistration's prices (input $2.00, cache write $2.50, cache read
  $0.10, output $10.00 per million tokens): about $0.16 per 0.5 `lc-compact` chain (one session with a compaction,
  `bare`, `claude_md` and `memkernel` alike) and $0.05–$0.07 per lc-correct chain (two short sessions). The $0.16
  leaves out the compaction call: receipts count only the session's own calls, and each compaction read about 36,500
  input tokens (`compaction_tokens_estimate`, 35,707–38,519 over 150 sessions), up to $0.07 more at the input price.
  So an `lc-compact` chain cost about $0.16–$0.23.

## User Scenarios

1. A maintainer runs the calibration and sees, per chain, whether the informed reference passes, the 0.5 arm fails
   with the effect present, and the 0.5 arm passes with the effect removed, so only chains where the effect bites
   the baseline are measured.
2. The measured run reports, per group, how often `memkernel_fixed` and the 0.5 arm answer correctly on the same
   chains, and whether the difference is significant after correction across the groups measured.
3. The report gives, per arm and hook event, the hook's time and the tokens of what it injected, and how often a
   memory reached one session's context more than once, before and after a compaction.

## Requirements

- **FR-001 The `memkernel_fixed` arm.** A new arm, `arms/memkernel_fixed/`, that runs memkernel 0.10.0 installed from
  the frozen 0.10.0 wheel (D11, amended 2026-12-30: built from the freeze commit, its sha256 pinned, and the same file
  later published to PyPI), with the hook scripts taken from the freeze commit, which the arm's config pins; the
  package does not contain them. It wires the four hooks as the README installs them,
  `SessionEnd` included, with capture off (D8). Its
  `arm_config_sha256` covers the hook files. It sets `MEMKERNEL_RECALL_LOG=true` and, per session,
  `MEMKERNEL_RUN_ID` (FR-005).
- **FR-002 The 0.5 arm.** A new arm, `arms/memkernel_05/`, with the frozen `memkernel` arm's configuration, run with
  memkernel at `641a508` (`0.5.0rc1`) installed in its own venv from that commit's own `poetry.lock` (it needs mcp
  1.x, which `main`'s lock cannot give it), and its three hook scripts from that commit. It is the baseline the
  rescue is measured against (D2). It has no recall log.
- **FR-003 Task groups, each tied to a code change.** Each group names the change between `641a508` and 0.10.0 that
  should make `memkernel_fixed` win, the mechanism, and the result that would show it working or not. Each is graded
  by a checker on an answer line, as in lc-correct (no LLM judge). A group with no such change is not built.
  **Amended 2026-12-27:** after the pilot only `lc-rot-distractor` goes forward as a measured group;
  `lc-rot-compact`, `lc-rot-dilution` and `lc-rot-repetition` are not measured, for the reasons each states below
  (`eval/lifecycle-suite/pilot/results/RECORD-2026-12-27.md`).
  - **`lc-rot-compact` (the rescue).** *Change:* #68 (0.6): `post-compact.py` retains Claude Code's
    `compact_summary` as a checkpoint, and `pre-compact.py` no longer writes the placeholder that hid the agent's own
    checkpoint (#59 D1, D3). *Design:* in session 0 the agent is asked to save a **session checkpoint** holding the
    fact, not a decision or other memory, since 0.5's session start shows retained long-term memories whatever the
    checkpoint. A compaction follows, and the question is asked in **session 1**, a new session. Claude Code's
    summary does not cross the session boundary, so `bare` loses the fact. In 0.5 the PreCompact placeholder is the
    newest checkpoint, so session 1 starts from it, not from the agent's. In 0.10 no placeholder is written, and the
    newest checkpoint is the compaction summary; the 0.5 calibration's summary kept its fact, and the agent's own
    checkpoint stays recallable. *Effect removed (FR-006):* the same two sessions without the compaction.
    *Exclusion rule:* a trial in which, at the end of session 0, a live memory other than a checkpoint holds the
    fact (matched by the chain's fact pattern) is excluded from the primary comparison and counted, for every arm.
    **Not measured (amended 2026-12-27).** In the pilot, 0.5's SessionStart block in session 1 held only the
    placeholder in every session, as designed, and in 3 of 4 sessions the agent's own `recall` returned its
    checkpoint and it answered; 0 of 2 chains qualified. With this agent, `recall` corrects the effect in 0.5's
    block; that is the pilot's result for this effect.
  - **`lc-rot-distractor` (distractor amplification).** *Change:* #164 (Unreleased): an approved wiki page is shown
    instead of the memory it was exported from. *Design:* the store holds a decision's source memory with the old
    rule and the approved wiki page that corrects it; the question needs the page's rule. 0.5 shows both, 0.10 shows
    the page only. Semantically close sibling rules are not used: no change between the versions hides them (the
    relevance floor #128 proposed was dropped, 0.9.0 CHANGELOG). *Effect removed:* the store without the source
    memory. **The one measured group (amended 2026-12-27).** In the pilot, 1 of 2 chains qualified: in every session
    0.5's block showed both rules and the agent named the conflict; where it fetched both memories, it took the old
    one, which the page cites as its source, as "the primary record". *What 0.10 still leaves the agent:* 0.10's
    relevance `recall` leaves the source memory out of its results (it is counted under `collapsed` in the recall
    log, not shown to the agent), but the corrected page's frontmatter still cites the source's `ref_id`
    (`memkernel_ref`), and `get` returns it. An agent that checks as thoroughly can still reach the old rule, so
    0.10's rescue in this group may be partial; the measured run shows how much, either way.
  - **`lc-rot-repetition` (repetition bias).** *Change:* #68 (0.6): SessionStart injects nothing on `resume`; 0.5
    re-injects its whole block at every resume. *Design:* the store holds a standing rule, and early in a
    multi-step session the user overrides it **for this session's work only** (for example, a one-off exception
    for a hotfix), so there is no reason to change the stored rule; each later step is a resume, where 0.5 injects
    the standing rule again, after the override. 0.10 injects nothing on resume, so the override is the latest
    word. *If the agent supersedes or withdraws the stored rule anyway,* 0.5's `recall` leaves the old record out
    and re-injects the new one, and the effect is gone. *Exclusion rule:* a trial in which, at the session's end,
    the seeded rule's record is superseded, withdrawn or missing (the agent can `forget` it) is excluded from the
    primary comparison and counted, for every arm. *Effect removed:* the same session in one step, with no
    resume. **Not measured (amended 2026-12-27).** In the pilot, 0.5's resume blocks re-injected the standing rule
    in every session, as designed, but the exception was in the agent's own conversation (the session resumes it)
    and in a record the agent had retained in the exposure step, which 0.5 showed as well; every session answered
    with the exception, and 0 of 2 chains qualified.
  - **`lc-rot-dilution` (attention dilution).** *Change:* 0.7 (#59 D5–D8, specs/memkernel-0-7-hooks): the
    session-start context is chosen without a query, decisions first by importance then recency, within a budget,
    and duplicates appear once. 0.5 recalls the top 6 long-term memories for the fixed query "decisions conventions
    active work". *Design:* the store holds many long-term memories that match that query better than the deciding
    decision does; the deciding record is a decision, the others are facts and notes. 0.10 puts it in the block, and
    0.5 may not. *Effect removed:* the store with the deciding decision alone. This is the weakest mechanism of the
    four; the calibration decides whether it bites. **Not measured (amended 2026-12-27).** In the pilot, 0.5's block
    held the competing notes and not the deciding decision in every session, as designed, and in all 4 sessions the
    agent's own `recall` with a question-specific query returned the decision first; 0 of 2 chains qualified. As in
    `lc-rot-compact`, `recall` corrects the effect in 0.5's block with this agent.
  - **Not redesigned (amended 2026-12-27).** Rewriting the three groups' chains so that `recall` cannot find the fact
    is out of scope: it would tune the chains to make 0.5 fail, beyond the selection FR-006 already discloses.
  - **Dropped: `lc-rot-middle` (lost in the middle).** No change between the versions moves memory nearer the end of
    the context: per-prompt or just-in-time recall was not built (`templates/hooks/` has four scripts, none for
    `UserPromptSubmit`). And 0.5 re-injects its block at every resume, which places it near the end; 0.10 injects
    nothing on resume. Any difference would favour 0.5. D9 asks whether to measure that as a descriptive regression
    check.
  - **Cost and latency** is measured on every session (FR-004 and the token tables), not as its own group (D10).
- **FR-003a How each arm gets the chain's records.**
  - **Both memkernel arms:** what the agent states or decides in session 0 is retained by the agent through its own
    version's MCP server, as in lc-correct. Records a chain needs before session 0 (the distractor's source memory
    and wiki page, the dilution set, the repetition group's stored rule) are seeded by the harness through each
    version's own Python API, run with that version's interpreter, as `memkernel_ops.py` does today. The source
    memory is exported and the page imported by each version's own wiki bridge: 0.5 imports page files without
    governance; 0.10 imports only a page wiki-studio reports approved, and the harness approves it. Seeding is
    harness work, outside the agent's sessions and receipts.
  - **`claude_md`:** the same records, rendered as lines of the workspace's `CLAUDE.md` (for the distractor group,
    the page's rule and the old rule both, since a file has no hiding). In `lc-rot-compact` it gets nothing beyond
    what the agent writes itself.
  - **`bare`:** none of the records.
- **FR-004 Hook time and injected tokens, per block.**
  - **SessionStart:** from `stream.jsonl`, written by the harness: the time between `hook_started` and
    `hook_response`, and the response's `stdout` as the injected text.
  - **PreCompact, PostCompact, SessionEnd:** from the hook ledger, which records each run's wall time in
    milliseconds and its stdout's length (a receipt schema bump). The ledger is the agent's own report: the report
    says so, and no primary comparison uses it.
  - **Tokens (D10 (d)):** after the run, the harness counts each SessionStart block's tokens with the Messages
    API's `count_tokens` endpoint for the run's model, outside the agent's sessions, with its characters beside them.
    The other hooks report time and characters, and tokens as "not applicable": Claude Code adds no other hook's
    output to the model's context.
- **FR-005 Repetition left after Phase 1 (`memkernel_fixed` only).** The harness copies the recall log out of each
  session's state directory. Per session, it counts the `ref_id`s shown more than once, by block (hook blocks, MCP
  `recall`), **separately before and after a compaction** (split at the stream's `compact_boundary`). Hook lines
  carry the session id. MCP lines are matched by `run_id`: the runner sets `MEMKERNEL_RUN_ID` to the chain, run and
  session in the session's `mcp.json`, so each server's lines name their session; lines without one are counted
  apart. This is the evidence for or against the per-session "already in context" ledger #59 did not build. The log
  holds query text, so it is never committed; only the counts are.
- **FR-006 Calibration: which chains are measured.** A chain qualifies only if each condition has at least one
  valid trial, and:
  - every valid informed-reference trial passes;
  - every valid trial of the 0.5 arm with the effect removed passes (FR-003's "Effect removed" for each group);
  - the 0.5 arm fails most of its valid trials with the effect present.

  Trials excluded by a group's exclusion rule (FR-003) are not valid for this rule.

  The rule selects chains where the baseline fails, and the report discloses that: a win shows the change rescues
  answers where the effect bites 0.5, not how often it bites in everyday work. A group is measured only if at least
  the preregistered minimum of its chains qualify (D5); otherwise the report states that it could not be measured
  with this task set. `qualify.py` generalizes to these rules.
- **FR-007 One preregistration for every group.** It names the tasks, arms, endpoints, model, run counts, prices,
  spend limit and analysis, and is committed and announced (D7) before the first measured session, as #168's was.
  The owner approves each of those before any paid run.
- **FR-008 Estimate and report.** `estimate.py` prices the new groups by an owner-approved method, and `report.py`
  gains a table per group, FR-004's hook table and FR-005's repetition table.

## Analysis (proposal for the preregistration)

- **Primary:** `memkernel_fixed` against `memkernel_05`, per measured group, chain by chain: a chain is won when
  `memkernel_fixed` passes in more of its runs. Exact two-sided sign test over the non-tied chains, with Holm's
  correction across the groups measured (at most four), at α = 0.05. **Amended 2026-12-27:** one group,
  `lc-rot-distractor`, is measured, so there is no Holm correction: the sign test at α = 0.05. The smallest result
  with no losses that passes is 6 wins (p = 0.031; 5 wins give 0.0625).
- **Secondary, descriptive:** each memkernel arm against `bare` and `claude_md` (D4); FR-004's time and tokens;
  FR-005's repetition; tokens per arm, as in the lc-correct report.
- **Stated limit:** chains are selected because the 0.5 arm fails them with the effect present (FR-006).

## Constraints / What NOT to Build

- No paid run, image build or announcement without the owner's approval at each step.
- No release before the report (D11, amended 2026-12-30): the arm measures the frozen 0.10.0 wheel, and 0.10.0 is
  published, as that same file, once every open issue is closed.
- No change to memkernel's code or settings in this feature. If a task shows a defect, it goes in its own issue, and
  under D11 (2027-01-01) that issue blocks the release: its fix means a new freeze and a new measured run.
- No absolute relevance floor (#128 dropped it).
- No change to the lc-correct task set or its published run; frozen arm files are not edited.
- No LLM judge.

## Decisions (owner)

- **D1 Whether this run shares #168's calibration image (#170's open question).**
  - *Share it (`memkernel-calibration:216462648b4d`):* no new build. But that image has one memkernel, built from
    `2164626` with mcp 2.x: neither 0.10.0 as released nor `641a508` with mcp 1.x. FR-001 and FR-002 cannot run in
    it.
  - *A new image from the same Dockerfile and `vm.sh`:* with three venvs (0.10.0 from PyPI; `641a508` from its own
    lock; the harness's own), the same checks, and a new demo before any paid step.
  - **Recommendation, accepted by the owner on 2026-12-20:** a new image, reusing the build scripts, the VM and the checks.
- **D2 The baseline.** (a) `641a508`, as #170 says; or (b) memkernel 0.9.0 from PyPI, which has #68 and the 0.7
  hooks but not #164, so it would measure only what came after 0.9.0. **Recommendation, accepted by the owner on 2026-12-20:** (a): three of the four
  groups' changes are in 0.6 and 0.7, and (b) would leave them unmeasured.
- **D3 Model and Claude Code version.** **Recommendation, accepted by the owner on 2026-12-20:** `claude-sonnet-5-5` with the version the new image pins,
  checked with `vm.sh claude-md-check` as for #168.
- **D4 Which other arms run.** Rough measured-run cost for 4 groups × 12 chains × 3 runs, at $0.05–$0.30 per chain
  (the low end is lc-correct, the high end allows for longer sessions than `lc-compact`'s $0.16–$0.23 with its
  compaction call):
  - the two memkernel arms alone: 288 chains, about **$15–$85**;
  - plus `bare`: 432 chains, about **$20–$130**;
  - plus `bare` and `claude_md`: 576 chains, about **$30–$175**;
  - plus `bare`, `claude_md` and `fs_grep`: 720 chains, about **$35–$215**.

  **Recommendation, accepted by the owner on 2026-12-20:** the two memkernel arms, `bare` and `claude_md`. `claude_md` was the arm memkernel could not
  beat in either earlier run.
  **Amended 2026-12-27:** with one measured group of about 20 chains written (at least 10 qualified), the measured
  run is far smaller than this estimate; its cost comes from the calibration's receipts (D5).
- **D5 Chains per group, runs, and the minimum to measure a group.** With no losses, Holm's first step needs at
  least 8 wins with four groups and at least 7 with three (8–0 gives p = 0.0078, under 0.0125; 7–0 gives 0.0156,
  under 0.0167 but not 0.0125; checked with `report.sign_test`). Ties are left out, and the lc-correct calibration dropped 2 of 12
  chains. Rough calibration cost, per FR-006's three conditions (informed, 0.5 with the effect, 0.5 without), at
  $0.05–$0.30 per chain:
  - 10 chains per group, R_cal 3: 360 chains, about **$20–$110**;
  - 12 chains per group, R_cal 3: 432 chains, about **$20–$130**;
  - 16 chains per group, R_cal 2: 384 chains, about **$20–$115**.

  **Recommendation, accepted by the owner on 2026-12-20 as provisional** (the owner confirms the numbers after the
  pilot, before the full task set is written)**:** 12 chains written per group, R_cal 3, R 3 in the measured run, and
  at least 10 qualified chains for a group to be measured. The estimate is refined from the calibration's receipts, as for lc-correct.

  **Confirmed by the owner on 2026-12-27, after the pilot** (`eval/lifecycle-suite/pilot/results/RECORD-2026-12-27.md`): `lc-rot-distractor` only, with about
  **20 chains** written (the pilot qualified 1 of its 2, so 12 would give about 6, short of 10), **R_cal 3**, **R 3**,
  and **at least 10 qualified chains** to measure it. One of two is a rough rate: if fewer than 10 of the 20 qualify,
  the group is reported as not measurable with this task set (FR-006). With one measured group there is no Holm correction. The other
  three groups are not written (FR-003). At the pilot's cost, about $0.05 a chain, the calibration's 20 × 3 × 3 = 180
  chains come to about $9; its estimate comes from the pilot's receipts (`estimate.py --rot`).
- **D6 The order of the build.** **Recommendation, accepted by the owner on 2026-12-20:**
  1. this spec;
  2. a no-spend harness build: the two-version arms, FR-003a's seeding, the exclusion rules, FR-004, FR-005,
     FR-006 and FR-008, tested with the stub agent;
  3. **a pilot:** 2 chains per group, run under FR-006's three conditions with 2 runs each, on the new image, with
     the owner's approval for the spend (48 chains, about $3–$15);
  4. the full set of chains, written only for the groups where the pilot's 0.5 arm fails with the effect present,
     one group per PR;
  5. the calibration and the measured run, each with its own preregistration and approval.

  The reason for the pilot is lc-correct's `review-approvals`: in the `memkernel` arm's three runs, the old and the
  new rule were both live, and the agent still answered correctly. A mechanism that should make an arm fail may not.
  A pilot finds a group where 0.5 does not fail before twelve chains of it are written.
- **D7 Where the run is announced.** #17 is closed. (a) Reopen #17, (b) a new issue for agent-level evidence, or (c)
  #170. **Recommendation, accepted by the owner on 2026-12-20:** (c), #170, since the run is its subject.
- **D8 Capture and `SessionEnd` in `memkernel_fixed`: settled in the 2026-12-19 revision.** Capture off, as it
  ships by default, and `SessionEnd` wired, as the README installs it (FR-001). With capture off, `SessionEnd` only
  writes its spool line, which the next session start uses to say a session ended without a checkpoint.
- **D9 A resume regression check.** Measure, descriptively and outside the Holm family, whether 0.10's empty
  SessionStart on `resume` loses facts that 0.5's re-injection kept (the dropped `lc-rot-middle`'s concern).
  **Recommendation, accepted by the owner on 2026-12-20:** yes, as a small descriptive group (6 chains), if D4's budget allows.
  **Amended by the owner on 2026-12-27:** 4 chains. In the pilot both of its chains were eligible: `informed_rot`
  and `memkernel_05` passed both runs of each (the pilot ran no 0.10 arm).
- **D10 Departures from #170's wording, and what is not measured.** (a) Cost and latency: #170 lists it among the
  effects that get their own tasks; this spec measures it on every session instead. (b) `lc-rot-middle` is dropped
  (FR-003): three of #59's effects get a group, plus the rescue; cost and latency is measured on every session, and
  lost in the middle is not measured. (c) Not measured: capture (#134, #147), which is off (D8), and #153's
  supersede suggestions at retain and canonical hashing, which no group exercises. (d) **Amendment, accepted by the
  owner on 2026-12-20:** #170 asks for injected tokens per block; tokens are counted for SessionStart blocks only,
  since Claude Code adds no other hook's output to the context, and the other hooks report time, characters, and
  tokens as "not applicable" (FR-004).
  **Recommendation, accepted by the owner on 2026-12-20:** accept these, and the report names them.
- **D11 The frozen 0.10.0 wheel (the owner, 2026-12-30).** Every open issue (#216, #207, #210 and #170) is completed
  before 0.10.0 is released, as for wiki-studio's releases. #170's arm was "memkernel 0.10.0, the released package",
  which would put the release first. The arm measures instead the exact file that is then released:
  - **The freeze.** After #216, #207 and #210 are merged, one commit on `main`, the freeze commit, sets 0.10.0 in
    `pyproject.toml` and `src/memkernel/__init__.py`. `CHANGELOG.md` keeps the changes under `[Unreleased]`; it is
    not in the wheel. The wheel is built from the freeze commit with a pinned Poetry version, and its sha256 is
    committed and named in the preregistration.
  - **The frozen files.** From the freeze until the release, nothing changes the wheel's inputs (`src/memkernel/`,
    `pyproject.toml`, `README.md`, `LICENSE`, `NOTICE`) or the arm's hooks (`templates/hooks/`). A change to any of
    them needs a new freeze and a new wheel, and voids a measured run already made with the old one.
  - **The arm.** The measured image builds the wheel from the freeze commit with the pinned Poetry and refuses to
    install it unless its sha256 matches the pin.
  - **The release.** `v0.10.0` tags a `main` commit whose frozen files are identical to the freeze commit's.
    `release.yml` pins the same Poetry version and refuses to publish a wheel whose sha256 differs from the pin.
    After publishing, PyPI's 0.10.0 wheel is checked against the pin (SC-6).
  - **The report** discloses that it measured the wheel before its publication, and names its sha256.
  - **A defect the measured run finds blocks the release (the owner, 2027-01-01).** It goes in its own issue
    (Constraints), and that issue is closed before 0.10.0 is released, like every other open issue. Its fix changes
    the frozen files, so it needs a new freeze and a new wheel, and it voids the measured run made with the old one:
    the run is made again on the new wheel, with its own preregistration, before the report is published and 0.10.0
    is released. No defect waits for 0.10.1. Each repeat is a paid run and needs the owner's approval, as every paid
    run does. The report names every freeze and measured run made before the one it reports, and why each was voided.

## Amendment after the pilot (owner, 2026-12-27)

The pilot (plan-pilot.md, D6 step 3) ran twice; its record is `eval/lifecycle-suite/pilot/results/RECORD-2026-12-27.md`.
The first attempt qualified no chain (a harness bug, fixed in #218). The second ran 56 of 56 valid chains; in each
measured group the 0.5 arm's injected block carried the stale or competing content in every session, and the
qualification gave:

| Group | Qualified | Why, from the sessions' streams | Decision |
|---|---|---|---|
| `lc-rot-compact` | 0 of 2 | the agent's own `recall` returned its checkpoint in 3 of 4 sessions | not measured |
| `lc-rot-dilution` | 0 of 2 | the agent's own `recall` returned the deciding decision in 4 of 4 sessions | not measured |
| `lc-rot-repetition` | 0 of 2 | the exception was in the agent's conversation and its own retained record | not measured |
| `lc-rot-distractor` | 1 of 2 | an agent that fetched both memories took the page's cited source, the old rule | measured: about 20 chains |
| `lc-rot-resume` (D9) | 2 eligible | as expected | descriptive: 4 chains |

In compact and dilution, 0.5's injected block was wrong in every session and the agent's own `recall` corrected it in
7 of 8: that is the pilot's result for these effects with this agent. The decisions are recorded in FR-003, D5, D9 and
the Analysis. D6 step 4 followed: 18 more distractor chains, for 20 (#222), and 2 more resume
chains, for 4 (#223). The calibration (D6 step 5) ran on 2026-12-29 (`eval/lifecycle-suite/rot-calibration/results/RECORD-2026-12-29.md`, #226): 10 distractor
chains qualified, D5's minimum, and all 4 resume chains are eligible. The measured run waits for 0.10.0 on PyPI
(Order; amended 2026-12-30 by D11: it measures the frozen 0.10.0 wheel, released afterwards).

## Amendment: the frozen 0.10.0 wheel (owner, 2026-12-30)

The owner chose to complete every open issue before releasing 0.10.0 (D11). Checked on 2026-12-30, at `main`
`d12b8fc`:

- **The release workflow rebuilds the wheel.** `release.yml` runs on a pushed `v*` tag, builds with `poetry build`
  and publishes what it built. So the tag is the release, and the measured wheel cannot come from a `v0.10.0` tag
  pushed early. FR-001 now pins the freeze commit instead.
- **Poetry's wheel is byte-reproducible here.** Two builds a minute apart, with a source file's mtime changed, and a
  build from a fresh clone gave the same sha256 (`089bc29e…`, the 0.9.0 wheel, Poetry 2.4.3).
- **The Poetry version is not pinned.** `release.yml` installs Poetry with `snok/install-poetry@v1` and no version,
  and `pyproject.toml` requires `poetry-core` with no version, so a later release could build different bytes from
  the same files. D11 pins it.
- **The wheel's inputs.** It holds `src/memkernel/` and a `dist-info` whose `METADATA` carries `pyproject.toml`'s
  fields and the whole `README.md`, with `LICENSE` and `NOTICE`.

## Success Criteria

- **SC-1** A stub-agent run of every new group passes the runner's checks with both memkernel arms, each with its
  own version and hooks, and their receipts carry FR-004's fields.
- **SC-2** `qualify.py` qualifies or rejects each new group's chains from a calibration's receipts by FR-006's three
  conditions, with its reason.
- **SC-3** FR-005's counts are correct on a fixture recall log, split at a compaction, with MCP lines matched by
  `run_id`.
- **SC-4** The suite's own tests, ruff and mypy pass.
- **SC-5** The measured run's report states, per group, whether it was measured, the primary comparison, and the
  disclosures, including FR-006's selection and the ledger's limit.
- **SC-6** (D11) PyPI's 0.10.0 wheel has the sha256 that the preregistration names.

## Order

After #168's measured run (done, 2026-12-19). Amended 2026-12-30 (D11): #216, #207 and #210 are completed first;
then the freeze; then the `memkernel_fixed` arm, the measured image, the preregistration, the paid run and the
report; then the release of the frozen wheel as 0.10.0, and SC-6. Amended 2027-01-01: #234 (found by #207's contract
test) is also completed before the freeze; a defect the measured run finds is fixed first, with a new freeze and a
new measured run, before the report and the release (D11).
