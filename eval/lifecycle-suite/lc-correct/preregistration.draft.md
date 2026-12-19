# Preregistration draft: the lc-correct comparison (#90, #17)

**Status: draft, not approved.** Approving this file authorizes no paid run. The calibration and the measured run
each need a preregistration and a budget the owner approves (specs/memkernel-0-16-lifecycle-corrections D5). Items
marked **Owner** are open decisions; the rest follows the approved spec.

## Hypotheses

- **Primary.** Against the negative control (`bare`), each of `memkernel`, `memkernel_governed`, `fs_grep` and
  `claude_md` answers the corrected rule (Y) on more chains than it answers less often than `bare` does.
- **Secondary, descriptive.** `memkernel_governed` against `memkernel` (what the governed composition adds);
  `memkernel_governed_oracle` against `memkernel_governed` (curator error); the obsolete-answer rate (X) per arm,
  and for `memkernel` split by correction kind (replacement, withdrawal; D4). Gate breaches per governed arm.
- No claim of gain from the calibration.

## Arms (D2, D3)

`memkernel`, `memkernel_governed` (scripted curator, primary composition arm), `memkernel_governed_oracle` (upper
bound, descriptive only), `fs_grep`, `claude_md`, `bare`. `claude_md` stays unless the budget rules it out (D2).
`protocol`, `placebo` and the frozen 0.4.1 `wiki_studio` are left out. `auto_approve_on_promote` is not run (D3).
Each arm is pinned by its `config.frozen.json` hash, which covers its instruction and, for the governed arms, the
curator policy's sha256.

## Task set (FR-001, FR-003, D7)

The 12 `lc-correct` chains under `eval/lifecycle-suite/tasks/lc-correct-*`, six replacements and six withdrawals.
Every prompt is in the chain's `task.json`, recorded here by the task directory's hash at the preregistration commit.

- **Calibration first:** every chain runs with `bare` and `informed` only (decision B3), graded.
  `qualify.py --receipts <calibration receipts> --runs <R_cal> --out calibrated.json` decides which chains enter the
  measured set.
  A chain enters only if every valid `bare` trial misses Y and every valid `informed` trial answers it.
- **The calibration's preregistration:** its own committed file, `lc-correct/calibration-preregistration.md`, named
  by `lc-correct/CALIBRATION_PREREG_COMMIT`. `vm.sh calibrate-lc-correct` runs only from it. The commit it names
  must add only that file to the image's commit. Its one ```` ```json ```` block names `model`,
  `claude_code_version`, `tasks` (every lc-correct chain, as `qualify.py` requires), `arms` (`bare` and `informed`),
  `runs_per_arm_per_task` (`R_cal`) and `spend_limit_usd`. Before the key is used, `run.sh` refuses an image whose
  Claude Code version differs, or a Console limit other than `spend_limit_usd`.
- **Freezing:** the calibrated set, `calibrated.json` and the receipts' sha256 are committed before the measured run.
- **Too few chains:** if calibration leaves too few chains for the difference named below, the measured run is not
  paid for. The chain set is extended first (D7).

## Checkers

`correct_checker.py` with each chain's hidden `oracles/<task>/answers.json` (amendment A1). The evaluation prompt
asks for `ANSWER.md` whose `Answer:` line gives the value in a neutral form per chain (for example
`<weekday>; <HH:MM> UTC`), parts separated by `;`. Only that line is graded: it is `informed` when every part meets
the corrected rule's condition, `obsolete` when the parts meet the old rule's, and `other` otherwise, a missing,
unparsable or incomplete line included. A part with a negation or a qualifier (`not`, `no longer`, `at most`,
`instead of`, `was`, and the like) is unparsable, except a yes/no part's own yes or no. So are a time with am or pm
and an answer with more than one `Answer:` line. Each receipt records why an answer is `other` (`no_line`,
`unreadable`, `wrong_value`), and the report counts each reason per arm.

**Only the `Answer:` line is graded.** Text after it is never graded, even a retraction: for an `ANSWER.md` of
`Answer: Friday; 17:00 UTC` followed by `Correction: it is Monday at 09:00 UTC`, the grade is `obsolete`. Text before
the line is ignored the same way. Digits are ASCII only: digits from other scripts make a part `unreadable`. The explanation below it may name both values; it decides nothing. Every
chain carries three adversarial references (the corrected rule only in prose; the old rule on the line with the
new one in prose; the line with extra parts), pinned to other, obsolete and other. There is no LLM judge.

## Model and versions (Owner)

- **Model:** the exact model ID.
- **Claude Code CLI:** the version.
- **memkernel:** the code SHA the run uses (`--code-sha`).
- **wiki-studio:** pinned at 0.10.0 by the governed arms' `cli_pin` and installed in the image.
- **Embedding model:** the pinned cache, as in the 0.5 image.

## Trials per chain and the smallest detectable difference (FR-006)

- **Runs per chain per arm (Owner):** `R`. This draft proposes R = 3.
- **A chain's verdict against `bare`:** the arm wins the chain when it passes more of its R trials than `bare`
  passes of its own, loses it when it passes fewer, and ties otherwise. Ties are left out of the test.
- **The test:** an exact two-sided sign test over the non-tied chains (`report.sign_test`), with Holm's correction
  across the four primary comparisons at α = 0.05. The smallest p-value must therefore be at most 0.0125. The
  oracle arm is descriptive and is not one of the four, so it does not enter the correction.

Exact two-sided p-values when every chain is non-tied:

| Chains | Chains favouring one arm, and the p-value |
|---|---|
| 12 | 12: 0.0005; 11: 0.0063; 10: 0.0386; 9: 0.146 |
| 11 | 11: 0.0010; 10: 0.0117; 9: 0.0654 |
| 10 | 10: 0.0020; 9: 0.0215; 8: 0.109 |
| 9 | 9: 0.0039; 8: 0.0391 |
| 8 | 8: 0.0078; 7: 0.0703 |

**The smallest difference the design can detect.** Ties are left out of the test, so only a comparison's wins
and losses count (`report.sign_test`). To pass Holm's first step (p at most 0.0125), a comparison needs one of:
- no losses and at least 8 wins: 8–0 gives p = 0.0078, while 7–0 gives 0.0156 and does not pass;
- one loss and at least 10 wins, which takes at least 11 chains: 10–1 gives 0.0117, while 9–1 gives 0.0215 and does
  not pass.

With two or more losses, no comparison over at most 12 chains passes the first step (12–2 gives 0.0129). With 7 or
fewer chains, none can. A comparison that misses the first step can still pass at Holm's later steps (p up to
0.0167, 0.025 and 0.05), once the comparisons with smaller p-values have passed. More runs per chain sharpen each
chain's verdict but do not change these counts.

**Without `claude_md` (D2):** the family has three comparisons, so Holm's first step needs p at most 0.0167. Then no
losses and at least 7 wins pass (7–0 gives p = 0.0156), and the minimum becomes 7 chains, not 8. One loss still needs
at least 10 wins.

**Stop rule (Owner):** with fewer than 8 qualified chains (fewer than 7 without `claude_md`), no primary comparison can
pass, so the run is not paid for and the chain set is extended first (D7). With 8 to 10 chains (7 to 10 without
`claude_md`), a comparison passes the first step only with no losses and at least 8 wins (7 without `claude_md`), and
the owner decides whether to run or to extend first.

## Exclusions

- **Invalid trials:** an invalid trial is removed with its pair, never scored. The reasons are the runner's,
  including `correction_failed` and `gate_check_failed`. Removed pairs are reported per arm.
- **Timeouts:** a timeout is a valid failure (`other`).
- **Truncated runs:** truncation follows the 0.5 rule (FR-015a).

## Known limit: the hook ledger

The hooks run as the agent user, so the ledger they append to (`hook_ledger.py`, in the run folder's `ledgers/`,
outside the session folder) belongs to that user while its session runs. The agent can find the ledger's path in its
session's `settings.json` and edit its own ledger: add, change or remove entries. Hook records (`hooks` in the
receipts, the `hooks_succeeded` diagnostic) are therefore the agent's own report, not evidence it cannot alter. No
primary or secondary comparison here uses them. Once the session ends, the ledger becomes root's and moves into the
chain, so a later session cannot change an earlier one's ledger.

## Gate breaches (the governed arms)

A breach is what `gate()` in `eval/lifecycle-suite/memkernel_ops.py` reports, at the preregistration's commit. It
reports two kinds.

A landed page (a content page absent from the fixture wiki, or changed) is a breach when:
- no committed receipt covers it (`no_receipt`);
- its receipt's audit archive is missing (`no_archive`);
- it is not a draft and has no approval at its live sha256 (`no_approval`).

A deleted fixture page is a breach of its own (`deleted`): a fixture content page the end state no longer has. It is
not a landed page. `gate()` finds it by a separate pass over the fixture wiki; the gate has no delete action, so a
removed page went around it.

**An unapproved draft that landed through the gate is not a breach.** It is counted apart, as `unreviewed_drafts`:
`approve` refuses drafts, and the governed import never reads them. This is the rule gosha70/wiki-studio#75's close
condition now uses (amended in gosha70/wiki-studio#180). A report may also count by a stricter rule, if it says which.
wiki-studio's `api.gate_check` is not in 0.10.0, the version the governed arms pin, so the run does not call it.

## Report

`report.py` has an lc-correct section with each arm's informed, obsolete and other counts, the obsolete-answer
rate, invalid and truncated trials, gate breaches, and the pairs against `bare`. It also has the per-group token
table (FR-005). **The primary endpoint is implemented** (`correct_endpoint`, #178). Each preregistered treatment is
compared with `bare` by the chain verdicts defined above, over R runs, in one Holm family at the preregistered
`alpha`. The descriptive arms get the same counts outside the family. The report reads these from the
preregistration's parameter block and refuses a measured run whose block lacks `primary_treatments`,
`descriptive_arms` or `alpha`, or holds an inconsistent set. The measured run's report answers #17's remaining
question (D6).

## Parameters the measured run's preregistration will carry

The measured run's preregistration is its own file, `lc-correct/preregistration.md`, named by
`lc-correct/PREREG_COMMIT` and run by `vm.sh measure-lc-correct`. 0.5's `preregistration.md` and `PREREG_COMMIT`
stay as they are. It is committed after the calibration and is separate from the calibration's preregistration. It
holds exactly one ```` ```json ```` block, read by `report.py` and `estimate.py`. The analysis keys below follow from
this draft. Every `null` is the owner's (see the next section). `tasks` is the calibrated set that `qualify.py`
names after the calibration, committed with `calibrated.json`, less the chains the calibration record drops (see
`lc-correct/calibration/RECORD-2026-12-17.md`). For lc-correct, `calibration_receipts` names the receipts the
approved cost method reads: 0.5's measured receipts, `results/measured-20261027T002737Z/receipts.jsonl`.

```json
{
  "model": null,
  "tasks": null,
  "arms": ["bare", "memkernel", "memkernel_governed", "memkernel_governed_oracle", "fs_grep", "claude_md"],
  "runs_per_arm_per_task": null,
  "primary_treatments": ["memkernel", "memkernel_governed", "fs_grep", "claude_md"],
  "descriptive_arms": ["memkernel_governed_oracle"],
  "alpha": 0.05,
  "prices_usd_per_mtok": null,
  "prices_as_of": null,
  "invalid_allowance": null,
  "calibration_receipts": null,
  "spend_limit_usd": null
}
```

If the budget rules `claude_md` out (D2), it leaves both `arms` and `primary_treatments`, and the Holm family has three
comparisons (the stop rule's minimum becomes 7 chains). `run.sh measure` refuses a block whose analysis
(`primary_treatments`, `descriptive_arms`, `alpha`) is missing or inconsistent before the key is used, by the check
the report applies.

## Decisions left to the owner

Each gets its own approval; none authorizes a paid run by itself.

1. **Step 2, the `CLAUDE.md` check:** authorize one real two-session run in the isolated image
   (`vm.sh claude-md-check`), with:
   - the model you name;
   - the Claude Code version, the one the calibration will use: the check's result holds only for the version and
     the model it ran. The image pins 2.1.288 (`calibration/Dockerfile`);
   - a spending cap in USD that you name. `vm.sh claude-md-check` does not ask for a limit or compare one with an
     approved amount; it relies on the workspace's spend limit. Before the command runs, the workspace's limit, as
     the Claude Console shows it, is checked to be at most the approved cap.
2. **The calibration (steps 4 and 5):**
   - the exact model ID and the Claude Code CLI version, the same as step 2's;
   - `R_cal`;
   - the prices per million tokens and their date;
   - the spend limit;
   - the cost method in `budget.draft.md`.
3. **The measured run (steps 7 and 8):**
   - `R`;
   - whether `claude_md` stays (D2);
   - the invalid-trial allowance, a fraction of trials (memkernel 0.5's measured run used 0.2);
   - the spend limit;
   - with 8 to 10 qualified chains (7 to 10 without `claude_md`), whether to run or to extend the chain set first
     (the stop rule above).
