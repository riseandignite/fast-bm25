#!/bin/bash
set -euxo pipefail
. bin/environment.sh
cd repo
PYTHONPATH=scripts python -c 'import build; build.cpp("wiki"); build.cpp("scidocs")'
for set in wiki scidocs; do
   file work/bin/"$set"/relative
   nm -S -C work/bin/"$set"/relative | grep 'review::search('
   objdump -dC work/bin/"$set"/relative | grep -E '(^[0-9a-f]+ <review::search\(|\s(tbl\s+v|umaxv\s+b|cmhs\s+v|shrn\s+v))' | sed -n "1,60p"
done
