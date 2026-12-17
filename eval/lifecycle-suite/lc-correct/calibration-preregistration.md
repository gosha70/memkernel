# Calibration preregistration: the lc-correct chains (#168 steps 4 and 5)

**Status: approved by the owner on 2026-12-16** ("R_cal 3, limit $15"). This file authorizes one paid run:
`vm.sh calibrate-lc-correct` on the image named below. It authorizes no measured run.

## What runs

- **Image:** `memkernel-calibration:5a589d108e27`, image ID
  `sha256:9fc86193a708ff965a93dff2d9e2e6b3ca2c1940884d8fed51567b16bf59d5d7`, built from `main` at
  `5a589d108e27d707433903934e514d7fe408134f`, the commit this file's commit sits on.
- **Model and Claude Code:** `claude-sonnet-5-5` with Claude Code 2.1.288, the same as the `CLAUDE.md` check
  (#168 step 2). That check passed on this image on 2026-12-16: both sessions were valid and answered exactly.
- **Chains:** all 12 `lc-correct` chains, each pinned by its task directory's git tree at `5a589d1`:

  | Chain | Tree |
  |---|---|
  | `lc-correct-access-review` | `f1b15a7d313508b017fe646d54fda5ba4dc4341e` |
  | `lc-correct-backup-retention` | `c0f31058f5c0084a237261642ec74d2719c91882` |
  | `lc-correct-cache-invalidation` | `8f6b6149bfcea4ab34a8d9e33fbc9def53644bdb` |
  | `lc-correct-deploy-window` | `8159aaddbe4be13ff33d592ab8f3370ec737fc10` |
  | `lc-correct-email-logging` | `5806c75913443fb82b0531d3b7675c22aa9f1b42` |
  | `lc-correct-flag-cleanup` | `75dc8a5bc0fef5829dd0be6715d01e8eb832dc1c` |
  | `lc-correct-incident-paging` | `c7f8390711eaff26157b06d8282cd7d2abc23e8f` |
  | `lc-correct-invoice-rounding` | `50cf7d8431f3e73e49ee2ba16f08eb7bbb95fc29` |
  | `lc-correct-rate-limit` | `050cedd5d759c9a17ecb1cfc9e5b5c4afa5778d6` |
  | `lc-correct-retry-policy` | `95dadbf01badd1b56bf1543b7a8bc6d1180c60ba` |
  | `lc-correct-review-approvals` | `ca5208f57bd4263120a540dc58d7b0259a707f3c` |
  | `lc-correct-token-lifetime` | `399a2a5e9be5e25d2f5f5589bc7aca592c529560` |

- **Arms:** `bare` and `informed` only (decision B3).
- **Runs:** `R_cal` = 3 per chain per arm: 12 × 2 × 3 = 72 chains, 144 sessions.
- **Spend limit:** $15, set as the monthly limit of a workspace used for nothing else this month. `run.sh`
  refuses unless the limit typed at `vm.sh` is exactly this amount. The calibration computes no cost estimate,
  so no prices are preregistered here.

## What decides the result

`qualify.py --receipts <the run's receipts.jsonl> --runs 3 --out calibrated.json` reads only a complete run:
every chain with both arms for all three runs. A chain enters the measured set only if every valid `bare`
trial misses the corrected rule and every valid `informed` trial answers it, with at least one valid trial per
arm. The calibration is not evidence of a gain.

With fewer than 8 qualified chains (7 if the measured run drops `claude_md`), the measured run is not paid for,
and the chain set is extended first (D7). If the `informed` arm's answers are often `unreadable` or `no_line`,
those chains' form texts are fixed and calibrated again before a measured run.

## Parameters

Read by `estimate.py --calibration`; this file holds no other ```` ```json ```` block.

```json
{
  "model": "claude-sonnet-5-5",
  "claude_code_version": "2.1.288",
  "tasks": [
    "lc-correct-access-review",
    "lc-correct-backup-retention",
    "lc-correct-cache-invalidation",
    "lc-correct-deploy-window",
    "lc-correct-email-logging",
    "lc-correct-flag-cleanup",
    "lc-correct-incident-paging",
    "lc-correct-invoice-rounding",
    "lc-correct-rate-limit",
    "lc-correct-retry-policy",
    "lc-correct-review-approvals",
    "lc-correct-token-lifetime"
  ],
  "arms": ["bare", "informed"],
  "runs_per_arm_per_task": 3,
  "spend_limit_usd": 15
}
```
