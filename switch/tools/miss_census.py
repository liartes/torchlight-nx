#!/usr/bin/env python3
"""Recensement des défauts de cache : les dernières lignes de l'en-tête précompilé généré incluent les macros d'accès
du census (src/cpu/miss_census.h) dans une build avec TORCHLIGHT_MISS_CENSUS, rien sinon. Lancé par
switch/build_switch.sh après toutes les étapes qui écrivent une macro d'accès. Idempotent.

D'après renut_nx_ultimate_base tools/miss_census.py (GPL-3.0).

  python3 switch/tools/miss_census.py [--annuler]
"""
import argparse
import glob
import os

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GEN = os.path.join(RACINE, 'switch', 'generated', 'default')

MARQUE = '// --- torchlight : recensement des défauts (switch/tools/miss_census.py) ---\n'
FIN = '// --- fin du recensement des défauts ---\n'
BLOC = MARQUE + '''#if defined(TORCHLIGHT_MISS_CENSUS)
#include "cpu/miss_census.h"
#endif
''' + FIN


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--annuler', action='store_true', help="retirer le bloc de l'en-tête")
    a = ap.parse_args()
    pch = glob.glob(os.path.join(GEN, '*_pch.h'))[0]
    texte = ouvert = open(pch, encoding='utf-8').read()
    if MARQUE in texte:
        debut = texte.index(MARQUE)
        texte = texte[:debut] + texte[texte.index(FIN) + len(FIN):]
    if not a.annuler:
        texte = texte.rstrip('\n') + '\n' + BLOC
    if texte != ouvert:  # sinon l'en-tête précompilé change de date et tout le code généré se recompile
        open(pch, 'w', encoding='utf-8', newline='\n').write(texte)
    print('census : %s %s le census dans une build TORCHLIGHT_MISS_CENSUS'
          % (os.path.basename(pch), 'ne porte plus' if a.annuler else 'porte'))


if __name__ == '__main__':
    main()
