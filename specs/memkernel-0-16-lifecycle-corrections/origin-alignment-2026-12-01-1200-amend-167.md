# Origin alignment check — memkernel-0-16-lifecycle-corrections, amendments for #167

Origin: #90, #17 and the owner's decisions (origin/2026-11-18-issues-90-17.md), plus the owner's issue #167
(origin/2026-12-01-issue-167.md), which amends the approved spec.

Origin claim: as in plan.md, and #167: "small amendments to the approved spec ... so that the governed-composition
measurement closes wiki-studio's tracking issue and pins what it measures."

Working claim:
> spec.md gains amendments C1–C3 and SC-6, with pointers from FR-004 and D6; tasks.md gains US4. C1: the measured run's report
> link goes to wiki-studio #75 with the calibration result and the governed arm's gate-record result. C2: the
> preregistration names the governed arms' exact wiki-studio version and wheel sha256, and the memkernel version and
> code SHA; the pin covers the wiki-studio library under `--memkernel-python` as well as the curator CLI, checked
> before a paid run (a task, since it is code). C3: the measured run's report states the composition arm's pages
> missing a receipt, an approval record or an approved `review_state`, how they are scored, and each chain's
> calibration outcome. Spec and task text only.

Mismatches:
  - none against #167's three amendments or its out-of-scope list (no arm, chain-count, budget-rule or wiki-studio
    change; no code).
  - #167 says wiki-studio "went from 0.8.1 to 0.11.0". The releases are 0.8.1 (2026-11-04) to 0.10.0 (2026-11-18);
    0.11.0 is wiki-studio `main`, unreleased. C2 states the checked facts.
  - C2's library check comes from #168 step 0, which leaves "pinning the wiki-studio library as well as the CLI" to
    #167. It is recorded as a task, not built here, as #167 allows no code.
  - C2 covers `memkernel_governed_oracle` as well as the `memkernel_governed` that #167 names: it shares that arm's
    `cli_pin` and runs in the same measured run. The spec says so.

Verdict: aligned
Confidence: high

Revision after the PR #176 review (pasted by the owner, 2026-12-01; not yet the owner's decision):
  - C2 now says how the wheel's sha256 is enforced: the image installs the library and the curator CLI with
    `pip install --require-hashes` from a file carrying the preregistered sha256, as the frozen arm's CLI is installed
    today, and the run checks both versions. A task is added (with #168 step 0).
  - C3 counts pages missing a receipt, an approval record or an approved `review_state` each on its own and in total
    (the review's non-blocking suggestion).
  - Both stay within #167: they make amendment 2's "pins its files" and amendment 3's counts precise. No arm,
    chain-count, budget-rule or wiki-studio change; no code.
