#!/usr/bin/env python3
"""Idées 235/236 : formes tardives du code généré (décalages et comptage de zéros).

D'après tools/late_forms.py de renut_nx_ultimate_base (GPL-3.0), partie `shifts` et `zeros` seulement :
  slw  : `x.u64 = a.u8 & 0x20 ? 0 : (s.u32 << (a.u8 & 0x3F));`
      -> `x.u64 = uint32_t(uint64_t(s.u32) << (a.u8 & 0x3F));`
  srw  : idem avec `>>` -> `uint64_t(s.u32) >> (a.u8 & 0x3F)`
  sraw : `temp.u32 = a.u32 & 0x3F; [clamp 0x1F; xer.ca] x.s64 = s.s32 >> temp.u32;`
      -> `x.s64 = int64_t(s.s32) >> (a.u32 & 0x3F);  // sraw`
  cntlzw : `x.u64 = x.u32 == 0 ? 32 : __builtin_clz(x.u32);` -> `x.u64 = REX_CNTLZW(x.u32);`
Les trois premières valeurs sont identiques pour toute entrée (décalage de 32 bits dans un registre de 64 bits
zéro-étendu : les bits au-dessus de 31 sont à zéro, donc un décalage >= 32 donne 0). REX_CNTLZW est défini dans
l'en-tête précompilé généré (macro `__builtin_clzg` si disponible, sinon la forme d'origine).

Dernière étape avant la copie du texte final (billboards_differes.py) ; idempotent ; `--restore` remet les formes du
générateur ; `--check` compte sans écrire. Usage : formes_tardives.py [--restore] [--check]
"""
import glob
import os
import re
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GEN = os.path.join(RACINE, 'switch', 'generated', 'default')
PCH = os.path.join(GEN, 'torchlight_pch.h')
X = r'((?:ctx\.|l_|ll_|m_|t_)?r\d+l?)'
SLW = re.compile(r'\.u64 = ' + X + r'\.u8 & 0x20 \? 0 : \(' + X + r'\.u32 << \(\1\.u8 & 0x3F\)\);$')
SRW = re.compile(r'\.u64 = ' + X + r'\.u8 & 0x20 \? 0 : \(' + X + r'\.u32 >> \(\1\.u8 & 0x3F\)\);$')
SLW_BACK = re.compile(r'\.u64 = uint32_t\(uint64_t\(' + X + r'\.u32\) << \(' + X + r'\.u8 & 0x3F\)\);$')
SRW_BACK = re.compile(r'\.u64 = uint64_t\(' + X + r'\.u32\) >> \(' + X + r'\.u8 & 0x3F\);$')
SRAW_N = re.compile(r'^\ttemp\.u32 = ' + X + r'\.u32 & 0x3F;$')
SRAW = re.compile(r'^\t' + X + r'\.s64 = ' + X + r'\.s32 >> temp\.u32;$')
SRAW_BACK = re.compile(r'^\t' + X + r'\.s64 = int64_t\(' + X + r'\.s32\) >> \(' + X + r'\.u32 & 0x3F\);  // sraw$')
CNTLZW = re.compile(r'\.u64 = ' + X + r'\.u32 == 0 \? 32 : __builtin_clz\(\1\.u32\);$')
CNTLZW_BACK = re.compile(r'\.u64 = REX_CNTLZW\(' + X + r'\.u32\);$')
MARQUE = '// torchlight : formes tardives du code généré (switch/tools/formes_tardives.py, idées 235/236)'
FIN = '// fin des formes tardives (switch/tools/formes_tardives.py)'
MACRO = MARQUE + '''
#ifndef REX_CNTLZW
#if defined(__has_builtin) && defined(__aarch64__)
#if __has_builtin(__builtin_clzg)
#define REX_CNTLZW(x) ((uint32_t)__builtin_clzg((uint32_t)(x), 32))
#endif
#endif
#ifndef REX_CNTLZW
#define REX_CNTLZW(x) ((uint32_t)(x) == 0 ? 32u : (uint32_t)__builtin_clz((uint32_t)(x)))
#endif
#endif
''' + FIN + '\n'


def restaurer(l):
    l = SLW_BACK.sub(lambda m: '.u64 = %s.u8 & 0x20 ? 0 : (%s.u32 << (%s.u8 & 0x3F));'
                     % (m.group(2), m.group(1), m.group(2)), l)
    l = SRW_BACK.sub(lambda m: '.u64 = %s.u8 & 0x20 ? 0 : (%s.u32 >> (%s.u8 & 0x3F));'
                     % (m.group(2), m.group(1), m.group(2)), l)
    l = SRAW_BACK.sub(lambda m: '\t%s.s64 = %s.s32 >> temp.u32;' % (m.group(1), m.group(2)), l)
    l = CNTLZW_BACK.sub(lambda m: '.u64 = %s.u32 == 0 ? 32 : __builtin_clz(%s.u32);' % (m.group(1), m.group(1)), l)
    return l


def ecrire(lignes, n, actif):
    out, amount = [], None
    for l in lignes:
        l = restaurer(l)
        if l and not l[0].isspace():
            amount = None
        if actif and l.startswith('\t') and not l.startswith('\t//'):
            m = SLW.search(l)
            if m:
                l = SLW.sub(lambda mm: '.u64 = uint32_t(uint64_t(%s.u32) << (%s.u8 & 0x3F));'
                            % (mm.group(2), mm.group(1)), l, count=1)
                n['slw'] += 1
            m = SRW.search(l)
            if m:
                l = SRW.sub(lambda mm: '.u64 = uint64_t(%s.u32) >> (%s.u8 & 0x3F);'
                            % (mm.group(2), mm.group(1)), l, count=1)
                n['srw'] += 1
            m = CNTLZW.search(l)
            if m:
                l = CNTLZW.sub(lambda mm: '.u64 = REX_CNTLZW(%s.u32);' % mm.group(1), l, count=1)
                n['cntlzw'] += 1
            m = SRAW_N.match(l)
            if m:
                amount = m.group(1)
            m2 = SRAW.match(l)
            if m2 and amount:
                l = '\t%s.s64 = int64_t(%s.s32) >> (%s.u32 & 0x3F);  // sraw' % (m2.group(1), m2.group(2), amount)
                n['sraw'] += 1
                amount = None
        out.append(l)
    return out


def main():
    restore = '--restore' in sys.argv
    check = '--check' in sys.argv
    actif = not restore
    fichiers = sorted(glob.glob(os.path.join(GEN, 'torchlight_recomp.*.cpp')))
    if not fichiers:
        sys.exit('ERREUR : formes_tardives : aucun fichier généré dans ' + GEN)
    n = {'slw': 0, 'srw': 0, 'sraw': 0, 'cntlzw': 0}
    changed = 0
    for chemin in fichiers:
        ancien = open(chemin, encoding='utf-8').read()
        lignes = ecrire(ancien.split('\n'), n, actif)
        nouveau = '\n'.join(lignes)
        if nouveau != ancien:
            changed += 1
            if not check:
                open(chemin, 'w', encoding='utf-8', newline='\n').write(nouveau)
    if os.path.isfile(PCH):
        texte = avant = open(PCH, encoding='utf-8').read()
        if MARQUE in texte:
            i = texte.index(MARQUE)
            j = texte.index(FIN, i) + len(FIN)
            if j < len(texte) and texte[j] == '\n':
                j += 1
            texte = texte[:i] + texte[j:]
        if actif:
            ancre = '#define REX_LOAD_U8(x)'
            if ancre not in texte:
                sys.exit('ERREUR : formes_tardives : pas de REX_LOAD_U8 dans ' + PCH)
            texte = texte.replace(ancre, MACRO + ancre, 1)
        if texte != avant and not check:
            open(PCH, 'w', encoding='utf-8', newline='\n').write(texte)
    print('formes_tardives%s : %s (%d fichiers%s)' %
          (' (check)' if check else '', ', '.join('%d %s' % (n[k], k) for k in ('slw', 'srw', 'sraw', 'cntlzw')),
           changed, ' ; rétabli' if restore else ''))


if __name__ == '__main__':
    main()
