#!/usr/bin/env python3
"""Idée 57 : stvlx / stvrx sans boucle d'octets.

D'après tools/vec_unaligned_stores.py de renut_nx_ultimate_base (GPL-3.0 ; sasrt-nx, 2026-10-14). Le générateur
écrit les magasins vectoriels gauches / droits non alignés (stvlx, stvrx) comme une boucle de jusqu'à 16 magasins
d'un octet :
    for (size_t i = 0; i < (16 - (ea & 0xF)); i++)          ->   REX_STVLX(ea, V);
        REX_STORE_U8(ea + i, V.u8[15 - i]);
    for (size_t i = 0; i < (ea & 0xF); i++)                  ->   REX_STVRX(ea, V);
        REX_STORE_U8(ea - i - 1, V.u8[i]);
REX_STVLX / REX_STVRX (rex/ppc/vec_unaligned.h) inversent le vecteur une fois et écrivent les mêmes octets avec au
plus cinq magasins. Exact : les mêmes octets reçoivent les mêmes valeurs et aucun autre octet n'est écrit (la plage
reste dans un bloc de 16 octets, qui ne traverse jamais le décalage hôte 0xE0000000). Les chargements lvlx / lvrx
ne sont pas touchés. REX_VEC_UNALIGNED_LOOPS (compilation) remet les boucles.
Idempotent ; --annuler remet les boucles ; --check compte sans écrire.
Usage : magasins_vectoriels.py [--annuler] [--check]
"""
import glob
import os
import re
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GEN = os.path.join(RACINE, 'switch', 'generated', 'default')
PCH = os.path.join(GEN, 'torchlight_pch.h')
GAUCHE = re.compile(r'^\tfor \(size_t i = 0; i < \(16 - \(ea & 0xF\)\); i\+\+\)\n'
                    r'\t\tREX_STORE_U8\(ea \+ i, ([\w.]+)\.u8\[15 - i\]\);$', re.M)
DROITE = re.compile(r'^\tfor \(size_t i = 0; i < \(ea & 0xF\); i\+\+\)\n'
                    r'\t\tREX_STORE_U8\(ea - i - 1, ([\w.]+)\.u8\[i\]\);$', re.M)
NOUVEAU_GAUCHE = re.compile(r'^\tREX_STVLX\(ea, ([\w.]+)\);$', re.M)
NOUVEAU_DROITE = re.compile(r'^\tREX_STVRX\(ea, ([\w.]+)\);$', re.M)
MARQUE = '// torchlight : stvlx / stvrx sans boucle d\'octets (switch/tools/magasins_vectoriels.py, idée 57)'
FIN = '// fin des macros stvlx / stvrx (switch/tools/magasins_vectoriels.py)\n'
MACROS = MARQUE + '''
#ifndef REX_STVLX
#if defined(REX_VEC_UNALIGNED_LOOPS)
#define REX_STVLX(ea, v) for (size_t i = 0; i < (16 - ((ea) & 0xF)); i++) REX_STORE_U8((ea) + i, (v).u8[15 - i])
#define REX_STVRX(ea, v) for (size_t i = 0; i < ((ea) & 0xF); i++) REX_STORE_U8((ea) - i - 1, (v).u8[i])
#else
#include <rex/ppc/vec_unaligned.h>
#define REX_STVLX(ea, v) rex::ppc::StoreVectorLeft(REX_RAW_ADDR(ea), (ea), (v).u8)
#define REX_STVRX(ea, v) rex::ppc::StoreVectorRight(REX_RAW_ADDR((ea) & ~0xFu), (ea), (v).u8)
#endif  // REX_VEC_UNALIGNED_LOOPS
#endif  // REX_STVLX
''' + FIN


def main():
    restore = '--annuler' in sys.argv
    check = '--check' in sys.argv
    fichiers = sorted(glob.glob(os.path.join(GEN, 'torchlight_recomp.*.cpp')))
    if not fichiers:
        sys.exit('ERREUR : magasins_vectoriels : aucun fichier généré dans ' + GEN)
    gauche = droite = changes = deja = 0
    for chemin in fichiers:
        texte = open(chemin, encoding='utf-8').read()
        if restore:
            nouveau, ng = NOUVEAU_GAUCHE.subn(
                r'\tfor (size_t i = 0; i < (16 - (ea & 0xF)); i++)\n\t\tREX_STORE_U8(ea + i, \1.u8[15 - i]);', texte)
            nouveau, nd = NOUVEAU_DROITE.subn(
                r'\tfor (size_t i = 0; i < (ea & 0xF); i++)\n\t\tREX_STORE_U8(ea - i - 1, \1.u8[i]);', nouveau)
            gauche += ng
            droite += nd
        else:
            deja += len(NOUVEAU_GAUCHE.findall(texte)) + len(NOUVEAU_DROITE.findall(texte))
            nouveau, ng = GAUCHE.subn(r'\tREX_STVLX(ea, \1);', texte)
            nouveau, nd = DROITE.subn(r'\tREX_STVRX(ea, \1);', nouveau)
            gauche += ng
            droite += nd
        if nouveau != texte:
            changes += 1
            if not check:
                open(chemin, 'w', encoding='utf-8', newline='\n').write(nouveau)
    texte = open(PCH, encoding='utf-8').read()
    nouveau = texte
    if MARQUE in nouveau:
        s = nouveau.index(MARQUE)
        nouveau = nouveau[:s] + nouveau[nouveau.index(FIN, s) + len(FIN):]
    if not restore:
        ancre = '#define REX_LOAD_U8(x)'
        if ancre not in nouveau:
            sys.exit('ERREUR : magasins_vectoriels : pas de REX_LOAD_U8 dans ' + PCH)
        nouveau = nouveau.replace(ancre, MACROS + ancre, 1)
    if nouveau != texte and not check:
        open(PCH, 'w', encoding='utf-8', newline='\n').write(nouveau)
    if restore:
        print('magasins_vectoriels : boucles stvlx / stvrx revenues (%d fichiers)' % changes)
    else:
        print('magasins_vectoriels%s : %d boucles stvlx et %d stvrx écrites en quelques magasins (%d fichiers ; '
              '%d déjà sous cette forme ; idée 57)' %
              (' (check)' if check else '', gauche, droite, changes, deja))


if __name__ == '__main__':
    main()
