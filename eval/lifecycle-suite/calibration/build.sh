#!/usr/bin/env bash
# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
#
# Build the calibration image from HEAD of a clean checkout with the full history (the 0.5 runtime's pinned commit):
#   eval/lifecycle-suite/calibration/build.sh
# The image is tagged memkernel-calibration:<short sha>.
set -euo pipefail

repo=$(git rev-parse --show-toplevel)
cd "$repo"
if [ -n "$(git status --porcelain)" ]; then
  echo "build.sh: the working tree is not clean; commit or stash first, so the image is exactly one commit" >&2
  exit 1
fi
sha=$(git rev-parse HEAD)
context=$(mktemp -d)
mk05=$(mktemp -d)
trap 'rm -rf "$context" "$mk05"' EXIT
git archive --format=tar HEAD | tar -x -C "$context"
# The 0.5 runtime's pinned files (its tree, lock, hooks and hashed requirements) come from the pinned commit, which
# the image's tree has no history for: staged here, each checked against its pin, and handed to the build as the
# mk05 context; the Dockerfile checks them again and installs the venv from them.
bash eval/lifecycle-suite/install_runtime_mk05.sh "$mk05" --files-only
docker build \
  --file "$context/eval/lifecycle-suite/calibration/Dockerfile" \
  --build-context "mk05=$mk05" \
  --build-arg "CODE_SHA=$sha" \
  --tag "memkernel-calibration:${sha:0:12}" \
  "$context"
echo "built memkernel-calibration:${sha:0:12} from $sha"
