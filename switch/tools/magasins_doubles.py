#!/usr/bin/env python3
"""Idée 86 : un magasin double (stfd) écrit depuis l'unité vectorielle.

D'après tools/double_stores.py de renut_nx_ultimate_base (GPL-3.0). Le générateur écrit un stfd par
    REX_STORE_U64(adresse, f1.u64);          (ou REX_STORE_STACK_U64)
Les bits du registre flottant sont inversés dans un registre entier, ce qui demande le passage entre les fichiers
de registres (`fmov x, d`, 5 cycles sur le Cortex-A57). En forme vectorielle, seuls les bits bougent
(`rev64 v.8b; str d`) : mêmes octets, aucun NaN n'est calmé.
    REX_STORE_F64BE(adresse, f1.f64);        (ou REX_STORE_STACK_F64BE)
Non réécrit quand le registre a été posé juste avant comme un entier sur la même ligne droite (`f0.s64 = ...` :
fctiwz / fctidz avant le stfd) : GCC garde cette valeur dans un registre entier et la forme vectorielle
ajouterait le passage au lieu de l'économiser.
Le pch définit REX_STORE_F64BE / REX_STORE_STACK_F64BE : forme vectorielle sur AArch64
(rex/ppc/float_be.h), forme entière ailleurs ou avec REX_FLOAT_STORES_INTEGER.
Idempotent ; --annuler remet REX_STORE_*_U64 ; --check compte sans écrire.
Usage : magasins_doubles.py [--annuler] [--check]
"""
import glob
import os
import re
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GEN = os.path.join(RACINE, 'switch', 'generated', 'default')
PCH = os.path.join(GEN, 'torchlight_pch.h')
FORWARD = re.compile(r'(REX_STORE(?:_STACK)?)_U64\(([^,\n]*), ((?:ctx\.|l{1,2}_)?f\d+)\.u64\)')
BACK = re.compile(r'(REX_STORE(?:_STACK)?)_F64BE\(([^,\n]*), ((?:ctx\.|l{1,2}_)?f\d+)\.f64\)')
MARQUE = '// torchlight : magasins doubles depuis l\'unité vectorielle (switch/tools/magasins_doubles.py, idée 86)'
FIN = '// fin des magasins doubles depuis l\'unité vectorielle (switch/tools/magasins_doubles.py)\n'
MACROS = MARQUE + '''
#ifndef REX_STORE_F64BE
#include <bit>
#if (defined(__aarch64__) || defined(_M_ARM64)) && !defined(REX_FLOAT_STORES_INTEGER)
#include <rex/ppc/float_be.h>
#define REX_STORE_F64BE(x, f) rex::ppc::DoubleToBigEndian(base + (u32)(x) + REX_PHYS_HOST_OFFSET(x), (f))
#define REX_STORE_STACK_F64BE(x, f) rex::ppc::DoubleToBigEndian(base + (u32)(x), (f))
#else
#define REX_STORE_F64BE(x, f) REX_STORE_U64(x, std::bit_cast<u64>((double)(f)))
#define REX_STORE_STACK_F64BE(x, f) REX_STORE_STACK_U64(x, std::bit_cast<u64>((double)(f)))
#endif
#endif
''' + FIN
FIN_LIGNE = re.compile(r'^\s*(?:loc_\w+:|case\b|default:)|[{}]|\(ctx, base\)|REX_CALL')


def valeur_entiere(lignes, k, reg):
    """Vrai si le registre flottant `reg` a été posé juste avant lignes[k], sur la même ligne droite, comme un
    entier (`.u64 =`, `.s64 =`, `.u32 =`, `.s32 =` : résultat d'une conversion, que GCC garde en registre entier)."""
    local = reg.split('.')[-1]
    ecrit = re.compile(r'(?<![\w.])(?:ctx\.)?' + re.escape(local) + r'(\.\w+)?\s*=[^=]')
    for q in range(k - 1, max(-1, k - 60), -1):
        l = lignes[q]
        if l.lstrip().startswith('//'):
            continue
        w = ecrit.search(l)
        if w:
            return w.group(1) in ('.u64', '.s64', '.u32', '.s32')
        if FIN_LIGNE.search(l):
            return False
    return False


def main():
    restore = '--annuler' in sys.argv
    check = '--check' in sys.argv
    fichiers = sorted(glob.glob(os.path.join(GEN, 'torchlight_recomp.*.cpp')) +
                      glob.glob(os.path.join(GEN, 'hot', 'n_*.h')))
    if not fichiers:
        sys.exit('ERREUR : magasins_doubles : aucun fichier généré dans ' + GEN)
    actif = not restore
    total = gardes = changes = deja = 0
    for chemin in fichiers:
        texte = open(chemin, encoding='utf-8').read()
        if 'U64(' not in texte and 'F64BE' not in texte:
            continue
        if restore:
            nouveau = BACK.sub(lambda m: '%s_U64(%s, %s.u64)' % (m.group(1), m.group(2), m.group(3)), texte)
        else:
            deja += len(BACK.findall(texte))
            lignes = texte.split('\n')
            for k, l in enumerate(lignes):
                if '_U64(' not in l or '.u64)' not in l:
                    continue
                def avancer(m, k=k):
                    nonlocal total, gardes
                    if valeur_entiere(lignes, k, m.group(3)):
                        gardes += 1
                        return m.group(0)
                    total += 1
                    return '%s_F64BE(%s, %s.f64)' % (m.group(1), m.group(2), m.group(3))
                lignes[k] = FORWARD.sub(avancer, l)
            nouveau = '\n'.join(lignes)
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
            sys.exit('ERREUR : magasins_doubles : pas de REX_MEMORY_SIZE dans ' + PCH)
        nouveau = nouveau.replace(ancre, MACROS + ancre, 1)
    if nouveau != texte and not check:
        open(PCH, 'w', encoding='utf-8', newline='\n').write(nouveau)
    if restore:
        print('magasins_doubles : REX_STORE_*_U64 revenus (%d fichiers)' % changes)
    else:
        print('magasins_doubles%s : %d magasins doubles depuis l\'unité vectorielle, %d gardés (valeur entière '
              'juste avant) ; %d fichiers modifiés ; %d déjà sous cette forme (idée 86)' %
              (' (check)' if check else '', total, gardes, changes, deja))


if __name__ == '__main__':
    main()
