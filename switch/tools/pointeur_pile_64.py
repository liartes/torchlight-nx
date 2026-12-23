#!/usr/bin/env python3
"""Idée 41 : les mises à jour du pointeur de pile r1 écrivent le registre entier (64 bits).

D'après tools/r1_full_writes.py de renut_nx_ultimate_base (GPL-3.0). Le générateur écrit un stwu r1,-N(r1) (et les
autres formes de mise à jour de r1) comme `ea = -N + r1.u32; ...; r1.u32 = ea;` : la moitié basse seulement. Sur
Xenon la forme de mise à jour écrit l'adresse effective dans tout le registre, et r1 tient dans 32 bits (pile des
threads dans l'espace 32 bits ; toute écriture de r1 est une mise à jour, un ajout ou une lecture 32 bits). Donc
`r1.u64 = ea;` est la même valeur, et en écriture 64 bits du champ de ctx elle évite un magasin 4 octets que la
lecture 64 bits du callee ne peut pas relayer sur l'A57.

Formes traitées : `ctx.r1`, `l_r1`, `ll_r1`, `r1l` (`.u32 = ea;` -> `.u64 = ea;`). Idempotent ; `--restore` remet
l'écriture 32 bits ; `--check` compte sans écrire. Usage : pointeur_pile_64.py [--restore] [--check]
"""
import glob
import os
import re
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GEN = os.path.join(RACINE, 'switch', 'generated', 'default')
MARQUE = '  // game-code idea 41'
FORWARD = re.compile(r'^(\t)(r1l|l_r1|ll_r1|ctx\.r1)\.u32 = ea;((?: REX_R1_SYNC\(\);)?)$')
BACK = re.compile(r'^(\t)(r1l|l_r1|ll_r1|ctx\.r1)\.u64 = ea;((?: REX_R1_SYNC\(\);)?)' + re.escape(MARQUE) + r'$')


def main():
    restore = '--restore' in sys.argv
    check = '--check' in sys.argv
    fichiers = sorted(glob.glob(os.path.join(GEN, 'torchlight_recomp.*.cpp')))
    if not fichiers:
        sys.exit('ERREUR : pointeur_pile_64 : aucun fichier généré dans ' + GEN)
    total = changed = 0
    for chemin in fichiers:
        texte = open(chemin, encoding='utf-8').read()
        out, n, modif = [], 0, False
        for l in texte.split('\n'):
            m = BACK.match(l)
            if m:
                l = '%s%s.u32 = ea;%s' % (m.group(1), m.group(2), m.group(3))
                if restore:
                    n += 1
                    modif = True
            elif not restore:
                f = FORWARD.match(l)
                if f:
                    l = '%s%s.u64 = ea;%s%s' % (f.group(1), f.group(2), f.group(3), MARQUE)
                    n += 1
                    modif = True
            out.append(l)
        total += n
        if modif:
            changed += 1
            if not check:
                open(chemin, 'w', encoding='utf-8', newline='\n').write('\n'.join(out))
    if restore:
        print('pointeur_pile_64 : écriture 32 bits rétablie sur %d sites (%d fichiers)' % (total, changed))
    else:
        print('pointeur_pile_64%s : %d sites r1.u64 = ea (%d fichiers ; idée 41)' %
              (' (check)' if check else '', total, changed))


if __name__ == '__main__':
    main()
