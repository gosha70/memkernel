# Origin alignment check — memkernel-0-20-context-rescue-evidence, plan (D6 step 2)

Origin: #170 (origin/2026-12-19-issue-170.md), #59's Phase 4, and the owner's decisions recorded in spec.md
(D1–D4, D6, D7, D9, D10 accepted on 2026-12-20, with D10's amendment (d); D5 provisional; D8 settled on
2026-12-19) and plan.md (P1–P5 and G1's pricing method, 2026-12-20), through the instruction of 2026-12-20 to write plan.md and tasks.md for the no-spend harness build only.

Origin claim: as in plan.md.

Working claim:
> The plan builds, with no spend and in four PRs: per-arm memkernel runtimes that run everything with a checked
> interpreter in isolated mode, an explicit pin contract verified at installation and preflight, an exact allowlist
> of experiment-owned settings, a test-only stand-in and test schedule reachable from the test suite only,
> the production `memkernel_05` arm (`641a508` from its own lock, three hooks) and a test-only stand-in for
> `memkernel_fixed` until 0.10.0 is published, and a CI job that runs the exact 0.5 code; hook time from the stream
> (SessionStart) and the ledger (other hooks), schema 4, token counts for SessionStart blocks, and repetition counts
> from the recall log split at the compaction, with a fixed v2/v3/v4 receipt matrix; the rot task model scheduled as
> explicit `(arm, variant)` slots with completeness checks, seeding as the grader against an intention manifest and a
> realized manifest, pages with the old rule replaced throughout, effect-present validity rules, pre-session failure
> receipts, scoring over valid pairs as `chain_verdicts` does, exclusion
> probes, FR-006's qualification and D9's separate descriptive eligibility rule; and the report, the estimator for G1's approved
> pricing method, and an end-to-end stub run. The test-only stand-in is reachable from the test suite only. It writes no real chains, builds no image and runs nothing
> paid.

Mismatches:
  - #170 asks for all five effects; the plan builds three effect groups plus the rescue, with cost and latency
    measured on every session and lost in the middle dropped. This is D10, which the owner accepted on 2026-12-20.
  - #170 names `memkernel_fixed` as the 0.10.0 release; this build has only a test-only stand-in, and the production
    arm follows the release (P1, the owner's decision).
  - #170 asks for injected tokens per block; tokens are counted for SessionStart blocks only, and the other hooks
    report tokens as "not applicable". This is D10's amendment (d), which the owner accepted on 2026-12-20.

Verdict: aligned
Confidence: medium
