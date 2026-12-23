#!/usr/bin/env python3
"""Les règles de prefetch d'un jeu, trouvées en les essayant sur un enregistrement de ses accès (lot I2 ; port de
renut_nx_ultimate_base tools/prefetch_tune.py, GPL-3.0).

Une build de census PC (TORCHLIGHT_MISS_CENSUS) écrit l'enregistrement de chaque accès mémoire de quelques secondes de
jeu (logs/miss_trace.go le demande ; src/cpu/miss_census.h). switch/tools/miss_replay.cpp le repasse dans le modèle de
caches de la Switch avec n'importe quelles règles, un jeu par seconde, et ce script cherche : les pointeurs derrière
lesquels les threads attendent le plus, chacun avec les avances que ses adresses permettent (l'objet à une distance
fixe, les lignes suivantes du tableau, 1 à 8 visites d'avance ; l'entrée plus loin dans le tableau ; ce que cette entrée
pointe, jusqu'à trois pointeurs ; ce qui est venu après ce pointeur la dernière fois ; la cible elle-même) et avec plus
ou moins de lignes, pour la L1 ou la L2. Le meilleur de chacun reste s'il fait gagner plus que --least de tous les
cycles ; ensuite chaque règle et chaque ligne doivent se justifier contre les autres, et ce qui ne le fait pas tomber.
Les règles sont ajustées sur les premiers enregistrements et jugées sur le dernier, que la recherche n'a jamais vu.

  python3 switch/tools/prefetch_tune.py logs/miss_trace_1.bin ... logs/miss_trace_3.bin \
      --sites logs/miss_trace_sites.txt --replay switch/out-census/miss_replay \
      --out switch/torchlight_prefetch_ahead.txt [--top 40] [--rounds 1] [--least 0.001]
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import miss_report as mr  # noqa: E402
import prefetch_ahead  # noqa: E402

HOPS = (1, 2, 3, 4, 6, 8)


def silent_stores(path):
    """Les adresses des magasins silencieux (lot I5 : switch/tools/silent_stores.py, pas encore porté), un par ligne."""
    out = set()
    for n, l in enumerate(open(path, encoding='utf-8'), 1):
        q = l.split('#')[0].split()
        if q:
            if len(q) != 1 or not re.fullmatch(r'[0-9A-Fa-f]{8}', q[0]):
                sys.exit('prefetch_tune : %s:%d : pas une adresse : %s' % (os.path.basename(path), n, l.strip()))
            out.add(int(q[0], 16))
    return out


class Replay:
    def __init__(self, exe, traces, model, tmp):
        self.exe, self.traces, self.tmp, self.n = exe, traces, tmp, 0
        self.model = model.split()
        self.at = {}

    def ask(self, traces, sets, order):
        """Les jeux et un ordre au rejeu qui a ces traces chargées (il est lancé la première fois) ; ses lignes."""
        key = tuple(traces)
        if key not in self.at:
            self.at[key] = subprocess.Popen([self.exe] + list(traces) + ['--serve'] + RELATIVE_FILE + self.model, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        p, out = self.at[key], []
        for k, rules in enumerate(sets):
            p.stdin.write('set s%d\n' % k + ''.join('%d %s\n' % (r[0], r[1]) for r in rules))
        p.stdin.write(order + '\n')
        p.stdin.flush()
        while True:
            l = p.stdout.readline()
            if not l or l.startswith('failed'):
                sys.exit('prefetch_tune : le rejeu a échoué')
            if l.startswith('done'):
                return out
            out.append(l)

    def close(self):
        for p in self.at.values():
            p.stdin.close()
            p.wait()

    def run(self, sets, traces=None):
        """Les cycles de chaque jeu de règles : [(tout, {thread: (cycles, attendus, attendus dans des prefetchs,
        prefetchs)}, lignes venues de la mémoire)]."""
        out = []
        for l in self.ask(traces or self.traces, sets, 'go'):
            w = l.split()
            out.append((int(w[1]), {int(x.split(':')[0]): tuple(int(v) for v in x.split(':')[1:]) for x in w[3:]}, int(w[2].split(':')[1])))
        if len(out) != len(sets):
            sys.exit('prefetch_tune : le rejeu a échoué')
        self.n += len(sets)
        return out

    def census(self, rules, sites, path):
        self.ask(self.traces, [rules], 'census|%s|%s' % (os.path.abspath(sites).replace('\\', '/'), path.replace('\\', '/')))


RELATIVE_FILE = []  # le même pour le rejeu : son argument
RELATIVE = set()    # les mots qui reçoivent une base (prefetch_ahead.relative()), par (fichier, ligne)
EARLIER = {}        # ce qui a dit l'adresse d'un site qui attend (miss_replay.cpp, « mine ») : {site : [(site de la règle, texte)]}
SILENT = set()      # les magasins qui sont des chargements maintenant (lot I5), par (fichier, ligne)


def earlier(rp, rules, waits, path):
    """pgr4-nx : pour chaque site qui attend, les règles qui auraient demandé sa ligne : à un accès antérieur dont
    l'adresse, ou le mot, se trouve à la même distance de celle qui manque, encore et encore."""
    ask = path + '.ask'
    with open(ask, 'w') as f:
        f.writelines('%d\n' % w for w in waits)
    rp.ask(rp.traces, [rules], 'mine|%s|%s' % (ask.replace('\\', '/'), path.replace('\\', '/')))
    found = {}
    for l in open(path):
        w, at, kind, d, share, lead = l.split()
        found.setdefault(int(w), []).append((int(share) * min(int(lead), 160), int(at), 'ahead' if kind == 'a' else 'lines', int(d), int(share), int(lead)))
    EARLIER.clear()
    for w, l in found.items():
        l.sort(reverse=True)
        EARLIER[w], near = [], set()
        for _, at, kind, d, share, lead in l:
            if len(EARLIER[w]) >= 14:
                break
            if (at, kind, d >> 5) in near:
                continue
            near.add((at, kind, d >> 5))
            EARLIER[w].append((at, '%s %d' % (kind, d)))


def offsets(lines, n, least, most):
    """Ce qu'il faut demander d'une cible, le plus tôt nécessaire d'abord."""
    use = [(o, m / n, lead) for o, m, lead, by, key in lines if key in SILENT or not re.match(r'st|dcbz', by)]
    offs, _ = mr.cover([(o, m) for o, m, _ in use], least, most)
    return sorted(offs, key=lambda o: min([lead for q, m, lead in use if abs(q - o) < 48 and m >= least / 2] or [9999]))


def spell(offs, add, near):
    return ' '.join('%d%s' % (o + add, '' if k < near else 'f') for k, o in enumerate(offs))


def candidates(s, number, site):
    """Chaque texte de règle qui vaut un essai pour les pointeurs qu'un chargement ramène : [liste de (site, texte)]."""
    step, regular, behind, link, chained, lines, jump, values, parent = s['src']
    n, me, out = max(1, s['n']), number[s['path'], s['line']], []
    shapes = []
    for least, most in ((0.1, 10), (0.2, 6), (0.3, 4), (0.15, 2), (0.15, 1)):
        offs = offsets(lines, n, least, most)
        if offs and offs not in shapes:
            shapes.append(offs)
    for offs in shapes:
        for near in sorted({0, min(2, len(offs)), min(4, len(offs)), len(offs)}):
            if values[1] >= 0.4 * n and 0 < abs(values[0]) < 16384:
                out += [[(me, 'lines ' + spell(offs, k * values[0], near))] for k in HOPS if abs(k * values[0]) < 60000]
            if regular >= 0.3 * n and 0 < abs(step) <= 1024:
                out += [[(me, 'array %d ' % (k * step) + spell(offs, 0, near))] for k in HOPS]
            if (s['path'], s['line']) in RELATIVE and regular >= 0.15 * n and 0 < abs(step) <= 1024:
                out += [[(me, 'rel %d ' % (k * step) + spell(offs, 0, near))] for k in HOPS]
            if chained >= 0.5 * n and link:
                out.append([(me, 'list %d ' % link + spell(offs, 0, near))])
            out.append([(me, 'lines ' + spell(offs, 0, near))])
        for near in sorted({0, len(offs)}):      # aucun pas nécessaire : ce que le jeu a fait après cet objet la dernière fois
            out += [[(me, 'log %d 12 ' % v + spell(offs, 0, near))] for v in (2, 6)]
        # Le pointeur se trouve dans ce que pointe un autre, et ainsi de suite jusqu'à l'entrée d'un tableau : les champs
        # en chemin, chaque ligne une visite plus tôt qu'elle n'est lue.
        up, fields = parent, []
        while up and up[2] >= 0.5 and up[0] in site and up[0] in number and len(fields) < 3 and site[up[0]]['src']:
            fields.insert(0, up[1])
            q = site[up[0]]
            st = q['src'][0]
            if q['src'][1] >= 0.3 * max(1, q['n']) and 0 < abs(st) <= 1024:
                at, kinds = number[up[0]], ('array', 'via', 'path2', 'path3')
                for k in (1, 2):
                    for near in (0, len(offs)):
                        chain = [(at, '%s %d %s' % (kinds[j], (k + len(fields) - j) * st, ' '.join(map(str, fields[:j + 1])))) for j in range(len(fields))]
                        out.append(chain + [(at, '%s %d %s ' % (kinds[len(fields)], k * st, ' '.join(map(str, fields))) + spell(offs, 0, near))])
                break
            up = q['src'][8]
    seen, uniq = set(), []
    for c in out:
        if str(c) not in seen:
            seen.add(str(c))
            uniq.append(c)
    return uniq


def walks(s, number):
    """Les règles pour un chargement qui attend lui-même, pas à travers un pointeur qu'il a ramené : sa propre adresse
    plus loin."""
    me, far = number[s['path'], s['line']], [64, 128, 192, 256, 384, 512, -64, -128, -256]
    if s['src'] and s['src'][1] >= 0.4 * max(1, s['n']) and abs(s['src'][0]) >= 64:      # d'objet en objet
        far += [k * s['src'][0] for k in HOPS if abs(k * s['src'][0]) < 60000]
    return [[(me, 'ahead %d%s' % (b, f))] for b in far for f in ('', 'f')] + [[(me, 'logat %d 12 0%s' % (v, f))] for v in (2, 6) for f in ('', 'f')]


def without(text, k):
    """Le texte d'une règle sans son k-ième décalage, ou None."""
    w = text.split()
    own = {'lines': 1, 'ahead': 1, 'list': 2, 'log': 3, 'logat': 3, 'array': 2, 'rel': 2, 'via': 3, 'path2': 4, 'path3': 5}[w[0]]
    return ' '.join(w[:own + k] + w[own + k + 1:]) if len(w) - own > 1 and own + k < len(w) else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('traces', nargs='+')
    ap.add_argument('--sites', default=os.path.join(RACINE, 'logs', 'miss_trace_sites.txt'))
    ap.add_argument('--gen', default=os.path.join(RACINE, 'switch', 'generated', 'default'),
                    help="l'arbre généré que la build du census a compilé")
    ap.add_argument('--raw', default='', help="l'arbre tel que le générateur l'a écrit (défaut : le même que --gen)")
    ap.add_argument('--replay', default=os.path.join(RACINE, 'switch', 'out-census', 'miss_replay'))
    ap.add_argument('--out', default=prefetch_ahead.RULES)
    ap.add_argument('--model', default='', help='d\'autres nombres pour le rejeu, entre guillemets ("--ways 8 --memory 300")')
    ap.add_argument('--top', type=int, default=60, help='combien de pointeurs essayer par tour')
    ap.add_argument('--rounds', type=int, default=3)
    ap.add_argument('--all-threads', action='store_true', help='garder les threads qui attendent à peine')
    ap.add_argument('--silent', default='', help='les magasins silencieux du jeu (lot I5) : ils sont des chargements dans la build des règles')
    ap.add_argument('--logs', action='store_true', help='essayer aussi les règles apprises (log, logat) : aucun gain sur la console dans le base')
    ap.add_argument('--start', default='', help='commencer avec ces règles au lieu de rien')
    ap.add_argument('--earlier', type=int, default=0, help='demander aussi ce qui a dit les adresses des N sites qui attendent le plus, n\'importe où avant eux')
    ap.add_argument('--least', type=float, default=0.0003, help='la part de tous les cycles qu\'une règle doit faire gagner')
    a = ap.parse_args()
    a.raw = a.raw or a.gen
    sys.stdout.reconfigure(line_buffering=True)      # aussi dans un fichier : la recherche dure, chaque trouvaille s'affiche aussitôt
    learn, test = (a.traces[:-1], a.traces[-1:]) if len(a.traces) > 1 else (a.traces, a.traces)
    number = {}
    for l in open(a.sites, encoding='utf-8'):
        i, _, rest = l.strip().partition(' ')
        f, _, line = rest.rpartition(' ')
        number[f, int(line)] = int(i)
    part, where = a.out + '.part', {}     # les règles jusqu'ici, pour un coup d'œil ou pour --start ; effacé à la fin

    def save(rules):
        with open(part, 'w', encoding='utf-8', newline='\n') as f:
            f.write("# La recherche tourne encore ou a été arrêtée (switch/tools/prefetch_tune.py) : ses règles jusqu'ici.\n")
            f.writelines('%s %s\n' % (where[x], t) for x, t, _ in rules if x in where)
    with tempfile.TemporaryDirectory() as tmp:
        rules, model = [], a.model
        # les adresses invitées vers les sites de l'enregistrement
        path = os.path.join(tmp, 'all.txt')
        with open(path, 'w') as f:
            f.writelines('%d %s %d 1 0 0 0\n' % (i, k[0], k[1]) for k, i in number.items())
        at = {}
        for s in mr.sites(path, a.gen, a.raw):
            if s['pc'] and '?' not in s['pc']:
                at.setdefault(int(s['pc'], 16), (s['path'], s['line']))
        # pgr4-nx : les mots auxquels une base s'ajoute (les décalages d'un graphe audio, les places d'une table), et où
        # la somme sert d'abord
        words = prefetch_ahead.relative_file(a.raw, {x: number[k] for x, k in at.items()}, os.path.join(tmp, 'rel.txt'))
        if words:
            RELATIVE.update(at[x] for x in words)
            RELATIVE_FILE[:] = ['--rel', os.path.join(tmp, 'rel.txt')]
            print('%d mots auxquels une base s\'ajoute' % len(words))
        if a.silent:
            SILENT.update(at[x] for x in silent_stores(a.silent) if x in at)
            if SILENT:
                model += ' --loads ' + ','.join(str(number[k]) for k in SILENT)
        if a.start:
            for x, l in prefetch_ahead.load_rules(a.start).items():
                if x in at:
                    rules += [(number[at[x]], ' '.join([k] + [prefetch_ahead.plain(v) for v in num]), number[at[x]]) for k, num in l]
        # Les threads qui n'attendent presque pas la mémoire (un mélangeur audio) font la moitié d'un enregistrement et
        # rien à gagner : laissés hors de la recherche.
        probe = Replay(a.replay, learn, model, tmp)
        idle = [t for t, v in probe.run([[]])[0][1].items() if v[1] < 0.08 * v[0]]
        probe.close()
        if idle and not a.all_threads:
            print('threads qui n\'attendent presque pas, laissés de côté : ' + ', '.join(map(str, idle)))
        rp = Replay(a.replay, learn, model + (' --drop ' + ','.join(map(str, idle)) if idle and not a.all_threads else ''), tmp)
        start, best = (x[0] for x in rp.run([[], rules]))
        why, tried = {}, {}
        print('sans règle : %.4g cycles' % start + (' ; %d au départ : %.2f %% gagnés' % (len(rules), 100 * (start - best) / start) if rules else ''))
        for turn in range(a.rounds):
            path = os.path.join(tmp, 'census.txt')
            rp.census(rules, a.sites, path)
            S = mr.sites(path, a.gen, a.raw)
            # Les sites sont des lignes des fichiers dont l'enregistreur a été bâti : dans un autre arbre ce sont
            # d'autres instructions.
            seen, right = sum(s['n'] for s in S), sum(s['n'] for s in S if re.match(r'l|st|dcb|ic', s['insn'] or ''))
            if right < 0.9 * seen:
                sys.exit('prefetch_tune : seulement %.0f %% des accès enregistrés sont des chargements ou des magasins dans %s : ce n\'est pas le code généré dont l\'enregistreur a été bâti' % (100 * right / max(1, seen), a.gen))
            site = {(s['path'], s['line']): s for s in S}
            where.update((number[k], s['pc']) for k, s in site.items() if k in number and s['pc'])
            before = best
            if a.earlier:
                top = sorted(((s['l2'], number.get((s['path'], s['line']))) for s in S if s['insn'] and re.match(r'l', s['insn'])), key=lambda x: -x[0])[:a.earlier]
                earlier(rp, rules, [w for m, w in top if w is not None and m * 160 >= a.least * start], os.path.join(tmp, 'mine.txt'))
            known = [s for s in S if s['pc'] and '?' not in s['pc'] and s['insn']]
            work = [(s['src'][2], 0, k) for k, s in enumerate(known) if s['src'] and re.match(r'lwzu?x? ', s['insn'])]
            if a.earlier:      # (la place d'une règle doit être un chargement simple à l'adresse connue)
                plain = {number[s['path'], s['line']]: s for s in known if (s['path'], s['line']) in number and re.match(r'l(?:[bhw]z|ha|wa|d|fs|fd)u?x? ', s['insn'])}
                work += [(s['l2'], 2, k) for k, s in enumerate(known) if EARLIER.get(number.get((s['path'], s['line'])))]
            work += [(s['l2'], 1, k) for k, s in enumerate(known) if re.match(r'l(?:[bhw]z|ha|wa|d|fs|fd)u?x? ', s['insn'])]
            for waits, own_walk, k in sorted(work, reverse=True)[:a.top]:
                s = known[k]
                me = number.get((s['path'], s['line']))
                if me is None or waits * 160 < a.least * start:
                    continue
                wait, me = me, {0: me, 1: -me, 2: me + (1 << 24)}[own_walk]
                own = [r for r in rules if r[2] == me]
                rest = [r for r in rules if r[2] != me]
                if own_walk == 2:
                    raw = [[(x, t + f)] for x, t in EARLIER[wait] if x in plain and (t[0] == 'a' or plain[x]['insn'].startswith('lwz')) for f in ('', 'f')]
                else:
                    raw = walks(s, number) if own_walk else candidates(s, number, site)
                cand = [[(x, t, me) for x, t in c] for c in raw]
                if not a.logs:
                    cand = [c for c in cand if not c[0][1].startswith('log')]
                got = rp.run([rest + c for c in cand] or [[]])
                if not cand:
                    continue
                k = min(range(len(cand)), key=lambda k: got[k][0])
                if cand[k][0][1].startswith('log'):      # combien d'avance, un log de quelle longueur
                    w = cand[k][0][1].split()
                    more = [[(cand[k][0][0], ' '.join([w[0], str(v), str(b)] + w[3:]), me)] for v in (1, 2, 3, 4, 6, 8, 12) for b in (7, 8, 9, 10, 11, 12, 13)]
                    cand, got = cand + more, got + rp.run([rest + c for c in more])
                    k = min(range(len(cand)), key=lambda k: got[k][0])
                if got[k][0] < best - (a.least if not own else 0) * start:
                    gain = got[k][0] - best
                    rules, best = rest + cand[k], got[k][0]
                    for x, _, _ in cand[k]:
                        why.setdefault(x, '%s %s' % (s['func'], s['insn']))
                    tried[me] = s
                    save(rules)
                    print('  %s %s %-26s %-60s %+.2f %%' % (s['func'], s['pc'], s['insn'], ' + '.join(t for _, t, _ in cand[k])[:60], 100 * gain / start))
            # chaque règle et chaque ligne contre toutes les autres
            while rules:
                cut = [rules[:k] + rules[k + 1:] for k in range(len(rules))]
                for k, r in enumerate(rules):
                    for j in range(len(r[1].split())):
                        t = without(r[1], j)
                        if t:
                            cut.append(rules[:k] + [(r[0], t, r[2])] + rules[k + 1:])
                got = rp.run(cut)
                k = min(range(len(cut)), key=lambda k: got[k][0])
                if got[k][0] > best + 0.1 * a.least * start:
                    break
                rules, best = cut[k], got[k][0]
            save(rules)
            print('tour %d : %d règles, %.2f %% des cycles gagnés (%d jeux essayés)' % (turn + 1, len(rules), 100 * (start - best) / start, rp.n))
            if before - best < a.least * start:
                break
        pc = {number[s['path'], s['line']]: s for s in S if (s['path'], s['line']) in number}
        rp.model = model.split()      # le juge voit tous les threads
        final = rp.run([[]] + [rules] + [rules[:k] + rules[k + 1:] for k in range(len(rules))], test)
        base, full = final[0], final[1]
        with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
            f.write('# Règles de prefetch (switch/tools/prefetch_ahead.py), trouvées par switch/tools/prefetch_tune.py sur un\n'
                    '# enregistrement de ce jeu. Une ligne par règle, en tête les adresses invitées.\n')
            order = sorted(range(len(rules)), key=lambda k: -final[2 + k][0])
            for k in order:
                x, t, _ = rules[k]
                f.write('%s %s    # %s : sans elle %+.2f %% des cycles\n' % (pc[x]['pc'], t, why.get(x, ''), 100 * (final[2 + k][0] - full[0]) / base[0]))
        print('%s : %d règles ; sur un enregistrement que la recherche n\'a pas vu : %.2f %% des cycles gagnés' % (a.out, len(rules), 100 * (base[0] - full[0]) / base[0]))
        print('  lignes venues de la mémoire, que les autres threads paient : %+.0f %%' % (100 * (full[2] - base[2]) / max(1, base[2])))
        for th in sorted(base[1], key=lambda t: -base[1][t][0]):
            b, r = base[1][th], full[1].get(th, (0, 0, 0, 0))
            print('  thread %d : %.4g -> %.4g cycles (%+.1f %%), attente %.0f -> %.0f %%, en prefetchs %.1f %%' % (
                th, b[0], r[0], 100 * (r[0] - b[0]) / b[0], 100 * b[1] / b[0], 100 * r[1] / max(1, r[0]), 100 * r[2] / max(1, r[0])))
        rp.close()
        if os.path.exists(part):
            os.remove(part)
    return 0


if __name__ == '__main__':
    sys.exit(main())
