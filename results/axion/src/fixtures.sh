#!/bin/bash
set -euxo pipefail
. bin/environment.sh
cd repo
/usr/bin/time -v python run.py fixtures
sha256sum cache/* >"$BASE/logs/downloads.sha256"
cmp work/data/wiki/metadata.json results/native/wiki/metadata.json
cmp work/data/scidocs/metadata.json results/native/scidocs/metadata.json
df -h /
