#!/usr/bin/env python3
"""Ce qu'un jeu attend encore avec ses règles de prefetch en place, et le motif derrière chaque attente : la liste à
lire pour ajuster le prédicteur de mémoire aux formes du jeu (lot I6).

Un enregistrement (`TORCHLIGHT_MISS_CENSUS`, `logs/miss_trace_<N>.bin`) repasse dans le modèle de temps
(`switch/tools/miss_replay.cpp`) avec les règles, et ce qui reste est trié de trois façons : les chargements qui
attendent, les fonctions, et les pointeurs derrière lesquels l'attente se trouve, chacun remonté jusqu'à son origine.
Pour chaque pointeur :

  pas N P %      P % des visites le lisent N octets après la précédente : un tableau (règle `array`), ou une marche
  écart N P %    P % des pointeurs qu'il rend sont N octets après le précédent : objets à distance fixe (règle `lines`)
  +O:W(L)        les chargements qui attendent lisent à l'offset O derrière lui, W attentes par visite, L accès plus
                 tard : la place qu'il y a pour demander plus tôt
  <- +F de       le pointeur lui-même est à l'offset F de ce que pointe le suivant (règles `via`, `path2`, `path3`)
  base+mot       pas un pointeur mais un mot auquel le jeu ajoute une base (règle `rel` ; son pas est celui du tableau)

Ni pas, ni écart, ni chaîne vers un tableau : aucune règle d'aujourd'hui ne l'atteint, et une forme nouvelle peut-être.

Les traces sont lourdes (452 Mo chacune) et peuvent avoir été effacées : `--census` lit alors un `logs/miss_census.txt`
déjà enregistré, ce qui donne les trois mêmes listes pour l'état où ce census a été pris (avec les règles, si la build
comptait les prefetchs), sans rejeu ni détail par thread.

D'après renut_nx_ultimate_base tools/miss_left.py (GPL-3.0), adapté à l'arbre généré de torchlight.

  python3 switch/tools/miss_left.py TRACE.bin [TRACE.bin ...] --sites logs/miss_trace_sites.txt --gen GEN --raw RAW
      --replay switch/out-census/miss_replay [--rules switch/torchlight_prefetch_ahead.txt] [--thread N] [--top 30]
  python3 switch/tools/miss_left.py --census logs/miss_census.txt --gen GEN [--raw RAW] [--top 30]
"""
import argparse
import collections
import os
import re
import subprocess
import sys
import tempfile

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import miss_report as mr  # noqa: E402
import prefetch_ahead  # noqa: E402

GEN = os.path.join(RACINE, 'switch', 'generated', 'default')
RULES = os.path.join(RACINE, 'switch', 'torchlight_prefetch_ahead.txt')
REPLAY = os.path.join(RACINE, 'switch', 'out-census', 'miss_replay')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('traces', nargs='*')
    ap.add_argument('--sites', default='', help="logs/miss_trace_sites.txt de l'enregistrement")
    ap.add_argument('--gen', default=GEN)
    ap.add_argument('--raw', default='', help="l'arbre tel que le générateur l'a écrit (mots « rel », adresses)")
    ap.add_argument('--replay', default=REPLAY)
    ap.add_argument('--census', default='', help='un logs/miss_census.txt déjà enregistré : sans rejeu, sans les traces')
    ap.add_argument('--rules', default='', help="les règles du jeu ; aucune : ce qu'il attend sans aucune")
    ap.add_argument('--thread', type=int, default=0, help='ce thread seulement (son numéro, dans les premières lignes)')
    ap.add_argument('--top', type=int, default=30)
    a = ap.parse_args()
    if not a.census and not (a.traces and a.sites):
        ap.error('il faut soit --census, soit des traces et --sites')
    number = {}
    if a.sites:
        for l in open(a.sites, encoding='utf-8'):
            i, _, rest = l.strip().partition(' ')
            f, _, line = rest.rpartition(' ')
            number[f, int(line)] = int(i)
    if a.census:
        S = mr.sites(a.census, a.gen, a.raw)
        words = set()
        if a.raw:
            at = {}
            for s in S:
                if s['pc'] and '?' not in s['pc'] and (s['path'], s['line']) in number:
                    at.setdefault(int(s['pc'], 16), number[s['path'], s['line']])
            if at:
                with tempfile.TemporaryDirectory() as tmp:
                    words = prefetch_ahead.relative_file(a.raw, at, os.path.join(tmp, 'rel.txt'))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            sets, out = os.path.join(tmp, 'sets.txt'), os.path.join(tmp, 'left.txt')
            text, every, at = 'set none\n', os.path.join(tmp, 'all.txt'), {}
            with open(every, 'w') as f:
                f.writelines('%d %s %d 1 0 0 0\n' % (i, k[0], k[1]) for k, i in number.items())
            for s in mr.sites(every, a.gen, a.raw):
                if s['pc'] and '?' not in s['pc']:
                    at.setdefault(int(s['pc'], 16), number[s['path'], s['line']])
            words = prefetch_ahead.relative_file(a.raw, at, os.path.join(tmp, 'rel.txt')) if a.raw else set()
            rel = ['--rel', os.path.join(tmp, 'rel.txt')] if words else []
            if a.rules:
                text += 'set rules\n' + ''.join('%d %s\n' % (at[x], ' '.join([k] + [prefetch_ahead.plain(v) for v in num]))
                                                for x, l in prefetch_ahead.load_rules(a.rules).items() if x in at for k, num in l)
            open(sets, 'w').write(text)
            threads = {}
            for l in subprocess.run([a.replay] + a.traces + ['--sets', sets] + rel, capture_output=True, text=True).stdout.splitlines():
                for t, c, w in re.findall(r' (\d+):(\d+):(\d+):\d+:\d+', l):
                    threads.setdefault(int(t), []).append((int(c), int(w)))
            for t, v in sorted(threads.items(), key=lambda x: -x[1][0][0]):
                print('thread %d : %.4g cycles, %.0f %% en attente' % (t, v[0][0], 100 * v[0][1] / v[0][0]) +
                      (' ; avec les règles %.4g (%+.1f %%), %.0f %% en attente' % (v[1][0], 100 * (v[1][0] - v[0][0]) / v[0][0], 100 * v[1][1] / v[1][0]) if len(v) > 1 else ''))
            if a.rules:      # le census prend le premier jeu
                open(sets, 'w').write(text[text.index('set rules\n'):])
            drop = ['--drop', ','.join(str(t) for t in range(256) if t != a.thread)] if a.thread else []
            r = subprocess.run([a.replay] + a.traces + ['--sets', sets] + rel + drop + ['--census', a.sites, out], capture_output=True, text=True)
            if r.returncode or not os.path.isfile(out):
                sys.exit('miss_left : le rejeu a échoué : ' + r.stderr[-300:])
            S = mr.sites(out, a.gen, a.raw)
    seen, right = sum(s['n'] for s in S), sum(s['n'] for s in S if re.match(r'l|st|dcb|ic', s['insn'] or ''))
    if right < 0.9 * seen:
        sys.exit('miss_left : seulement %.0f %% des accès enregistrés sont des chargements ou des magasins dans %s : ce n\'est pas le code généré dont l\'enregistreur a été fait' % (100 * right / max(1, seen), a.gen))
    site, total, acc = {(s['path'], s['line']): s for s in S}, sum(s['l2'] for s in S) or 1, 0
    print('\nLes chargements qui attendent (% de ce qui reste, et cumulé) :')
    for s in sorted(S, key=lambda s: -s['l2'])[:a.top]:
        acc += s['l2']
        print('  %5.2f %5.1f  %-13s %s %-28s %d visites, %.2f attentes par visite' % (100 * s['l2'] / total, 100 * acc / total, s['func'], s['pc'], s['insn'], s['n'], s['l2'] / max(1, s['n'])))
    by = collections.Counter()
    for s in S:
        by[s['func']] += s['l2']
    print('\nLes fonctions : ' + ', '.join('%s %.1f' % (k, 100 * v / total) for k, v in by.most_common(a.top)))
    print('\nLes pointeurs derrière lesquels l\'attente se trouve, jusqu\'à leur origine :')
    for s in sorted((s for s in S if s['src']), key=lambda s: -s['src'][2])[:a.top]:
        chain, q, been = [], s, set()
        while q and (q['path'], q['line']) not in been:
            been.add((q['path'], q['line']))
            src = q['src']
            chain.append('%s %s' % (q['pc'], q['insn']) + (' base+mot' if q['pc'] and '?' not in q['pc'] and int(q['pc'], 16) in words else '') + (' [pas %d %d %%, écart %d %d %%]' % (src[0], 100 * src[1] / max(1, q['n']), src[7][0], 100 * src[7][1] / max(1, q['n'])) if src else ''))
            up = src[8] if src else None
            if not up or up[2] < 0.4:
                break
            chain[-1] += ' <- +%d de' % up[1]
            q = site.get(up[0])
        print('  %5.2f  %s  %s' % (100 * s['src'][2] / total, s['func'], '  '.join(chain)))
        print('         %d visites : %s' % (s['n'], ' '.join('+%d:%.2f(%d)' % (o, m / max(1, s['n']), lead) for o, m, lead, _, _ in s['src'][5][:8])))
    return 0


if __name__ == '__main__':
    sys.exit(main())
