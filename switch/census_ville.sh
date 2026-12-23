#!/bin/bash
# Couche C4 (2026-12-16) : recensement des défauts en ville, pour choisir les chargements de la traîne
# (switch/tools/trail_tune.py --census). Comme census_pc.sh, mais : build switch/out-census-c4 (SDK avec la traîne,
# bibliothèques dans out-census-c4/sdk-lib), données out-census-c4/donnees-census-ville (la sauvegarde de la Lite, le
# personnage 4.TSV = Shakira, en ville), le chemin du menu PC (MANETTE ci-dessous ; en ville A agit : plus rien après),
# et une copie de logs/miss_census.txt à chaque réécriture (logs/instantanes/), pour retrancher le chargement (--minus).
# Usage : DISPLAY=:0 ./switch/census_ville.sh [secondes=900]
set -e
cd "$(dirname "$0")/.."
DUREE=${1:-900}

B=switch/out-census-c4
D=$B/donnees-census-ville
rm -rf logs
mkdir -p logs/instantanes
# Menu PC : A (titre), bas + A (« Load Character »), bas + A (Shakira = 4.TSV, deuxième de la liste), puis rien.
MANETTE="40:a,70:bas,80:a,100:bas,110:a"
LD_LIBRARY_PATH="$PWD/$B/sdk-lib" ./$B/torchlight \
  --game_data_root="$PWD/assets" --gpu_plugin=xenos --license_mask=1 --torchlight_natif=true \
  --user_data_root="$PWD/$D" --log_file="$PWD/$B/torchlight-census.log" \
  --torchlight_manette="$MANETTE" > $B/torchlight-census.txt 2>&1 &
P=$!
DEBUT=$(date +%s)
FIN=$(( DEBUT + DUREE ))
DERNIER=""
while kill -0 $P 2>/dev/null && [ $(date +%s) -lt $FIN ]; do
  sleep 5
  if [ -f logs/miss_census.txt ]; then
    M=$(stat -c %Y logs/miss_census.txt)
    if [ "$M" != "$DERNIER" ]; then
      sleep 2   # (qu'il ait fini de l'écrire)
      cp logs/miss_census.txt "logs/instantanes/miss_census.$(( $(date +%s) - DEBUT )).txt"
      DERNIER=$M
    fi
  fi
done
if kill -0 $P 2>/dev/null; then echo "encore en vie à la fin"; else echo "ARRETE avant la fin"; fi
kill -9 $P 2>/dev/null || true
wait $P 2>/dev/null || true
for f in /dev/shm/xenia_memory_*; do [ -e "$f" ] && ! fuser "$f" >/dev/null 2>&1 && rm -f "$f"; done
ls -l logs logs/instantanes
