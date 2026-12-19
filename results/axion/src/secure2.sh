#!/bin/bash
set -euo pipefail
. bin/environment.sh
test "$(cat logs/phase2.status)" = 0
cd shared
export PYTHONPATH="$BASE/bin:scripts"
sha256sum --check --quiet "$BASE/phase2/build/binaries.sha256"
sha256sum --check --quiet "$BASE/phase2/build/driver.sha256"
python "$BASE/bin/check2.py" "$BASE/phase2"
cd "$BASE"
mkdir send2
find phase2 -type f \( -name '*.bin.gz' -o -name '*.csv' -o -name 'events.jsonl' -o -name 'checked.json' -o -name 'lock.json' -o -name '*.sha256' \) -print0 | xargs -0 cp --parents -t send2
cd send2
find . -type f -print0 | sort -z | xargs -0 sha256sum > ../phase2.sha256
cp ../phase2.sha256 .
sha256sum -c --quiet phase2.sha256
tar -cf ../p2.tar .
cd ..
sha256sum p2.tar >p2.tar.sha256
du -sh send2
