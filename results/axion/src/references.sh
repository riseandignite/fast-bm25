#!/bin/bash
set -euxo pipefail
. bin/environment.sh
cd repo
PYTHONPATH=scripts python - <<'PY'
from pathlib import Path
import run,measure,json
from common import DATA,digest
root=run.fresh(Path("work/refs"))
lk={"inputs":{},"binaries":{}}
for n in ('wiki','scidocs'):
    measure.validate(n)
    lk['inputs'][n]=digest(DATA/n/'metadata.json')
    lk['binaries'][n]={'oracle':measure.signatures(n,'oracle')}
(root/'lock.json').write_text(json.dumps(lk,indent=2)+'\n')
for i,n in enumerate(('wiki','scidocs'),1):
    run.one(root,n,'-','oracle')
    (root/n/'oracle.done').write_text(f"{i} {n} - oracle\n")
PY
