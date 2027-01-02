#!/usr/bin/env bash
# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
#
# Entry point of the calibration image (README.md in this directory).
#   demo       the credential-free demonstration (stub agent, no key, no network)
#   preflight  check versions and that the key belongs to the dedicated workspace; spends nothing
#   calibrate  preflight, then the 0.5 calibration run (tasks.txt, its seven arms, one run), then the secret scan
#   calibrate-lc-correct  the lc-correct calibration as the calibration preregistration (mounted at /prereg) fixes
#              it (#168 step 5): every lc-correct chain with bare and informed, R_cal runs; refused before the key
#              unless the image's Claude Code version and the spend limit are the preregistered ones; then the scan
#   measure    preflight, the cost check against the spend limit (estimate.py), then the measured run as the
#              preregistration (mounted at /prereg) fixes it, then the secret scan
#   claude-md-check  preflight, then two short real sessions of the claude_md arm (#168 step 2): does a session the
#              runner starts load the workspace's CLAUDE.md? Then the secret scan
#   pilot      the #170 context-rot pilot as its parameter block (mounted at /prereg, phase pilot) fixes it: refused
#              before the key unless the block is the pilot's and the image's Claude Code version and the spend limit
#              are the block's, and its estimate (estimate.py --rot) is within the limit; then the calibration slots,
#              with memkernel_05 on the image's 0.5 runtime, in two runner invocations (the four measured groups,
#              then lc-rot-resume: a run's slots must suit every task in it), then the secret scan of both
#   calibrate-rot  the #170 context-rot calibration as its parameter block (mounted at /prereg, phase calibration,
#              priced from the pilot's committed receipts) fixes it, checked and run as pilot is
set -euo pipefail

# Image paths; the variables exist so tests can run this script outside the image (tests/unit/test_calibration_run.py).
suite=${CALIBRATION_SUITE_DIR:-/opt/memkernel/eval/lifecycle-suite}
runs=${CALIBRATION_RUNS_DIR:-/runs}
environment=${CALIBRATION_ENVIRONMENT:-/opt/environment.txt}
hf_home=${CALIBRATION_HF_HOME:-/opt/cache/huggingface}
calibration="$suite/calibration"
overrides=$(env | grep -E '^CALIBRATION_(SUITE_DIR|RUNS_DIR|ENVIRONMENT|HF_HOME)=' || true)
model=${CALIBRATION_MODEL:-claude-sonnet-5-5}
mode=${1:-calibrate}
case "$mode" in
  measure) label=measured ;;
  claude-md-check) label=claude-md-check ;;
  pilot) label=pilot ;;
  calibrate-rot) label=rot-calibration ;;
  *) label=calibration ;;
esac
run_id=${CALIBRATION_RUN_ID:-$label-$(date -u +%Y%m%dT%H%M%SZ)}
preregistration=${MEASURED_PREREGISTRATION:-/prereg/preregistration.md}
calibration_preregistration=${CALIBRATION_PREREGISTRATION:-/prereg/calibration-preregistration.md}
pilot_parameters=${PILOT_PARAMETERS:-/prereg/pilot-parameters.md}
rot_calibration_parameters=${ROT_CALIBRATION_PARAMETERS:-/prereg/calibration-parameters.md}
run_dirs=("$run_id")   # the runs finish scans: one per runner invocation (two in pilot)

preflight() {
  if [ -n "$overrides" ]; then
    echo "WARNING: image paths overridden (tests only; recorded in the run as overrides.txt):" >&2
    printf '%s\n' "$overrides" | sed 's/^/  /' >&2
  fi
  echo "code: ${CODE_SHA:?image built without CODE_SHA}"
  echo "run.sh: sha256 $(sha256sum "$0" | cut -d' ' -f1)"
  echo "claude: $(claude --version)"
  echo "wiki-studio: $(wiki-studio --version)"
  if [ -n "${LC_GOVERNED_WIKI_STUDIO:-}" ]; then
    echo "governed wiki-studio: $("$LC_GOVERNED_WIKI_STUDIO" --version) ($LC_GOVERNED_WIKI_STUDIO)"
  fi
  for env in ${LC_GOVERNED_ENVS:-}; do  # #210: VERSION=PYTHON,CURATOR_CLI, one per governed version
    case "$env" in
      ?*=?*,?*) ;;
      *) echo "preflight: LC_GOVERNED_ENVS entry '$env' is not VERSION=PYTHON,CURATOR_CLI" >&2; exit 1 ;;
    esac
    curator_cli=${env##*,}
    governed_python=${env#*=}
    governed_python=${governed_python%%,*}
    library=$("$governed_python" -c 'import importlib.metadata as m; print(m.version("wiki-studio"))')
    echo "governed environment ${env%%=*}: library $library ($governed_python, which runs the MCP server too)," \
      "curator $("$curator_cli" --version) ($curator_cli)"
  done
  echo "environment: $environment sha256 $(sha256sum "$environment" | cut -d' ' -f1)"
  # The server runs offline (HF_HUB_OFFLINE), so the image's cache must hold the pinned revision; check it
  # before the key is used.
  local model_dir cached
  model_dir="$hf_home/hub/models--sentence-transformers--${EMBEDDING_MODEL:?image built without EMBEDDING_MODEL}"
  cached=$(cat "$model_dir/refs/main" 2>/dev/null || true)
  if [ "$cached" != "${EMBEDDING_MODEL_REVISION:?image built without EMBEDDING_MODEL_REVISION}" ] \
    || [ ! -d "$model_dir/snapshots/$cached" ]; then
    echo "preflight: the image's cache holds embedding model revision '${cached:-none}', not the pinned" \
      "$EMBEDDING_MODEL_REVISION; refusing" >&2
    exit 1
  fi
  echo "embedding model: sentence-transformers/$EMBEDDING_MODEL revision $cached (pinned; the server runs offline)"
  probe="$runs/.write-probe-$$"
  if ! (: > "$probe") 2>/dev/null; then
    echo "preflight: $runs is not writable by uid $(id -u); on Linux run: sudo chown $(id -u):$(id -g) <host runs dir>" >&2
    return 1
  fi
  rm -f "$probe"
  if [ -z "${ANTHROPIC_API_KEY:-}" ]; then
    echo "preflight: ANTHROPIC_API_KEY is not set (pass it with docker run -e ANTHROPIC_API_KEY)" >&2
    return 1
  fi
  if [ -z "${CALIBRATION_WORKSPACE_ID:-}" ]; then
    echo "preflight: CALIBRATION_WORKSPACE_ID is not set (the wrkspc_ id of the dedicated workspace)" >&2
    return 1
  fi
  # A model listing costs nothing; its anthropic-workspace-id header names the workspace the key runs in.
  headers=$(curl -sS -D - -o /dev/null https://api.anthropic.com/v1/models \
    -H "x-api-key: ${ANTHROPIC_API_KEY}" -H "anthropic-version: 2023-06-01" | tr -d '\r')
  status=$(printf '%s\n' "$headers" | awk 'NR==1 {print $2}')
  workspace=$(printf '%s\n' "$headers" | awk -F': ' 'tolower($1)=="anthropic-workspace-id" {print $2}')
  if [ "$status" != "200" ]; then
    echo "preflight: the key was rejected (HTTP $status)" >&2
    return 1
  fi
  if [ "$workspace" != "$CALIBRATION_WORKSPACE_ID" ]; then
    echo "preflight: the key runs in workspace '${workspace:-unknown}', not $CALIBRATION_WORKSPACE_ID; refusing" >&2
    return 1
  fi
  echo "workspace: $workspace (matches CALIBRATION_WORKSPACE_ID)"
  echo "model: $model; spend cap: the workspace's spend limit, verified by you in the Console"
}

# Blinding (the #90 review): in the image the runner is root and each session runs as the agent user, from the
# world-readable agent tools; outside it (tests, a dev checkout) nothing here is set and the runner runs as before.
agent_args=()
if [ -n "${LC_AGENT_UID:-}" ]; then
  agent_args=(--agent-cmd "setpriv --reuid=$LC_AGENT_UID --regid=${LC_AGENT_GID:-$LC_AGENT_UID} --clear-groups -- claude"
              --agent-uid "$LC_AGENT_UID" --agent-gid "${LC_AGENT_GID:-$LC_AGENT_UID}"
              --hooks-dir "$LC_AGENT_TOOLS" --ledger-script "$LC_AGENT_TOOLS/hook_ledger.py"
              --ops-script "$LC_AGENT_TOOLS/memkernel_ops.py" --seed-ops-script "$LC_AGENT_TOOLS/seed_ops.py")
fi
# The governed arms' curator CLI (memkernel-0-16 C2, #168 step 0): the image's hash-pinned 0.10.0, never the frozen
# wiki_studio arm's 0.4.1 on PATH. The runner version-checks this exact file, and the library beside memkernel.
if [ -n "${LC_GOVERNED_WIKI_STUDIO:-}" ]; then
  agent_args+=(--wiki-studio-cmd "$LC_GOVERNED_WIKI_STUDIO")
fi
# The CLAUDE.md check runs the agent as the run modes do, and takes only the agent's arguments.
check_args=()
if [ -n "${LC_AGENT_UID:-}" ]; then
  check_args=(--agent-cmd "setpriv --reuid=$LC_AGENT_UID --regid=${LC_AGENT_GID:-$LC_AGENT_UID} --clear-groups -- claude"
              --agent-uid "$LC_AGENT_UID" --agent-gid "${LC_AGENT_GID:-$LC_AGENT_UID}"
              --ledger-script "$LC_AGENT_TOOLS/hook_ledger.py")
fi

finish() {  # $1 = the runner's exit status; scans each run (partial output after a failure too) and exits
  local status=$1 copy scan code dir
  for dir in "${run_dirs[@]}"; do
    [ -d "$runs/$dir" ] || continue
    copy=0
    cp "$environment" "$runs/$dir/environment.txt" || copy=$?
    if [ "$copy" -ne 0 ]; then
      echo "$mode: could not copy $environment into the run (exit $copy); scanning anyway" >&2
    fi
    if [ -n "$overrides" ]; then
      printf '%s\n' "$overrides" > "$runs/$dir/overrides.txt" || true
    fi
    if [ "$mode" = measure ]; then  # where and when the preregistration was announced (SC-5)
      printf '%s\n' "$MEASURED_ANNOUNCEMENT" > "$runs/$dir/announcement.txt" || copy=$?
    fi
    scan=0
    python3 "$suite/scan_secrets.py" "$runs/$dir" || scan=$?
    if [ "$scan" -ne 0 ]; then  # loud whichever exit status wins below
      echo "SECRET SCAN FOUND HITS in $runs/$dir (exit $scan): do not commit anything from this run" >&2
    fi
    # On a rootful Docker host the run is the host's root's; RUNS_OWNER (uid:gid) hands it to whoever copies it off.
    # Lima's rootless Docker needs none: the container's root is the VM user, and vm.sh fetch reads with sudo.
    if [ -n "${RUNS_OWNER:-}" ]; then
      chown -R "$RUNS_OWNER" "$runs/$dir" && chmod -R u+rwX "$runs/$dir" || copy=$?
    fi
    echo "$label output: $runs/$dir" \
      "(runner exit $status, secret scan exit $scan, environment copy exit $copy)"
    # the runner's failure is reported first, then the scan's, then the copy's
    for code in "$scan" "$copy"; do
      if [ "$status" -eq 0 ] && [ "$code" -ne 0 ]; then
        status=$code
      fi
    done
  done
  exit "$status"
}

rot_phase() {  # $1 = the block's phase (pilot or calibration), $2 = the block: the #170 context-rot runs
  local phase=$1 block=$2 claude_code limit arg
  if [ ! -f "$block" ]; then
    echo "$mode: no parameter block at $block (mount the approved $phase block at /prereg)" >&2
    exit 1
  fi
  echo "$phase parameters: $block sha256 $(sha256sum "$block" | cut -d' ' -f1)"
  mk05=${LC_MK05_RUNTIME:?LC_MK05_RUNTIME, the 0.5 runtime in the image, is not set}
  claude_code=$(claude --version | awk '{print $1}')
  limit=${MEASURED_SPEND_LIMIT:?MEASURED_SPEND_LIMIT, the spend limit of the workspace in USD, is required}
  # Before the key: the block is the phase's, the image's Claude Code version and the Console's limit are the
  # block's, and the estimate plus the preflight margin is within the limit.
  checks=(--rot --preregistration "$block" --phase "$phase" --claude-code-version "$claude_code")
  python3 "$suite/estimate.py" "${checks[@]}" --limit "$limit" \
    || { echo "$mode: refused before any paid session" >&2; exit 1; }
  measured_args=() resume_args=()
  while IFS= read -r arg; do [ -n "$arg" ] && measured_args+=("$arg"); done \
    < <(python3 "$suite/estimate.py" "${checks[@]}" --runner-args --invocation measured)
  while IFS= read -r arg; do [ -n "$arg" ] && resume_args+=("$arg"); done \
    < <(python3 "$suite/estimate.py" "${checks[@]}" --runner-args --invocation resume)
  if [ "${#measured_args[@]}" -gt 0 ]; then
    model=${measured_args[${#measured_args[@]}-1]}   # the arguments end with --model MODEL
  elif [ "${#resume_args[@]}" -gt 0 ]; then
    model=${resume_args[${#resume_args[@]}-1]}
  else
    echo "$mode: the block names no task; refused before any paid session" >&2
    exit 1
  fi
  preflight
  run_dirs=("$run_id-measured" "$run_id-resume")
  common=(--run-root "$runs" --preregistration "$block" --code-sha "$CODE_SHA"
          --memkernel-cmd /opt/mk-venv/bin/memkernel --memkernel-python /opt/mk-venv/bin/python
          --shared-cache /opt/cache --runtime "mk05=$mk05/venv/bin/python,$mk05/hooks")
  status=0
  if [ "${#measured_args[@]}" -gt 0 ]; then
    python3 "$suite/runner.py" run "${measured_args[@]}" --run-id "$run_id-measured" "${common[@]}" \
      ${agent_args[@]+"${agent_args[@]}"} || status=$?
  fi
  if [ "$status" -eq 0 ] && [ "${#resume_args[@]}" -gt 0 ]; then  # no second invocation after a failed first
    python3 "$suite/runner.py" run "${resume_args[@]}" --run-id "$run_id-resume" "${common[@]}" \
      ${agent_args[@]+"${agent_args[@]}"} || status=$?
  fi
  finish "$status"
}

case "$mode" in
  demo)
    python3 "$suite/runner.py" demo
    ;;
  preflight)
    preflight
    ;;
  calibrate)
    preflight
    tasks=()
    while IFS= read -r task; do
      case "$task" in ''|'#'*) ;; *) tasks+=(--task "$task") ;; esac
    done < "$calibration/tasks.txt"
    arms=()
    for arm in bare placebo protocol claude_md fs_grep memkernel wiki_studio; do arms+=(--arm "$arm"); done
    status=0
    python3 "$suite/runner.py" run \
      "${tasks[@]}" "${arms[@]}" \
      --runs 1 --run-root "$runs" --run-id "$run_id" --phase calibration --model "$model" \
      --code-sha "$CODE_SHA" \
      --memkernel-cmd /opt/mk-venv/bin/memkernel --memkernel-python /opt/mk-venv/bin/python \
      --shared-cache /opt/cache ${agent_args[@]+"${agent_args[@]}"} || status=$?
    finish "$status"
    ;;
  calibrate-lc-correct)
    if [ ! -f "$calibration_preregistration" ]; then
      echo "calibrate-lc-correct: no calibration preregistration at $calibration_preregistration" \
        "(vm.sh calibrate-lc-correct mounts the one CALIBRATION_PREREG_COMMIT names)" >&2
      exit 1
    fi
    echo "calibration preregistration: $calibration_preregistration" \
      "sha256 $(sha256sum "$calibration_preregistration" | cut -d' ' -f1)"
    claude_code=$(claude --version | awk '{print $1}')
    # vm.sh passes the workspace's limit, as the Console shows it, in MEASURED_SPEND_LIMIT for either paid run
    limit=${MEASURED_SPEND_LIMIT:?MEASURED_SPEND_LIMIT, the spend limit of the workspace in USD, is required}
    # Before the key: the block, the image's Claude Code version and the Console's limit must be the preregistered ones.
    args=()
    while IFS= read -r arg; do args+=("$arg"); done < <(python3 "$suite/estimate.py" --calibration \
      --preregistration "$calibration_preregistration" --claude-code-version "$claude_code" --limit "$limit" \
      --runner-args)
    # estimate.py prints the arguments only once every check passed; on a refusal it prints its reason to stderr
    [ "${#args[@]}" -gt 0 ] || { echo "calibrate-lc-correct: refused before any paid session" >&2; exit 1; }
    model=${args[${#args[@]}-1]}   # runner_args ends with --model MODEL: preflight prints the preregistered model
    preflight
    status=0
    python3 "$suite/runner.py" run \
      "${args[@]}" --run-root "$runs" --run-id "$run_id" --phase calibration \
      --preregistration "$calibration_preregistration" --code-sha "$CODE_SHA" \
      --memkernel-cmd /opt/mk-venv/bin/memkernel --memkernel-python /opt/mk-venv/bin/python \
      --shared-cache /opt/cache ${agent_args[@]+"${agent_args[@]}"} || status=$?
    finish "$status"
    ;;
  measure)
    if [ ! -f "$preregistration" ]; then
      echo "measure: no preregistration at $preregistration (vm.sh measure mounts the one PREREG_COMMIT names)" >&2
      exit 1
    fi
    echo "preregistration: $preregistration sha256 $(sha256sum "$preregistration" | cut -d' ' -f1)"
    if [ -z "${MEASURED_ANNOUNCEMENT:-}" ]; then  # SC-5: vm.sh measure checks the #17 comment and passes it on
      echo "measure: MEASURED_ANNOUNCEMENT (the #17 comment's URL and posting time) is not set" >&2
      exit 1
    fi
    echo "announcement: $MEASURED_ANNOUNCEMENT"
    args=()
    while IFS= read -r arg; do args+=("$arg"); done \
      < <(python3 "$suite/estimate.py" --preregistration "$preregistration" --runner-args)
    [ "${#args[@]}" -gt 0 ] || { echo "measure: the preregistration names no tasks or arms" >&2; exit 1; }
    model=${args[${#args[@]}-1]}   # runner_args ends with --model MODEL: preflight prints the preregistered model
    preflight
    # The cost check spends nothing: the estimate comes from the committed calibration receipts (FR-016).
    python3 "$suite/estimate.py" --preregistration "$preregistration" --repo "$(dirname "$(dirname "$suite")")" \
      --limit "${MEASURED_SPEND_LIMIT:?MEASURED_SPEND_LIMIT, the spend limit of the workspace in USD, is required}" || exit 1
    governed_envs=()  # #210: each governed arm runs in the environment of its pinned wiki-studio
    for env in ${LC_GOVERNED_ENVS:-}; do governed_envs+=(--governed-env "$env"); done
    status=0
    python3 "$suite/runner.py" run \
      "${args[@]}" --run-root "$runs" --run-id "$run_id" --phase measured --preregistration "$preregistration" \
      --code-sha "$CODE_SHA" \
      --memkernel-cmd /opt/mk-venv/bin/memkernel --memkernel-python /opt/mk-venv/bin/python \
      ${governed_envs[@]+"${governed_envs[@]}"} \
      --shared-cache /opt/cache ${agent_args[@]+"${agent_args[@]}"} || status=$?
    finish "$status"
    ;;
  claude-md-check)
    preflight
    status=0
    python3 "$suite/runner.py" claude-md-check --run-root "$runs" --run-id "$run_id" --model "$model" \
      --code-sha "$CODE_SHA" ${check_args[@]+"${check_args[@]}"} || status=$?
    finish "$status"
    ;;
  pilot)
    rot_phase pilot "$pilot_parameters"
    ;;
  calibrate-rot)
    rot_phase calibration "$rot_calibration_parameters"
    ;;
  *)
    echo "usage: run.sh [demo|preflight|calibrate|calibrate-lc-correct|measure|claude-md-check|pilot|calibrate-rot]" >&2
    exit 2
    ;;
esac
