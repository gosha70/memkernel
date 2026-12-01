# Tasks: memkernel-0-16-lifecycle-corrections

## US1: tasks and runner
- [x] The 12 `lc-correct` chains (#90's eight and four more, D7) with references, competing pages and checkers, including the both-values rule (FR-001, SC-1)
- [x] Per-arm correction events; `shared_artifact` limited to exposure state (FR-002, SC-2)

## US2: the composition arm
- [x] `memkernel_governed`, scripted and oracle curators, the gate-record check (FR-004, SC-3)

## US3: report and pre-run documents
- [x] Per-group token table (FR-005, SC-4); calibration tooling (FR-003); the preregistration and budget drafts, with trials per chain and the detectable difference (FR-006, D7)

## US4: amendments for #167 (before and after the measured run)
- [ ] The preregistration names the governed arms' exact wiki-studio version and its wheel's sha256, and the
  memkernel version and code SHA they run (C2, FR-004, FR-006)
- [ ] A paid run checks the `wiki-studio` library's version under `--memkernel-python` against the governed arm's
  `cli_pin`, as `check_cli_pin` checks the CLI, and refuses to start on a mismatch or a missing library (C2; code,
  built before the measured run)
- [ ] The image installs the governed arms' wiki-studio library and curator CLI from a requirements file with the
  preregistered wheel sha256, using `pip install --require-hashes`; a unit test pins the file, and an image build
  with a wrong hash fails (C2; with #168 step 0)
- [ ] The measured run's report states the composition arm's count of landed pages missing a receipt, an approval
  record or an approved `review_state`, each counted on its own and in total, how such pages are scored, and each
  chain's calibration outcome (C3, SC-6)
- [ ] When the measured run's report is published, post its link on gosha70/wiki-studio#75 with the calibration
  result and the governed arm's gate-record result (C1, next to D6)
