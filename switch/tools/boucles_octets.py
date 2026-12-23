#!/usr/bin/env python3
"""Couche C6 (2026-12-16) : les boucles d'octets que le compilateur du 360 écrit en place (strcmp, strlen, memcmp, copies,
strcpy), huit octets à la fois. D'après tools/byte_loops.py et sdk/include/rex/ppc/byte_loops.h de renut_nx_ultimate_base
(idées 181 à 185 et 222, GPL-3.0), adaptés aux formes de Torchlight (REX_LOAD_U8(p.u32 + 0), REX_STORE_U8(d.u32 + 0, v.u8),
la reconnaissance de switch/tools/census_formes.py) ; sans les appels « silencieux » en assembleur du base (idée 233).

Devant une telle boucle va une ligne (REX_SKIP_*) : elle passe les octets que la boucle passerait sans sortir, huit à la
fois, et s'arrête devant son dernier tour (l'octet qui diffère, le zéro, le dernier du compte), que la boucle fait
elle-même. Les registres, les champs de condition et la sortie sont donc son propre travail : exact. Rien n'est lu au-delà
d'une page de 4 Ko que la boucle n'atteindrait pas (un groupe de huit qui la traverserait arrête le saut).

Reconnue par ce que font les instructions, dans l'ordre que le compilateur a choisi, registres vérifiés : chaque pointeur
avance d'un par tour et rien d'autre ne l'écrit, la boucle a une seule étiquette, aucun appel, aucun autre accès mémoire.
Lancée après les couches C2/C3 de build_switch.sh (sur le texte final) ; idempotente (--restaurer). Les macros vont dans
l'en-tête précompilé (pas d'en-tête du SDK). TORCHLIGHT_BOUCLES_OCTETS_OFF (compilation) : les macros ne font rien.

  python3 switch/tools/boucles_octets.py [--gen DOSSIER] [--restaurer] [--verifier]
"""
import argparse
import collections
import glob
import os
import re
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GEN = os.path.join(RACINE, 'switch', 'generated', 'default')

G = r'(?:(?:ctx\.|l_|ll_|m_)?r\d+)'
LOADB = re.compile(r'^(%s)\.u64 = REX_LOAD_U8\((%s)\.u32 \+ 0\);$' % (G, G))
STEP = re.compile(r'^(%s)\.s64 = (%s)\.s64 \+ (-?1);$' % (G, G))
CMP = re.compile(r'^((?:ctx\.)?cr\d)\.compare<(u?int32_t)>\((%s)\.[su]32, (?:(0)|(%s)\.[su]32), xer\);$' % (G, G))
SUB = re.compile(r'^(%s)\.u64 = (%s)\.u64 - (%s)\.u64;$' % (G, G, G))
IF = re.compile(r'^if \((!?)((?:ctx\.)?cr\d)\.eq\) goto (\w+);$')
CTR = re.compile(r'^--((?:ctx\.)?ctr)\.u64;$')
IFCTR = re.compile(r'^if \(((?:ctx\.)?ctr)\.u32 != 0\) goto (\w+);$')
STOREB = re.compile(r'^REX_STORE_U8\((%s)\.u32 \+ 0, (%s)\.u8\);$' % (G, G))
LABEL = re.compile(r'^(loc_[0-9A-F]{8}):')
IGNORE = re.compile(r'^(?://.*|)$')
OURS = re.compile(r'^\tREX_SKIP_(?:STRCMP|STRLEN|MEMCMP|COPY|STRCPY)\(.*\);\s*$')
MARQUE = "// torchlight C6 : boucles d'octets huit à la fois (switch/tools/boucles_octets.py, idées 181-185/222 du base)\n"
FIN = '// (fin de switch/tools/boucles_octets.py)\n'
MACROS = MARQUE + r'''#include <bit>
#include <cstring>
namespace torchlight::octets {
[[gnu::always_inline]] inline const uint8_t* Hote(const uint8_t* base, uint32_t ea) { return base + ea + REX_PHYS_HOST_OFFSET(ea); }
[[gnu::always_inline]] inline uint64_t Huit(const uint8_t* base, uint32_t ea) {  // le premier octet invité en bas
  uint64_t v;
  std::memcpy(&v, Hote(base, ea), 8);
  return v;
}
[[gnu::always_inline]] inline bool SurLaPage(uint32_t ea) { return (ea & 0xFFFu) <= 0xFF8u; }
// le bit 7 du premier octet nul (et rien en dessous)
[[gnu::always_inline]] inline uint64_t Zeros(uint64_t v) { return (v - 0x0101010101010101ull) & ~v & 0x8080808080808080ull; }
// strcmp : les tours avant celui qui trouve un zéro en a ou un octet différent (base, idée 222 : les huit premiers en place,
// la suite dans une fonction partagée).
[[gnu::noinline]] inline uint32_t TexteEgalSuite(const uint8_t* base, uint32_t a, uint32_t b) {
  uint32_t n = 0;
  while (SurLaPage(a + n) && SurLaPage(b + n)) {
    const uint64_t x = Huit(base, a + n);
    const uint64_t stop = (x ^ Huit(base, b + n)) | Zeros(x);
    if (stop) return n + (uint32_t(std::countr_zero(stop)) >> 3);
    n += 8;
  }
  return n;
}
[[gnu::always_inline]] inline uint32_t TexteEgal(const uint8_t* base, uint32_t a, uint32_t b) {
  if (__builtin_expect(SurLaPage(a) & SurLaPage(b), 1)) {
    const uint64_t x = Huit(base, a);
    const uint64_t stop = (x ^ Huit(base, b)) | Zeros(x);
    if (__builtin_expect(stop != 0, 1)) return uint32_t(std::countr_zero(stop)) >> 3;
    return 8 + TexteEgalSuite(base, a + 8, b + 8);
  }
  return 0;
}
// strlen : les tours avant celui qui trouve le zéro.
[[gnu::noinline]] inline uint32_t Texte(const uint8_t* base, uint32_t a) {
  uint32_t n = 0;
  while (SurLaPage(a + n)) {
    const uint64_t stop = Zeros(Huit(base, a + n));
    if (stop) return n + (uint32_t(std::countr_zero(stop)) >> 3);
    n += 8;
  }
  return n;
}
// memcmp : les tours avant celui qui trouve un octet différent, ou le dernier de `reste` (0 : 2^32 tours, laissé tel quel).
[[gnu::noinline]] inline uint32_t OctetsEgaux(const uint8_t* base, uint32_t a, uint32_t b, uint32_t reste) {
  if (reste == 0) return 0;
  const uint32_t most = reste - 1;
  uint32_t n = 0;
  while (n < most && SurLaPage(a + n) && SurLaPage(b + n)) {
    const uint64_t stop = Huit(base, a + n) ^ Huit(base, b + n);
    n += stop ? uint32_t(std::countr_zero(stop)) >> 3 : 8u;
    if (stop) break;
  }
  return n < most ? n : most;
}
// copies : combien des `most` octets suivants un magasin de 8, 4, 2 ou 1 peut prendre ; 0 : la boucle continue seule (la
// destination à moins de huit octets après la source, où la boucle répète ce qu'elle vient d'écrire ; ou une fin de page).
[[gnu::always_inline]] inline uint32_t PasCopie(uint32_t d, uint32_t s, uint32_t most) {
  if (most == 0 || d - s < 8u || !SurLaPage(d) || !SurLaPage(s)) return 0;
  return most >= 8 ? 8 : most >= 4 ? 4 : most >= 2 ? 2 : 1;
}
// strcpy : les octets avant le zéro parmi les huit en s (8 : aucun).
[[gnu::always_inline]] inline uint32_t PasTexte(const uint8_t* base, uint32_t d, uint32_t s) {
  if (d - s < 8u || !SurLaPage(d) || !SurLaPage(s)) return 0;
  const uint64_t stop = Zeros(Huit(base, s));
  return stop ? uint32_t(std::countr_zero(stop)) >> 3 : 8u;
}
}  // namespace torchlight::octets
#if defined(TORCHLIGHT_BOUCLES_OCTETS_OFF)
#define REX_SKIP_STRCMP(A, B, CR) ((void)0)
#define REX_SKIP_STRLEN(A) ((void)0)
#define REX_SKIP_MEMCMP(A, B, P, END, CR, T) ((void)0)
#define REX_SKIP_COPY(D, S, LEFT) ((void)0)
#define REX_SKIP_STRCPY(D, S) ((void)0)
#else
// CR : le champ que la fin de la boucle pose et que sa sortie du milieu ne pose pas (il tient la réponse du dernier tour
// entier : égal, ou pas encore au bout).
#define REX_SKIP_STRCMP(A, B, CR)                                                        \
  do {                                                                                   \
    const uint32_t rex_n_ = torchlight::octets::TexteEgal(base, (A).u32, (B).u32);       \
    if (rex_n_) {                                                                        \
      (A).s64 += rex_n_;                                                                 \
      (B).s64 += rex_n_;                                                                 \
      (CR).compare<int32_t>(0, 0, xer);                                                  \
    }                                                                                    \
  } while (0)
#define REX_SKIP_STRLEN(A)                                                 \
  do {                                                                     \
    (A).s64 += torchlight::octets::Texte(base, (A).u32);                   \
  } while (0)
#define REX_SKIP_MEMCMP(A, B, P, END, CR, T)                                                               \
  do {                                                                                                     \
    const uint32_t rex_n_ = torchlight::octets::OctetsEgaux(base, (A).u32, (B).u32, (END).u32 - (P).u32);  \
    if (rex_n_) {                                                                                          \
      (A).s64 += rex_n_;                                                                                   \
      (B).s64 += rex_n_;                                                                                   \
      (CR).compare<T>(T((P).u32), T((END).u32), xer);                                                      \
    }                                                                                                      \
  } while (0)
#define REX_SKIP_MAGASIN_(D, S, N)                                                       \
  {                                                                                      \
    if ((N) == 8) REX_STORE_U64((D).u32 + 0, REX_LOAD_U64((S).u32 + 0));                 \
    else if ((N) == 4) REX_STORE_U32((D).u32 + 0, REX_LOAD_U32((S).u32 + 0));            \
    else if ((N) == 2) REX_STORE_U16((D).u32 + 0, REX_LOAD_U16((S).u32 + 0));            \
    else REX_STORE_U8((D).u32 + 0, REX_LOAD_U8((S).u32 + 0));                            \
    (S).s64 += (N);                                                                      \
    (D).s64 += (N);                                                                      \
  }
#define REX_SKIP_COPY(D, S, LEFT)                                                                                     \
  while (const uint32_t rex_n_ = torchlight::octets::PasCopie((D).u32, (S).u32, (LEFT).u32 - ((LEFT).u32 != 0))) {  \
    REX_SKIP_MAGASIN_(D, S, rex_n_)                                                                                   \
    (LEFT).u64 -= rex_n_;                                                                                             \
  }
#define REX_SKIP_STRCPY(D, S)                                                                \
  for (uint32_t rex_t_ = 8; rex_t_ == 8;) {                                                  \
    rex_t_ = torchlight::octets::PasTexte(base, (D).u32, (S).u32);                           \
    for (uint32_t rex_m_ = rex_t_; rex_m_;) {                                                \
      const uint32_t rex_n_ = rex_m_ >= 8 ? 8 : rex_m_ >= 4 ? 4 : rex_m_ >= 2 ? 2 : 1;       \
      REX_SKIP_MAGASIN_(D, S, rex_n_)                                                        \
      rex_m_ -= rex_n_;                                                                      \
    }                                                                                        \
  }
#endif
''' + FIN


def reconnaitre(label, corps):
    """La ligne à mettre devant une boucle de ces instructions (de son étiquette à son goto arrière), ou None. La logique
    est celle de recognise() du base (tools/byte_loops.py), avec les formes de Torchlight."""
    ops = []
    for t in corps:
        t = re.sub(r'\s*//.*$', '', t).strip()
        if IGNORE.match(t):
            continue
        for nom, p in (('load', LOADB), ('step', STEP), ('cmp', CMP), ('sub', SUB), ('if', IF), ('ctr', CTR),
                       ('ifctr', IFCTR), ('store', STOREB)):
            m = p.match(t)
            if m:
                ops.append((nom,) + m.groups())
                break
        else:
            return None
    kinds = [o[0] for o in ops]
    n = collections.Counter(kinds)
    steps = {o[1]: (int(o[3]), k) for k, o in enumerate(ops) if o[0] == 'step' and o[1] == o[2]}
    if len(steps) != n['step'] or not ops or kinds[-1] not in ('if', 'ifctr') or ops[-1][-1] != label:
        return None
    loads = [(o[1], o[2], k) for k, o in enumerate(ops) if o[0] == 'load']
    written = [o[1] for o in ops if o[0] in ('load', 'step', 'sub')]
    if len(written) != len(set(written)):     # un registre écrit deux fois : seulement la différence sur un de ses opérandes
        twice = [r for r, c in collections.Counter(written).items() if c > 1]
        subs = [o for o in ops if o[0] == 'sub']
        if not (len(subs) == 1 and twice == [subs[0][1]] and written.count(subs[0][1]) == 2 and subs[0][1] in subs[0][2:]):
            return None
    pointers = {p for _, p, _ in loads}
    values = {v for v, _, _ in loads}
    if pointers & values or any(steps.get(p, (0, 0))[0] != 1 for p in pointers):
        return None
    if any(k > steps[p][1] for _, p, k in loads):      # chaque octet est lu avant que son pointeur avance
        return None
    at = {}
    for k, o in enumerate(ops):
        at.setdefault(o[0], []).append(k)
    last = len(ops) - 1
    if len(loads) == 2 and n['sub'] == 1 and not n['store'] and kinds[last] == 'if':
        (a, pa, _), (b, pb, _) = loads
        sub = ops[at['sub'][0]]
        if pa == pb or set(sub[2:4]) != {a, b} or at['sub'][0] < max(k for _, _, k in loads) or len(steps) != 2 or len(at['if']) != 2:
            return None
        diff, out = sub[1], ops[at['if'][0]]
        if out[3] == label or at['sub'][0] > at['if'][0] or min(steps[pa][1], steps[pb][1]) < at['if'][0]:
            return None
        cmps = [(k, ops[k]) for k in at.get('cmp', ())]
        if len(cmps) != 2 or cmps[0][0] > at['if'][0] or cmps[1][0] < at['if'][0]:
            return None
        (k1, c1), (k2, c2) = cmps
        back = ops[last]
        if c1[1] != out[2] or c2[1] != back[2]:
            return None
        if c1[4] == '0' and out[1] == '' and c1[3] in (a, b) and c2[4] == '0' and c2[3] == diff and back[1] == '':
            if c1[3] == diff and k1 > at['sub'][0]:
                return None             # le test du zéro porte sur la différence : une autre boucle
            if c1[3] != a:              # l'octet testé à zéro d'abord
                pa, pb = pb, pa
            return 'strcmp', '\tREX_SKIP_STRCMP(%s, %s, %s);' % (pa, pb, c2[1])
        if c1[4] == '0' and out[1] == '!' and c1[3] == diff and k1 > at['sub'][0] and back[1] == '!' and c2[4] is None:
            x, y = c2[3], c2[5]
            if x in (pa, pb) and y not in written and k2 > steps[x][1]:
                return 'memcmp', '\tREX_SKIP_MEMCMP(%s, %s, %s, %s, %s, %s);' % (pa, pb, x, y, c2[1], c2[2])
        return None
    if len(loads) != 1 or n['sub']:
        return None
    v, p, k0 = loads[0]
    if not n['store']:
        if len(steps) == 1 and n['cmp'] == 1 and n['if'] == 1 and len(ops) == 4:
            c = ops[at['cmp'][0]]
            if c[3] == v and c[4] == '0' and c[1] == ops[last][2] and ops[last][1] == '!' and at['cmp'][0] > k0:
                return 'strlen', '\tREX_SKIP_STRLEN(%s);' % p
        return None
    if n['store'] != 1:
        return None
    ks = at['store'][0]
    st = ops[ks]
    d = st[1]
    if st[2] != v or d == p or d in values or steps.get(d, (0, 0))[0] != 1 or ks > steps[d][1] or ks < k0:
        return None
    if kinds[last] == 'ifctr':
        if len(steps) == 2 and n['ctr'] == 1 and len(ops) == 6 and ops[at['ctr'][0]][1] == ops[last][1]:
            return 'copy', '\tREX_SKIP_COPY(%s, %s, %s);' % (d, p, ops[last][1])
        return None
    if n['cmp'] != 1 or n['if'] != 1 or n['ctr']:
        return None
    c = ops[at['cmp'][0]]
    if c[4] != '0' or c[1] != ops[last][2] or ops[last][1] != '!':
        return None
    if c[3] == v and len(steps) == 2 and len(ops) == 6 and at['cmp'][0] > k0:
        return 'strcpy', '\tREX_SKIP_STRCPY(%s, %s);' % (d, p)
    left = c[3]
    if len(steps) == 3 and len(ops) == 7 and steps.get(left, (0, 0))[0] == -1 and at['cmp'][0] > steps[left][1] and left not in (v, d, p):
        return 'copy', '\tREX_SKIP_COPY(%s, %s, %s);' % (d, p, left)
    return None


def un(texte, st):
    lignes, out = texte.split('\n'), []
    for x, l in enumerate(lignes):
        m = LABEL.match(l)
        if m:
            for y in range(x + 1, min(x + 45, len(lignes))):
                if LABEL.match(lignes[y]) or lignes[y].startswith('}'):
                    break
                if 'goto %s;' % m.group(1) in lignes[y]:
                    hit = reconnaitre(m.group(1), lignes[x + 1:y + 1])
                    if hit:
                        st[hit[0]] += 1
                        out.append(hit[1])
                    break
        out.append(l)
    return '\n'.join(out)


def restaurer(texte):
    return '\n'.join(l for l in texte.split('\n') if not OURS.match(l))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--gen', default=GEN)
    ap.add_argument('--restaurer', action='store_true')
    ap.add_argument('--verifier', action='store_true', help='compter sans écrire')
    a = ap.parse_args()
    actif = not a.restaurer
    st, modifies = collections.Counter(), 0
    for path in sorted(glob.glob(os.path.join(a.gen, '*_recomp.*.cpp'))):
        old = open(path, encoding='utf-8', newline='').read()
        if 'REX_LOAD_U8(' not in old:
            continue
        new = restaurer(old)
        if actif:
            new = un(new, st)
        if new != old:
            modifies += 1
            if not a.verifier:
                open(path, 'w', encoding='utf-8', newline='').write(new)
    pchs = glob.glob(os.path.join(a.gen, '*_pch.h'))
    if len(pchs) != 1:
        sys.exit('ERREUR : boucles_octets : pas un seul *_pch.h dans %s' % a.gen)
    texte = nouveau = open(pchs[0], encoding='utf-8', newline='').read()
    if MARQUE in nouveau:
        i = nouveau.index(MARQUE)
        nouveau = nouveau[:i] + nouveau[nouveau.index(FIN, i) + len(FIN):]
    if actif:
        # devant le bloc du recensement s'il y est (il doit rester le dernier), sinon à la fin
        j = nouveau.find('// --- torchlight : recensement des défauts')
        nouveau = nouveau[:j] + MACROS + nouveau[j:] if j >= 0 else nouveau.rstrip('\n') + '\n' + MACROS
    if nouveau != texte:
        modifies += 1
        if not a.verifier:
            open(pchs[0], 'w', encoding='utf-8', newline='').write(nouveau)
    print('boucles_octets%s : %s ; %d fichiers modifiés' % (
        ' (vérification)' if a.verifier else '',
        'retirées' if a.restaurer else ', '.join('%d %s' % (st[k], k) for k in ('strcmp', 'strlen', 'memcmp', 'copy', 'strcpy')),
        modifies))
    return 0


if __name__ == '__main__':
    sys.exit(main())
