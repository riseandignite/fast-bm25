set -euo pipefail
. bin/environment.sh
cd repo
PYTHONPATH=scripts python "$BASE/bin/compare_oracles.py"
