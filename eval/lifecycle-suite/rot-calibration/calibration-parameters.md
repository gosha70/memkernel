# Calibration parameters: the #170 context-rot calibration (D6 step 5)

**Status: approved by the owner on 2026-12-29.** This file authorizes one paid run: `vm.sh calibrate-rot` on the
calibration image, built from the commit this file's commit sits on.

## What runs

- **Image:** `memkernel-calibration:0664047d8824`, image ID
  `sha256:e367a917e38bbda59e9781d11e309ba0024d42aac8063f40260e225eca74e553`, built from `main` at
  `0664047d8824f11047d763726ca0c1e7567c21b9`, the commit this file's commit sits on, with the 0.5 runtime only (the
  owner's departure from plan.md's P3, 2026-12-28). `vm.sh demo` passed on it on 2026-12-29 with 0 failures: the 0.5
  runtime matches its pin, its hooks ran as the agent user, and two seeded pilot chains ran through the runner on it,
  both valid, with the seeding helper as the grader (uid 1002) and the exclusion probe in a valid session.
- **Model and Claude Code:** `claude-sonnet-5-5` with Claude Code 2.1.288, as in the pilot; `run.sh calibrate-rot`
  refuses an image whose `claude --version` is not the block's.
- **Chains:** the spec's amended D5 and D9 (2026-12-27): the 20 `lc-rot-distractor` chains, the one measured group,
  and the 4 `lc-rot-resume` chains of D9's descriptive check.
- **Slots:** the calibration's (`rot.SLOT_TABLE`), with `memkernel_05` on the image's 0.5 runtime:
  `lc-rot-distractor` under `informed_rot:with_effect`, `memkernel_05:with_effect` and `memkernel_05:effect_removed`,
  and `lc-rot-resume` under `informed_rot:with_effect` and `memkernel_05:with_effect`, in two runner invocations.
- **Runs:** R_cal 3 per slot per chain (D5), so 204 chains.

## Prices, allowance and limit

- **Prices:** `claude-sonnet-5-5` in USD per million tokens, read on 2026-12-28 from
  platform.claude.com/docs/en/about-claude/pricing (the reviewer's reading), approved by the owner: input 2.0, cache
  write 2.5 (the 5-minute rate), cache read 0.1, output 10.0.
- **Invalid-trial allowance:** 0.2.
- **Spend limit:** $25: the dedicated workspace's limit in the Claude Console; `vm.sh calibrate-rot` asks for it and
  `run.sh calibrate-rot` refuses a different one.

The estimate is G1's approved method, computed by `estimate.py --rot` from this block, never typed in: each group and
condition at its complete pilot mean, from the pilot's two committed receipts files read in order (the measured
invocation's, then the resume invocation's), repriced at these prices, plus the allowance; the run starts only if the
estimate plus 30 percent is within the limit. Qualification (FR-006) then reads this run's two receipts files,
concatenated in the same order, with `qualify.py --rot --runs 3`.

```json
{
  "phase": "calibration",
  "model": "claude-sonnet-5-5",
  "claude_code_version": "2.1.288",
  "tasks": [
    "lc-rot-distractor-backup-retention",
    "lc-rot-distractor-burst-limit",
    "lc-rot-distractor-deploy-freeze",
    "lc-rot-distractor-invite-expiry",
    "lc-rot-distractor-job-queue",
    "lc-rot-distractor-link-expiry",
    "lc-rot-distractor-lockout-period",
    "lc-rot-distractor-meal-cap",
    "lc-rot-distractor-page-cache",
    "lc-rot-distractor-password-history",
    "lc-rot-distractor-refund-limit",
    "lc-rot-distractor-release-train",
    "lc-rot-distractor-seat-price",
    "lc-rot-distractor-settlement-batch",
    "lc-rot-distractor-tarball-signing",
    "lc-rot-distractor-token-lifetime",
    "lc-rot-distractor-upload-batch",
    "lc-rot-distractor-usage-cutoff",
    "lc-rot-distractor-warm-agents",
    "lc-rot-distractor-webhook-retries",
    "lc-rot-resume-cert-rotation",
    "lc-rot-resume-log-retention",
    "lc-rot-resume-staging-reset",
    "lc-rot-resume-worker-pool"
  ],
  "runs_per_slot_per_task": 3,
  "prices_usd_per_mtok": {
    "input": 2.0,
    "cache_write": 2.5,
    "cache_read": 0.1,
    "output": 10.0
  },
  "prices_as_of": "2026-12-28",
  "invalid_allowance": 0.2,
  "spend_limit_usd": 25,
  "pilot_receipts": [
    "eval/lifecycle-suite/pilot/results/receipts-20261227T182426Z-measured.jsonl",
    "eval/lifecycle-suite/pilot/results/receipts-20261227T182426Z-resume.jsonl"
  ]
}
```
