#!/usr/bin/env bash
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

uname -r
sudo modprobe nfsv4
# Keep the test client's directory delegations disabled when the switch is available.
# https://github.com/nfs-ganesha/nfs-ganesha/issues/1385
parameter=/sys/module/nfsv4/parameters/directory_delegations
if [[ -f "${parameter}" ]]; then
  printf 'N\n' | sudo tee "${parameter}"
fi
