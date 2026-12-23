#!/bin/bash
# Compile torchlight.nro dans le conteneur devkitpro/devkita64.
# Prérequis : code généré dans switch/generated (./gen_manifest.sh puis
# rexglue codegen avec le rexglue de nfsmw-nx), Mesa NVK assemblé (voir CLAUDE.md).
# Usage : ./build_switch.sh [cible ninja...]   (JOBS=n pour limiter le parallélisme ; OUT=dossier et
# CMAKE_OPTIONS="-DTORCHLIGHT_LTO=ON" pour un essai dans un autre dossier)
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
WS="$(cd "$HERE/../.." && pwd)"   # ~/workspace, monté au même chemin dans le conteneur
NFSMW="$WS/nfsmw-nx"
NVK_SDK="$WS/mesa-switch/nvk-sdk/opt/devkitpro/portlibs/switch"
OUT="${OUT:-$HERE/out}"   # OUT=... : autre dossier de compilation (essais)
mkdir -p "$OUT" && OUT="$(cd "$OUT" && pwd)"   # absolu : la compilation se fait depuis switch/ (dans Docker)
JOBS="${JOBS:-$(nproc)}"

# Icône du .nro : nro-icon.png à la racine du dépôt (versionnée, ce n'est pas une image du jeu ; jamais
# assets/TitleIcon.png, que le .nro distribué ne doit pas contenir). Recadrée au centre en carré et mise en JPEG 256x256
# (format attendu par elf2nro) dans switch/out/icone.jpg. Si elle change, le .nro est refait.
mkdir -p "$OUT"
ICONE_SRC="$HERE/../nro-icon.png"
if [ -f "$ICONE_SRC" ]; then
  python3 - "$ICONE_SRC" "$OUT/icone.jpg.new" <<'PY'
import sys
from PIL import Image
src = Image.open(sys.argv[1]).convert("RGBA")
fond = Image.new("RGBA", src.size, (0, 0, 0, 255))
fond.alpha_composite(src)
w, h = fond.size
c = min(w, h)
fond = fond.crop(((w - c) // 2, (h - c) // 2, (w - c) // 2 + c, (h - c) // 2 + c))
fond.convert("RGB").resize((256, 256), Image.LANCZOS).save(sys.argv[2], "JPEG", quality=95)
PY
  if ! cmp -s "$OUT/icone.jpg.new" "$OUT/icone.jpg"; then
    mv "$OUT/icone.jpg.new" "$OUT/icone.jpg"
    rm -f "$OUT/torchlight"  # nouvelle édition de liens, donc nouveau .nro avec l'icône
  else
    rm -f "$OUT/icone.jpg.new"
  fi
fi

# Règles de prefetch (switch/tools/prefetch_ahead.py, switch/torchlight_prefetch_ahead.txt) : EN PREMIER, avant toute
# passe qui ajoute ou retire des commentaires d'instruction (une règle s'attache à une adresse comptée en
# commentaires) et avant tout ce qui recopie le code ; idempotent. Sans fichier de règles, rien ; les instructions
# sont actives avec -DTORCHLIGHT_PREFETCH_AHEAD=ON (défaut) et valent (void)0 avec OFF (build de comparaison B).
python3 "$HERE/tools/prefetch_ahead.py"
# Magasins qui ne changent rien (switch/tools/silent_stores.py, switch/torchlight_silent_stores.txt, lot I5) : marqués
# ICI, avant les passes qui ajoutent ou retirent des lignes (la marque doit rester voisine de son magasin) ; la
# comparaison est posée à la fin, sur le texte que les passes ont laissé. Idempotent ; sans liste, rien.
python3 "$HERE/tools/silent_stores.py" --mark
# Constantes de .rdata repliées (switch/tools/constantes_lecture_seule.py) : il faut la copie de l'image du jeu
# (switch/tools/image_jeu.py, donnée dérivée du jeu, jamais versionnée) ; sans elle, étape sautée (code d'origine).
IMAGE_JEU="$HERE/out-pc/image_jeu.bin"
if [ -f "$IMAGE_JEU" ]; then
  python3 "$HERE/tools/constantes_lecture_seule.py" --image "$IMAGE_JEU"
else
  echo "AVERTISSEMENT : $IMAGE_JEU absent (switch/tools/image_jeu.py) : constantes de .rdata non repliées" >&2
fi
# Chargements flottants inversés dans l'unité vectorielle sur la Switch (switch/tools/chargements_flottants.py) :
# APRÈS les constantes (un chargement replié n'est plus un chargement).
python3 "$HERE/tools/chargements_flottants.py"
# Appels indirects marqués, et promus en appels directs gardés d'après switch/appels_indirects_promus.txt
# (switch/tools/appels_indirects.py) : AVANT les appels directs, qui rendent ensuite directs les appels promus.
python3 "$HERE/tools/appels_indirects.py" --promouvoir "$HERE/appels_indirects_promus.txt"
# Registres en variables locales dans les fonctions feuilles (switch/tools/registres_locaux_feuilles.py --toutes) :
# après les étapes qui lisent ctx.<registre> (constantes, flottants, appels indirects).
python3 "$HERE/tools/registres_locaux_feuilles.py" --toutes
# Registres en variables locales le temps des boucles sans appel des autres fonctions
# (switch/tools/registres_locaux_boucles.py) : après les feuilles, avant les appels directs.
python3 "$HERE/tools/registres_locaux_boucles.py"
# Appels directs entre fonctions recompilées sans interception (switch/tools/appels_directs.py) : à refaire après
# chaque génération du code ; sans effet (aucun fichier touché) si c'est déjà fait.
python3 "$HERE/tools/appels_directs.py"
# Accès à la pile sans volatile (switch/tools/pile_non_volatile.py) : idem, à refaire après chaque génération.
python3 "$HERE/tools/pile_non_volatile.py"
# Plus d'écriture de l'adresse de retour dans ctx.lr avant chaque appel (switch/tools/retour_sans_lr.py) : après
# appels_indirects.py, qui accepte les deux formes de la ligne avant un bctrl.
python3 "$HERE/tools/retour_sans_lr.py"
# rlwinm / rlwimi en décalages et extractions simples (switch/tools/decalages_rlwinm.py, exact : test
# switch/tools/test_decalages_rlwinm.py) : en dernier.
python3 "$HERE/tools/decalages_rlwinm.py"
# Opérations atomiques du jeu sans le verrou global de l'hôte (switch/tools/atomiques_sans_verrou.py) : le compare-and-swap
# suffit, les sections ne contiennent rien d'autre. Après les registres locaux, qui renomment ces lignes.
python3 "$HERE/tools/atomiques_sans_verrou.py"
# Boucle des particules de BillboardRenderer::_updateRenderQueue séparable (switch/tools/billboards_differes.py) : après
# toutes les autres étapes, elle en recopie le texte final.
python3 "$HERE/tools/billboards_differes.py"
# fmadds / fmsubs / fnmadds / fnmsubs arrondies une seule fois, comme le Xenon (switch/tools/fmadds_simples.py, d'après
# le port 96 de renut_nx_ultimate_base) ; les natives prennent la même forme (src/torchlight_fmadds.h).
python3 "$HERE/tools/fmadds_simples.py"
# Celles dont les trois entrées sont prouvées simples, sans le test (switch/tools/fmadds_prouvees.py ; vérification à
# l'exécution sur PC : -DTORCHLIGHT_VERIF_SIMPLES=ON).
python3 "$HERE/tools/fmadds_prouvees.py"
# stvewx / stvehx : la lane lue dans le registre, sans aller-retour par la pile (switch/tools/lanes_registre.py, d'après
# le port 85 de renut_nx_ultimate_base ; test : switch/tools/test_lanes_registre.py).
python3 "$HERE/tools/lanes_registre.py"
# Boucle du mélange des textures d'équipement de sub_822DC6B0 faite par l'hôte (switch/tools/melange_natif.py,
# torchlight_melange de src/torchlight_donnees_natif.cpp, d'après torchlight-recomp) : idempotent.
python3 "$HERE/tools/melange_natif.py"
# ---- Reports cumulés de renut_nx_ultimate_base (branche renut-reports, 2026-12-15) : chaque idée réduit des
# instructions ou des attentes à résultat identique ; gardées ensemble jusqu'à l'A/B global final (pas d'A/B par idée).
# Couche C2 (idées 168 + hoist, 41, 93, 235/236 ; outils du lot J3a) : sur le texte final des passes précédentes.
GEN="$HERE/generated/default"
python3 "$HERE/tools/flush_flux.py" --gen "$GEN" --sources "$HERE/../src" "$NFSMW/sdk/src" "$NFSMW/sdk/include" \
  --tomls "$HERE/.."   # sans --redo : avec, la preuve refaite sur le code hissé change encore 28 fichiers (non idempotent)
python3 "$HERE/tools/flush_hissage.py" --gen "$GEN"
python3 "$HERE/tools/pointeur_pile_64.py"
python3 "$HERE/tools/ecriture_lr_epilogue.py"
python3 "$HERE/tools/formes_tardives.py"
# Couche C3 (idées 88, 86, 57 ; outils du lot J3b, en-têtes rex/ppc/float_be.h et vec_unaligned.h du SDK).
python3 "$HERE/tools/magasins_simples.py"
python3 "$HERE/tools/magasins_doubles.py"
python3 "$HERE/tools/magasins_vectoriels.py"
# Couche C6 (idées 181-185/222 : boucles d'octets huit à la fois ; macros dans l'en-tête précompilé, devant le bloc du
# recensement) : sur le texte final des passes précédentes.
python3 "$HERE/tools/boucles_octets.py"
# ---- fin des reports cumulés
# La comparaison devant les magasins marqués (switch/tools/silent_stores.py --apply, lot I5) : après toutes les passes
# qui réécrivent ces lignes, donc ici.
python3 "$HERE/tools/silent_stores.py" --apply
# Recensement des défauts (switch/tools/miss_census.py) : en dernier, après toutes les étapes qui définissent une
# macro d'accès dans l'en-tête précompilé ; sans effet hors d'une build -DTORCHLIGHT_MISS_CENSUS=ON.
python3 "$HERE/tools/miss_census.py"
# Mémoire du jeu sans volatile (switch/tools/memoire_non_volatile.py) : essayée le 2026-11-01, pas de gain sur la
# console (ville ~2 % plus lente) ; étape retirée, outil gardé (à relancer en dernier, avec
# -DTORCHLIGHT_MEMOIRE_NON_VOLATILE=ON, puis switch/tools/boucles_infinies.py sur l'ELF).

DOCKER=docker
if ! docker info >/dev/null 2>&1; then DOCKER="sg docker -c"; fi

CMD="cd '$HERE' && \
cmake -S . -B '$OUT' -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_TOOLCHAIN_FILE='$NFSMW/tools/switch/cmake/switch-devkitA64.cmake' \
  -DREXSDK_DIR='$NFSMW/sdk' \
  -DREXGLUE_SWITCH_NVK_SDK='$NVK_SDK' \
  -DGIT_EXECUTABLE=/bin/false $CMAKE_OPTIONS && \
cmake --build '$OUT' -j $JOBS $*"

RUN="docker run --rm --user $(id -u):$(id -g) -e HOME=/tmp -v '$WS:$WS' devkitpro/devkita64 bash -c \"$CMD\""
if [ "$DOCKER" = docker ]; then eval "$RUN"; else sg docker -c "$RUN"; fi

# Ordre des fonctions (switch/ordre_fonctions.ld) : le code de démarrage de libnx doit rester à l'adresse 0, sinon
# le .nro ne démarre pas (piège de nfsmw-nx). Vérifié à chaque compilation.
if [ -f "$OUT/torchlight" ]; then
  START=$(llvm-nm-20 "$OUT/torchlight" 2>/dev/null | awk '$3 == "_start" {print $1}')
  if [ -n "$START" ] && [ "$((16#$START))" != 0 ]; then
    echo "ERREUR : _start à 0x$START au lieu de 0 (ordre des fonctions) : ce .nro ne démarrerait pas" >&2
    rm -f "$OUT/torchlight.nro"
    exit 1
  fi
fi
