#!/bin/bash
set -euxo pipefail
. bin/environment.sh
cd repo
PYTHONPATH=scripts python - <<'PY'
import measure
for name in ('wiki','scidocs'):
    measure.validate(name)
    for key in ('lucene','bp'):
        measure.check_index(name,key)
PY
