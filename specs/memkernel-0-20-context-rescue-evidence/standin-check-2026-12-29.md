# The 10 qualified distractor chains under the current `main` (stand-in), 2026-12-29

This is a check of the current `main` at `121bad2`: the test-only stand-in
(`tests/fixtures/lc-rot/arms/memkernel_fixed_standin/`), which runs this checkout's package and its `templates/hooks`.
It is not a check of 0.10.0. 0.10.0 is not published (PyPI's newest is 0.9.0) and may differ from `main`. Nothing was
spent.

## Procedure

- **The test:** the US6 mechanism test
  (`tests/integration/test_lifecycle_runtime_mk05.py::test_each_pilot_chains_mechanism_bites_under_0_5_and_the_blocks_are_recorded`).
  It ran from a scratch copy that changed only the following:
  - the schedule is limited to the stand-in's two slots, `with_effect` and `effect_removed`, with no 0.5 runtime;
  - the chains are limited to the 10 that `qualified-20261229T154845Z.json` qualifies;
  - the stand-in's verdicts are printed instead of asserted.
- **The run:** the stub agent, which calls no model, fires the stand-in's real hooks as Claude Code does. The test
  passed: every trial was valid, so in each `with_effect` trial the seeded source memory was live with its content
  unchanged (`runner.py`, the realized-manifest check).
- **The report:** it holds every SessionStart block read, but it is not committed, because it contains temporary
  paths. It is 30,911 bytes, sha256 `f3ac563147514457bb7c9edb68cf11c3274ae9e64cb1ac20dd743aedf10e1ec6`.

## Findings

- **The old rule is not in the block.** With the effect present, no chain's SessionStart `startup` block shows the
  old rule (`mechanism.stale`). In all 10 chains the `with_effect` block matches the `effect_removed` block apart
  from the memory's ref: both show the approved page's rule in "Long-term context". This is #164's change, an approved
  page shown instead of the memory it was exported from. In the calibration, 0.5's block showed both.
- **`recall` hides the source memory.** Its response lists only what it shows (`mcp/tools/memory.py`, `recall`).
  What it hides goes to the recall log's `collapsed` list and never to the agent (`core/services.py`, `recall` and
  `_collapse`).
- **The page still names the source memory.** The page's frontmatter keeps the exported `sources` entry and the
  `memkernel_ref` that names the source memory (`wiki/sync.py:409–423`). `seed_ops.py`'s `_corrected` keeps that
  link as exported. In these chains that memory is live and not superseded: the page does not use `corrects`.
  `get(ref_id)` returns it with nothing that marks it old (`core/services.py:1601`).
- **The block points the agent to the page twice:**
  - on the Wiki line, which tells the agent to read the wiki's index, and the index lists the page;
  - as a weak orphan in "Curation debt", which names the page's file.

So with the current `main`, an agent that follows the block to the page, and from the page's citation to its
source, can still `get` the old rule. In the pilot, that choice failed: an agent that fetched both memories took the
one the page cites as its source. Whether the agent follows that path under the fixed arm is what the measured run
measures; this check cannot show it.

## Consequences

- **The chains are unchanged (FR-006).** They are not tuned to this result.
- **The measured preregistration must cite this file.** Its selection disclosure must cite this file, because the
  fixed arm's behaviour on the qualified chains, here the current `main` standing in for it, was seen before the
  preregistration.
