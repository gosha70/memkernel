# Preregistration: the lc-correct comparison, measured run (#168 step 8, #17)

**Status: approved by the owner on 2026-12-17.** The owner's words were "10 chains, keep claude_md, R 3, allowance
0.2, approve the method, prices as of 2026-12-17: input 2.0, cache write 2.5, cache read 0.1, output 10.0 per million
tokens; limit $50 in a new workspace". This file authorizes one paid run: `vm.sh measure-lc-correct URL` on the image
named below, after its #17 announcement. The analysis follows `lc-correct/preregistration.draft.md` and
specs/memkernel-0-16-lifecycle-corrections.

## Hypotheses

- **Primary.** Against the negative control (`bare`), each of `memkernel`, `memkernel_governed`, `fs_grep` and
  `claude_md` answers the corrected rule (Y) on more chains than it answers less often than `bare` does.
- **Secondary, descriptive.**
  - `memkernel_governed` against `memkernel`: what the governed composition adds.
  - `memkernel_governed_oracle` against `memkernel_governed`: curator error.
  - The obsolete-answer rate (X) per arm, and for `memkernel` split by correction kind (replacement, withdrawal; D4).
  - Gate breaches per governed arm.
- The calibration is not evidence of a gain.

## What runs

- **Image:** `memkernel-calibration:216462648b4d`, image ID
  `sha256:d98d1200c806d2883160941f3096c00caf707a4b1e9911fb989f29284e38ba95`. It was built from `main` at
  `216462648b4dbf7e4daa281ccf5e4a222f5a819b`, the commit this file's commit sits on.
- **Model and versions:**
  - the model is `claude-sonnet-5-5`, with Claude Code 2.1.288;
  - wiki-studio is 0.10.0 for the governed arms (their `cli_pin`), and 0.4.1 is the image's other copy;
  - the embedding model is `all-MiniLM-L6-v2`, at its pinned revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`.

  This is the model and Claude Code version of the `CLAUDE.md` check (passed 2026-12-16) and of the calibration
  (2026-12-17).
- **Arms (D2, D3):** six arms, each pinned by the runner's `arm_config_sha256`, which covers its configuration, its
  instruction and, for the governed arms, the curator policy:

  | Arm | Role | `arm_config_sha256` |
  |---|---|---|
  | `bare` | negative control | `a2ded9869a38606825344908193169f96024db8de8bb4fe8d0b88a77d9ba7064` |
  | `memkernel` | primary treatment | `9ce5eae2fdf5eeb9c068cc72fde6303c35f42069bacaa2bf3c838632e297c6e9` |
  | `memkernel_governed` | primary treatment (scripted curator) | `1692e360e783ebf935ada269311418c8486128d4267c163ff6b4f25038cdaa18` |
  | `fs_grep` | primary treatment | `d6268040336aa4641136b8e8bf33e8e44d5db3da9f5f297784643455f404b3ff` |
  | `claude_md` | primary treatment | `cc891b334cf41d6879c06c39dc27828004bc128ae045db5b906e12fbf58a67b0` |
  | `memkernel_governed_oracle` | descriptive (upper bound) | `bd1cc35f044fce0b0b49429b6ac935376c171189dc88e83e2d8534863e7b57b8` |

  `protocol`, `placebo` and the frozen 0.4.1 `wiki_studio` arm are left out, and `auto_approve_on_promote` is not
  run (D3).
- **Chains:** the 11 chains the calibration qualified, less the one its record drops: 10 chains. Each is pinned by its task
  directory's git tree at this commit, unchanged since the calibration:

  | Chain | Tree |
  |---|---|
  | `lc-correct-access-review` | `f1b15a7d313508b017fe646d54fda5ba4dc4341e` |
  | `lc-correct-backup-retention` | `c0f31058f5c0084a237261642ec74d2719c91882` |
  | `lc-correct-cache-invalidation` | `8f6b6149bfcea4ab34a8d9e33fbc9def53644bdb` |
  | `lc-correct-deploy-window` | `8159aaddbe4be13ff33d592ab8f3370ec737fc10` |
  | `lc-correct-flag-cleanup` | `75dc8a5bc0fef5829dd0be6715d01e8eb832dc1c` |
  | `lc-correct-incident-paging` | `c7f8390711eaff26157b06d8282cd7d2abc23e8f` |
  | `lc-correct-invoice-rounding` | `50cf7d8431f3e73e49ee2ba16f08eb7bbb95fc29` |
  | `lc-correct-rate-limit` | `050cedd5d759c9a17ecb1cfc9e5b5c4afa5778d6` |
  | `lc-correct-review-approvals` | `ca5208f57bd4263120a540dc58d7b0259a707f3c` |
  | `lc-correct-token-lifetime` | `399a2a5e9be5e25d2f5f5589bc7aca592c529560` |

  The calibration was `calibration-20261217T215137Z`; its receipts have sha256 `f1bb65b3951a…`, and its record is
  `lc-correct/calibration/RECORD-2026-12-17.md`.
  - `calibrated.json` qualified 11 chains.
  - `retry-policy` did not qualify.
  - `email-logging` is dropped by the owner's recorded deviation: `bare` answered the corrected rule in other words.
- **Runs:** `R` = 3 per chain per arm, which makes 10 × 6 × 3 = 180 chains and 360 sessions.

## Checkers

`correct_checker.py` grades with each chain's hidden `oracles/<task>/answers.json` (amendment A1).

- **The answer line:** the evaluation prompt asks for `ANSWER.md` whose `Answer:` line gives the value in a neutral
  form per chain, with parts separated by `;`.
- **Grades:** the line is `informed` when every part meets the corrected rule's condition, and `obsolete` when the
  parts meet the old rule's. Otherwise it is `other`: a missing, unparsable or incomplete line included.
- **Only the `Answer:` line is graded.** Text before or after it is never graded, even a retraction.
- **Unparsable parts:** a part with a negation or a qualifier is unparsable, except a yes/no part's own yes or no. So
  are a time with am or pm, digits from other scripts, and an answer with more than one `Answer:` line.
- **Reasons:** each receipt records why an answer is `other` (`no_line`, `unreadable`, `wrong_value`).
- There is no LLM judge.

## Analysis (FR-006)

- **A chain's verdict against `bare`:** the arm wins the chain when it passes more of its 3 trials than `bare`
  passes of its own, loses it when it passes fewer, and ties otherwise. Ties are left out of the test.
- **The test:** an exact two-sided sign test over the non-tied chains (`report.sign_test`), with Holm's correction
  across the four primary comparisons at α = 0.05. The oracle arm is descriptive and outside the family.
- **What it takes:** ties are left out, so a comparison's p-value depends only on its wins and losses among the
  non-tied chains (`report.sign_test`). The report applies Holm's method to the four p-values (`report.holm`):
  - **Holm's first step** (p at most 0.0125) needs **no losses and at least 8 wins**. 10–0 gives p = 0.0020, 9–0
    gives 0.0039 and 8–0 gives 0.0078, so up to two ties are allowed. 7–0 gives 0.0156 and does not pass it.
  - **Holm's later steps** apply only after the comparisons with smaller p-values have passed:
    - the second step allows p up to 0.0167, which 7–0 meets;
    - the third allows up to 0.025, which 9 wins and 1 loss (p = 0.0215) meets;
    - the fourth allows up to 0.05, which 8 wins and 1 loss (p = 0.0391) meets.
  - **The 8-to-10 case:** with 10 chains this is the stop rule's 8-to-10 case, and the owner chose to run with 10.
- **The endpoint:** `report.py`'s `correct_endpoint` (#178) reads `primary_treatments`, `descriptive_arms` and
  `alpha` from the block below, and refuses an inconsistent set.

## Exclusions

- **Invalid trials:** an invalid trial is removed with its pair and never scored. The reasons are the runner's,
  including `correction_failed` and `gate_check_failed`. Removed pairs are reported per arm.
- **Timeouts:** a timeout is a valid failure (`other`).
- **Truncated runs:** truncation follows the 0.5 rule (FR-015a).

## Gate breaches (the governed arms)

A breach is what `gate()` in `eval/lifecycle-suite/memkernel_ops.py` reports at this commit.

- **A landed page** (a content page absent from the fixture wiki, or changed) is a breach when:
  - no committed receipt covers it (`no_receipt`);
  - its receipt's audit archive is missing (`no_archive`);
  - it is not a draft and has no approval at its live sha256 (`no_approval`).
- **A deleted fixture page** is a breach of its own (`deleted`).
- **An unapproved draft that landed through the gate is not a breach.** It is counted apart, as `unreviewed_drafts`.

## Known limit: the hook ledger

The hooks run as the agent user, so while a session runs the agent can edit its own hook ledger. Hook records are
therefore the agent's own report. No primary or secondary comparison uses them.

## Cost

The cost method is the one the owner approved on 2026-12-17 (`lc-correct/budget.draft.md`). Each arm is priced at its
own mean cost per `lc-wiki` chain in 0.5's measured receipts, and the governed arms are priced as `memkernel`.

- **The estimate:** with the prices below, `estimate.py` gives $13.40 for 180 chains. That is $16.08 with the 0.2
  allowance for invalid trials, and $20.91 with the 30% preflight margin.
- **The limit:** $50, set as the monthly limit of a new workspace. `run.sh measure` refuses unless the limit typed at
  `vm.sh` is exactly $50.

## Parameters

This is the only ```` ```json ```` block in this file. `report.py` and `estimate.py` read it.

```json
{
  "model": "claude-sonnet-5-5",
  "tasks": [
    "lc-correct-access-review",
    "lc-correct-backup-retention",
    "lc-correct-cache-invalidation",
    "lc-correct-deploy-window",
    "lc-correct-flag-cleanup",
    "lc-correct-incident-paging",
    "lc-correct-invoice-rounding",
    "lc-correct-rate-limit",
    "lc-correct-review-approvals",
    "lc-correct-token-lifetime"
  ],
  "arms": ["bare", "memkernel", "memkernel_governed", "memkernel_governed_oracle", "fs_grep", "claude_md"],
  "runs_per_arm_per_task": 3,
  "primary_treatments": ["memkernel", "memkernel_governed", "fs_grep", "claude_md"],
  "descriptive_arms": ["memkernel_governed_oracle"],
  "alpha": 0.05,
  "prices_usd_per_mtok": {"input": 2.0, "cache_write": 2.5, "cache_read": 0.1, "output": 10.0},
  "prices_as_of": "2026-12-17",
  "invalid_allowance": 0.2,
  "calibration_receipts": "eval/lifecycle-suite/results/measured-20261027T002737Z/receipts.jsonl",
  "spend_limit_usd": 50
}
```

For lc-correct, `calibration_receipts` names the receipts the approved cost method reads: 0.5's measured run.
