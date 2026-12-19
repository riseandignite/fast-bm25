#!/bin/bash
set -euo pipefail
. bin/environment.sh
test "$(cat logs/phase1.status)" = 0
cd repo
(cd "$BASE/freeze" && sha256sum --check --quiet SHA256SUMS)
sha256sum --check --quiet "$BASE/freeze/files.sha256"
PYTHONPATH=scripts python "$BASE/bin/check1.py" work/phase1/evidence
cd "$BASE"
mkdir send1
cp -r repo/work/phase1/evidence send1/phase1
cp -r freeze send1/
cd send1
find . -type f -print0 | sort -z | xargs -0 sha256sum > ../phase1.sha256
cp ../phase1.sha256 .
sha256sum -c --quiet phase1.sha256
tar -cf ../p1.tar .
cd ..
sha256sum p1.tar >p1.tar.sha256
du -sh send1
