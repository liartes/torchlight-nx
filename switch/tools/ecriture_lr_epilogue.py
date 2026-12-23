#!/usr/bin/env python3
"""Idée 93 : l'écriture de ctx.lr à l'épilogue est supprimée quand la valeur y est déjà.

Sur Switch, REX_LR est (void)0 (retour_sans_lr.py) : aucun appel n'écrit ctx.lr. Une fonction qui n'écrit ctx.lr
que par les écritures d'épilogue (rechargement de l'adresse sauvegardée sur la pile puis mtlr) et dont tous les appels
directs vont à des fonctions qui préservent ctx.lr le laisse donc inchangé du début à la fin : l'écriture d'épilogue
réécrit la valeur d'entrée. On la remplace par REX_LR_WRITE_SAME(reg) : rien sur Switch, l'écriture d'origine avec
REX_LR_STORES (option CMake TORCHLIGHT_RETOUR_LR, build PC de vérification).

Preuve conservative : chaque fonction est « préservante » si (1) elle n'a aucune écriture de ctx.lr hors des sites
d'épilogue (les 78 mtlr calculés restent), (2) elle n'a aucun appel indirect, promu ou inconnu (un appel direct
sub_X ou __imp__sub_X vise une fonction préservante), (3) la sauvegarde de l'adresse de retour sur la pile n'est
écrite qu'une fois, au prologue, dans son emplacement (n'importe quel décalage par rapport à r1 à l'entrée), et
chaque écriture d'épilogue suit immédiatement le rechargement de cet emplacement dans le même registre. Les appels
d'imports hôtes (__imp__Rtl..., Ke..., X...) et ppc_trap ne modifient pas ctx.lr dans le port (vérifié : aucun
écrit dans torchlight/src ni nfsmw-nx/sdk/src hors changement de contexte), mais ne sont pas suivis par la preuve.
Plus grand point fixe sur le graphe des appels directs. `--annuler` remet les écritures d'origine ; `--check` compte.
Usage : ecriture_lr_epilogue.py [--annuler] [--check]
"""
import collections
import glob
import os
import re
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GEN = os.path.join(RACINE, 'switch', 'generated', 'default')
PCH = os.path.join(GEN, 'torchlight_pch.h')
FUNC = re.compile(r'^DEFINE_REX_FUNC\((\w+)\) \{$')
ECRIT = re.compile(r'^\tctx\.lr = ([A-Za-z0-9_.]+\.u64);$')
ECRIT_SAME = re.compile(r'^\tREX_LR_WRITE_SAME\(([A-Za-z0-9_.]+\.u64)\);$')
RECHARGE = re.compile(r'^\t([A-Za-z0-9_.]+)\.u64 = REX_LOAD(?:_STACK)?_U32\((?:(?:ctx\.|l_|ll_|m_|t_)?)r1\.(?:u32|s64) \+ (-?\d+)\);$')
SAUVE = re.compile(r'^\tREX_STORE(?:_STACK)?_U(8|16|32|64)\((?:(?:ctx\.|l_|ll_|m_|t_)?)r1\.(?:u32|s64) \+ (-?\d+), ')
APPEL = re.compile(r'(?:__imp__)?(sub_[0-9A-F]{8})\(ctx, base\)')
CTX = re.compile(r'\bctx\s*[,)]')
INDIRECT = re.compile(r'REX_CALL_INDIRECT|REX_PROMOTED_CALL')
MARQUE = '// torchlight : écriture de ctx.lr d\'épilogue supprimée (switch/tools/ecriture_lr_epilogue.py, idée 93)'
FIN = '// fin des écritures ctx.lr d\'épilogue (switch/tools/ecriture_lr_epilogue.py)'
MACRO = MARQUE + '''
#ifndef REX_LR_WRITE_SAME
#if defined(REX_LR_STORES)
#define REX_LR_WRITE_SAME(x) (ctx.lr = (x))
#else
#define REX_LR_WRITE_SAME(x) ((void)0)
#endif
#endif
''' + FIN + '\n'


def fonctions(texte):
    out, nom, lignes = [], None, []
    for l in texte.split('\n'):
        m = FUNC.match(l)
        if m:
            nom, lignes = m.group(1), []
            continue
        if nom is not None:
            if l == '}':
                out.append((nom, lignes))
                nom = None
            else:
                lignes.append(l)
    return out


def analyser(fichiers):
    """{nom: (lignes, sites_epilogue, callees, sur)} ; sur = préservante par les règles locales."""
    info = {}
    for chemin in fichiers:
        texte = open(chemin, encoding='utf-8').read()
        for nom, ls in fonctions(texte):
            codes = [(i, l) for i, l in enumerate(ls) if l.strip() and not l.lstrip().startswith('//')]
            # emplacements de sauvegarde sur la pile : intervalle [off, off+taille)
            magasins = []
            for k, (i, l) in enumerate(codes):
                m = SAUVE.match(l)
                if m:
                    taille = int(m.group(1)) // 8
                    off = int(m.group(2))
                    magasins.append((k, off, off + taille))
            sites, autre_ecrit, callees, inconnu = [], 0, set(), False
            for k, (i, l) in enumerate(codes):
                m = ECRIT.match(l)
                if m:
                    reg = m.group(1)
                    ok = False
                    if k > 0:
                        prec = RECHARGE.match(codes[k - 1][1])
                        if prec and prec.group(1) == reg.rsplit('.', 1)[0]:
                            off = int(prec.group(2))
                            # un seul magasin couvre [off, off+4) et il est avant le rechargement
                            couv = [z for z in magasins if z[1] <= off and z[2] >= off + 4]
                            if len(couv) == 1 and couv[0][0] < k - 1:
                                ok = True
                    if ok:
                        sites.append((i, reg))
                    else:
                        autre_ecrit += 1
                ms = ECRIT_SAME.match(l)
                if ms:
                    sites.append((i, ms.group(1)))
                for a in APPEL.finditer(l):
                    callees.add(a.group(1))
                reste = APPEL.sub('', l)
                if CTX.search(reste) and not l.lstrip().startswith(('return', '__imp__')) and 'ppc_trap' not in l:
                    if not ('sub_' in reste and 'REX_PROMOTED' in l):
                        inconnu = True
                if INDIRECT.search(l):
                    inconnu = True
            sur = autre_ecrit == 0 and not inconnu
            info[nom] = (ls, sites, callees, sur)
    return info


def main():
    annuler = '--annuler' in sys.argv
    check = '--check' in sys.argv
    fichiers = sorted(glob.glob(os.path.join(GEN, 'torchlight_recomp.*.cpp')))
    if not fichiers:
        sys.exit('ERREUR : ecriture_lr_epilogue : aucun fichier généré dans ' + GEN)
    info = analyser(fichiers)
    pres = {nom for nom, (_, _, _, sur) in info.items() if sur}
    # plus grand point fixe : retrait des appelants d'une fonction retirée
    rev = collections.defaultdict(list)
    for nom, (_, _, callees, _) in info.items():
        for c in callees:
            if c in info:
                rev[c].append(nom)
    q = collections.deque(nom for nom in info if nom not in pres)
    while q:
        r = q.popleft()
        for appelant in rev.get(r, ()):
            if appelant in pres:
                pres.discard(appelant)
                q.append(appelant)
    ecrits = changed = 0
    for chemin in fichiers:
        ancien = open(chemin, encoding='utf-8').read()
        out = ancien.split('\n')
        modif = False
        for i, l in enumerate(out):
            m = FUNC.match(l)
            if not m or m.group(1) not in info:
                continue
            nom = m.group(1)
            _, sites, _, _ = info[nom]
            for k, reg in sites:
                pos = i + 1 + k            # corps : ligne 0 = i + 1
                cur = out[pos]
                if annuler:
                    ms = ECRIT_SAME.match(cur)
                    if ms:
                        out[pos] = '\tctx.lr = %s;' % ms.group(1)
                        ecrits += 1
                        modif = True
                elif nom in pres:
                    me = ECRIT.match(cur)
                    if me:
                        out[pos] = '\tREX_LR_WRITE_SAME(%s);' % me.group(1)
                        ecrits += 1
                        modif = True
        if modif:
            changed += 1
            if not check:
                open(chemin, 'w', encoding='utf-8', newline='\n').write('\n'.join(out))
    if os.path.isfile(PCH):
        texte = avant = open(PCH, encoding='utf-8').read()
        if MARQUE in texte:
            i = texte.index(MARQUE)
            j = texte.index(FIN, i) + len(FIN)
            if j < len(texte) and texte[j] == '\n':
                j += 1
            texte = texte[:i] + texte[j:]
        if not annuler:
            ancre = '#define REX_LOAD_U8(x)'
            if ancre not in texte:
                sys.exit('ERREUR : ecriture_lr_epilogue : pas de REX_LOAD_U8 dans ' + PCH)
            texte = texte.replace(ancre, MACRO + ancre, 1)
        if texte != avant and not check:
            open(PCH, 'w', encoding='utf-8', newline='\n').write(texte)
    print('ecriture_lr_epilogue%s : %d sites %s, %d fonctions préservantes sur %d, %d fichiers' %
          (' (check)' if check else '', ecrits,
           'rétablis' if annuler else 'supprimés', len(pres), len(info), changed))


if __name__ == '__main__':
    main()
