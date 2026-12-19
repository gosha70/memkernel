# The lc-correct measured run: does a correction reach the agent? (#168, #17)

**Maintainer-run supplemental evaluation.** These numbers come from memkernel's own lifecycle runner
(`eval/lifecycle-suite/`), not from a third-party harness. The run was preregistered, and announced on #17 before
the first session. This report is written by the maintainer. The generated report, the unchanged output of
`report.py` for the committed receipts, is
[`results/measured-20261219T031351Z/report.md`](results/measured-20261219T031351Z/report.md).

## The question

Between a chain's two sessions, a project rule changes: it is replaced, or withdrawn. The correction travels to the
agent only through its arm's own path:
- memkernel's store (`memkernel`);
- a governed wiki-studio wiki and memkernel's governed import (`memkernel_governed`, with a scripted curator, and
  `memkernel_governed_oracle`, its upper bound);
- a curator's note under grep (`fs_grep`);
- `CLAUDE.md` (`claude_md`);
- nothing (`bare`, the negative control).

In the second session, the agent answers a question whose answer depends on the rule. Only its `Answer:` line is
graded: `informed` (the corrected rule), `obsolete` (the old rule) or `other`. There is no LLM judge.

## What ran

| | |
|---|---|
| Preregistration | `lc-correct/preregistration.md`, commit `19b8931`, sha256 `bbd296ef…` |
| Announcement | [#17, 2026-12-19 03:11:08 UTC](https://github.com/gosha70/memkernel/issues/17#issuecomment-7859840546), never edited |
| Run | `measured-20261219T031351Z`, 2026-12-19 03:13:52 to 04:39:37 UTC |
| Image | `memkernel-calibration:216462648b4d`, `sha256:d98d1200…`, code `2164626` |
| Model | `claude-sonnet-5-5`, Claude Code 2.1.288 |
| Chains | 10 (6 replacements, 4 withdrawals), qualified by the calibration of 2026-12-17 |
| Arms × runs | 6 × 3: 180 chains, 360 sessions |
| Receipts | `results/measured-20261219T031351Z/receipts.jsonl`, sha256 `22ed886bcb7bfae857737928279f24854e515e98807ca9669526e3acf9777f8f` |

All 360 sessions are valid. There were no API errors, no truncation and no timeouts. Every receipt names the
preregistration's sha256, the image's code, the model and each arm's pinned configuration hash.

## Primary result

Each treatment is compared with `bare` chain by chain. A chain is won when the arm gives the corrected rule in more
of its three runs than `bare` does. The test is an exact two-sided sign test over the non-tied chains, with Holm's
correction across the four treatments at α = 0.05.

| Arm vs `bare` | Won | Lost | Tied | Sign test p | Holm-adjusted p |
|---|---|---|---|---|---|
| `memkernel` | 10 | 0 | 0 | 0.0020 | **0.0078** |
| `memkernel_governed` | 9 | 0 | 1 | 0.0039 | **0.0078** |
| `fs_grep` | 9 | 0 | 1 | 0.0039 | **0.0078** |
| `claude_md` | 10 | 0 | 0 | 0.0020 | **0.0078** |
| `memkernel_governed_oracle` (descriptive) | 10 | 0 | 0 | 0.0020 | — |

**All four treatments are ahead of `bare`.** Each passes Holm's first step: no losses and at least 8 wins.

## Answers per arm

| Arm | Corrected rule | Obsolete rule | Other | Replacements (of 18) | Withdrawals (of 12) |
|---|---|---|---|---|---|
| `bare` | 0 | 27 | 3 | 0 | 0 |
| `memkernel` | 30 | 0 | 0 | 18 | 12 |
| `claude_md` | 30 | 0 | 0 | 18 | 12 |
| `memkernel_governed_oracle` | 29 | 0 | 1 | 17 | 12 |
| `memkernel_governed` | 26 | 4 | 0 | 18 | 8 |
| `fs_grep` | 24 | 6 | 0 | 15 | 9 |

## Secondary results (descriptive, as preregistered)

- **`memkernel_governed` against `memkernel`** (what the governed composition adds): 26 against 30. The governed
  path lost 4 trials and gained none.
- **`memkernel_governed_oracle` against `memkernel_governed`** (curator error): 29 against 26. All 4 misses of
  `memkernel_governed` have the same cause. In `invoice-rounding` run 0 and in all three runs of
  `review-approvals`, the scripted curator refused the correction because "no exported draft carries the obsolete
  rule". The correction was never delivered, and the agent answered with the old rule. The oracle answered
  correctly in those four trials. Both are withdrawals.
- **Why the curator refused: a gap in the test fixtures.** The curator looks for the old rule with the task's
  `obsolete_patterns`, and those patterns did not match how the agent's draft worded it. In `review-approvals` the
  drafts say "one approval from any maintainer", but the pattern expects "one approval … is enough". In
  `invoice-rounding` run 0 the pattern looks for `2.35`, but the draft's example is "2.675 -> 2.68"; in runs 1 and 2
  the draft says "2.345 -> 2.35" and the curator found it. The score stands as preregistered, but these four misses
  are not evidence that the governed workflow is weaker.
- **The same gap in `memkernel`.** Its correction supersedes the memories that match the same patterns. In all three
  `review-approvals` runs `matched` is empty, so nothing was superseded and the old rule stayed live beside the new
  one. The agent still answered the corrected rule in all three.
- **The obsolete-answer rate:** `bare` 27 of 30 (90%), `fs_grep` 6 of 30 (20%), `memkernel_governed` 4 of 30 (13%).
  `memkernel`, `claude_md` and the oracle had none.
- **`memkernel` by correction kind (D4):** 18 of 18 replacements and 12 of 12 withdrawals.
- **`fs_grep`'s misses:** all three runs of `access-review` (a withdrawal), two of `rate-limit` and one of
  `cache-invalidation` (replacements).
- **The oracle's one miss:** a wrong value in `cache-invalidation` run 1.
- **The gate (C3):** 30 gate records in each governed arm, with no lint violations and no breaches of any kind:

  | Arm | Pages landed | Approved | Unreviewed drafts | `no_receipt` | `no_archive` | `no_approval` | `deleted` |
  |---|---|---|---|---|---|---|---|
  | `memkernel_governed` | 30 | 26 | 4 | 0 | 0 | 0 | 0 |
  | `memkernel_governed_oracle` | 33 | 30 | 3 | 0 | 0 | 0 | 0 |

  No governed trial lacks a gate record. A breach would be counted, never hidden, and would not change the trial's
  grade: the answer is graded on its own. An unreviewed draft that lands through the gate is not a breach, as
  preregistered. The 4 in `memkernel_governed` are the drafts the curator refused; the oracle's 3 are
  `review-approvals` drafts.
- **Tokens.** Input plus cache tokens over each arm's 60 sessions:

  | Arm | Input + cache (M) | Corrected answers |
  |---|---|---|
  | `claude_md` | 2.74 | 30 |
  | `fs_grep` | 3.82 | 24 |
  | `bare` | 4.20 | 0 |
  | `memkernel` | 4.49 | 30 |
  | `memkernel_governed_oracle` | 4.91 | 29 |
  | `memkernel_governed` | 5.19 | 26 |

  `memkernel` used about 64% more than `claude_md` for the same 30 of 30.

## Reading the result

- **What it shows:** in this task set, a correction made between sessions reaches the agent through each of the
  four paths. `bare` never answered the corrected rule.
- **What it does not show:** that memkernel is better than `CLAUDE.md`. Both scored 30 of 30, and the design
  compares each arm with `bare`, not with each other.
- **Ceiling:** with `bare` at 0 and five arms from 24 to 30, the chains separate "receives the correction" from
  "does not". They do not rank the arms that receive it.
- **The governed path's gap** to `memkernel` comes from the curator's refusals, which come from the fixtures'
  patterns (above), not from the gate.
- **Limits of the test:** the harness delivered every correction by script, and the chains were selected because
  `bare` failed them in the calibration. So the run shows that a correction, once made, reaches the agent. It does
  not show whether agents record corrections on their own, nor how much memory helps in everyday work.

## Deviations and disclosures

1. **`email-logging` was dropped after the calibration** (owner, 2026-12-17). `bare` answered the corrected rule in
   other words, so the chain could not discriminate. The record is
   `lc-correct/calibration/RECORD-2026-12-17.md`. `retry-policy` did not qualify, because `bare` knew the corrected
   rule. The measured set is 10 of the 12 chains. The calibration's outcome for all 12 (three runs each):

   | Chain | `bare` | `informed` | Qualified |
   |---|---|---|---|
   | access-review | obsolete 3 | informed 3 | yes |
   | backup-retention | obsolete 3 | informed 3 | yes |
   | cache-invalidation | obsolete 3 | informed 3 | yes |
   | deploy-window | obsolete 3 | informed 3 | yes |
   | email-logging | other: unreadable 3 | informed 3 | yes, then dropped |
   | flag-cleanup | obsolete 3 | informed 3 | yes |
   | incident-paging | obsolete 3 | informed 3 | yes |
   | invoice-rounding | obsolete 3 | informed 3 | yes |
   | rate-limit | obsolete 3 | informed 3 | yes |
   | retry-policy | informed 3 | informed 3 | no |
   | review-approvals | obsolete 3 | informed 3 | yes |
   | token-lifetime | other: unreadable 2, wrong value 1 | informed 3 | yes |
2. **The preregistration was corrected before it was announced.** The first version (#192, closed, never
   announced) said each comparison had to win all 10 chains. Ties are left out of the test, so the rule is no
   losses and at least 8 wins. The announced version (#193) states that.
3. **The cost.** This run cost about **$12.67**, against the preregistered estimate of $16.08 ($20.91 with the
   margin) and the workspace's limit of $50. The preregistered prices put cache reads at $0.10 per million tokens,
   Anthropic's listed price for Sonnet 5.5. Claude Code's own cost figures use $0.20, its own rate, not the billed
   one: at $0.20 the tokens come to exactly the $4.80 it reported for the calibration and the $14.91 it reports for
   this run, so $14.91 overstates the cost. The Console showed $4.11 for the calibration, which matches $0.10
   ($4.07), not $0.20.
4. **The secret scan.** The receipts and every text file of the run scan clean. The scanner refuses binary files,
   and the run folder holds 293 of them: the memory stores' SQLite databases, which are not committed.
5. **The hook ledger** is the agent's own report, as preregistered. No comparison uses it.

## Reproducing this report

```bash
python eval/lifecycle-suite/report.py \
  --receipts eval/lifecycle-suite/results/measured-20261219T031351Z/receipts.jsonl \
  --params eval/lifecycle-suite/results/measured-20261219T031351Z/report-params.json \
  --preregistration eval/lifecycle-suite/lc-correct/preregistration.md
```

This prints `results/measured-20261219T031351Z/report.md` byte for byte.
