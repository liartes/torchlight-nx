#!/usr/bin/env python3
"""Magasins qui ne changent rien : un magasin qui réécrit ce qui est déjà là n'est pas fait (lot I5, idée 215 du base).

Un jeu écrit ce qui s'y trouve déjà : un drapeau remis à zéro dans chaque objet à chaque image, une matrice remise à
l'identité. Sur la Switch un tel magasin coûte autant qu'un autre : la ligne vient de la mémoire, est marquée modifiée et
y retourne. Dans les démos de Beautiful Katamari, 69 % des magasins qui ratent la L2 sont à des endroits comme ceux-là ;
une boucle efface un octet dans chaque objet d'une liste, 99 fois sur 100 déjà effacé, pour 8 % des échantillons du
thread principal.

La liste est celle du jeu, `switch/torchlight_silent_stores.txt` (une adresse invitée par ligne), tirée de son
recensement de caches (`TORCHLIGHT_MISS_CENSUS` écrit `logs/miss_silent.txt` : combien de fois chaque magasin a trouvé sa
valeur en place ; `--make` ci-dessous). Là, le mot est lu et comparé d'abord, et le magasin fait seulement s'il diffère.
Exact : la mémoire est la même après, et un magasin écarté est un magasin venu au moment où sa valeur a été lue. La ligne
reste propre, et une lecture est ce que le processeur recouvre et ce qu'une règle de prefetch peut demander d'avance
(`switch/tools/prefetch_tune.py --silent`). Magasins entiers de 8 à 64 bits ; un magasin flottant sous la forme de ses
bits compte comme un. Les builds PC font tous les magasins (le census les compte) : REX_SILENT_* y valent vrai.
`-DTORCHLIGHT_SILENT_STORES=OFF` : sur la Switch aussi.

D'après renut_nx_ultimate_base tools/silent_stores.py (GPL-3.0, idée 215), adapté aux macros du code généré de
torchlight (REX_LOAD_U32(x) à un argument, REX_STORE_U32(x, y)).

  python3 switch/tools/silent_stores.py --mark       tôt (switch/build_switch.sh) : une ligne devant chaque magasin
  python3 switch/tools/silent_stores.py --apply      tard, sur les corps des fonctions déjà passées
  python3 switch/tools/silent_stores.py --restore
  python3 switch/tools/silent_stores.py --make logs/miss_silent.txt --minus ANTERIEUR --gen GEN --rules SORTIE
"""
import argparse
import collections
import glob
import os
import re
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
GEN = os.path.join(RACINE, 'switch', 'generated', 'default')
RULES = os.path.join(RACINE, 'switch', 'torchlight_silent_stores.txt')

FUNC = re.compile(r'^DEFINE_REX_FUNC\w*\(sub_([0-9A-F]{8})\) \{')
NOTE = re.compile(r'^\t// [a-z][\w.]*(?: |$)')
MARK = re.compile(r'^\s*REX_SILENT_STORE\(0x([0-9A-F]{8})u\);\s*$')
STORE = re.compile(r'^(\s*)(REX_STORE_U(8|16|32|64))\((.*)\);(\s*)$')
OURS = re.compile(r'^(\s*)if \(REX_SILENT_U\d+\(.*?\)\) (?=REX_STORE_U)')
MARQUE = '// --- torchlight : les magasins qui ne changent rien ne sont pas faits (switch/tools/silent_stores.py) ---\n'
FIN = '// --- fin des magasins silencieux ---\n'
MACROS = MARQUE + '''// La mémoire contient-elle autre chose que ce qu'on va y mettre ? Une lecture, que le processeur recouvre, au lieu
// d'un magasin qui attend sa ligne. Aucun état ne change : la mémoire est la même après.
#if defined(__SWITCH__) && !defined(TORCHLIGHT_SILENT_STORES_OFF)
#define REX_SILENT_U8(x, y) (__builtin_expect(REX_LOAD_U8(x) != (u8)(y), 0))
#define REX_SILENT_U16(x, y) (__builtin_expect(REX_LOAD_U16(x) != (u16)(y), 0))
#define REX_SILENT_U32(x, y) (__builtin_expect(REX_LOAD_U32(x) != (u32)(y), 0))
#define REX_SILENT_U64(x, y) (__builtin_expect(REX_LOAD_U64(x) != (u64)(y), 0))
#else
#define REX_SILENT_U8(x, y) true
#define REX_SILENT_U16(x, y) true
#define REX_SILENT_U32(x, y) true
#define REX_SILENT_U64(x, y) true
#endif
#define REX_SILENT_STORE(at) ((void)0)
''' + FIN


def load_rules(path):
    """Les adresses de la liste du jeu, un ensemble."""
    out = set()
    for n, l in enumerate(open(path, encoding='utf-8'), 1):
        q = l.split('#')[0].split()
        if q:
            if len(q) != 1 or not re.fullmatch(r'[0-9A-Fa-f]{8}', q[0]):
                sys.exit('silent_stores : %s:%d : pas une adresse : %s' % (os.path.basename(path), n, l.strip()))
            out.add(int(q[0], 16))
    return out


def restore(text):
    """Sans les marques ni les comparaisons (pour remettre une liste à jour ou tout retirer)."""
    return '\n'.join(OURS.sub(r'\1', l) for l in text.split('\n') if not MARK.match(l))


def mark(text, rules, done):
    """Une ligne devant le magasin de chaque adresse de la liste. L'adresse d'une instruction est comptée en
    commentaires depuis le début de la fonction : c'est le générateur qui les écrit, une passe qui en ajoute ou en
    retire fausse la liste, donc --mark passe avant elles."""
    out, func, k = [], None, 0
    for l in text.split('\n'):
        m = FUNC.match(l)
        if m:
            func, k = int(m.group(1), 16), 0
        elif func is not None and NOTE.match(l):
            at = func + 4 * k
            k += 1
            out.append(l)
            if at in rules and re.match(r'^\t// st[bdhw] ', l):     # entier, sans forme qui met à jour son registre (stwu)
                out.append('\tREX_SILENT_STORE(0x%08Xu);' % at)
                done.add(at)
            continue
        out.append(l)
    return '\n'.join(out)


def split_args(s):
    out, depth, cur = [], 0, ''
    for c in s:
        if c == ',' and depth == 0:
            out.append(cur.strip())
            cur = ''
            continue
        depth += (c in '([{') - (c in ')]}')
        cur += c
    return out + [cur.strip()]


def apply(text, st):
    """La comparaison devant chaque magasin marqué ; les marques s'en vont. Une marque dont le magasin n'est pas le
    suivant (une passe l'a déplacée ou jointe) s'en va seule."""
    out, pending, left, skip = [], False, 0, False
    for l in text.split('\n'):
        if l and not l[0].isspace() and l.rstrip().endswith('{'):
            skip, pending = bool(re.search(r'\bo_sub_', l)), False
        if MARK.match(l):
            pending, left = not skip, 4
            continue
        if pending and l.strip() and not l.strip().startswith('//'):
            m = STORE.match(l)
            if m:
                args = split_args(m.group(4))
                if len(args) == 2 and not re.search(r'\+\+|--|[^=!<>]=[^=]', m.group(4)):
                    l = '%sif (REX_SILENT_U%s(%s)) %s' % (m.group(1), m.group(3), ', '.join(args), l.strip())
                    st['tested'] += 1
                else:
                    st['left alone'] += 1
                pending = False
            else:
                left -= 1
                if left == 0 or 'goto ' in l or l.startswith(('loc_', '}')) or '_STORE_' in l:
                    st['left alone'] += 1
                    pending = False
        out.append(l)
    return '\n'.join(out)


def make(a):
    """La liste du jeu, depuis logs/miss_silent.txt d'un recensement : les magasins dont les défauts L2 pèsent au moins
    --least de tous ceux des magasins et dont --same de leurs exécutions ne changent rien."""
    import miss_report as mr

    def read(path):
        d = {}
        for l in open(path, encoding='utf-8'):
            w = l.split()
            if not l.startswith('#'):
                d[' '.join(w[:-5]), int(w[-5])] = [int(x) for x in w[-4:]]
        return d
    now, was = read(a.make), read(a.minus) if a.minus else {}
    d = {k: [max(0, x - y) for x, y in zip(v, was.get(k, [0] * 4))] for k, v in now.items()}
    tmp = a.rules + '.sites'
    with open(tmp, 'w', encoding='utf-8') as f:
        for i, (k, v) in enumerate(d.items(), 1):
            if v[0]:
                f.write('%d %s %d %d %d %d 0\n' % (i, k[0], k[1], v[0], v[1], v[2]))
    site = {(s['path'], s['line']): s for s in mr.sites(tmp, a.gen, a.raw)}
    os.remove(tmp)
    total, out = sum(v[2] for v in d.values()) or 1, []
    # Le census nomme des lignes des fichiers dont il a été fait : dans un autre arbre ce sont d'autres instructions.
    hit = sum(v[2] for k, v in d.items() if k in site and re.match(r'st|dcbz', site[k]['insn'] or ''))
    if hit < 0.8 * total:
        sys.exit("silent_stores : seulement %.0f %% des magasins du census sont des magasins dans %s : ce n'est pas le code généré dont le census a été fait" % (100 * hit / total, a.gen))
    for k, (n, l1, l2, same) in sorted(d.items(), key=lambda x: -x[1][2]):
        s = site.get(k)
        # Un magasin entier simple : `stfs` est une suite de lignes dans le code généré, `stwu` ne change jamais rien.
        if s and s['pc'] and '?' not in s['pc'] and l2 >= a.least * total and same >= a.same * n and re.match(r'st[bdhw] ', s['insn'] or ''):
            out.append('%s    # %s %s : %.1f %% des défauts L2 des magasins, %.0f %% de ses magasins ne changent rien' % (s['pc'], s['func'], s['insn'], 100 * l2 / total, min(100, 100 * same / n)))
    with open(a.rules, 'w', encoding='utf-8', newline='\n') as f:
        f.write('# Magasins qui trouvent le plus souvent leur valeur en place (switch/tools/silent_stores.py), tirés du\n'
                '# recensement de caches de ce jeu.\n' + '\n'.join(out) + '\n')
    print('%s : %d magasins' % (a.rules, len(out)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--gen', default=GEN)
    ap.add_argument('--rules', default=RULES)
    for x in ('--mark', '--apply', '--restore'):
        ap.add_argument(x, action='store_true')
    ap.add_argument('--make', default='', help='logs/miss_silent.txt d\'un census : écrire la liste')
    ap.add_argument('--minus', default='', help='un census antérieur du même run')
    ap.add_argument('--raw', default='')
    ap.add_argument('--least', type=float, default=0.001, help='la part d\'un magasin dans les défauts L2 des magasins')
    ap.add_argument('--same', type=float, default=0.9, help='la part de ses magasins qui ne changent rien')
    a = ap.parse_args()
    if a.make:
        return make(a)
    on = os.environ.get('TORCHLIGHT_SILENT_STORES', '1') != '0' and os.path.isfile(a.rules) and not a.restore
    rules, done, st = load_rules(a.rules) if on and a.mark else set(), set(), collections.Counter()
    for path in sorted(glob.glob(os.path.join(a.gen, '*_recomp.*.cpp'))):
        old = new = open(path, encoding='utf-8', newline='').read()
        if a.mark or a.restore:
            new = restore(new)
        if rules:
            new = mark(new, rules, done)
        if a.apply:
            new = apply(new, st)
        if new != old:
            open(path, 'w', encoding='utf-8', newline='').write(new)
    if a.mark or a.restore:
        pch = glob.glob(os.path.join(a.gen, '*_pch.h'))[0]
        old = new = open(pch, encoding='utf-8', newline='').read()
        if MARQUE in new:
            i = new.index(MARQUE)
            new = new[:i] + new[new.index(FIN, i) + len(FIN):]
        if on:
            new = new.rstrip('\n') + '\n' + MACROS
        if new != old:
            open(pch, 'w', encoding='utf-8', newline='').write(new)
    gone = sorted(rules - done)
    print('silent_stores : ' + ('retirés' if a.restore else '%d magasins marqués%s' % (len(done), ' ; pas de magasin entier à ' + ', '.join('%08X' % x for x in gone) if gone else '') if a.mark else
                                '%d magasins faits seulement quand ils changent quelque chose, %d laissés tels quels' % (st['tested'], st['left alone'])))
    return 0


if __name__ == '__main__':
    sys.exit(main())
