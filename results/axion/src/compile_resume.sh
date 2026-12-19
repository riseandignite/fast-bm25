#!/bin/bash
set -euxo pipefail
. bin/environment.sh
cd repo
# Only the number of parallel Cargo build jobs changes. Keep codegen, ThinLTO and runtime flags locked.
cp scripts/infino.py "$BASE/bin/infino.py"
sed -i '/"--jobs",/{n;s/"1"/"3"/;}' "$BASE/bin/infino.py"
chmod +x "$BASE/bin/infino.py"
diff -u scripts/infino.py "$BASE/bin/infino.py" > "$BASE/logs/cargo-jobs.diff" || test "$?" = 1
PYTHONPATH="$BASE/bin:scripts" /usr/bin/time -v python -c 'import build,infino; print(infino.__file__);build.rust("infino-lto")'
df -h /
