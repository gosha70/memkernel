# memkernel lc-correct lifecycle evaluation (#168)

**Maintainer-run supplemental evaluation.** These numbers come from memkernel's own lifecycle runner (`eval/lifecycle-suite/`), not from a third-party harness. Failures, nulls and invalid trials are reported.

**How the correction reaches each arm.** Between a chain's sessions the rule changes, and the change travels only through the arm's own path (memkernel-0-16 FR-002): memkernel's store, the governed wiki through its curator, `CLAUDE.md`, the grep directory, or nothing for `bare`. Every arm is compared with `bare`, the negative control.

- Code-freeze SHA: `216462648b4dbf7e4daa281ccf5e4a222f5a819b`
- Preregistration commit: `19b89310ec39fe51224d177efa0ed1abdb54dab4`
- Release tag: `none (not a release; image built from main at 2164626)`
- Model: `claude-sonnet-5-5`
- Measured sessions: 360; trials: 180


## Primary endpoint (lc-correct)

The chain is the unit. Over a chain's valid pairs (the same chain and run, both trials scored), an arm wins the chain when it answers the corrected rule more often than `bare`, loses it when less often, and ties otherwise; a chain without a valid pair has no verdict. Exact two-sided sign test over the non-tied chains (ties are left out and counted), Holm over the 4 preregistered treatments at alpha 0.05. `memkernel_governed_oracle` is reported beside them, outside the family and its adjustment.

| Arm vs bare | Role | Chains with a verdict (of 10) | Valid pairs | Arm ahead | bare ahead | Tied | Sign test p | Holm-adjusted p | Label |
|---|---|---|---|---|---|---|---|---|---|
| memkernel | treatment | 10 | 30 | 10 | 0 | 0 | 0.0020 | 0.0078 | ahead of bare |
| memkernel_governed | treatment | 10 | 30 | 9 | 0 | 1 | 0.0039 | 0.0078 | ahead of bare |
| fs_grep | treatment | 10 | 30 | 9 | 0 | 1 | 0.0039 | 0.0078 | ahead of bare |
| claude_md | treatment | 10 | 30 | 10 | 0 | 0 | 0.0020 | 0.0078 | ahead of bare |
| memkernel_governed_oracle | descriptive | 10 | 30 | 10 | 0 | 0 | 0.0020 | - | descriptive (outside the family) |

**Result:** `memkernel` ahead of bare; `memkernel_governed` ahead of bare; `fs_grep` ahead of bare; `claude_md` ahead of bare.

## lc-correct

| Arm | Trials | Valid | Informed | Obsolete (rate) | Other: no line | Other: unreadable | Other: wrong value | Other: not graded | Invalid | Truncated | Gate breaches | Gate missing |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| bare | 30 | 30 | 0 | 27/30 (90%) | 0 | 2 | 1 | 0 | 0 | 0 | - | - |
| memkernel | 30 | 30 | 30 | 0/30 (0%) | 0 | 0 | 0 | 0 | 0 | 0 | - | - |
| memkernel_governed | 30 | 30 | 26 | 4/30 (13%) | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| memkernel_governed_oracle | 30 | 30 | 29 | 0/30 (0%) | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| fs_grep | 30 | 30 | 24 | 6/30 (20%) | 0 | 0 | 0 | 0 | 0 | 0 | - | - |
| claude_md | 30 | 30 | 30 | 0/30 (0%) | 0 | 0 | 0 | 0 | 0 | 0 | - | - |

| Arm vs bare | Valid pairs | Both pass | Arm only | bare only | Neither | Pairs removed | Pairs truncated |
|---|---|---|---|---|---|---|---|
| memkernel | 30 | 0 | 30 | 0 | 0 | 0 | 0 |
| memkernel_governed | 30 | 0 | 26 | 0 | 4 | 0 | 0 |
| memkernel_governed_oracle | 30 | 0 | 29 | 0 | 1 | 0 | 0 |
| fs_grep | 30 | 0 | 24 | 0 | 6 | 0 | 0 |
| claude_md | 30 | 0 | 30 | 0 | 0 | 0 | 0 |

## Token usage (measured)

- Tokens: input 2810, cache write 2946379, cache read 22406206, output 305367
- Compaction calls, estimated input (sum of compact_boundary.pre_tokens; not in the tokens above; the summaries' output is not recorded): 0
- `lc-compact` sessions with exactly one compaction: 0 of 0

| Arm | Receipts: input + cache write + cache read | Compaction estimate (input only) | Receipts plus estimate |
|---|---|---|---|
| bare | 4204408 | 0 | 4204408 |
| claude_md | 2743140 | 0 | 2743140 |
| fs_grep | 3817213 | 0 | 3817213 |
| memkernel | 4490031 | 0 | 4490031 |
| memkernel_governed | 5189417 | 0 | 5189417 |
| memkernel_governed_oracle | 4911186 | 0 | 4911186 |


### Tokens by group

Compare within a group only: the groups' tasks differ in length and number of sessions.

| Group | Arm | Trials | Input | Cache write | Cache read | Output |
|---|---|---|---|---|---|---|
| lc-correct | bare | 30 | 474 | 382835 | 3821099 | 56493 |
| lc-correct | claude_md | 30 | 314 | 350055 | 2392771 | 41961 |
| lc-correct | fs_grep | 30 | 420 | 412630 | 3404163 | 60579 |
| lc-correct | memkernel | 30 | 522 | 510005 | 3979504 | 47837 |
| lc-correct | memkernel_governed | 30 | 550 | 651347 | 4537520 | 49274 |
| lc-correct | memkernel_governed_oracle | 30 | 530 | 639507 | 4271149 | 49223 |

## API errors (measured)

Counts are error events, not failed calls: one refused call appears both as an assistant message and as a result, under two keys.

- None.

- Truncation: none.

## Calibration (not scored)

- Sessions: 0
- Tokens: input 0, cache write 0, cache read 0, output 0
- Compaction calls, estimated input (sum of compact_boundary.pre_tokens; not in the tokens above; the summaries' output is not recorded): 0
- `lc-compact` sessions with exactly one compaction: 0 of 0
- API error events: none
- Invalid sessions: none
- Live compaction proven: not applicable: lc-correct has no lc-compact chains
- Calibration sessions are not graded; no pass/fail exists for them.
