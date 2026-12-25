#!/usr/bin/env bash
# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
#
# Install the memkernel_05 runtime (memkernel 0.5.0rc1 at 641a508) into ROOT, laid out as the runner expects:
#   ROOT/venv          the runtime's venv, installed only from hashed, committed files
#   ROOT/requirements  the committed requirements files it was installed from (the pin check hashes them)
#   ROOT/hooks         the three hook scripts from the pinned commit
#   ROOT/source.tar    the pinned commit's tree, as `git archive --format=tar`
# Every hash comes from arms/memkernel_05/config.frozen.json; any mismatch stops the install. The checkout must have
# the full history (the pinned commit). Run from the repository root with Python 3.11:
#   bash eval/lifecycle-suite/install_runtime_mk05.sh ROOT [--files-only|--from-files]
# --files-only writes and checks the files and installs no venv (calibration/build.sh, on the host: the image has no
# history); --from-files takes the files already in ROOT, checks them, and installs the venv (the calibration image).
# An existing ROOT/venv is kept (CI restores it from its cache); the runner's pin check verifies it either way.
set -euo pipefail

root=${1:?usage: install_runtime_mk05.sh ROOT [--files-only|--from-files]}
mode=${2:-}
case "$mode" in
  ''|--files-only|--from-files) ;;
  *) echo "install_runtime_mk05: unknown option $mode (--files-only or --from-files)" >&2; exit 2 ;;
esac
arm=eval/lifecycle-suite/arms/memkernel_05
python=${PYTHON:-python3}

pin() { # pin KEY...: a value from the arm's pin
  "$python" - "$arm/config.frozen.json" "$@" <<'PY'
import json, sys
value = json.load(open(sys.argv[1]))["pin"]
for key in sys.argv[2:]:
    value = value[key]
print(value)
PY
}
check() { # check FILE SHA256
  local actual
  actual=$(sha256sum "$1" | cut -d' ' -f1)
  if [ "$actual" != "$2" ]; then
    echo "install_runtime_mk05: $1 has sha256 $actual, the pin says $2" >&2
    exit 1
  fi
}

commit=$(pin source commit)
mkdir -p "$root/requirements" "$root/hooks"
if [ "$mode" != --from-files ]; then
  git archive --format=tar "$commit" > "$root/source.tar"
  git show "$commit:poetry.lock" > "$root/poetry.lock"
  for name in requirements.txt requirements-torch-cpu.txt; do cp "$arm/$name" "$root/requirements/$name"; done
  for script in session-start.py pre-compact.py post-compact.py; do
    git show "$commit:templates/hooks/$script" > "$root/hooks/$script"
  done
fi
check "$root/source.tar" "$(pin source archive_sha256)"
check "$root/poetry.lock" "$(pin source lock_sha256)"
for name in requirements.txt requirements-torch-cpu.txt; do
  check "$root/requirements/$name" "$(pin requirements "$name")"
done
for script in session-start.py pre-compact.py post-compact.py; do
  check "$root/hooks/$script" "$(pin hooks files "$script")"
done
if [ "$mode" = --files-only ]; then
  echo "install_runtime_mk05: the pinned files are in $root (no venv installed)"
  exit 0
fi

if [ ! -x "$root/venv/bin/python" ]; then
  "$python" -m venv "$root/venv"
  "$root/venv/bin/pip" install --no-cache-dir --no-deps --require-hashes -r "$root/requirements/requirements.txt"
  "$root/venv/bin/pip" install --no-cache-dir --no-deps --require-hashes \
    --index-url https://download.pytorch.org/whl/cpu -r "$root/requirements/requirements-torch-cpu.txt"
  "$root/venv/bin/pip" install --no-cache-dir --no-deps "$root/source.tar"
fi
"$root/venv/bin/python" -I -c "import importlib.metadata as m, sys; print('memkernel', m.version('memkernel'), sys.version.split()[0])"
