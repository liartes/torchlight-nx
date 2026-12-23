#!/usr/bin/env python3
"""logs/miss_census.txt d'une build TORCHLIGHT_MISS_CENSUS (src/cpu/miss_census.h) rapporté aux fonctions et aux
instructions du jeu : quels chargements invités ratent la L2 du modèle, et de quoi chaque adresse est faite.

  python3 switch/tools/miss_report.py logs/miss_census.txt [--top 60] [--json out/miss_sites.json]

Un site est une ligne d'un fichier généré ; son instruction invitée est le commentaire au-dessus
(« // lwz r11,4(r3) »). « stride » : les défauts qu'un prefetcher à pas couvre (la ligne a bougé de la même distance
trois fois de suite).

D'après renut_nx_ultimate_base tools/miss_report.py (GPL-3.0), adapté à l'arbre généré de torchlight
(switch/generated/default/torchlight_recomp.N.cpp, une fonction par DEFINE_REX_FUNC).
"""
import argparse
import collections
import glob
import json
import os
import re
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DEF = re.compile(r'^(?:DEFINE_REX_FUNC\w*|REX_WEAK_FUNC|PPC_FUNC_IMPL)\((?:__imp__)?(\w+)\)|^\[\[[^\]]*\]\].*\b(?:inl_)?(sub_[0-9A-F]{8})\(')
LOC = re.compile(r'^loc_([0-9A-F]{8}):')
NOTE = re.compile(r'^\s*// ([a-z][a-z0-9_.]*) (.*)$')


def read(path):
    """{(fichier, ligne): [accès, L1, L2, sur un pas, partie pointeur ou None]} ; les défauts d'une partie pointeur :
    {(décalage, (fichier, ligne) de l'accès qui rate): (défauts, avance)}"""
    rows, ids = [], {}
    for l in open(path, encoding='utf-8', errors='replace'):
        if l.startswith('#'):
            continue
        head, _, tail = l.partition(' | ')
        p = head.split()
        key = (' '.join(p[1:-5]), int(p[-5]))
        ids[int(p[0])] = key
        rows.append((key, [int(v) for v in p[-4:]], tail))
    out = {}
    for key, counts, tail in rows:
        src = None
        if tail:
            tail, _, jump = tail.partition(' |')
            jump, _, parent = jump.partition(' ^ ')
            a, _, b = tail.partition(' :')
            v = [int(x) for x in b.split()]
            a = [int(x) for x in a.split()]
            u = [int(x) for x in parent.split()]
            lines = {(v[i], ids.get(v[i + 3], ('?', 0))): (v[i + 1], v[i + 2]) for i in range(0, len(v), 4)}
            src = a[:5] + [lines, [int(x) for x in jump.split()], (a + [0, 0, 0])[5:8],
                         (ids.get(u[0], ('?', 0)), u[1], u[2] / u[3]) if u else None]     # dans la cible de quel pointeur ce pointeur se trouve, où, combien de fois
        out[key] = counts + [src]
    return out


def minus(a, b):
    """Les comptes du census a sans ceux du census antérieur b du même run."""
    for k, old in b.items():
        new = a.get(k)
        if new is None:
            continue
        for i in range(4):
            new[i] = max(0, new[i] - old[i])
        if new[4] and old[4]:
            x, y = new[4], old[4]
            for i in (1, 2, 4):     # regular, behind, chained
                x[i] = max(0, x[i] - y[i])
            x[5] = {o: (m - y[5].get(o, (0, 0))[0], lead) for o, (m, lead) in x[5].items() if m > y[5].get(o, (0, 0))[0]}
            x[7] = [x[7][0], max(0, x[7][1] - (y[7][1] if y[7][0] == x[7][0] else 0)), x[7][2]]
            x[6] = [max(0, q - (y[6][i] if i < len(y[6]) else 0)) for i, q in enumerate(x[6])]
    return a


def instructions(raw):
    """{fonction: [(adresse, texte)]} de l'arbre tel que le générateur de code l'a écrit (un commentaire une
    instruction)."""
    out = {}
    for path in glob.glob(os.path.join(raw, '*_recomp.*.cpp')):
        cur, pc = None, 0
        for l in open(path, encoding='utf-8', errors='replace'):
            m = DEF.match(l)
            if m:
                f = m.group(1) or m.group(2)
                cur = out.setdefault(f, []) if re.search(r'[0-9A-F]{8}$', f) else None
                pc = int(f[-8:], 16) if cur is not None else 0
                continue
            m = LOC.match(l)
            if m:
                pc = int(m.group(1), 16)
                continue
            m = NOTE.match(l)
            if m and cur is not None:
                cur.append((pc, (m.group(1) + ' ' + m.group(2)).strip()))
                pc += 4
    return out


def sites(path, gen, raw, earlier=''):
    by = collections.defaultdict(list)
    for (f, line), v in (minus(read(path), read(earlier)) if earlier else read(path)).items():
        if v[0]:
            src = v[4]
            if src:
                src = src[:5] + [sorted(((o, m, lead, b) for (o, b), (m, lead) in src[5].items()), key=lambda x: -x[1]), src[6], src[7], src[8]]
            by[f].append([line] + v[:4] + [src])
    real = instructions(raw) if raw else {}
    out = []
    for f, rows in by.items():
        local = os.path.join(gen, os.path.basename(f.replace('\\', '/')))
        if not os.path.isfile(local):
            continue
        lines = open(local, encoding='utf-8', errors='replace').read().split('\n')
        func, at, k = None, [], 0
        for l in lines:
            m, c = DEF.match(l), LOC.match(l)
            if m:
                func, k = m.group(1) or m.group(2), 0
            elif c and func and re.search(r'[0-9A-F]{8}$', func):
                k = (int(c.group(1), 16) - int(func[-8:], 16)) // 4
            elif NOTE.match(l):
                k += 1
            at.append((func, k))        # k : les instructions invitées de la fonction jusqu'ici
        for line, n, l1, l2, stride, src in rows:
            k, note = line - 1, None
            while k >= 0 and k > line - 14:
                m = NOTE.match(lines[k])
                if m:
                    note = m.group(1) + ' ' + m.group(2)
                    break
                k -= 1
            f_, i_ = at[line - 1]
            pc = '%08X' % (int(f_[-8:], 16) + 4 * (i_ - 1)) if f_ and re.search(r'[0-9A-F]{8}$', f_) and i_ else ''
            if pc and note and real.get(f_):      # les passes retirent et ajoutent des lignes : l'instruction de ce texte la plus proche
                near = min((abs(int(pc, 16) - a), a) for a, t in real[f_] if t == note.strip()) if any(t == note.strip() for a, t in real[f_]) else None
                pc = '%08X' % near[1] if near and near[0] <= 256 else pc + '?'
            out.append({'path': f, 'func': f_, 'pc': pc, 'file': os.path.basename(local), 'line': line, 'insn': note, 'n': n, 'l1': l1, 'l2': l2,
                        'stride': stride, 'src': src})
    insn = {}
    for s in out:
        insn[s['path'], s['line']] = s['insn'] or ''
    for s in out:
        if s['src']:
            s['src'][5] = [(o, m, lead, insn.get(b, ''), b) for o, m, lead, b in s['src'][5]]
    return out


def write_rules(path, S, rest):
    """Les prefetchs qui valent leur place : pour un chargement dont les pointeurs ont des défauts derrière eux, les
    lignes qui ratent dans au moins une visite sur cinq, d'une cible à venir : celle à une distance fixe là où les
    objets sont côte à côte, l'entrée plus loin dans un tableau de pointeurs. (Jamais ce que la dernière marche avait
    là, bien que le census le montre : sur la console les ordres retenus coûtaient plus qu'ils ne faisaient gagner, sous
    trois formes.) Combien d'avance : environ le temps de AHEAD accès. Là où rien ne dit ce qui vient, les lignes de
    cette cible qui ne servent qu'au-delà de la fenêtre du processeur."""
    out, vias = [], {}
    site = {(s['path'], s['line']): s for s in S}
    arrays = {}
    for s in sorted((s for s in S if s['src'] and s['pc'] and '?' not in s['pc']), key=lambda s: -s['src'][2]):
        step, regular, behind, link, chained, lines, jump, values, parent = s['src']
        n = max(1, s['n'])
        if behind < 0.002 * rest or s['insn'] is None or not re.match(r'lwzx?u?x? ', s['insn']):
            continue
        gap = max(1, values[2])
        # Le tampon de store cache le défaut d'un magasin ; un prefetch pour lui ne prendrait un tampon de défaut aux
        # chargements.
        offs, per = cover([(o, m / n) for o, m, _, by, _ in lines if not re.match(r'st|dcbz', by)],
                          most=max(5, min(10, 5 + gap // 90)))      # plus il y a de temps entre deux visites, plus de lignes tiennent
        if not offs:
            continue
        far = max(1, min(8, -(-AHEAD // gap)))        # visites d'avance
        # Six tampons de remplissage, chacun pris environ 240 cycles : une ligne tous les 16 accès, quatre à la fois.
        # Les lignes nécessaires d'abord entrent dans la L1, autant que cela en donne ; les autres dans la L2 (f).
        first = {o: min([lead for q, m, lead, by, _ in lines if abs(q - o) < 48 and m >= 0.1 * n and not re.match(r'st|dcbz', by)] or [9999]) for o in offs}
        near = set(sorted(offs, key=lambda o: first[o])[:max(1, min(4, gap // 16))])
        kind = None
        if values[1] >= 0.6 * n and 0 < abs(values[0]) < 60000 // far:
            kind = 'lines ' + ' '.join('%d%s' % (o + far * values[0], '' if o in near else 'f') for o in offs)
        elif chained >= 0.6 * n and regular >= 0.6 * n and 0 < abs(step) < 60000 // far:      # le lien de la liste, à une distance fixe
            kind = 'lines ' + ' '.join('%d%s' % (o + far * step, '' if o in near else 'f') for o in offs)
        elif regular >= (0.4 if gap >= 100 else 0.6) * n and 0 < abs(step) <= 256:   # une supposition fausse coûte peu à une visite longue
            kind = 'array %d ' % (far * step) + ' '.join(map(str, offs))
            arrays[s['pc']] = (len(out), step, far, offs)
        elif parent and parent[2] >= 0.7 and parent[0] in site:      # le champ de l'entrée suivante d'un tableau (sa ligne est venue une visite avant)
            up = site[parent[0]]
            if up['src'] and up['pc'] and '?' not in up['pc'] and up['src'][1] >= 0.4 * max(1, up['n']) and 0 < abs(up['src'][0]) <= 256 and gap >= 100:
                out.append('%s via %d %d %s    # %s %s, +%d of %s: %.1f %% of the misses, %.2f of them a visit' % (
                    up['pc'], up['src'][0], parent[1], ' '.join(map(str, offs)), s['func'], s['insn'], parent[1], up['insn'], 100 * behind / rest, per))
                vias.setdefault(up['pc'], (up, set()))[1].add(parent[1])
                continue
        if not kind:
            # Rien ne dit ce qui vient : les lignes de cette cible même. Le processeur recouvre lui-même ce dont il a
            # besoin dans sa fenêtre (environ 36 accès) ; ce dont il a besoin plus tard, il ne le sait pas encore.
            late = [o for o in offs if first[o] >= WINDOW]
            if late:
                near = set(sorted(late, key=lambda o: first[o])[:4])
                kind = 'lines ' + ' '.join('%d%s' % (o, '' if o in near else 'f') for o in late)
        if kind:
            out.append('%s %s' % (s['pc'], kind))
            out[-1] += '    # %s %s: %.1f %% of the misses, %.2f of them a visit, every %d accesses' % (s['func'], s['insn'], 100 * behind / rest, per, gap)
    # La ligne où le champ d'un via se trouve doit être là quand le via la lit : la règle du tableau la demande une
    # visite plus tôt.
    for pc, (up, fields) in vias.items():
        i, step, far, offs = arrays.get(pc, (None, up['src'][0], 1, []))
        new = offs + [f for f in sorted(fields) if not any(abs(f - o) < 16 for o in offs)]
        text = '%s array %d %s' % (pc, max(2, far) * step, ' '.join(map(str, new)))
        if i is None:
            out.append(text + '    # %s %s: for the via on it' % (up['func'], up['insn']))
        else:
            out[i] = text + out[i][out[i].index('    #'):]
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('# Prefetch rules (switch/tools/prefetch_ahead.py), written by switch/tools/miss_report.py --rules from a cache-miss census of this game.\n')
        f.write('\n'.join(out) + '\n')
    print('%s: %d rules' % (path, len(out)))


def cover(misses, least=0.15, most=7):
    """Les décalages en octets à demander : [(décalage, défauts par visite)] -> (décalages, défauts par visite de
    chargements en tout). Un objet se trouve n'importe où dans une ligne de 64 octets (par pas de 16), donc demander le
    décalage o couvre o + d dans (64 - |d|) cas sur 64 : le meilleur d'abord, puis ce qu'il laisse, jusqu'à `least`
    défauts par visite. Des décalages à une ligne entière d'écart coûtent un prefetch chacun."""
    left = {}
    for o, m in misses:
        left[o] = left.get(o, 0) + m
    per = sum(left.values())
    out = []
    while left and len(out) < most:
        gain = {o: sum(m * max(0, 64 - abs(o - q)) / 64 for q, m in left.items()) for o in left}
        o = max(gain, key=lambda k: gain[k])
        if gain[o] < least:
            break
        out.append(o)
        left = {q: m * (1 - max(0, 64 - abs(o - q)) / 64) for q, m in left.items()}
    return sorted(out), per


WINDOW = 16     # accès : nécessaire si peu après son pointeur, une ligne vaut d'être demandée même sans avance
AHEAD = 120     # accès : environ 300 cycles, ce que prend un défaut à la mémoire de la Switch


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('census')
    ap.add_argument('--gen', default=os.path.join(RACINE, 'switch', 'generated', 'default'),
                    help="l'arbre généré que la build a compilé")
    ap.add_argument('--raw', default='', help="l'arbre tel que le générateur de code l'a écrit : adresses exactes")
    ap.add_argument('--minus', default='', help="un census antérieur du même run : seulement ce qui vient après")
    ap.add_argument('--rules', default='', help='écrire les règles de prefetch que ces comptes demandent')
    ap.add_argument('--top', type=int, default=60)
    ap.add_argument('--json', default='')
    a = ap.parse_args()
    S = sites(a.census, a.gen, a.raw, a.minus)
    n, l1, l2, st = (sum(s[k] for s in S) for k in ('n', 'l1', 'l2', 'stride'))
    print('%d sites : %.3g accès (des sites qui ont raté au moins une fois), %.3g défauts L1, %.3g défauts L2, %.1f %% de ceux-ci sur un pas'
          % (len(S), n, l1, l2, 100 * st / max(1, l2)))
    S.sort(key=lambda s: -(s['l2'] - s['stride']))
    rest, acc = l2 - st, 0
    for s in S[:a.top]:
        acc += s['l2'] - s['stride']
        print('%5.2f %5.1f  %-13s %-34s %9.3g runs, %5.1f %% miss the L2  (%s:%d)' % (
            100 * (s['l2'] - s['stride']) / rest, 100 * acc / rest, s['func'], s['insn'], s['n'], 100 * s['l2'] / max(1, s['n']), s['file'], s['line']))
    print('\npointers whose targets miss (the load that fetched them; step: its own distance from run to run, how regular):')
    for s in sorted((s for s in S if s['src']), key=lambda s: -s['src'][2])[:a.top]:
        step, regular, behind, link, chained, lines, jump, values, parent = s['src']
        print('%5.2f  %s %-13s %-30s %9.3g runs, step %6d %3.0f %%, link %4d %3.0f %%, apart %6d %3.0f %%, every %d accesses;  %s' % (
            100 * behind / rest, s['pc'], s['func'], s['insn'], s['n'], step, 100 * regular / max(1, s['n']), link, 100 * chained / max(1, s['n']),
            values[0], 100 * values[1] / max(1, s['n']), values[2],
            ' '.join('+%d:%.2f%s(%d)' % (o, m / max(1, s['n']), 's' if re.match(r'st|dcbz', by) else '', lead) for o, m, lead, by, _ in lines[:14])))
    if a.rules:
        write_rules(a.rules, S, rest)
    F = collections.Counter()
    for s in S:
        F[s['func']] += s['l2'] - s['stride']
    print('by function:', ', '.join('%s %.1f %%' % (f, 100 * v / rest) for f, v in F.most_common(25)))
    if a.json:
        json.dump(S, open(a.json, 'w'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
