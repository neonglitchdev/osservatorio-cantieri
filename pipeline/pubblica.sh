#!/bin/zsh
# G.2 – pubblica sito/ sul ramo gh-pages come un solo commit senza storia: i dati di ogni giorno non gonfiano il repo.
set -euo pipefail
R=${0:A:h:h}
T=$(mktemp -d /Volumes/Samsung/tmp/osservatorio-pubblica.XXXXXX)
trap 'rm -rf "$T"' EXIT
cp -R "$R/sito/." "$T/"
python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$T/dati/siti.json"   # niente pubblicazione con un indice rotto
touch "$T/.nojekyll"
cd "$T"
git init -q -b gh-pages
git add -A
git -c user.name="Osservatorio dei cantieri" -c user.email="osservatorio@users.noreply.github.com" commit -q -m "Pubblicazione del $(date '+%d/%m/%Y %H:%M')"
git push -q -f https://github.com/neonglitchdev/osservatorio-cantieri.git gh-pages
echo "pubblicato $(date '+%d/%m/%Y %H:%M'): $(ls "$T/dati/siti" | grep -c json) siti"
