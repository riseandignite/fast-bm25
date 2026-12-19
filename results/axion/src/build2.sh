#!/bin/bash
set -euxo pipefail
. bin/environment.sh
cd "$BASE"
test "$(cat logs/secure1.status)" = 0
python bin/adapt.py
cd shared
export CARGO_TARGET_DIR="$BASE/repo/work/cargo"
export PYTHONPATH="$BASE/bin:scripts"
/usr/bin/time -v python -c 'import build; build.rust("infino-lto",offline=True)' > "$BASE/phase2/build/rust.log" 2>&1 &
rp=$!
python - <<'PY'
import build,subprocess
cmd=[build.compiler(),*build.FLAGS,'work/generated/wiki/relative/relative.cpp','-o','work/bin/wiki/relative','-ldl','-pthread']
print(cmd)
subprocess.run(cmd,check=True)
build.java(versions=(build.CURRENT,),offline=True)
PY
wait "$rp"
cp work/bin/infino-lto.json "$BASE/phase2/build/"
sha256sum work/generated/wiki/relative/* bench/rust/src/main.rs bench/java/*.java work/bin/infino-lto work/bin/wiki/relative work/bin/10.6.1/* work/jars/*.jar > "$BASE/phase2/build/binaries.sha256"
objdump -dC work/bin/wiki/relative | grep -E '(^[0-9a-f]+ <review::search\(|\s(tbl\s+v|umaxv\s+b))' > "$BASE/phase2/build/vectors.txt"
