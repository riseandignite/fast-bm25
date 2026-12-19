#!/bin/bash
set -euxo pipefail
. bin/environment.sh
cd repo
PYTHONPATH=scripts python "$BASE/bin/neon.py"
