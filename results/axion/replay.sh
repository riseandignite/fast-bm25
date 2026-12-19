#!/bin/sh
# Rebuild both Linux tables from an unmodified release. No compilation or network.
set -eu
e=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$e"
py=$(command -v "${1:-python3}")
export PYTHONDONTWRITEBYTECODE=1
unset PYTHONOPTIMIZE PYTHONPATH
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
trap 'exit 1' HUP INT TERM
(cd "$e/../.." && "$py" -B -c 'import run; run.check_manifest()')
"$py" src/verify_bundle.py --both
"$py" verify_sources.py
"$py" snapshot.py "$tmp/stage"
cd "$tmp/stage/source"
patch -F 0 -p1 < "$e/src/linux.patch"
cp "$e/src/linux_sample.py" scripts/
export PYTHONPATH="$PWD/scripts:$e/src"
cp -R "$e/phase1" "$tmp/p1"
# Move the published tables out of the way so every file must be regenerated.
mv "$tmp/p1/tables" "$tmp/expected"
"$py" -c 'from pathlib import Path; import tables,sys; x=Path(sys.argv[1]); tables.produce(x,x/"tables")' "$tmp/p1"
cp "$e/src/check1.py" "$tmp/check1.py"
(cd "$tmp" && patch -F 0 -p0 < "$e/docs/check1-offline.patch")
"$py" "$tmp/check1.py" "$tmp/p1"
diff -r "$tmp/expected" "$tmp/p1/tables"
"$py" "$e/src/score_deltas.py" results/native "$tmp/p1" > "$tmp/deltas.csv"
cmp "$e/docs/score-deltas.csv" "$tmp/deltas.csv"
"$py" "$e/check_plans.py"
cp -R "$e/phase2" "$tmp/p2"
mkdir "$tmp/expected2"
mv "$tmp/p2/"*.csv "$tmp/expected2/"
"$py" "$e/src/check2.py" "$tmp/p2"
diff -r "$e/phase2" "$tmp/p2"
"$py" "$e/src/diagnostics.py" "$tmp/p1" > "$tmp/diagnostics.txt"
"$py" "$e/src/load_diagnostics.py" "$tmp/p2" > "$tmp/load-diagnostics.txt"
cmp "$e/docs/diagnostics.txt" "$tmp/diagnostics.txt"
cmp "$e/docs/load-diagnostics.txt" "$tmp/load-diagnostics.txt"
printf '%s\n' 'All Axion tables and cross-platform score deltas reproduced byte for byte.'
