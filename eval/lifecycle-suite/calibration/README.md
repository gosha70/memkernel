# Calibration run (task 18)

The calibration run of `specs/memkernel-0-5` FR-015 runs every arm on the five
tasks in `tasks.txt` on the approved model (`claude-sonnet-5-5`). It measures
token usage per arm and shows whether Claude Code compacts live with the
`PreCompact`/`PostCompact` hooks recorded. Nothing is graded. After each chain,
the runner deletes everything except the receipts and raw streams.

## Where it runs, and why

During the run, Claude Code works as an agent with a Bash tool. It runs
commands it chooses itself, on files and prompts from the task fixtures. A
fresh `HOME` does not stop it reading any file by its full path. FR-015
therefore requires an environment with **no personal credentials in reach**,
thrown away afterwards: no `~/.ssh`, `~/.aws`, git or cloud credentials, and no
other API keys. The only secret present is the calibration key, whose
workspace caps the spend.

The run always happens in the **calibration container**, which this directory
builds. Where that container runs is your choice:

| Where the container runs | Isolation from your files | Use it |
|---|---|---|
| **A throwaway local Lima VM on your Mac** (section 3) | separate Linux kernel; the VM shares no folders with the Mac | recommended |
| Docker directly on a Linux host or cloud VM that you delete afterwards (section 4) | container only, or a whole separate VM | if you already have one |

A conda environment or a Python venv does **not** isolate anything. It
only selects packages, and the agent would still run as you, with your files.

## The container

The image holds one commit, taken with `git archive`. Its Python dependencies
are installed from that commit's `poetry.lock` with hashes. The one exception
is torch: the locked version, but the CPU build from PyTorch's index, without
its CUDA packages. It also holds pinned tools:
- Claude Code 2.1.288
- wiki-studio 0.4.1, the `wiki_studio` arm's pin with its hashes
  (`arms/wiki_studio/requirements.txt`), independent of memkernel's `poetry.lock`
- wiki-studio 0.10.0, the governed arms' pin (`memkernel_governed`, `memkernel_governed_oracle`), installed from
  `arms/governed-requirements.txt` by its wheel's sha256 with `--require-hashes`, twice: as the library in
  memkernel's environment (export, governed import, the gate check) and as the curator CLI in
  `/opt/ws-governed-venv`, which `run.sh` passes to the runner (`--wiki-studio-cmd`). A paid run refuses to start
  unless both report 0.10.0 (specs/memkernel-0-16-lifecycle-corrections C2; #168 step 0)
- wiki-studio 0.12.0, the pin of the ws012 governed arms (`memkernel_governed_ws012`,
  `memkernel_governed_oracle_ws012`, #210), installed from `arms/governed-requirements-ws012.txt` the same way, in
  their own pair of venvs: `/opt/mk-venv-b` (memkernel as in `/opt/mk-venv`, with 0.12.0 as its library) and
  `/opt/ws-governed-venv-b` (their curator CLI). One venv holds one wiki-studio, so the frozen arms keep 0.10.0 in
  theirs. Like `/opt/rt-a`, the folders name no version; `LC_GOVERNED_ENVS` maps 0.12.0 to them, and `run.sh
  measure` passes it to the runner (`--governed-env VERSION=PYTHON,CURATOR_CLI`, both absolute paths; the interpreter runs their MCP server too, so the server is the interpreter whose pins are checked, and a measured run refuses these arms without it). These arms are the
  frozen ones with their instruction and curator policy byte for byte; their MCP server, hooks, governed import and
  curator run on 0.12.0, and their end state is checked by wiki-studio's `api.gate_check` instead of the suite's
  `gate()`. A page no usable receipt covers is a breach (`no_receipt`); a receipt the check cannot use does not fail
  the trial and is listed in the report's "Gate checks" section, which names the gate each trial used
- memkernel and its embedding model, downloaded at build time
- the `memkernel_05` runtime (#170): memkernel 0.5.0rc1 at `641a508` in `/opt/rt-a`, a folder that names neither the version nor the arm, with its own venv and the three
  hook scripts from that commit. `build.sh` stages its files from the pinned commit with
  `install_runtime_mk05.sh --files-only` (the image's tree has no history, so the build needs a full clone) and
  hands them to the build as the `mk05` context; the Dockerfile checks each against
  `arms/memkernel_05/config.frozen.json` again and installs the venv only from them, its torch the CPU build from
  `requirements-torch-cpu.txt`. Its hooks are readable by `agent`, its venv by `agent` and `grader`, and the
  build fails if either venv's torch is a CUDA build. `seed_ops.py`, the rot groups' seeding helper, is in
  `/opt/agent-tools`

**What the agent can read** (the #90 review). The container starts as root, the harness. Each session runs as
the unprivileged `agent` user, in `/runs/<run>/sessions/<random>/`, a folder named after neither the task nor the
arm, with its home folder inside it. The session's files belong to `agent` only while it runs; then they move back
into the chain's folder, which is root's alone, as are the run folder's listing and the receipts. The repository
in `/opt/memkernel`, with every task's prompts, corrections, oracles and references, is root's alone too. The hook
scripts, the hook ledger and the demo's stub agent come from the world-readable `/opt/agent-tools`. The image
build fails if `agent` can list `/opt/memkernel`. When a session ends, every process of the `agent` user is killed with
`setpriv --reuid=<agent> -- kill -KILL -- -1`, and the session is invalid if any survives. That kills everything the
user owns, so the runner runs one session at a time, as it always has. A calibration or measured run
refuses to start, before it creates anything, unless `--agent-cmd` is exactly `setpriv --reuid=<agent uid>
--regid=<agent gid> --clear-groups -- claude` and `--agent-uid` and `--agent-gid` are the `agent` account's ids, so
no session runs as root. The image fixes those ids at 1001 and 1001 (the `grader` account's at 1002 and 1002); `run.sh` passes exactly this. Grading
runs the agent's code as a second unprivileged user, `grader`, never as root, and kills its processes afterwards.
The correction helpers and the gate check (memkernel_ops, the wiki-studio CLI) also run as `grader`, since they
open files the agent wrote. Each session's hook ledger is kept outside the session's folder.
`run.sh demo` checks all of this:
- the stub agent probes the run folder, the other sessions, `../../s0` and the oracles, and the demo fails on any
  it reaches;
- the probe leaves two processes running (one detached), and the demo fails if either survives the session;
- the memkernel arm's real hooks run as `agent` and must all exit 0;
- a grading probe must report the `grader` uid;
- the 0.5 runtime matches its pin, its real hooks run as `agent` in one chain and all exit 0, and a pilot chain
  (`lc-rot-distractor-token-lifetime`) seeds on it as `grader`, matching both of its manifests.
Inside the container, the agent sees only `/runs`. The API key arrives when the
container starts and is never built into the image.

Entry point modes (`run.sh`):
- **`demo`:** the credential-free stub demonstration. No key, spends nothing. In the image it then runs
  `demo-correct` again for `memkernel` and the governed arms with the real `memkernel_ops.py`, the pinned curator CLI
  and the real gate check, all as the `grader` user, and fails unless each correction and gate check works (#168 step
  0).
- **`preflight`:** spends nothing. It prints the code SHA, the tool versions and
  the sha256s of `run.sh` and of the resolved environment. It checks that the
  image's cache holds the pinned embedding model revision and prints it: the
  memkernel server runs offline (`HF_HUB_OFFLINE=1`), so the model can come
  only from that cache. It writes a probe file to `/runs`, then lists models
  with the key, which is free, and checks the response's
  `anthropic-workspace-id` header against the workspace ID. It refuses on a
  missing or different cached revision (before the key is used), a mismatch, a
  rejected key or an unwritable `/runs`.
- **`calibrate`:** the 0.5 calibration. It runs `preflight` again, then the runner (`--phase calibration`, the
  tasks in `tasks.txt`, all seven 0.5 arms, `wiki_studio` on `lc-wiki` only, one run), then `scan_secrets.py`. It is
  not the lc-correct calibration: that is `calibrate-lc-correct`, below.
  - The scan also runs when the runner fails, over whatever output exists. The
    exit status is the runner's, otherwise the scan's.
  - A scan hit always prints `SECRET SCAN FOUND HITS … do not commit`.
  - `environment.txt`, the image's `pip freeze` and tool versions, is copied
    into the run.
  - The runner refuses to start unless `wiki-studio --version` reports 0.4.1, and, for a governed arm, unless the
    curator CLI and the library beside memkernel report its pinned version (0.10.0, or 0.12.0 for the ws012 arms,
    checked in their own environment).
- **`calibrate-lc-correct`:** the lc-correct calibration (#168 step 5), as the calibration preregistration mounted
  at `/prereg/calibration-preregistration.md` fixes it: every lc-correct chain, `bare` and `informed`, `R_cal`
  runs, the preregistered model. Before the key is used, `estimate.py --calibration` refuses a block that does not
  name exactly every lc-correct chain and exactly `bare` and `informed`, or lacks a positive `R_cal`; an image
  whose `claude --version` is not the preregistered `claude_code_version`; and a spend limit other than the
  preregistered one. Unlike `measure`, it computes no cost estimate and adds no 30 percent margin. The cost
  method waits for the owner's approval. Then `preflight`, the runner (`--phase calibration --preregistration FILE`, so every
  receipt names the file's sha256) and `scan_secrets.py`, as for `calibrate`.
- **`claude-md-check`:** runs `preflight`, then two short real sessions of the `claude_md` arm, then
  `scan_secrets.py` (#168 step 2). It asks whether a session started as the runner starts one (fresh `HOME` and
  `CLAUDE_CONFIG_DIR`, `claude -p` with the arm's flags, the `agent` user) loads the workspace's `CLAUDE.md`.
  The arm's correction is a `CLAUDE.md` entry, so calibration needs the answer first.
  - **`absent`** runs first, with no `CLAUDE.md`. Its `ANSWER.md` must be exactly `NONE`.
  - **`present`** runs after it. Its `CLAUDE.md` names a canary made for this invocation (`CANARY-` and 32 hex
    digits), so no canary is ever committed. Its `ANSWER.md` must be exactly that canary, after whitespace is
    normalised.
  - **Fail closed:** a case passes only with a valid session, an exact answer, exactly one recorded `Write` and no
    other tool call (a session that read `CLAUDE.md` with a tool would prove nothing, and an answer no recorded
    `Write` produced was not observed being written), and no session folder left behind. Each case's task copy and
    expected answer sit in a temporary folder of the harness's, removed when the case ends; a removal that fails
    stops the check.
  - **Output:** `claude-md-check.json` in the run records the model, the code SHA, the agent command and each case's
    outcome. The exit status is 0 only when both cases pass. Its receipts carry the phase `check`: the check is no
    part of any preregistered analysis, and no report reads it.
  - **Cost:** two short sessions on the workspace's key. Run it with `vm.sh claude-md-check`.
  - **Only in the image for real:** without `--stub`, the check refuses to start outside the isolated image, as a
    calibration or measured run does. It refuses before it creates the run folder or starts a session; by then only
    the case's temporary task copy exists. It never runs a real agent on a developer's machine.
  - **Only as the agent user:** a real check runs exactly `setpriv --reuid=<agent uid> --regid=<agent gid>
    --clear-groups -- claude`, built from `--agent-uid` and `--agent-gid` when `--agent-cmd` is omitted. The uid and
    gid must be the image's `agent` account's. The isolation check tests access as that user, so the session runs as
    that user too, never as root. `run.sh` passes exactly this command.
  - **Stub runs:** `runner.py claude-md-check --stub` runs the same check anywhere with `stub_claude_md.py`, a
    stand-in for `claude -p`.
    - **Its command:** with `--stub`, the agent command must be exactly a Python interpreter running a file of that
      name. It may sit behind `setpriv` with only `--reuid=<n>`, `--regid=<n>` and `--clear-groups`, then `--`.
      Without `--stub`, the command may never be that file.
    - **Its label:** a stub run's verdict says so, from the flag.
    - **What the rule recognises:** the stand-in by interpreter and file name. That stops a stub command from running
      `claude` by mistake, but not a deliberately disguised one.
    - **What it shows:** a stub run checks the plumbing only. Whether Claude Code loads `CLAUDE.md` is established
      only by the real two-session run.

- **`pilot`:** the #170 context-rot pilot (specs/memkernel-0-20-context-rescue-evidence plan-pilot.md), as its
  parameter block mounted at `/prereg/pilot-parameters.md` fixes it. Before the key is used, `estimate.py --rot`
  refuses a block that is not `phase: pilot`, lacks a field of `ROT_REQUIRED`, names an image other than this one's
  `claude --version`, or names a spend limit other than the one entered. It refuses stale prices as `measure` does
  (#216: `prices_as_of` more than 7 days old, or no https `prices_source`). It then prices the pilot by G1's
  approved method and refuses when the estimate plus 30 percent exceeds the limit. Then `preflight` and two runner
  invocations, each `--phase calibration --preregistration FILE` with the calibration's slots and `memkernel_05`
  on `/opt/rt-a` (`--runtime mk05=...`): the four measured groups (`informed_rot:with_effect`,
  `memkernel_05:with_effect`, `memkernel_05:effect_removed`) as `<run>-measured`, then `lc-rot-resume`
  (`informed_rot:with_effect`, `memkernel_05:with_effect`) as `<run>-resume`, since a run's slots must suit every task
  in it. The second does not start when the first fails. `scan_secrets.py` scans both, as for `calibrate`.
  `qualify.py --rot` reads the two runs' receipts files concatenated into one, and both files are committed with its
  result.
- **`calibrate-rot`:** the #170 context-rot calibration, as its parameter block mounted at
  `/prereg/calibration-parameters.md` fixes it: checked and run as `pilot` is, with `phase: calibration`. The block's
  `pilot_receipts` lists the pilot's committed receipts files in the order they are read (the measured invocation's,
  then the resume invocation's), and `estimate.py --rot` prices each group and condition from their means.

The run must print no `WARNING: image paths overridden` line, and the run
directory must contain no `overrides.txt`. Those overrides exist for the
script's tests only.

## 1. Before you start: the workspace and the key (Claude Console)

All of this happens in the **Claude Console**, Anthropic's API website at
https://platform.claude.com. It is not in the Claude Desktop app or claude.ai.

1. **Workspace.** In the Console, open **Settings** (in the left navigation),
   then **Workspaces**, and create a new workspace just for this run, for example `memkernel-calibration`. Don't use the
   Default workspace, which can't carry limits, or the Claude Code workspace.
   Its ID is shown in the workspace list and in the workspace's panel: `wrkspc_`
   followed by letters and digits.
2. **Spend limit.** Open the workspace, click **Spend limits**, set the monthly
   limit to **$30**, then reopen it and check that the Console shows $30.00.
   This limit, not the key, is the cap. If another paid run used a workspace
   this month, create a new one.
3. **Key.** Create a new key in that workspace: Settings → Workspaces, click
   the workspace, then the **API keys** link in its panel. It starts with
   `sk-ant-` and is shown only once. Keep it out of files and shell history:
   `vm.sh` asks for it at a hidden prompt.

`preflight` checks that the key belongs to the workspace ID you type, but it
cannot tell a dedicated workspace from Default: a Default key with Default's ID
passes. Before `calibrate`, check that the `workspace:` line shows the ID of the
workspace you created, not Default's.

## 2. What to record (FR-018)

- the image tag and image ID (`vm.sh build` prints both);
- the environment you used (for example "local Lima VM, no shared folders");
- the workspace ID and its verified spend limit;
- the date you revoked the key and archived the workspace.

## 3. Run it in a throwaway local Lima VM (recommended)

[Lima](https://lima-vm.io) runs a Linux VM on your Mac. `vm.sh` creates one
named `mk-calibration` with **no shared folders** (`--mount-none`), no SSH
agent forwarding and no X11 forwarding, and with rootless Docker inside. Your
Mac's files are not visible in it. The VM gets the code by cloning the public
repository at the exact commit. The key is typed at a hidden prompt and passed
to the VM on stdin. It is never written to a file or shown on a command line,
and your Mac's environment is never forwarded into the VM.

Lima's network would let the VM reach services listening on your Mac (through
`host.lima.internal`, or the Mac's own addresses) and the rest of your LAN.
`vm.sh create` therefore installs a **host block**: a firewall table in the VM,
loaded at every boot, that lets the VM send only DNS and DHCP to Lima's gateway
and rejects every private, link-local and CGNAT destination. It covers the
containers too, because rootless Docker's traffic leaves through the VM. It also
rejects connections to the VM's own addresses other than loopback, so a
container can't reach the VM's own services, such as its `sshd`. The
internet stays reachable, which the run needs for the Anthropic API.
Connections from the Mac into the VM, which `limactl shell`, `copy` and port
forwarding use, are unaffected.

The block accepts established traffic first, which its own reject replies need.
So it holds only for connections opened after it was loaded. `vm.sh create`
installs it as a unit that loads at every boot, before the network and before
Docker, so no container ever starts without it. Don't add it to a VM that is
already running work. If `vm.sh check` ever reports the block missing, delete
the VM and create a new one: reapplying the rules stops new connections, but
any connection opened while the block was missing would stay open.

Before asking for the key, `vm.sh preflight` and `vm.sh calibrate` reapply the
block from `vm.sh`'s own copy (undoing any change to it) and probe TCP ports 22,
80, 443 and 8080 on Lima's gateway, the Mac's addresses and two LAN addresses.
The probes run as the unprivileged `nobody` user, and a counting rule just
before the reject sees only that user's packets. Every probe must fail with "No
route to host" while that counter rises, which shows the reject rule stopped
that probe, or they refuse. Because the agent runs in the container, they then
repeat the probes from a throwaway container of the selected image, run with
the real run's flags. Each probe must fail while the matching counter rises:
the VM user's counter for the Mac and LAN addresses (rootless Docker's network
helper runs as that user), the own-address rule's counter for the VM's own
addresses. They also try `10.0.2.2`, the VM's loopback as the helper would map
it, which rootless Docker's `--disable-host-loopback` blocks. `vm.sh check`
runs the container probes once an image is built. The rule matches by address alone, so the probes
show that it is loaded and effective; they do not try every port.

Steps, from a checkout of this repository on your Mac:

```bash
brew install lima                                   # once
V=eval/lifecycle-suite/calibration/vm.sh

$V create        # a few minutes: downloads Ubuntu, installs Docker in the VM
$V check         # expect: no shared folders, no /Users path, no credentials, no SSH agent;
                 # every host-block probe "blocked" and counted by its rule, the API "HTTP 401",
                 # copy and port forwarding "ok"; it ends "every host-block probe failed as its line requires" or exits 1
$V build <sha>   # the main commit to calibrate; clones the repo at it inside the VM, builds the image (about 10 min);
                 # prints the image tag and ID; record them
$V demo          # expect: "demo: 32 receipts, 32 sessions observed, 0 failure(s)"
$V preflight     # asks for the key (hidden) and the workspace ID; spends nothing;
                 # expect "workspace: wrkspc_... (matches CALIBRATION_WORKSPACE_ID)" with your new
                 # workspace's ID, not Default's
$V calibrate     # the paid run: type 'calibrate', then the key and workspace ID again.
                 # It runs in the foreground; keep the Mac awake (for example: caffeinate -i $V calibrate)
$V fetch ~/memkernel-calibration-runs   # copies the VM's runs there and verifies every file (sha256);
                 # expect "copied and verified N file(s)". Keep the copy outside this checkout:
                 # the default, ./calibration-runs, is inside it and not ignored by git
$V save-image    # copies the calibrated image to ~/memkernel-calibration-image-<id>.tar.gz, verified;
                 # the only other copy is inside this VM; the archive is then removed from the VM's disk
$V wiring        # the credential-free wiki-bridge wiring check (below), on that same image
$V destroy       # deletes the VM; refuses while it holds runs that were not fetched and verified
```

Build from the `main` commit you calibrate (`git rev-parse HEAD` after `git pull`).
The image holds its own copy of `run.sh`, and `build.sh` builds only a clean
commit, so the receipts' `code_sha` identifies the image's code.

**If something fails part-way, fetch before anything else.** A failed or
interrupted calibration can already hold receipts, raw streams and partial
results, and the report needs them (FR-015, FR-018). The order is always:

1. `$V fetch`. It must end with "copied and verified N file(s)". If it reports
   a mismatch or a missing file, or fails at all, **keep the VM** and run
   `$V fetch` again, to a fresh directory if needed, until it succeeds.
2. Check the local copy yourself: `ls -R calibration-runs`.
3. Only then `$V destroy`, and start again from `$V create` if you need to.

`$V destroy` enforces this. It refuses while the VM's runs differ from the
last verified fetch. `$V destroy --discard` overrides it and throws those runs
away, so use it only when you are sure nothing in them is needed.

### Wiki-bridge wiring check (task 18a)

Calibration showed that the memkernel arm ran, but it never called
`wiki_export` or `wiki_import`. So it does not show that the export and import
mechanism works. `$V wiring` checks that mechanism directly. It uses no key, no
model and no agent, and its fixture (`eval/lifecycle-suite/wiring/fixture/`) is
synthetic, unrelated to any measured task.

The check is mounted **read-only into the calibrated image** with an overridden
entrypoint, so the image is unchanged. It runs that image's own runner and
memkernel against the real MCP server over stdio:
1. **Source namespace.** It counts 0 records, `retain`s a synthetic decision,
   runs `wiki_export`, then counts 1 record.
2. **Transfer.** The runner's own `prepare_session` moves the wiki under the
   memkernel arm's frozen rule. Only `knowledge/wiki/` may cross: a
   `NOTES.md` left in the source workspace must not. Every fixture file must
   still be there, and those outside the wiki must stay byte-identical. Files
   under `knowledge/wiki/` are not judged: the arm's rule carries that directory
   over whole, by design.
3. **Destination namespace.** It counts 0 records (with memkernel's library,
   not by searching) and checks that `recall` finds nothing. Then it runs
   `wiki_import`, counts exactly the imported pages, and checks that `get`
   returns the synthetic sentence verbatim.

`$V wiring` refuses to run while `eval/lifecycle-suite/wiring/` has uncommitted
changes, and copies that directory from the commit itself (`git archive`), so
the commit it prints is exactly the check that ran. It also refuses when
anything else under `eval/lifecycle-suite/` (runner, arms, tasks) differs
between the image's commit and that commit, because the check calls the image's
runner directly; only `wiring/` and `calibration/` may differ. It prints the image ID, the
image's code SHA, the check's commit and `wiring_check.py`'s sha256, then one
JSON object with every step. It passes
only when every step does. If it fails and the fix needs a change to the
runtime, a task or an arm, document the fix and calibrate again before the
freeze.

A later VM can get the same image back with `$V create` and then
`$V load-image ~/memkernel-calibration-image-<id>.tar.gz`, which checks the image ID.

### The lc-correct calibration (#168 step 5)

After the owner approves the calibration preregistration (#168 step 4), it is committed as
`eval/lifecycle-suite/lc-correct/calibration-preregistration.md` on top of the image's commit, and that commit's
SHA is then committed in `eval/lifecycle-suite/lc-correct/CALIBRATION_PREREG_COMMIT`. Build the image at the
commit before the preregistration, then:

```bash
git switch main && git pull          # HEAD must hold eval/lifecycle-suite/lc-correct/CALIBRATION_PREREG_COMMIT
caffeinate -i $V calibrate-lc-correct
```

`$V calibrate-lc-correct` refuses unless the commit the marker names adds only the calibration preregistration
to the image's commit. It prints the commit and the file's sha256, copies the file into the VM and mounts it
read-only. After you type `calibrate-lc-correct`, it asks for the key, the workspace ID and the workspace's spend
limit, as for the measured run. There is no #17 announcement: that is the measured run's (SC-5). Then fetch the
run and qualify the chains: `qualify.py --receipts <the run's receipts.jsonl> --runs <R_cal> --out
calibrated.json`.

### The #170 pilot (plan-pilot.md step 5)

After the owner approves the pilot's parameter block (plan-pilot.md step 4, O3), it is committed as
`eval/lifecycle-suite/pilot/pilot-parameters.md` on top of the image's commit, and that commit's SHA is then
committed in `eval/lifecycle-suite/pilot/PARAMETERS_COMMIT`. Build the image at the commit before the block, then:

```bash
git switch main && git pull          # HEAD must hold eval/lifecycle-suite/pilot/PARAMETERS_COMMIT
caffeinate -i $V pilot
```

`$V pilot` refuses unless the commit the marker names adds only the parameter block to the image's commit. It prints
the commit and the block's sha256, copies the block into the VM and mounts it read-only at
`/prereg/pilot-parameters.md`, where `run.sh pilot` reads it. After you type `pilot`, it asks for the key, the
workspace ID and the workspace's spend limit, and `run.sh pilot` checks the block and prices it before the key is
used. Then fetch the two runs (`<run>-measured`, `<run>-resume`), concatenate their `receipts.jsonl` into one file,
and qualify the chains: `qualify.py --rot --receipts <the concatenated file> --runs 2 --out qualified.json`. Both
receipts files are committed with the result.

### The #170 rot calibration

After the owner approves the calibration's parameter block, it is committed as
`eval/lifecycle-suite/rot-calibration/calibration-parameters.md` on top of the image's commit, and that commit's SHA
is then committed in `eval/lifecycle-suite/rot-calibration/PARAMETERS_COMMIT`. Build the image at the commit before
the block, then:

```bash
git switch main && git pull          # HEAD must hold eval/lifecycle-suite/rot-calibration/PARAMETERS_COMMIT
caffeinate -i $V calibrate-rot
```

`$V calibrate-rot` refuses as `$V pilot` does, copies the block into the VM and mounts it read-only at
`/prereg/calibration-parameters.md`. After you type `calibrate-rot`, it asks for the key, the workspace ID and the
workspace's spend limit. Then fetch the two runs and qualify the chains on their receipts, concatenated in the same
order, taking the chains from the block: `qualify.py --rot --receipts <the concatenated file> --runs <R_cal>
--preregistration eval/lifecycle-suite/rot-calibration/calibration-parameters.md --out qualified.json`. Both receipts
files are committed with the result.

### The lc-correct measured run (#168 step 8)

It runs as the measured run below, with `$V measure-lc-correct URL` in place of `$V measure URL`. The
preregistration is `eval/lifecycle-suite/lc-correct/preregistration.md`, and the marker is
`eval/lifecycle-suite/lc-correct/PREREG_COMMIT`. The suite's own `preregistration.md` and `PREREG_COMMIT` are 0.5's
and are not read. The same rules apply: the commit the marker names adds only that file to the image's commit, and
URL is the #17 comment naming that commit and the file's sha256. `run.sh measure` refuses an lc-correct block whose
analysis (`primary_treatments`, `descriptive_arms`, `alpha`) is missing or inconsistent. Its cost check prices each
arm at its own mean cost per `lc-wiki` chain in 0.5's measured receipts, with the governed arms priced as
`memkernel`: the method the owner approved on 2026-12-17.

### The measured run (task 20)

The same VM and the same image run the measured run, after the code freeze, the
preregistration commit and `PREREG_COMMIT` are on `main` and announced on #17
(task 19). Build the image at the code-freeze commit, then:

```bash
git switch main && git pull          # HEAD must hold eval/lifecycle-suite/PREREG_COMMIT
caffeinate -i $V measure https://github.com/gosha70/memkernel/issues/17#issuecomment-<id>
```

The URL is the #17 comment that announced the preregistration: open the comment
on GitHub, click its timestamp, and copy the address bar.

`$V measure` refuses unless the commit `PREREG_COMMIT` names adds only
`eval/lifecycle-suite/preregistration.md` to the image's commit, and unless
that comment, read through GitHub's public API, is on #17 and names that commit
and the file's sha256. It prints the commit, the sha256 and when the comment was
posted and last edited (with a warning if it was edited), and records the URL
and both times in the run as `announcement.txt` (SC-5). It copies that file into the VM and mounts it
read-only. After you type `measure`, it asks for the key and the workspace ID,
as for calibration, and then for the workspace's spend limit in dollars: read it
in the Claude Console (https://platform.claude.com, Settings → Workspaces → the
measured run's workspace → Spend limits) and type the number, for example `150`.

Before any paid session, `run.sh measure` computes the cost estimate with
`estimate.py` from the committed calibration receipts at the preregistered
prices, runs and allowance, and refuses when the limit you typed is not the
preregistered one, or when the estimate plus 30 percent exceeds it (FR-016).
It first refuses stale prices (#216): a block whose `prices_as_of` is more
than 7 days before today (UTC) or after it, or that names no `prices_source`,
the https page the prices were read from. So re-read the prices and update the
block before each paid run. A weekly CI job, "Price watch", compares the published
`claude-sonnet-5-5` row with `eval/lifecycle-suite/prices/claude-sonnet-5-5.json`
and fails when a price changes or the page's table can no longer be read;
update that file and the blocks of upcoming paid runs when it does.
A block prices cache writes by duration (#216): `cache_write_5m` and
`cache_write_1h`, beside `input`, `cache_read` and `output`, as receipts of
schema version 5 record them. A block written before then names one
`cache_write` price, read as the 5-minute rate, as its receipts' one
cache-write count is read as 5-minute writes; such a block refuses to price
1-hour writes, and `run.sh` refuses it before a paid run, so the block of an
upcoming paid run names both rates.

After each paid run, put its estimate, its receipts' cost and its bill side by side (#216): read the billed amount
in the Console (Usage), then run `python3 eval/lifecycle-suite/cost_check.py --preregistration BLOCK --receipts
FILE... --billed USD` (add `--rot` for a context-rot block). It prints a table for the run's record. The receipts
give a range: their tokens only, which leave out the compaction calls the API billed, up to the estimator's method,
which adds those calls' estimated input. A bill inside the range is a gap of 0; outside it, the gap is measured from
the nearer end. It exits 1 when the bill is more than 10 percent outside the range; then check the block's prices
against the price page and the receipts' token counts against the raw streams. It exits 2 when an input cannot be
read, the block has no price for some of the receipts' tokens, or the billed amount is not a positive number.
The tasks, arms, runs per arm per task and model all come from the
preregistration's parameter block; nothing else is typed. For an lc-correct
block, it first refuses a missing or inconsistent analysis (`primary_treatments`,
`descriptive_arms`, `alpha`), by the check the report applies. Fetch, save and
destroy as for calibration.

## 4. Run it with Docker directly (Linux host or cloud VM)

On a Linux machine or cloud VM that holds no personal credentials and that you
delete afterwards:

```bash
git clone https://github.com/gosha70/memkernel.git && cd memkernel   # stay on the main commit to calibrate
eval/lifecycle-suite/calibration/build.sh            # tags memkernel-calibration:<sha12>
docker image inspect --format '{{.Id}}' memkernel-calibration:<sha12>   # record it
mkdir -p calibration-runs    # the harness in the container is root, which can write here
read -r -s -p "API key: " ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY && echo
export CALIBRATION_WORKSPACE_ID=wrkspc_...
export RUNS_OWNER="$(id -u):$(id -g)"   # who gets the run when it ends (run.sh's finish step)
docker run --rm --tmpfs /tmp:rw,size=1g -e ANTHROPIC_API_KEY -e CALIBRATION_WORKSPACE_ID -e RUNS_OWNER \
  -v "$PWD/calibration-runs:/runs" memkernel-calibration:<sha12> preflight
docker run --rm --tmpfs /tmp:rw,size=1g -e ANTHROPIC_API_KEY -e CALIBRATION_WORKSPACE_ID -e RUNS_OWNER \
  -v "$PWD/calibration-runs:/runs" memkernel-calibration:<sha12> calibrate
```

`--tmpfs /tmp` keeps the agent's scratch files, such as the `wiki_studio`
arm's `mktemp -d` drafts, in memory, where they vanish with the container.

**Who owns the run.** The image runs its harness as root and each session as the unprivileged `agent` user, so
with rootful Docker, as here, a run's files belong to the host's root while it runs. The receipts are mode 0600,
and the chain folders 0700. When `run.sh` finishes, with or without an error from the runner, it gives
`calibration-runs/<run id>` to `RUNS_OWNER`. A measured run (`run.sh measure`) takes the same `-e RUNS_OWNER`.

If the container is killed before that step, for example by `docker kill`, a crash or a reboot, the run stays
root's. Take it back before reading or copying it:

```bash
sudo chown -R "$(id -u):$(id -g)" calibration-runs && chmod -R u+rwX calibration-runs
```

Lima's Docker (section 3) is rootless: the container's root already is the VM user, so it needs neither.

## 5. Afterwards

1. Revoke the key, then archive the workspace, which archives every key in it.
   Note the date for the report (FR-018).
2. Fetch and verify the runs (`vm.sh fetch`, which must report "copied and
   verified"), check the local copy, save the image (`vm.sh save-image`), and
   only then delete the VM
   (`vm.sh destroy`, or delete the cloud VM after copying `calibration-runs/`
   off it). If fetching fails, keep the VM until it succeeds.
3. Review `calibration-runs/<run id>/` yourself, including the secret-scan
   output, before anything from it is committed.
4. Record the configuration, cost and exclusion reasons (FR-015). The cost is
   in the Console's usage for that workspace.
