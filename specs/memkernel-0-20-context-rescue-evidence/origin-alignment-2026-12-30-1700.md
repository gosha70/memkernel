# Origin alignment check — memkernel-0-20-context-rescue-evidence, D11: the frozen 0.10.0 wheel

Fired because spec.md changed after the last record (2026-12-29-2126): the owner's decision of 2026-12-30 that
every open issue is completed before 0.10.0 is released amends FR-001, the Constraints, the Order and the Success
Criteria, and adds D11 and a section, "Amendment: the frozen 0.10.0 wheel".

Origin read in full: #170's body as it stands on 2026-12-30 (unchanged from `origin/2026-12-19-issue-170.md`, no
comments); the owner's decisions in spec.md (D1–D10 and the amendment after the pilot); the open issues #207, #210
and #216.

Origin claim (#170):
> A `memkernel_fixed` arm: memkernel 0.10.0, the released package, with its hook templates (the owner, 2026-11-27).

and from #170's Order: "After #168's measured run".

Working claim:
> The `memkernel_fixed` arm runs memkernel 0.10.0 from the frozen wheel: built from the freeze commit with a pinned
> Poetry, its sha256 committed and named in the preregistration, with the hook scripts from that commit. Nothing that
> goes into the wheel, nor the hooks, changes until the release. 0.10.0 is released after the report, as that same
> file: `release.yml` refuses a wheel with another sha256, and PyPI's file is checked against the pin (SC-6).

Mismatches (each a decision the owner made, recorded in spec.md):
  - #170 says "the released package"; the arm measures the package before it is released. What is measured is the
    same file, byte for byte, that PyPI then serves, and SC-6 checks it, so the measured package is the released
    one. Only the order changes, which the owner chose on 2026-12-30 so that 0.10.0 ships after every open issue,
    #170 included.
  - "With its hook templates": taken from the freeze commit instead of the `v0.10.0` tag; the tag must point to a
    commit whose hooks are identical (D11).
  - The earlier mismatches stand as recorded (2026-12-22, 2026-12-27).

Verdict: aligned
Confidence: high

`check-origin-alignment.sh` was not run: it is not in this repository and not on this machine.
