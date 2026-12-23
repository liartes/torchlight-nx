#!/usr/bin/env python3
"""Règles de prefetch : les lignes qu'un pointeur chargé va demander, demandées au moment où il est chargé, et avec
elles celles du nœud ou de l'entrée suivants (lot I3).

La moitié au moins des cycles des threads chauds sur la Switch passent dans des chargements qui attendent la mémoire.
L'A57 ne commence un autre défaut pendant qu'un des siens est ouvert que dans sa fenêtre de 128 entrées, et son
prélecteur de pas ne suit pas les pointeurs : un parcours d'objets attend les lignes de chaque objet l'une après
l'autre. Quels chargements amènent ces pointeurs, quelles lignes derrière eux manquent et à quelle distance, c'est
switch/tools/miss_report.py --regles qui le mesure sur une build PC avec TORCHLIGHT_MISS_CENSUS ; les règles sont
donc celles du jeu, dans switch/torchlight_prefetch_ahead.txt, une ligne par règle, par l'adresse du chargement :

    <adresse> lines <décalage> ...               les lignes du pointeur chargé, à ces décalages
    <adresse> ahead <décalage> ...               les lignes à cette distance derrière l'adresse du chargement (un tableau)
    <adresse> list <lien> <décalage> ...         et celles du nœud suivant (son pointeur est à <lien> octets dans ce nœud)
    <adresse> array <pas> <décalage> ...         et celles de l'entrée suivante, <pas> octets plus loin dans le tableau
    <adresse> rel <pas> <décalage> ...           idem pour un tableau de mots qui ne sont des pointeurs qu'une fois une
                                                 base ajoutée (relative() trouve la base)
    <adresse> via <pas> <champ> <décalage> ...   et ce que pointe le champ <champ> de l'entrée suivante
    <adresse> log <visites> <bits> <décalage> ... l'objet venu <visites> visites plus tard la dernière fois
    <adresse> logat <visites> <bits> <décalage> ... idem pour un chargement ordinaire, sur ses adresses
    <adresse> trail                              la ligne du chargement va dans la traîne de son thread, et un thread
                                                 auxiliaire sur un autre cœur demande ce qui l'a suivie la dernière fois
                                                 (couche C4, port 779 du base ; sdk/include/rex/trail.h de nfsmw-nx)
    <adresse> path2 <pas> <f1> <f2> <décalage> ... et plus loin : le pointeur en <f2> derrière celui en <f1>

Un décalage suivi d'un f (2032f) ne va que dans la L2. L'A57 a six tampons de remplissage pour sa L1, et un prefetch
qui les trouve pleins attend : sur dix lignes demandées d'un coup, les dernières ont pesé 3 % du thread principal de
Beautiful Katamari, un tiers de moins en allant dans la L2. Les lignes dont un objet a besoin d'abord vont donc dans
la L1, autant que les tampons en prennent, les autres dans la L2.

Les instructions s'écrivent dans le code généré juste après le chargement (pour un tableau, juste devant : le
chargement peut réécrire son propre index) ; les copies du code les ont donc aussi. Un prefetch est un indice : il ne
change aucun état du jeu et ne peut pas faillir. La lecture d'anticipation, elle, lit la mémoire une fois de plus que
le jeu, par une adresse devinée. Une valeur lue n'est donc suivie que là où un objet du jeu peut se trouver (alignée,
0xA0000000 à 0xFFCFFFFF), et sur la Switch sa lecture est une de celles que le gestionnaire d'exceptions connaît
(rex_pf_peek_ ; la table, lot I4, s'ouvre avec TORCHLIGHT_PF_PEEK) : si elle faillit, elle rend 0. Ailleurs `list` et
`via` ne lisent rien.

Une native écrite à la main prend la place de sa fonction, et une règle posée dedans ne s'exécuterait jamais : chaque
règle existe aussi en macro, REX_PF_SITE_<adresse>(pointeur), pour que la native la demande.

Un jeu sans fichier de règles ne reçoit rien. L'option CMake TORCHLIGHT_PREFETCH_AHEAD=OFF compile les instructions
hors du binaire. Lancé en tête de la chaîne de switch/build_switch.sh : les règles s'attachent à une adresse
d'instruction comptée en commentaires, donc avant toute passe qui en ajoute ou en retire ; idempotent (--restore).

D'après renut_nx_ultimate_base tools/prefetch_ahead.py (GPL-3.0, idées 174 à 177 et 203, 228).

  python3 switch/tools/prefetch_ahead.py [--gen DOSSIER] [--rules FICHIER] [--restore] [--check] [--retune]
"""
import argparse
import glob
import os
import re
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GEN = os.path.join(RACINE, 'switch', 'generated', 'default')
RULES = os.path.join(RACINE, 'switch', 'torchlight_prefetch_ahead.txt')

FUNC = re.compile(r'^DEFINE_REX_FUNC\w*\(sub_([0-9A-F]{8})\) \{')
NOTE = re.compile(r'^\t// [a-z][\w.]*(?: |$)')
LOAD = re.compile(r'^\t((?:ctx\.|l_|ll_)?r\d+)\.u64 = REX_LOAD(?P<d>_D)?_U32\((?P<args>.+)\);\s*$')
# N'importe quel chargement ordinaire, pour les règles qui n'ont besoin que de son adresse.
# Le chargement d'un vecteur (lvx, lvlx, lvrx, ...) : l'instruction devant lui qui calcule son adresse (couche C4).
VECTOR = re.compile(r'^\t// lv\w+ ')
VECTOR_EA = re.compile(r'^\t(?:ea|temp\.u32) = (?P<ea>.+);\s*$')
FROM = re.compile(r'^\t[^/]*\bREX_LOAD(?P<d>_D)?_[UF](?:8|16|32|64)(?:_R)?\((?P<args>[^()]+(?:\([^()]*\)[^()]*)*)\)')
OURS = re.compile(r'^\tREX_PF_(?:LINES|AHEAD|TRAIL|LIST|LOG|LOGAT|ARRAY|REL|VIA|PATH2|PATH3)\(.*\);\s*$')
MARQUE = '// --- torchlight : les lignes qu\'un pointeur chargé va demander (switch/tools/prefetch_ahead.py) ---\n'
FIN = '// --- fin des règles de prefetch ---\n'
CENSUS = '// --- torchlight : recensement des défauts'
BLOC = MARQUE + r'''#if defined(TORCHLIGHT_PREFETCH_AHEAD)
// Dans la L1 (pldl1keep), ou avec TORCHLIGHT_PREFETCH_AHEAD_L2 seulement dans la L2 (pldl2keep) : la L1 de l'A57
// (32 Ko, deux voies) garde ce qu'elle a, les chargements tombent alors dans la L2.
#if defined(TORCHLIGHT_MISS_CENSUS)      // le modèle des caches du recensement (src/cpu/miss_census.h)
void RexMissPrefetch(uint32_t ea);
void RexMissPrefetchFar(uint32_t ea);
#define REX_PF_ONE_(p) RexMissPrefetch((u32)(p))
#define REX_PF_TWO_(p) RexMissPrefetchFar((u32)(p))
#elif defined(TORCHLIGHT_PREFETCH_AHEAD_L2)
#define REX_PF_ONE_(h) __builtin_prefetch((h), 0, 2)
#else
#define REX_PF_ONE_(h) __builtin_prefetch((h), 0, 3)
#endif
#if !defined(REX_PF_TWO_)
#define REX_PF_TWO_(h) __builtin_prefetch((h), 0, 2)
#endif
// Un décalage, ou REX_PF_FAR + un décalage : la L2 seulement. Des constantes : il reste un prefetch par ligne.
#define REX_PF_FAR 0x1000000
// Toutes les lignes d'une cible avec un seul regard sur la vue où elle est (un décalage au delà de la fin d'une
// vue : un prefetch de rien, pas plus).
[[gnu::always_inline]] static inline void rex_pf_one_(const uint8_t* base, u32 p, const uint8_t* host, int off) {
  (void)base, (void)p, (void)host;
#if defined(TORCHLIGHT_MISS_CENSUS)
  off >= REX_PF_FAR / 2 ? REX_PF_TWO_(p + (u32)(off - REX_PF_FAR)) : REX_PF_ONE_(p + (u32)off);
#else
  if (off >= REX_PF_FAR / 2)
    REX_PF_TWO_(host + (off - REX_PF_FAR));
  else
    REX_PF_ONE_(host + off);
#endif
}
template <class... O>
[[gnu::always_inline]] static inline void rex_pf_lines_(const uint8_t* base, u32 p, O... off) {
  const uint8_t* const host = (const uint8_t*)REX_RAW_ADDR(p);
  (rex_pf_one_(base, p, host, off), ...);
}
// Où un objet du jeu peut se trouver : les vues physiques (la dernière finit à 0xFFD00000).
[[gnu::always_inline]] static inline bool rex_pf_object_(u32 p) { return p - 0xA0000000u < 0x5FD00000u && (p & 3u) == 0; }
// Un mot lu par une adresse devinée : 0 là où il ne peut pas être lu (le gestionnaire d'exceptions trouve la lecture
// dans sa table, lot I4).
[[gnu::always_inline]] static inline u32 rex_pf_peek_(const uint8_t* base, u32 ea) {
#if defined(__SWITCH__) && defined(__aarch64__) && defined(TORCHLIGHT_PF_PEEK) && !defined(TORCHLIGHT_MISS_CENSUS)
  u32 v;
  __asm__("1:\tldr %w0, %1\n\t.pushsection rex_spec_load, \"a\", %%progbits\n\t.balign 4\n\t.word 1b - .\n\t.popsection"
          : "=r"(v)
          : "m"(*(const u32*)REX_RAW_ADDR(ea)));
  return __builtin_bswap32(v);
#elif defined(TORCHLIGHT_PF_PEEK_PLAIN)  // les essais sur PC
  return __builtin_bswap32(*(const volatile u32*)REX_RAW_ADDR(ea));
#else
  (void)base, (void)ea;
  return 0;
#endif
}
// Une liste : les lignes du nœud suivant.
template <class... O>
[[gnu::always_inline]] static inline void rex_pf_list_(const uint8_t* base, u32 p, u32 link, O... off) {
  if (rex_pf_object_(p)) [[likely]] {
    const u32 q = rex_pf_peek_(base, p + link);
    rex_pf_lines_(base, q, off...);
  }
}
// Un tableau de pointeurs : l'entrée `step` octets après celle en ea, quand elle est sur la même page de 4 Ko (le jeu
// lit là aussi).
template <class... O>
[[gnu::always_inline]] static inline void rex_pf_array_(const uint8_t* base, u32 ea, u32 step, O... off) {
  if (((ea ^ (ea + step)) >> 12) == 0) [[likely]] {
#if defined(__SWITCH__) && defined(__aarch64__)
    const u32 q = rex_pf_peek_(base, ea + step);
#else
    const u32 q = __builtin_bswap32(*(const volatile u32*)REX_RAW_ADDR(ea + step));
#endif
    rex_pf_lines_(base, q, off...);
  }
}
// pgr4-nx : idem pour un tableau de mots qui ne sont des pointeurs qu'une fois une base ajoutée (des décalages dans
// un bloc, des places dans une table) : la base est dans un registre quand le jeu charge un tel mot.
template <class... O>
[[gnu::always_inline]] static inline void rex_pf_rel_(const uint8_t* base, u32 ea, u32 from, int shift, u32 step, O... off) {
  if (((ea ^ (ea + step)) >> 12) == 0) [[likely]] {
#if defined(__SWITCH__) && defined(__aarch64__)
    const u32 q = rex_pf_peek_(base, ea + step);
#else
    const u32 q = __builtin_bswap32(*(const volatile u32*)REX_RAW_ADDR(ea + step));
#endif
    rex_pf_lines_(base, from + (q << shift), off...);
  }
}
// Le pointeur du champ `field` de la même entrée, suivi aussi.
template <class... O>
[[gnu::always_inline]] static inline void rex_pf_via_(const uint8_t* base, u32 ea, u32 step, u32 field, O... off) {
  if (((ea ^ (ea + step)) >> 12) == 0) [[likely]] {
    rex_pf_list_(base, rex_pf_peek_(base, ea + step), field, off...);
  }
}
// Et plus loin : la ligne de chaque pointeur a été demandée par une règle d'un pas de moins.
template <class... O>
[[gnu::always_inline]] static inline void rex_pf_path2_(const uint8_t* base, u32 ea, u32 step, u32 f1, u32 f2, O... off) {
  if (((ea ^ (ea + step)) >> 12) == 0) [[likely]] {
    const u32 q = rex_pf_peek_(base, ea + step);
    if (rex_pf_object_(q)) [[likely]] rex_pf_list_(base, rex_pf_peek_(base, q + f1), f2, off...);
  }
}
template <class... O>
[[gnu::always_inline]] static inline void rex_pf_path3_(const uint8_t* base, u32 ea, u32 step, u32 f1, u32 f2, u32 f3, O... off) {
  if (((ea ^ (ea + step)) >> 12) == 0) [[likely]] {
    const u32 q = rex_pf_peek_(base, ea + step);
    if (!rex_pf_object_(q)) [[unlikely]] return;
    const u32 p = rex_pf_peek_(base, q + f1);
    if (rex_pf_object_(p)) [[likely]] rex_pf_list_(base, rex_pf_peek_(base, p + f2), f3, off...);
  }
}
// Aucun pas fixe ne mène à l'objet suivant, mais un jeu fait presque la même chose d'une image à l'autre : les
// pointeurs sont écrits dans l'ordre des visites, et ce qui se trouve quelques visites plus loin là où les mêmes
// pointeurs sont venus la dernière fois est ce qu'il faut demander. Un log par règle, pour toutes les copies du code ;
// les threads peuvent s'y mêler : des mots entiers, et chaque place masquée à chaque usage.
template <int BITS>
struct alignas(64) RexPfLog {
  u32 w = 0, r = 0;             // où va le prochain pointeur, et où en est celui-ci dans le dernier tour
  u32 missed = 0xFFFFFFF0u;     // la dernière visite dont le pointeur n'était pas là
  alignas(64) u32 at[1u << BITS]{};
  u32 found[1u << (BITS - 3)]{};  // par le hachage d'un pointeur : où il se trouve, d'un huitième
};
// Pas le pointeur venu ici la dernière fois (un parti : regarder quelques places plus loin ; un nouveau : rester ;
// perdu deux fois de suite : là où l'index l'a), ou une visite sur huit, pour l'index. La place derrière le pointeur,
// ou celle où il était.
template <int BITS>
[[gnu::noinline]] inline u32 rex_pf_seek_(RexPfLog<BITS>& t, u32 p, u32 w, u32 r, bool same) {
  constexpr u32 M = (1u << BITS) - 1;
  const u32 h = (p * 0x9E3779B1u) >> (35 - BITS);
  if (same) {
    ++r;
  } else {
    u32 d = 1;
    while (d < 8 && !(w - r > d && t.at[(r + d) & M] == p)) ++d;
    if (d < 8) {
      r += d + 1;
    } else {
      const u32 c = t.found[h];
      if (w - t.missed == 1 && w - c - 1 < M - 8 && t.at[c & M] == p) r = c + 1;
      t.missed = w;
    }
    if (w - r > M - 8) r = w - M / 2;   // écrasé depuis
  }
  if (!(w & 7)) t.found[h] = w;
  return r;
}
template <int VISITS, int BITS, class... O>
[[gnu::always_inline]] static inline void rex_pf_log_(const uint8_t* base, RexPfLog<BITS>& t, u32 p, O... off) {
  static_assert(VISITS >= 1 && VISITS <= 16 && BITS >= 6 && BITS <= 16);
  constexpr u32 M = (1u << BITS) - 1;
  const u32 w = t.w;
  u32 r = t.r;
  const bool same = t.at[r & M] == p;
  if (same && (w & 7)) [[likely]]
    ++r;
  else
    r = rex_pf_seek_<BITS>(t, p, w, r, same);
  t.at[w & M] = p;
  t.w = w + 1;
  t.r = r;
  const u32 q = t.at[(r + VISITS - 1) & M];
  rex_pf_lines_(base, q, off...);
}
// Le deuxième argument, l'adresse de la règle, ne sert qu'à --retune.
#define REX_PF_LINES(p, site, ...) rex_pf_lines_(base, (p), __VA_ARGS__)
#define REX_PF_AHEAD(ea, site, ...) rex_pf_lines_(base, (u32)(ea), __VA_ARGS__)
#define REX_PF_LIST(p, site, link, ...) rex_pf_list_(base, (p), (link), __VA_ARGS__)
#define REX_PF_LOG(p, site, visits, bits, ...) rex_pf_log_<visits, bits>(base, rex_pf_log_##site, (p), __VA_ARGS__)
#define REX_PF_LOGAT(ea, site, visits, bits, ...) rex_pf_log_<visits, bits>(base, rex_pf_log_##site, (u32)(ea), __VA_ARGS__)
#define REX_PF_ARRAY(ea, site, step, ...) rex_pf_array_(base, (u32)(ea), (u32)(step), __VA_ARGS__)
#define REX_PF_REL(ea, from, shift, site, step, ...) rex_pf_rel_(base, (u32)(ea), (u32)(from), (shift), (u32)(step), __VA_ARGS__)
#define REX_PF_VIA(ea, site, step, field, ...) rex_pf_via_(base, (u32)(ea), (u32)(step), (field), __VA_ARGS__)
#define REX_PF_PATH2(ea, site, step, f1, f2, ...) rex_pf_path2_(base, (u32)(ea), (u32)(step), (f1), (f2), __VA_ARGS__)
#define REX_PF_PATH3(ea, site, step, f1, f2, f3, ...) rex_pf_path3_(base, (u32)(ea), (u32)(step), (f1), (f2), (f3), __VA_ARGS__)
// Couche C4 (port 779 du base) : une entrée de la traîne du thread (rex/trail.h), six instructions que rien n'attend. En
// assembleur : le compilateur n'a pas à croire qu'elle écrit la mémoire du jeu ou ses registres. L'anneau est aligné sur
// sa taille : les bits bas du pointeur bouclent.
[[gnu::always_inline]] static inline void rex_pf_trail_([[maybe_unused]] PPCContext& c, [[maybe_unused]] u32 entry) {
#if defined(__SWITCH__) && defined(__aarch64__)
  uint64_t p, q;
  __asm__ __volatile__("ldr %0, [%2, %3]\n\tcbz %0, 1f\n\tstr %w4, [%0]\n\tadd %1, %0, #4\n\tbfi %0, %1, #0, #19\n\tstr %0, [%2, %3]\n1:"
                       : "=&r"(p), "=&r"(q)
                       : "r"(&c), "i"(__builtin_offsetof(PPCContext, trail)), "r"(entry));
#else
  (void)entry;
#endif
}
#define REX_PF_TRAIL(ea, site, ...) rex_pf_trail_(ctx, (u32)(ea) >> 6)
#else
#define REX_PF_TRAIL(ea, site, ...) ((void)0)
#define REX_PF_PATH2(ea, site, step, f1, f2, ...) ((void)0)
#define REX_PF_PATH3(ea, site, step, f1, f2, f3, ...) ((void)0)
#define REX_PF_LINES(p, site, ...) ((void)0)
#define REX_PF_AHEAD(ea, site, ...) ((void)0)
#define REX_PF_LIST(p, site, link, ...) ((void)0)
#define REX_PF_LOG(p, site, visits, bits, ...) ((void)0)
#define REX_PF_LOGAT(ea, site, visits, bits, ...) ((void)0)
#define REX_PF_ARRAY(ea, site, step, ...) ((void)0)
#define REX_PF_REL(ea, from, shift, site, step, ...) ((void)0)
#define REX_PF_VIA(ea, site, step, field, ...) ((void)0)
#endif
''' + FIN


def spell(x):
    """Un nombre d'une règle tel que le code généré l'écrit : un décalage tel quel, un vers la L2 (un tuple) avec
    REX_PF_FAR."""
    return 'REX_PF_FAR %s %d' % ('-' if x[0] < 0 else '+', abs(x[0])) if isinstance(x, tuple) else str(x)


def plain(x):
    """Le même nombre tel que le fichier de règles l'écrit."""
    return '%df' % x[0] if isinstance(x, tuple) else str(x)


def number(x, far):
    if x.endswith('f') and not x.startswith('0x'):
        assert far
        return (int(x[:-1], 0),)
    return int(x, 0)


IN_FRONT = ('ahead', 'trail', 'logat', 'array', 'rel', 'via', 'path2', 'path3')


def load_rules(path):
    rules = {}
    for n, raw in enumerate(open(path, encoding='utf-8'), 1):
        q = raw.split('#')[0].split()
        if not q:
            continue
        try:
            at, kind = int(q[0], 16), q[1]
            own = {'lines': 0, 'ahead': 0, 'trail': -1, 'list': 1, 'log': 2, 'logat': 2, 'array': 1, 'rel': 1, 'via': 2, 'path2': 3, 'path3': 4}[kind]      # les nombres devant les décalages
            num = [number(x, k >= own) for k, x in enumerate(q[2:])]
            assert len(num) > own
            assert not kind.startswith('log') or 1 <= num[0] <= 16 and 6 <= num[1] <= 16
            assert not kind.startswith('log') or not any(k.startswith('log') for k, _ in rules.get(at, ()))     # un log par adresse
            assert all(-65536 < (x[0] if isinstance(x, tuple) else x) < 65536 for x in num)
        except (ValueError, IndexError, KeyError, AssertionError):
            sys.exit(f'prefetch_ahead : {os.path.basename(path)}:{n} : pas une règle : {raw.strip()}')
        rules.setdefault(at, []).append((kind, num))
    return rules


def block(rules):
    """Le texte de l'en-tête précompilé : les macros, et celle de chaque règle pour les natives écrites à la main (la
    première règle d'une adresse qui prend le pointeur chargé ; celle d'un tableau a besoin de l'adresse d'où il a
    été chargé)."""
    sites = []
    for at in sorted(rules):
        for kind, num in rules[at]:
            if kind.startswith('log'):
                sites.append('inline constinit RexPfLog<%d> rex_pf_log_0x%08Xu;\n' % (num[1], at))
    if sites:
        sites = ['#if defined(TORCHLIGHT_PREFETCH_AHEAD)\n'] + sites + ['#endif\n']
    if any(kind == 'trail' for l in rules.values() for kind, _ in l):      # (l'application le dit au thread auxiliaire : rex::trail::GameWrites)
        sites += ['#if defined(TORCHLIGHT_PREFETCH_AHEAD)\n', '#define REX_PF_HAS_TRAIL 1\n',
                  '#include <rex/trail.h>\n',
                  '// le code du jeu écrit la traîne : le thread auxiliaire vaut d\'être créé (une fois, avant tout thread du jeu)\n',
                  'inline const bool rex_pf_game_writes_trail_ = (rex::trail::GameWrites(), true);\n', '#endif\n']
    for at in sorted(rules):
        for kind, num in rules[at]:
            if kind not in IN_FRONT:
                sites.append('#define REX_PF_SITE_%08X(p) REX_PF_%s((p), 0x%08Xu, %s)\n' % (at, kind.upper(), at, ', '.join(map(spell, num))))
                break
    return BLOC[:-len(FIN)] + ''.join(sites) + FIN


def write_pch(gen, text, check=False):
    """Le bloc de l'en-tête précompilé remplacé par text ('' l'enlève). Le bloc du census (switch/tools/miss_census.py,
    ajouté en dernier) reste derrière : ses macros REX_RAW_ADDR comptent, et un prefetch ne doit pas compter deux fois
    (l'adresse de l'hôte, ici, ne se compte donc pas)."""
    pch = glob.glob(os.path.join(gen, '*_pch.h'))[0]
    old = new = open(pch, encoding='utf-8', newline='').read()
    if MARQUE in new:
        i = new.index(MARQUE)
        tail = new[new.index(FIN, i) + len(FIN):]
        new = new[:i] + text + tail     # à sa place : ce que les étapes suivantes ont ajouté reste derrière
    elif text:
        j = new.find(CENSUS)
        new = new[:j] + text + new[j:] if j >= 0 else new.rstrip('\n') + '\n' + text
    if new != old and not check:
        open(pch, 'w', encoding='utf-8', newline='').write(new)


INSN = re.compile(r'^\t// ([a-z][\w.]*)(?: (.*))?$')
THROUGH = re.compile(r'[rfv]\d+,(-?\d+)\((r\d+)\)$')
SUM = re.compile(r'\.[us]64 = (\S+)\.[us]64 \+ (\S+)\.[us]64;')
MOVES = re.compile(r'(?:l|st)\w*ux?$')     # un accès qui réécrit son registre de base (lwzu, stwu, lbzux)


def written(op, args):
    """Les registres qu'une instruction écrit."""
    out, w = [], args.split(',')
    if not op.startswith(('st', 'cmp', 'mt')):
        out.append(w[0])
    if MOVES.match(op):
        m = re.search(r'\((r\d+)\)$', args)
        out.append(m.group(1) if m else w[1] if len(w) > 1 else '')
    return out


def relative(lines):
    """pgr4-nx : les mots de 32 bits qui deviennent une adresse quand un registre s'y ajoute, dans la même portion
    droite : lwz rI,.. ; (rlwinm rI,rI,s,0,31-s ;) add rX,rB,rI ; un accès d(rX). {l'adresse du mot : (l'adresse de
    l'accès, d, s, rB tel que le C++ l'écrit)}. rB n'est pas réécrit du chargement du mot à la somme, par une
    instruction ni sous ce nom dans le C++ (une passe a pu le renommer), donc sa valeur au chargement est celle qui
    s'ajoute."""
    out, func, k, seen = {}, None, 0, []
    for n, l in enumerate(lines):
        m = FUNC.match(l)
        if m:
            func, k, seen = int(m.group(1), 16), 0, []
            continue
        if l.startswith('loc_'):
            seen = []
            continue
        m = INSN.match(l) if func is not None else None
        if not m:
            continue
        seen = seen[-13:] + [(func + 4 * k, m.group(1), m.group(2) or '', n)]
        k += 1
        use, op, args, _ = seen[-1]
        if op[0] == 'b':
            seen = []
            continue
        m = THROUGH.match(args) if re.match(r'l(?:wz|bz|hz|ha|fs|fd|d)$|st(?:w|b|h|fs|fd|d)$', op) else None
        if not m:
            continue
        made = [j for j in range(len(seen) - 1) if m.group(2) in written(seen[j][1], seen[j][2])]
        if not made or seen[made[-1]][1] != 'add':
            continue
        j = made[-1]
        pair = seen[j][2].split(',')[1:]
        spelled = SUM.search(lines[seen[j][3] + 1]) if seen[j][3] + 1 < len(lines) else None
        if not spelled:
            continue
        for word, plus in ((0, 1), (1, 0)):
            r, shift = pair[word], 0
            for at, op, args, line in reversed(seen[:j]):
                to = written(op, args)
                if pair[plus] in to:
                    break
                if r not in to:
                    continue
                q = re.match(r'r\d+,(r\d+),(\d+),0,(\d+)$', args) if op == 'rlwinm' else None
                if q and not shift and int(q.group(2)) + int(q.group(3)) == 31:
                    r, shift = q.group(1), int(q.group(2))
                    continue
                own = re.compile(r'(?<![\w.])' + re.escape(spelled.group(plus + 1)) + r'\.\w+ = ')
                if op == 'lwz' and not any(own.search(x) for x in lines[line:seen[j][3] + 1]):
                    out.setdefault(at, (use, int(m.group(1)), shift, spelled.group(plus + 1)))
                break
    return out


def relative_file(raw, number, path):
    """Les mots du code qui reçoivent une base, pour --rel du rejeu ; number : le site d'une adresse invitée dans un
    enregistrement. Leurs adresses ; aucun fichier s'il n'y en a pas."""
    words = {}
    for f in sorted(glob.glob(os.path.join(raw, '*_recomp.*.cpp'))):
        words.update(relative(open(f, encoding='utf-8').read().split('\n')))
    words = {x: v for x, v in words.items() if x in number and v[0] in number}
    if words:
        with open(path, 'w') as f:
            f.writelines('%d %d %d %d\n' % (number[x], number[v[0]], v[1], v[2]) for x, v in sorted(words.items()))
    return set(words)


def statement(kind, num, reg, ea, at, plus=None):
    n = ', '.join(spell(x) for x in num) or '0'
    if kind == 'rel':
        return f'\tREX_PF_REL({ea}, {plus[3]}.u32, {plus[2]}, 0x{at:08X}u, {n});'
    if kind == 'lines':
        return f'\tREX_PF_LINES({reg}.u32, 0x{at:08X}u, {n});'
    if kind in ('list', 'log'):
        return f'\tREX_PF_{kind.upper()}({reg}.u32, 0x{at:08X}u, {n});'
    return f'\tREX_PF_{kind.upper()}({ea}, 0x{at:08X}u, {n});'


def one(text, rules, done, off):
    out, func, k, note = [], None, 0, 0
    sums = {} if off or not any(kind == 'rel' for l in rules.values() for kind, _ in l) else relative([l for l in text.split('\n') if not OURS.match(l)])
    for l in text.split('\n'):
        if OURS.match(l):
            continue
        m = FUNC.match(l)
        if m:
            func, k = int(m.group(1), 16), 0
        elif func is not None and NOTE.match(l):
            k, note = k + 1, len(out)
        out.append(l)
        if func is None or off:
            continue
        at = func + 4 * (k - 1)
        if at in rules and at not in done:
            if all(kind in ('ahead', 'trail', 'logat') for kind, _ in rules[at]):
                m, reg = FROM.match(l), ''
            else:
                m = LOAD.match(l)
                reg = m.group(1) if m else ''
            if not m and all(kind == 'trail' for kind, _ in rules[at]) and len(out) == note + 2 and VECTOR.match(out[note]):
                # devant toute l'instruction : les étapes qui joignent ces chargements cherchent ses lignes côte à côte
                m = VECTOR_EA.match(l)
                if m:
                    out.insert(note, statement('trail', [], '', m.group('ea'), at))
                    done.add(at)
                continue
            if not m:
                continue
            args = m.group('args')
            ea = args
            if m.group('d'):
                a, _, d = args.rpartition(', ')
                ea = f'{a} + {d}'
            if any(kind == 'rel' for kind, _ in rules[at]) and at not in sums:
                continue        # pas de somme là dans ce code : nommée à la fin, comme une règle sans chargement
            # (ceux de devant d'abord : après un de derrière, « la dernière ligne » n'est plus le chargement)
            for kind, num in sorted(rules[at], key=lambda r: r[0] not in IN_FRONT):
                new = statement(kind, num, reg, ea, at, sums.get(at))
                if kind in IN_FRONT:     # devant le chargement, qui peut réécrire son propre index (lwzx r9,r9,r11)
                    out.insert(len(out) - 1, new)
                else:
                    out.append(new)
            done.add(at)
    return '\n'.join(out)


TUNE = re.compile(r'^(\t*REX_PF_(LINES|AHEAD|TRAIL|LIST|LOG|LOGAT|ARRAY|REL|VIA|PATH2|PATH3)\(.*?, 0x([0-9A-F]{8})u, )[^()]*\);\s*$')


def retune(gen, rules):
    """Les nombres des règles changés dans du code déjà traité (les copies aussi) : les instructions d'une règle
    prennent ses nouveaux décalages, ou s'en vont quand la règle n'est plus là. Une adresse nouvelle demande toute la
    chaîne de switch/build_switch.sh."""
    seen, changed = set(), 0
    for path in sorted(glob.glob(os.path.join(gen, '*_recomp.*.cpp'))) + sorted(glob.glob(os.path.join(gen, 'hot', 'n_*.h'))):
        old = open(path, encoding='utf-8', newline='').read()
        if 'REX_PF_' not in old:
            continue
        out = []
        for l in old.split('\n'):
            m = TUNE.match(l)
            if m:
                at = int(m.group(3), 16)
                seen.add(at)
                num = [n for k, n in rules.get(at, ()) if k.upper() == m.group(2)]
                if not num:
                    continue
                l = m.group(1) + (', '.join(map(spell, num[0])) or '0') + ');'
            out.append(l)
        new = '\n'.join(out)
        if new != old:
            open(path, 'w', encoding='utf-8', newline='').write(new)
            changed += 1
    write_pch(gen, block(rules))
    more = sorted(set(rules) - seen)
    print('prefetch_ahead : les instructions de %d règles posées dans %d fichiers%s'
          % (len(set(rules) & seen), changed, ' ; pas encore là (relancer build_switch.sh) : ' + ', '.join('%08X' % x for x in more) if more else ''))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--gen', default=GEN)
    ap.add_argument('--rules', default=RULES)
    ap.add_argument('--restore', action='store_true', help="retirer les règles du code généré")
    ap.add_argument('--check', action='store_true', help="dire ce qui changerait, sans écrire")
    ap.add_argument('--retune', action='store_true', help="changer les nombres des règles dans du code déjà traité")
    a = ap.parse_args()
    if a.retune:
        return retune(a.gen, load_rules(a.rules))
    off = a.restore or os.environ.get('TORCHLIGHT_PREFETCH_AHEAD', '1') == '0' or not os.path.isfile(a.rules)
    rules, done = {} if off else load_rules(a.rules), set()
    for path in sorted(glob.glob(os.path.join(a.gen, '*_recomp.*.cpp'))):
        old = open(path, encoding='utf-8', newline='').read()
        if off and 'REX_PF_' not in old:
            continue
        new = one(old, rules, done, off)
        if new != old and not a.check:
            open(path, 'w', encoding='utf-8', newline='').write(new)
    write_pch(a.gen, '' if a.restore else block(rules), a.check)
    gone = sorted(set(rules) - done)
    if gone:
        print('prefetch_ahead : pas de chargement 32 bits à ' + ', '.join('%08X' % x for x in gone))
    print('prefetch_ahead : %s' % ('retirées' if a.restore else 'aucune règle' if off else '%d règles dans' % len(done)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
