#!/bin/bash
set -euo pipefail
. bin/environment.sh
cd repo
for job in setup fixtures compile_resume cpp instrument neon java_check references; do test "$(cat "$BASE/logs/$job.status")" = 0; done
mkdir "$BASE/freeze"
python run.py smoke >"$BASE/logs/smoke.txt" 2>&1
PYTHONPATH=scripts python - <<'PY' >"$BASE/logs/infino-check.txt" 2>&1
import measure
for name in ('wiki','scidocs'):
    measure.validate(name)
    for key in ('infino-lto','compact-lto'):
        measure.check_index(name,key)
PY
{
uname -smr; lscpu; nproc; cat /etc/os-release; free -b
cat /proc/self/cgroup; cat /proc/pressure/{cpu,io,memory}
python -V; python -m pip freeze; "$CXX" --version; "$CXX" -### -O3 -std=c++20 -mcpu=native -fno-fast-math -ffp-contract=off -c -x c++ /dev/null
rustc -vV; rustc --print cfg -C target-cpu=native; cargo -V
ldd --version; java -version; javac -version; sha256sum "$JAVA_HOME"/bin/{java,javac} "$JAVA_HOME"/lib/{modules,server/libjvm.so}
dpkg-query -W 'libc6' 'libstdc++6' 'clang-18' 'libssl3*'
} >"$BASE/freeze/host.txt" 2>&1
sha256sum -c docs/candidate.sha256
cp --parents work/bin/{wiki,scidocs}/*.json work/bin/infino-lto.json work/app-1.1.0/{Cargo.toml,Cargo.lock,compiler.json} "$BASE/freeze/"
cp "$BASE/bin/source.sha256" "$BASE/freeze/"
python scripts/linux_sample.py >"$BASE/freeze/counters.json"
PYTHONPATH=scripts python - <<'PY' >"$BASE/freeze/commands.json"
import json,run,measure
print(json.dumps([[n,d,e]+(list(map(str,measure.arguments(n,e,d))) if e!='oracle' else [str(measure.BIN/n/'oracle'),str(measure.paths(n)[1]),str(measure.paths(n)[0]/'queries.bin'),str(measure.ROOT/'work/phase1'/n/'oracle.bin')]) for n,d,e in run.jobs()],indent=2))
PY
sha256sum run.py src/* scripts/*py bench/{rust/{Cargo.lock,Cargo.toml,root.lock,src/main.rs},java/*} requirements.txt rust-toolchain.toml inputs/* work/jars/*.jar work/data/{scidocs,wiki}/metadata.json >"$BASE/freeze/files.sha256"
python run.py measure --out work/phase1 --next
cp work/phase1/{lock,host}.json "$BASE/freeze/"
cp work/refs/lock.json "$BASE/freeze/reference-lock.json"
python - <<'PYREF'
import json
from pathlib import Path
a,b=[json.loads(Path('work',name,'lock.json').read_text()) for name in ('refs','phase1')]
assert a['inputs']==b['inputs']
for k in a['inputs']:
    assert a['binaries'][k]['oracle']==b['binaries'][k]['oracle']
    Path('work/refs',k).rename(Path('work/phase1',k))
PYREF
(cd "$BASE/freeze" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum >SHA256SUMS && sha256sum SHA256SUMS)
date -u
for i in $(seq 3 23); do
    printf 'STEP %s  ' "$i"; date -u
    /usr/bin/time -a -o "$BASE/logs/phase1-time.txt" -f "$i %e %U %S %M %F %R %x" python run.py measure --out work/phase1 --next
done
date -u
