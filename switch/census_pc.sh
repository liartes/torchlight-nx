#!/bin/bash
# Recensement des défauts de cache sur PC (build switch/out-census, -DTORCHLIGHT_MISS_CENSUS=ON) : lance le jeu sur
# une copie de la sauvegarde de la console avec une manette de script qui appuie sur A régulièrement (le modèle ralentit
# beaucoup le jeu, les appuis espacés laissent le temps d'arriver au menu puis à la partie), puis s'arrête après la durée
# demandée. Le census écrit logs/miss_census.txt toutes les 30 s (et logs/miss_silent.txt).
# Usage : ./census_pc.sh [secondes]   (600 par défaut)
# Il faut un serveur X : la session de la machine peut refuser le compte de l'agent. Un Xvfb jetable dans un conteneur
# suffit (socket /tmp/.X11-unix partagé) : DISPLAY=:99 XDG_RUNTIME_DIR=/tmp/xdg-census ./census_pc.sh 480. La
# présentation échoue alors faute de DRI3 (« vulkan: No DRI3 support detected »), le jeu simule et charge ses scènes.
set -e
cd "$(dirname "$0")/.."
DUREE=${1:-600}
D=switch/out-census/donnees-census
if [ ! -d "$D" ]; then cp -a switch/out-pc/donnees-test "$D"; fi   # sauvegarde PC lisible par l'agent
rm -rf logs
mkdir -p logs
# Un A toutes les 20 s : la manette du PC est un script en secondes réelles, et le census rend le jeu lent.
MANETTE=$(python3 -c "print(','.join('%d:a' % t for t in range(20, $DUREE + 40, 20)))")
LD_LIBRARY_PATH="/srv/freebuff-lab/nfsmw-nx/sdk/out/linux-amd64" ./switch/out-census/torchlight \
  --game_data_root="$PWD/assets" --gpu_plugin=xenos --license_mask=1 --torchlight_natif=true \
  --user_data_root="$PWD/$D" --log_file="$PWD/switch/out-census/torchlight-census.log" \
  --torchlight_manette="$MANETTE" > switch/out-census/torchlight-census.txt 2>&1 &
P=$!
FIN=$(( $(date +%s) + DUREE ))
while kill -0 $P 2>/dev/null && [ $(date +%s) -lt $FIN ]; do sleep 5; done
if kill -0 $P 2>/dev/null; then echo "encore en vie à la fin"; else echo "ARRETE avant la fin"; fi
kill -9 $P 2>/dev/null || true
wait $P 2>/dev/null || true
for f in /dev/shm/xenia_memory_*; do [ -e "$f" ] && ! fuser "$f" >/dev/null 2>&1 && rm -f "$f"; done
ls -l logs
