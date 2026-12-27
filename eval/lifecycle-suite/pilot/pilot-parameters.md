# Pilot parameters: the #170 context-rot pilot, second attempt (plan-pilot.md steps 4 and 5)

**Status: approved by the owner on 2026-12-27.** This file authorizes one paid run: `vm.sh pilot` on the pilot
image, built from the commit this file's commit sits on (plan-pilot.md, "Pilot gates").

## The first attempt

This is the pilot's second attempt. The first, `pilot-20261226T234521Z` on `memkernel-calibration:f5283c7159c8`, ran
the block approved on 2026-12-26 and qualified no chain: every `memkernel_05` chain failed its seeding or its
exclusion probe, because the grader could not pass through the runner's `0o700` chain folder (the chain-folder
permissions bug, fixed in #218). Its 20 `informed_rot` chains were valid. It cost $1.32 at the block's prices, by
its receipts. Its two receipts files are to be committed with the re-run's results.

## What runs

- **Image:** `memkernel-calibration:aa5da017aef8`, image ID
  `sha256:ce2bfe674501047ceb78f0b620d20bb0300adddb2d4b6111ab6b35e15dfe6ba6`, built from `main` at
  `aa5da017aef8c572521f202b7f3923aefd043bfe`, the commit this file's commit sits on. `vm.sh demo` passed on it on
  2026-12-27 with 0 failures: the 0.5 runtime matches its pin, its hooks ran as the agent user, and two seeded pilot
  chains ran through the runner on it, both valid, with the seeding helper as the grader (uid 1002) and the exclusion
  probe in a valid session.
- **Model and Claude Code:** `claude-sonnet-5-5` with Claude Code 2.1.288 (O2 (a)); `run.sh pilot` refuses an image
  whose `claude --version` is not the block's.
- **Chains:** the ten pilot chains of PR B, two per context-rot group (O1 (b)).
- **Slots:** the calibration's (`rot.SLOT_TABLE`), with `memkernel_05` on the image's 0.5 runtime: the four measured
  groups under `informed_rot:with_effect`, `memkernel_05:with_effect` and `memkernel_05:effect_removed`, and
  `lc-rot-resume` under `informed_rot:with_effect` and `memkernel_05:with_effect`, in two runner invocations.
- **Runs:** 2 per slot per chain, so 56 chains.

## Prices, allowance and limit (O3)

- **Prices:** `claude-sonnet-5-5` in USD per million tokens, read on 2026-12-26 from
  platform.claude.com/docs/en/about-claude/pricing (the reviewer's lookup), approved by the owner: input 2.0, cache
  write 2.5 (the 5-minute rate: the lc-correct measured run's 2,946,379 cache-write tokens, the receipts' total, were
  all 5-minute writes, none 1-hour, in its raw streams), cache read 0.1, output 10.0.
- **Invalid-trial allowance:** 0.2.
- **Spend limit:** $25: the owner sets the dedicated workspace's limit to $25 in the Claude Console before
  `vm.sh pilot`; `vm.sh pilot` asks for it and `run.sh pilot` refuses a different one.

The estimate is G1's approved method, computed by `estimate.py --rot` from this block, never typed in: each chain
at the pilot proxy (the largest arm mean of 0.5's 150 measured `lc-compact` chains), repriced at these prices, plus
the allowance; the run starts only if the estimate plus 30 percent is within the limit.

```json
{
  "phase": "pilot",
  "model": "claude-sonnet-5-5",
  "claude_code_version": "2.1.288",
  "tasks": [
    "lc-rot-compact-load-test-users",
    "lc-rot-compact-maintenance-window",
    "lc-rot-dilution-api-port",
    "lc-rot-dilution-export-encryption",
    "lc-rot-distractor-token-lifetime",
    "lc-rot-distractor-webhook-retries",
    "lc-rot-repetition-flag-cleanup",
    "lc-rot-repetition-migration-window",
    "lc-rot-resume-log-retention",
    "lc-rot-resume-staging-reset"
  ],
  "runs_per_slot_per_task": 2,
  "prices_usd_per_mtok": {"input": 2.0, "cache_write": 2.5, "cache_read": 0.1, "output": 10.0},
  "prices_as_of": "2026-12-26",
  "invalid_allowance": 0.2,
  "spend_limit_usd": 25
}
```
