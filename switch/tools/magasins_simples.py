#!/usr/bin/env python3
"""Idée 88 : un magasin simple (stfs) écrit depuis l'unité vectorielle.

D'après tools/single_stores.py de renut_nx_ultimate_base (GPL-3.0). Le générateur écrit un stfs par
    temp.f32 = float(f1.f64);
    REX_STORE_U32(adresse, temp.u32);        (ou REX_STORE_STACK_U32)
Le passage du registre vectoriel aux registres généraux (`fmov w, s`), l'inversion et le magasin entier coûtent
l'étape lente du Cortex-A57. En forme vectorielle, l'inversion se fait dans l'unité vectorielle et le magasin part
de là (`rev32 v.8b; str s`) : mêmes 4 octets.
    REX_STORE_F32BE(adresse, f1.f64);        (ou REX_STORE_STACK_F32BE)
Non réécrit quand `temp` est relu avant d'être réécrit (un chargement relayé depuis le magasin).
Le pch définit REX_STORE_F32BE / REX_STORE_STACK_F32BE : forme vectorielle sur AArch64
(rex/ppc/float_be.h), forme entière ailleurs ou avec REX_FLOAT_STORES_INTEGER.
Idempotent ; --annuler remet les deux lignes ; --check compte sans écrire.
Usage : magasins_simples.py [--annuler] [--check]
"""
import glob
import os
import re
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GEN = os.path.join(RACINE, 'switch', 'generated', 'default')
PCH = os.path.join(GEN, 'torchlight_pch.h')
CONVERT = re.compile(r'^\ttemp\.f32 = float\(((?:ctx\.|l{1,2}_)?f\d+)\.f64\);$')
STORE = re.compile(r'^\t(REX_STORE(?:_STACK)?_U32)\((.*), temp\.u32\);$')
NEW = re.compile(r'^\t(REX_STORE(?:_STACK)?_F32BE)\((.*), ((?:ctx\.|l{1,2}_)?f\d+)\.f64\);$')
FIN_FONCTION = re.compile(r'^\}')
TEMP = re.compile(r'(?<![\w.])temp\.')
TEMP_ECRIT = re.compile(r'^\ttemp\.\w+ = (.*)$')
MARQUE = '// torchlight : magasins simples depuis l\'unité vectorielle (switch/tools/magasins_simples.py, idée 88)'
FIN = '// fin des magasins simples depuis l\'unité vectorielle (switch/tools/magasins_simples.py)\n'
MACROS = MARQUE + '''
#ifndef REX_STORE_F32BE
#include <bit>
#if (defined(__aarch64__) || defined(_M_ARM64)) && !defined(REX_FLOAT_STORES_INTEGER)
#include <rex/ppc/float_be.h>
#define REX_STORE_F32BE(x, f) rex::ppc::FloatToBigEndian(base + (u32)(x) + REX_PHYS_HOST_OFFSET(x), float(f))
#define REX_STORE_STACK_F32BE(x, f) rex::ppc::FloatToBigEndian(base + (u32)(x), float(f))
#else
#define REX_STORE_F32BE(x, f) REX_STORE_U32(x, std::bit_cast<u32>(float(f)))
#define REX_STORE_STACK_F32BE(x, f) REX_STORE_STACK_U32(x, std::bit_cast<u32>(float(f)))
#endif
#endif
''' + FIN


def temp_mort_apres(lignes, k):
    """Vrai si `temp` est écrit avant d'être relu après lignes[k] (ou si la fonction finit avant)."""
    for q in range(k + 1, len(lignes)):
        ligne = lignes[q]
        if FIN_FONCTION.match(ligne):
            return True
        if ligne.lstrip().startswith('//') or not TEMP.search(ligne):
            continue
        w = TEMP_ECRIT.match(ligne)
        return bool(w) and not TEMP.search(w.group(1))
    return True


def reecrire(texte, actif):
    """Rend le nouveau texte, les sites réécrits, ceux déjà sous la forme vectorielle et ceux gardés pour une
    relecture de temp."""
    lignes = texte.split('\n')
    if not actif:  # --annuler : retour aux deux lignes d'origine
        sortie = []
        for ligne in lignes:
            m = NEW.match(ligne)
            if m:
                sortie.append('\ttemp.f32 = float(%s.f64);' % m.group(3))
                sortie.append('\t%s(%s, temp.u32);' % (m.group(1).replace('_F32BE', '_U32'), m.group(2)))
            else:
                sortie.append(ligne)
        return '\n'.join(sortie), 0, 0, 0
    sortie = []
    n = gardes = deja = 0
    i = 0
    while i < len(lignes):
        if NEW.match(lignes[i]):
            deja += 1
            sortie.append(lignes[i])
            i += 1
            continue
        c = CONVERT.match(lignes[i])
        s = STORE.match(lignes[i + 1]) if c and i + 1 < len(lignes) else None
        if s:
            if temp_mort_apres(lignes, i + 1):
                sortie.append('\t%s(%s, %s.f64);' % (s.group(1).replace('_U32', '_F32BE'), s.group(2),
                                                    c.group(1)))
                n += 1
                i += 2
                continue
            gardes += 1
        sortie.append(lignes[i])
        i += 1
    return '\n'.join(sortie), n, deja, gardes


def main():
    restore = '--annuler' in sys.argv
    check = '--check' in sys.argv
    fichiers = sorted(glob.glob(os.path.join(GEN, 'torchlight_recomp.*.cpp')) +
                      glob.glob(os.path.join(GEN, 'hot', 'n_*.h')))
    if not fichiers:
        sys.exit('ERREUR : magasins_simples : aucun fichier généré dans ' + GEN)
    total = gardes = deja = changes = 0
    actif = not restore
    for chemin in fichiers:
        texte = open(chemin, encoding='utf-8').read()
        if 'temp.u32);' not in texte and 'F32BE' not in texte:
            continue
        nouveau, n, d, k = reecrire(texte, actif)
        total += n
        deja += d
        gardes += k
        if nouveau != texte:
            changes += 1
            if not check:
                open(chemin, 'w', encoding='utf-8', newline='\n').write(nouveau)
    texte = open(PCH, encoding='utf-8').read()
    nouveau = texte
    if MARQUE in nouveau:
        s = nouveau.index(MARQUE)
        nouveau = nouveau[:s] + nouveau[nouveau.index(FIN, s) + len(FIN):]
    if actif:
        ancre = '#define REX_MEMORY_SIZE'
        if ancre not in nouveau:
            sys.exit('ERREUR : magasins_simples : pas de REX_MEMORY_SIZE dans ' + PCH)
        nouveau = nouveau.replace(ancre, MACROS + ancre, 1)
    if nouveau != texte and not check:
        open(PCH, 'w', encoding='utf-8', newline='\n').write(nouveau)
    if restore:
        print('magasins_simples : les deux lignes revenues (%d fichiers)' % changes)
    else:
        print('magasins_simples%s : %d magasins simples depuis l\'unité vectorielle, %d gardés (temp relu) ; '
              '%d fichiers modifiés ; %d déjà sous cette forme (idée 88)' %
              (' (check)' if check else '', total, gardes, changes, deja))


if __name__ == '__main__':
    main()
