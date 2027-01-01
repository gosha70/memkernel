# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
#
# Disposable calibration environment (specs/memkernel-0-5 FR-015, task 18).
# Built by build.sh from `git archive` of one commit, so the image holds exactly
# that code. Python dependencies come from that commit's poetry.lock, with
# hashes. The one exception is torch: the locked version, but the CPU build
# from PyTorch's index, and the CUDA-only packages are left out. wiki-studio,
# in its own venv, is the wiki_studio arm's pin with its hashes
# (arms/wiki_studio/requirements.txt), not memkernel's locked version. The governed arms'
# wiki-studio (arms/governed-requirements.txt, by its wheel's sha256) is installed twice, both
# with --require-hashes: as the library in /opt/mk-venv (export, governed import, the gate
# check) and as the curator CLI in /opt/ws-governed-venv (memkernel-0-16 C2, #168 step 0). The ws012 governed
# arms' wiki-studio (arms/governed-requirements-ws012.txt, #210) is installed the same way in their own pair of
# venvs, /opt/mk-venv-b (memkernel as in /opt/mk-venv, with that wiki-studio as its library) and
# /opt/ws-governed-venv-b (their curator CLI): one venv holds one wiki-studio. Like /opt/rt-a, the folders name no
# version (an agent can see its MCP server's command); LC_GOVERNED_ENVS, root's, maps the version to them. The embedding
# model is cached at a pinned revision and the build fails on any other. The resolved
# environment is written to /opt/environment.txt, readable by root only (it names each runtime's
# folder with its version), and copied into every run after its sessions end.
# Nothing from the host is mounted except the runs directory, and no credential
# is baked in: the API key arrives at `docker run` time only.
#
# Blinding (the #90 review): the container starts as root, the harness's user. The
# repository under /opt/memkernel (tasks, corrections, oracles, references) is root's
# alone; memkernel itself is installed in /opt/mk-venv. Each agent session runs as the
# unprivileged `agent` user through setpriv, with the hook scripts, the hook ledger and
# the demo's stub agent taken from the world-readable /opt/agent-tools. The runner gives
# a session's files to `agent` only while that session runs, and kills every `agent`
# process when it ends. Grading runs the candidate's code as the separate `grader` user,
# and so do the correction helpers and the gate check (memkernel_ops, the wiki-studio CLI),
# which open files the agent wrote; their copies are in /opt/agent-tools too.
# `run.sh demo` checks all of it: the probe, the real memkernel hooks as `agent`, the
# grader's uid, and that no process the probe left behind survives its session.
#
# The memkernel_05 runtime (memkernel-0-20 FR-002, the #170 pilot): memkernel 0.5.0rc1 at 641a508 in
# /opt/rt-a, a folder that names neither the version nor the arm (plan.md §1: the settings name each hook
# with its runtime's paths, and /compact prints those commands to the agent), laid out as
# install_runtime_mk05.sh lays it out. build.sh stages its pinned files from the
# pinned commit (this tree has no history) as the mk05 build context; the installer checks each against
# arms/memkernel_05/config.frozen.json again and installs the venv only from them, with torch as the CPU
# build (requirements-torch-cpu.txt). Its hooks are readable by `agent`, its venv by `agent` and
# `grader` (the seeding runs as `grader`, on this interpreter); `run.sh demo` checks its pin, its hooks
# as `agent`, and a stub rot chain seeded as `grader`.
ARG PYTHON_IMAGE=python:3.11-slim@sha256:0dd364ba7e10242f07755449e3a3d0e35f9efd987952737b90def6709ab0c5ce

FROM ${PYTHON_IMAGE} AS lock
ARG POETRY_VERSION=2.4.3
ARG POETRY_EXPORT_VERSION=1.10.1
COPY pyproject.toml poetry.lock /lock/
RUN pip install --no-cache-dir "poetry==${POETRY_VERSION}" "poetry-plugin-export==${POETRY_EXPORT_VERSION}" \
 && cd /lock && poetry export --only main --format requirements.txt --output requirements.txt \
 && python - <<'EOF'
# Drop torch, installed from the CPU index below, and its CUDA-only dependencies (nvidia-*, cuda-*, triton).
import re
from pathlib import Path
path = Path("/lock/requirements.txt")
entries = re.split(r"\n(?=\S)", path.read_text())
skip = re.compile(r"^(torch|triton|nvidia-[a-z0-9-]+|cuda-[a-z0-9-]+)==")
kept = [entry for entry in entries if entry.strip() and not skip.match(entry)]
path.write_text("\n".join(kept) + "\n")
torch = re.search(r'^name = "torch"\nversion = "([^"]+)"', Path("/lock/poetry.lock").read_text(), re.M)
Path("/lock/torch-version").write_text(torch.group(1))
EOF

FROM ${PYTHON_IMAGE}
ARG CODE_SHA
ARG CLAUDE_CODE_VERSION=2.1.288
ARG WIKI_STUDIO_VERSION=0.4.1
ARG GOVERNED_WIKI_STUDIO_VERSION=0.10.0
ARG GOVERNED_WS012_WIKI_STUDIO_VERSION=0.12.0
ARG EMBEDDING_MODEL=all-MiniLM-L6-v2
ARG EMBEDDING_MODEL_REVISION=1110a243fdf4706b3f48f1d95db1a4f5529b4d41
ARG MK05_VERSION=0.5.0rc1

RUN apt-get update \
 && apt-get install -y --no-install-recommends nodejs npm git curl ca-certificates procps \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
 && npm cache clean --force

COPY --from=lock /lock/requirements.txt /lock/torch-version /opt/lock/
COPY . /opt/memkernel
COPY --from=mk05 . /opt/rt-a/
RUN python -m venv /opt/mk-venv \
 && /opt/mk-venv/bin/pip install --no-cache-dir --no-deps --require-hashes -r /opt/lock/requirements.txt \
 && /opt/mk-venv/bin/pip install --no-cache-dir --no-deps --index-url https://download.pytorch.org/whl/cpu \
      "torch==$(cat /opt/lock/torch-version)" \
 && /opt/mk-venv/bin/pip install --no-cache-dir --no-deps /opt/memkernel \
 && /opt/mk-venv/bin/pip install --no-cache-dir --no-deps --only-binary=:all: --require-hashes \
      -r /opt/memkernel/eval/lifecycle-suite/arms/governed-requirements.txt \
 && test "$(/opt/mk-venv/bin/python -c 'import importlib.metadata as m; print(m.version("wiki-studio"))')" \
      = "${GOVERNED_WIKI_STUDIO_VERSION}" \
 && /opt/mk-venv/bin/pip check \
 && /opt/mk-venv/bin/python -c 'import torch, sys; sys.exit(0 if torch.version.cuda is None else 1)' \
 && python -m venv /opt/ws-venv \
 && /opt/ws-venv/bin/pip install --no-cache-dir --no-deps --require-hashes \
      -r /opt/memkernel/eval/lifecycle-suite/arms/wiki_studio/requirements.txt \
 && test "$(/opt/ws-venv/bin/wiki-studio --version)" = "${WIKI_STUDIO_VERSION}" \
 && ln -s /opt/ws-venv/bin/wiki-studio /usr/local/bin/wiki-studio \
 && python -m venv /opt/ws-governed-venv \
 && /opt/ws-governed-venv/bin/pip install --no-cache-dir --no-deps --only-binary=:all: --require-hashes \
      -r /opt/memkernel/eval/lifecycle-suite/arms/governed-requirements.txt \
 && test "$(/opt/ws-governed-venv/bin/wiki-studio --version)" = "${GOVERNED_WIKI_STUDIO_VERSION}" \
 && python -m venv /opt/mk-venv-b \
 && /opt/mk-venv-b/bin/pip install --no-cache-dir --no-deps --require-hashes -r /opt/lock/requirements.txt \
 && /opt/mk-venv-b/bin/pip install --no-cache-dir --no-deps --index-url https://download.pytorch.org/whl/cpu \
      "torch==$(cat /opt/lock/torch-version)" \
 && /opt/mk-venv-b/bin/pip install --no-cache-dir --no-deps /opt/memkernel \
 && /opt/mk-venv-b/bin/pip install --no-cache-dir --no-deps --only-binary=:all: --require-hashes \
      -r /opt/memkernel/eval/lifecycle-suite/arms/governed-requirements-ws012.txt \
 && test "$(/opt/mk-venv-b/bin/python -c 'import importlib.metadata as m; print(m.version("wiki-studio"))')" \
      = "${GOVERNED_WS012_WIKI_STUDIO_VERSION}" \
 && /opt/mk-venv-b/bin/python -c 'from wiki_studio import api; api.gate_check' \
 && /opt/mk-venv-b/bin/pip check \
 && /opt/mk-venv-b/bin/python -c 'import torch, sys; sys.exit(0 if torch.version.cuda is None else 1)' \
 && python -m venv /opt/ws-governed-venv-b \
 && /opt/ws-governed-venv-b/bin/pip install --no-cache-dir --no-deps --only-binary=:all: --require-hashes \
      -r /opt/memkernel/eval/lifecycle-suite/arms/governed-requirements-ws012.txt \
 && test "$(/opt/ws-governed-venv-b/bin/wiki-studio --version)" = "${GOVERNED_WS012_WIKI_STUDIO_VERSION}" \
 && HF_HOME=/opt/cache/huggingface /opt/mk-venv/bin/python -c \
      "from sentence_transformers import SentenceTransformer; SentenceTransformer('${EMBEDDING_MODEL}')" \
 && cached=$(cat "/opt/cache/huggingface/hub/models--sentence-transformers--${EMBEDDING_MODEL}/refs/main") \
 && { [ "$cached" = "${EMBEDDING_MODEL_REVISION}" ] \
      || { echo "the Hub served ${EMBEDDING_MODEL} revision $cached, not the pinned ${EMBEDDING_MODEL_REVISION}" >&2; exit 1; }; } \
 && HF_HOME=/opt/cache/huggingface HF_HUB_OFFLINE=1 /opt/mk-venv/bin/python -c \
      "from sentence_transformers import SentenceTransformer; SentenceTransformer('${EMBEDDING_MODEL}')" \
 && cd /opt/memkernel && bash eval/lifecycle-suite/install_runtime_mk05.sh /opt/rt-a --from-files && cd / \
 && /opt/rt-a/venv/bin/pip check \
 && test "$(/opt/rt-a/venv/bin/python -I -c 'import importlib.metadata as m; print(m.version("memkernel"))')" \
      = "${MK05_VERSION}" \
 && /opt/rt-a/venv/bin/python -I -c 'import torch, sys; sys.exit(0 if torch.version.cuda is None else 1)' \
 && HF_HOME=/opt/cache/huggingface HF_HUB_OFFLINE=1 /opt/rt-a/venv/bin/python -I -c \
      "from sentence_transformers import SentenceTransformer; SentenceTransformer('${EMBEDDING_MODEL}')" \
 && { echo "# code ${CODE_SHA}"; echo "# claude-code ${CLAUDE_CODE_VERSION}"; \
      echo "# wiki-studio ${WIKI_STUDIO_VERSION}"; \
      echo "# governed wiki-studio ${GOVERNED_WIKI_STUDIO_VERSION}"; \
      echo "# ws012 governed wiki-studio ${GOVERNED_WS012_WIKI_STUDIO_VERSION} at /opt/mk-venv-b and /opt/ws-governed-venv-b"; \
      echo "# embedding model sentence-transformers/${EMBEDDING_MODEL} revision ${EMBEDDING_MODEL_REVISION}"; \
      echo "# run.sh sha256 $(sha256sum /opt/memkernel/eval/lifecycle-suite/calibration/run.sh | cut -d' ' -f1)"; \
      echo "# memkernel venv (pip freeze):"; \
      /opt/mk-venv/bin/pip freeze --all; \
      echo "# wiki-studio venv (pip freeze):"; \
      /opt/ws-venv/bin/pip freeze --all; \
      echo "# governed wiki-studio venv (pip freeze):"; \
      /opt/ws-governed-venv/bin/pip freeze --all; \
      echo "# ws012 governed memkernel venv /opt/mk-venv-b (pip freeze):"; \
      /opt/mk-venv-b/bin/pip freeze --all; \
      echo "# ws012 governed wiki-studio venv /opt/ws-governed-venv-b (pip freeze):"; \
      /opt/ws-governed-venv-b/bin/pip freeze --all; \
      echo "# memkernel_05 runtime ${MK05_VERSION} at /opt/rt-a, source sha256 $(sha256sum /opt/rt-a/source.tar | cut -d' ' -f1) (pip freeze):"; \
      /opt/rt-a/venv/bin/pip freeze --all; } > /opt/environment.txt \
 && chmod 600 /opt/environment.txt

RUN groupadd --system --gid 1001 agent && groupadd --system --gid 1002 grader \
 && useradd --system --no-create-home --uid 1001 --gid 1001 --shell /usr/sbin/nologin agent \
 && useradd --system --no-create-home --uid 1002 --gid 1002 --shell /usr/sbin/nologin grader \
 && test "$(id -u agent):$(id -g agent) $(id -u grader):$(id -g grader)" = "1001:1001 1002:1002" \
 && command -v setpriv && test -x /usr/bin/kill \
 && mkdir -p /opt/agent-tools /runs \
 && cp /opt/memkernel/templates/hooks/*.py /opt/memkernel/eval/lifecycle-suite/hook_ledger.py \
      /opt/memkernel/eval/lifecycle-suite/stub_agent.py /opt/memkernel/eval/lifecycle-suite/memkernel_ops.py \
      /opt/memkernel/eval/lifecycle-suite/stub_ops.py /opt/memkernel/eval/lifecycle-suite/stub_claude_md.py \
      /opt/memkernel/eval/lifecycle-suite/seed_ops.py \
      /opt/agent-tools/ \
 && chmod -R a+rX /opt/agent-tools /opt/cache /opt/mk-venv /opt/ws-venv /opt/ws-governed-venv /opt/rt-a \
      /opt/mk-venv-b /opt/ws-governed-venv-b \
 && chown -R root:root /opt/memkernel && chmod -R go-rwx /opt/memkernel \
 && setpriv --reuid=1001 --regid=1001 --clear-groups -- sh -c '! ls /opt/memkernel >/dev/null 2>&1' \
 && setpriv --reuid=1001 --regid=1001 --clear-groups -- sh -c '! cat /opt/environment.txt >/dev/null 2>&1' \
 && setpriv --reuid=1001 --regid=1001 --clear-groups -- /opt/mk-venv/bin/python -c 'import memkernel' \
 && for uid in 1001 1002; do \
      setpriv --reuid=$uid --regid=$uid --clear-groups -- /opt/mk-venv-b/bin/python -c 'import memkernel, wiki_studio' \
      || exit 1; done \
 && setpriv --reuid=1001 --regid=1001 --clear-groups -- sh -c 'cat /opt/rt-a/hooks/*.py > /dev/null' \
 && for uid in 1001 1002; do \
      setpriv --reuid=$uid --regid=$uid --clear-groups -- /opt/rt-a/venv/bin/python -I -c 'import memkernel' \
      || exit 1; done
ENV CODE_SHA=${CODE_SHA} \
    CLAUDE_CODE_VERSION=${CLAUDE_CODE_VERSION} \
    WIKI_STUDIO_VERSION=${WIKI_STUDIO_VERSION} \
    GOVERNED_WIKI_STUDIO_VERSION=${GOVERNED_WIKI_STUDIO_VERSION} \
    LC_GOVERNED_WIKI_STUDIO=/opt/ws-governed-venv/bin/wiki-studio \
    GOVERNED_WS012_WIKI_STUDIO_VERSION=${GOVERNED_WS012_WIKI_STUDIO_VERSION} \
    LC_GOVERNED_ENVS=${GOVERNED_WS012_WIKI_STUDIO_VERSION}=/opt/mk-venv-b/bin/memkernel,/opt/mk-venv-b/bin/python,/opt/ws-governed-venv-b/bin/wiki-studio \
    EMBEDDING_MODEL=${EMBEDDING_MODEL} \
    EMBEDDING_MODEL_REVISION=${EMBEDDING_MODEL_REVISION} \
    LC_AGENT_UID=1001 \
    LC_AGENT_GID=1001 \
    LC_AGENT_TOOLS=/opt/agent-tools \
    LC_GRADER_UID=1002 \
    LC_GRADER_GID=1002 \
    LC_DEMO_HOOKS_PYTHON=/opt/mk-venv/bin/python \
    LC_MK05_RUNTIME=/opt/rt-a \
    MK05_VERSION=${MK05_VERSION} \
    LC_SHARED_CACHE=/opt/cache
USER root
WORKDIR /root
ENTRYPOINT ["/opt/memkernel/eval/lifecycle-suite/calibration/run.sh"]
CMD ["calibrate"]
