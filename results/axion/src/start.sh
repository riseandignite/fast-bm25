#!/bin/bash
set -euo pipefail
cd "$HOME/fast-bm25-validation"
task="$1"; shift
test ! -f "logs/$task.log"
( set +e; date -u; bash "bin/$task.sh" "$@"; rc=$?; date -u; echo "$rc" > "logs/$task.status"; exit "$rc" ) >"logs/$task.log" 2>&1
