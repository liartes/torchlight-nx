#!/usr/bin/env python3
"""Couche C4 : quels chargements de Torchlight écrivent la traîne (port 779 de renut_nx_ultimate_base, tools/trail_tune.py ;
GPL-3.0 ; base docs/memory-predictor.md, « The trail »).

La traîne n'a besoin d'aucun motif : le thread du jeu note les lignes qu'il visite, et un thread auxiliaire sur un autre
cœur demande ce qui est venu ensuite la dernière fois (sdk/include/rex/trail.h de nfsmw-nx). Le jeu n'a qu'à dire quels
chargements l'écrivent : ceux dont les visites attendent la mémoire assez souvent pour valoir les six instructions.

Seul le mode --census du base est porté : la liste que le recensement écrit pendant qu'il tourne (logs/miss_census.txt,
build TORCHLIGHT_MISS_CENSUS, switch/census_pc.sh) dit quels chargements attendent. Le base : à 2 % près de la recherche
sur enregistrements dans son modèle. Les enregistrements du lot I2 ont été effacés et le rejeu (miss_replay.cpp) n'a pas
la traîne : pas de --rounds ici.

Le recensement doit avoir été fait sur le code de --gen tel quel (ses numéros de ligne) ; les règles sont des adresses
invitées et valent ensuite pour tout arbre.

  python3 switch/tools/trail_tune.py --census logs/miss_census.txt --gen switch/generated/default \\
      [--minus logs/miss_census.avant.txt] [--rules switch/torchlight_prefetch_ahead.txt] --out switch/torchlight_prefetch_ahead.txt
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import miss_report as mr  # noqa: E402
import prefetch_ahead  # noqa: E402

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def write(path, rules, loads):
    """Le fichier de règles : les autres règles du jeu telles quelles (sans leurs `trail`), puis les chargements de la traîne."""
    def reste(l):
        w = l.split('#')[0].split()
        return not w or w[1] != 'trail'
    with open(path + '.new', 'w', encoding='utf-8', newline='\n') as f:
        if rules:
            f.writelines([l for l in open(rules, encoding='utf-8') if reste(l)])
        f.writelines('%s trail    # %s %s\n' % x for x in sorted(loads))
    os.replace(path + '.new', path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--census', required=True, help='logs/miss_census.txt du recensement')
    ap.add_argument('--gen', default=os.path.join(RACINE, 'switch', 'generated', 'default'))
    ap.add_argument('--raw', default='', help="l'arbre tel que le générateur l'a écrit (défaut : --gen)")
    ap.add_argument('--rules', default='', help='les autres règles du jeu, gardées devant')
    ap.add_argument('--out', required=True)
    ap.add_argument('--ratio', type=float, default=0.04, help='part des visites qui attendent la mémoire (base : 0.04)')
    ap.add_argument('--least', type=float, default=60, help="attentes au moins (base : 60 ; et au moins 1/10 000 de toutes)")
    ap.add_argument('--minus', default='', help="un recensement antérieur du même run : seulement ce qui vient après (la ville, pas le chargement)")
    a = ap.parse_args()
    S = [s for s in mr.sites(a.census, a.gen, a.raw or a.gen, a.minus) if s['insn'] and s['insn'].startswith('l') and s['pc'] and '?' not in s['pc']]
    tout = sum(s['l2'] for s in S)
    loads, eu = {}, 0
    for s in S:
        if s['l2'] >= max(a.least, tout * 1e-4) and s['l2'] >= a.ratio * s['n']:
            loads[s['pc']] = (s['pc'], s['func'], s['insn'])
            eu += s['l2']
    if not loads:
        sys.exit("trail_tune : aucun chargement de %s n'attend : %s est-il le code du recensement ?" % (a.census, a.gen))
    if a.rules:
        prefetch_ahead.load_rules(a.rules)      # (vérifie qu'elles se lisent)
    write(a.out, a.rules, loads.values())
    prefetch_ahead.load_rules(a.out)
    print('%s : %d chargements écrivent la traîne : %.0f %% des attentes que le recensement a vues sont là' % (a.out, len(loads), 100 * eu / tout))
    return 0


if __name__ == '__main__':
    sys.exit(main())
