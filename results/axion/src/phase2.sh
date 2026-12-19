#!/bin/bash
set -euxo pipefail
. bin/environment.sh
test "$(cat logs/secure1.status)" = 0
test "$(cat logs/build2.status)" = 0
cd shared
export PYTHONPATH="$BASE/bin:scripts"
sha256sum --check --quiet "$BASE/phase2/build/binaries.sha256"
python "$BASE/bin/phase2-plan.py"
sha256sum "$BASE"/bin/{load.cpp,load.rs,Load.java,adapt.py,build2.sh,phase2-plan.py,run2.py,phase2.sh,linux_sample.py} >"$BASE/phase2/build/driver.sha256"
date -u
python "$BASE/bin/run2.py"
