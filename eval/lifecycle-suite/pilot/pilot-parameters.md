# Pilot parameters: the #170 context-rot pilot (plan-pilot.md steps 4 and 5)

**Status: approved by the owner on 2026-12-26.** This file authorizes one paid run: `vm.sh pilot` on the pilot
image, built from the commit this file's commit sits on (plan-pilot.md, "Pilot gates").

## What runs

- **Image:** `memkernel-calibration:f5283c7159c8`, image ID
  `sha256:352b612d4d19d337b2ce1f4aeb1833648172b39ccbad1cf423a0cc443f9c52cf`, built from `main` at
  `f5283c7159c8c542c6d05c7efaf7a44f3afddc69`, the commit this file's commit sits on. `vm.sh demo` passed on it on
  2026-12-26 with 0 failures: the 0.5 runtime matches its pin, its hooks ran as the agent user, and a pilot chain
  seeded on it as the grader.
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
