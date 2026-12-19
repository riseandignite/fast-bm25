#!/bin/bash
set -euxo pipefail
. bin/environment.sh
cd repo
sha256sum --check --quiet SHA256SUMS
patch -p1 <"$BASE/bin/linux.patch"
cp "$BASE/bin/linux_sample.py" scripts/
python scripts/linux_sample.py >"$BASE/logs/counters.json"
sha256sum -c docs/candidate.sha256
