#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build Rattle's compiler from what upstream/fetch.sh made, and start a container with it.
# This takes hours: about 7 with JOBS=3 on a Mac with Apple silicon, where Docker emulates x86.
# JOBS (4) sets how much runs at once. Each job needs about 4 GiB.
set -euo pipefail
cd "$(dirname "$0")/../.."
bash upstream/fetch.sh
# No files that macOS adds, and nothing that Cargo made.
COPYFILE_DISABLE=1 tar c --no-xattrs --exclude antt/target --exclude rattle/build LICENSE NOTICE CHANGES.md upstream/perch.patch antt rattle x86-model evm/export/Dockerfile |
  docker build --platform linux/amd64 --label "org.getperch.rattle=$(python3 evm/tool/version.py)" --build-arg JOBS="${JOBS:-4}" -t perch -f evm/export/Dockerfile -
docker run -d --init --platform linux/amd64 --name "${RATTLE_CONTAINER:-perch}" perch
