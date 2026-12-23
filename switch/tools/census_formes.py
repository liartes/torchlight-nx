#!/usr/bin/env python3
"""Recensement complet des formes du code généré (lot J1, session S14).

Compte, sur les 218 fichiers torchlight_recomp.*.cpp de switch/generated/default, les formes
visées par les idées du lot J (docs/game-code-ideas.md de renut_nx_ultimate_base) et d'autres
formes utiles (pile, sauts indirects, vectoriel, verrous, boucles d'octets, petits appels,
magasins flottants, horloge, atomiques).

Les motifs sont adaptés de ceux des outils du base (r1_full_writes.py, late_forms.py,
tiny_calls.py, single_stores.py, double_stores.py, byte_loops.py, vec_unaligned_loads.py,
interlocked.py) au style de notre code généré (REX_LOAD_U8(ptr.u32 + 0), REX_STORE_U8(...),
ctx.r1, etc.).

Usage : python3 switch/tools/census_formes.py [--gen DIR] [--json FICHIER]
"""
import argparse
import collections
import glob
import json
import os
import re
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GEN_DEFAUT = os.path.join(RACINE, 'switch', 'generated', 'default')

G = r'(?:(?:ctx\.|l_|ll_|m_|t_)?r\d+)'
X = r'((?:ctx\.|l_|ll_|m_|t_)?r\d+)'
F = r'(?:(?:ctx\.|l{1,2}_)?f\d+)'
FUNC = re.compile(r'^DEFINE_REX_FUNC\((\w+)\) \{$')
INSN = re.compile(r'^\t// ([A-Za-z0-9_.]+)')
INSN_FULL = re.compile(r'^\t// ([A-Za-z0-9_.]+)\s*(.*)$')


def fonctions(texte):
    """[{nom, lignes}] : chaque DEFINE_REX_FUNC de fichier."""
    out, nom, corps = [], None, []
    for l in texte.split('\n'):
        m = FUNC.match(l)
        if m:
            nom, corps = m.group(1), []
            continue
        if nom is not None:
            if l.startswith('}'):
                out.append({'nom': nom, 'lignes': corps})
                nom = None
            else:
                corps.append(l)
    return out


# ---------------------------------------------------------------- idée 41 / 231-232 : r1
R1_U32_EA = re.compile(r'^\tctx\.r1\.u32 = ea;$')
R1_U64_EA = re.compile(r'^\tctx\.r1\.u64 = ea;$')
R1_ADD = re.compile(r'^\tctx\.r1\.(s64|u64|u32|s32) = ctx\.r1\.\1 \+ (-?\d+);$')
EA_R1 = re.compile(r'^\tea = -?\d+ \+ ctx\.r1\.u32;$')
R1_ANY = re.compile(r'^\tctx\.r1\.[a-z0-9]+ = ')


def compter_r1(textes):
    c = collections.Counter()
    formes = collections.Counter()
    for t in textes:
        for l in t.split('\n'):
            if R1_U32_EA.match(l):
                c['u32 = ea'] += 1
            elif R1_U64_EA.match(l):
                c['u64 = ea'] += 1
            elif R1_ADD.match(l):
                c['ctx.r1 = ctx.r1 + N'] += 1
            elif EA_R1.match(l):
                c['ea = N + ctx.r1.u32'] += 1
            if R1_ANY.match(l):
                formes[re.sub(r'-?\d+', 'N', l.strip())] += 1
    c['formes'] = dict(formes.most_common(12))
    return c


# ---------------------------------------------------------------- idée 93 : lien (ctx.lr)
MTLR = re.compile(r'^\t// mtlr ')
LR_WRITE = re.compile(r'^\tctx\.lr = ')


def compter_lr(fichiers):
    c = collections.Counter()
    for f in fichiers:
        for fn in fonctions(f['texte']):
            ls = fn['lignes']
            mtlr = [i for i, l in enumerate(ls) if MTLR.match(l)]
            writes = [i for i, l in enumerate(ls) if LR_WRITE.match(l)]
            c['fonctions'] += 1
            c['mtlr (commentaires)'] += len(mtlr)
            if mtlr:
                c['fonctions avec mtlr'] += 1
            c['ecritures ctx.lr'] += len(writes)
            # écritures ctx.lr qui ne suivent pas un commentaire mtlr (mtlr hors épilogue)
            hors_epilogue = [i for i in writes if i == 0 or not MTLR.match(ls[i - 1])]
            c['ctx.lr hors épilogue (mtlr)'] += len(hors_epilogue)
            # lectures de ctx.lr (mflr, ou usage comme donnee)
            lectures = [l for l in ls if 'ctx.lr' in l and not LR_WRITE.match(l)]
            c['lectures ctx.lr'] += len(lectures)
            if lectures:
                c['fonctions lisant ctx.lr'] += 1
            # appels (écrivains potentiels de ctx.lr sur une build PC)
            if any('REX_LR(' in l or 'REX_CALL_INDIRECT' in l or 'REX_PROMOTED' in l for l in ls):
                c['fonctions avec appel'] += 1
    # repli de l'idée 93 : sur Switch, REX_LR est (void)0 et ctx.lr n'est écrit qu'en épilogue
    c['sites idée 93 candidats'] = c['mtlr (commentaires)'] if c['ctx.lr hors épilogue (mtlr)'] == 0 else 0
    return c


# ---------------------------------------------------------------- idées 235 / 236
SLW = re.compile(r'\.u64 = ' + X + r'\.u8 & 0x20 \? 0 : \(' + X + r'\.u32 << \(\1\.u8 & 0x3F\)\);$')
SRW = re.compile(r'\.u64 = ' + X + r'\.u8 & 0x20 \? 0 : \(' + X + r'\.u32 >> \(\1\.u8 & 0x3F\)\);$')
SRAW_N = re.compile(r'^\ttemp\.u32 = ' + X + r'\.u32 & 0x3F;$')
SRAW = re.compile(r'^\t' + X + r'\.s64 = ' + X + r'\.s32 >> temp\.u32;$')
CNTLZW = re.compile(r'\.u64 = ' + X + r'\.u32 == 0 \? 32 : __builtin_clz\(\1\.u32\);$')
CNTLZD = re.compile(r'\.u64 = ' + X + r'\.(?:u32|s32|u64|s64) == 0 \? 64 : __builtin_clzll\(')


def compter_decalages(textes):
    c = collections.Counter()
    for t in textes:
        ls = t.split('\n')
        for i, l in enumerate(ls):
            if SLW.search(l):
                c['slw'] += 1
            if SRW.search(l):
                c['srw'] += 1
            if CNTLZW.search(l):
                c['cntlzw'] += 1
            if CNTLZD.search(l):
                c['cntlzd'] += 1
            if SRAW.match(l) and any(SRAW_N.match(ls[q]) for q in range(max(0, i - 5), i)):
                c['sraw'] += 1
    return c


def compter_stockage_vec(fichiers):
    """Idée 57 : boucles de stockage vectoriel non aligné (stvlx/stvrx en boucles d'octets)."""
    LEFT = re.compile(r'^\tfor \(size_t i = 0; i < \(16 - \(ea & 0xF\)\); i\+\+\)\n'
                      r'\t\tREX_STORE_U8\(ea \+ i, ([\w.]+)\.u8\[15 - i\]\);$', re.M)
    RIGHT = re.compile(r'^\tfor \(size_t i = 0; i < \(ea & 0xF\); i\+\+\)\n'
                       r'\t\tREX_STORE_U8\(ea - i - 1, ([\w.]+)\.u8\[i\]\);$', re.M)
    c = collections.Counter()
    for f in fichiers:
        c['boucles gauche (stvlx)'] += len(LEFT.findall(f['texte']))
        c['boucles droite (stvrx)'] += len(RIGHT.findall(f['texte']))
    c['total'] = c['boucles gauche (stvlx)'] + c['boucles droite (stvrx)']
    return c


# ---------------------------------------------------------------- idées 244/246/248 : appels indirects
def compter_indirects(fichiers):
    c = collections.Counter()
    for f in fichiers:
        ls = f['texte'].split('\n')
        for i, l in enumerate(ls):
            if l.rstrip() == '\t// bctrl':
                c['bctrl (commentaires)'] += 1
            if 'REX_CALL_INDIRECT_FUNC_AT(' in l:
                c['REX_CALL_INDIRECT_FUNC_AT'] += 1
            if 'REX_PROMOTED_IS(' in l:
                c['sites promus'] += 1
                c['cibles promues'] += l.count('REX_PROMOTED_IS(')
            if re.match(r'\t// bctr\s*$', l):
                c['bctr (commentaires)'] += 1
                # ce que le générateur en fait : switch local ou appel indirect
                bloc = '\n'.join(ls[i + 1:i + 14])
                if 'switch (' in bloc:
                    c['bctr -> switch local'] += 1
                elif 'REX_CALL_INDIRECT_FUNC(' in bloc:
                    c['bctr -> appel indirect (ctr)'] += 1
                else:
                    c['bctr -> autre'] += 1
        c['fonctions'] += 1
    return c


# ---------------------------------------------------------------- idée 159 : chargements vectoriels non alignés
VEC = re.compile(r'^\t// (lvlx128|lvrx128|stvlx128|stvrx128|stvlx|stvrx|vor128|vxor128)\s*(.*)$')


def regs_vec(operandes):
    """(destination, adresse) pour lvlx/lvrx : vD,rA,rB -> (vD, 'rA+rB')."""
    p = [x.strip() for x in operandes.split(',')]
    d = p[0] if p else ''
    a = '+'.join(p[1:]) if len(p) >= 3 else ''
    return d, a


def compter_vectoriel(fichiers):
    c = collections.Counter()
    for f in fichiers:
        ls = f['texte'].split('\n')
        seq = []
        for i, l in enumerate(ls):
            m = VEC.match(l)
            if m:
                seq.append((i, m.group(1), m.group(2).strip()))
        for i, mn, op in seq:
            c[mn] += 1
        # paires lvlx128 + lvrx128 + vor128 dans un même droit chemin
        for k, (i, mn, op) in enumerate(seq):
            if mn != 'lvlx128':
                continue
            d1, a1 = regs_vec(op)
            for k2 in range(k + 1, min(k + 10, len(seq))):
                i2, mn2, op2 = seq[k2]
                entre = '\n'.join(ls[i + 1:i2])
                if re.match(r'^(loc_|})', entre.strip().split('\n')[0] if entre.strip() else ''):
                    break
                if 'goto ' in entre or 'REX_CALL' in entre or 'REX_LR' in entre:
                    break
                if mn2 == 'lvrx128':
                    d2, a2 = regs_vec(op2)
                    # chercher le vor128 qui combine d1 et d2
                    for k3 in range(k2 + 1, min(k2 + 8, len(seq))):
                        i3, mn3, op3 = seq[k3]
                        if mn3 == 'vor128':
                            o3 = [x.strip() for x in op3.split(',')]
                            if len(o3) >= 3 and d1 in o3[1:] and d2 in o3[1:]:
                                c['paires lvlx+lvrx+vor'] += 1
                                if a1 == a2:
                                    c['  meme adresse'] += 1
                                else:
                                    c['  adresses differentes'] += 1
                                break
                    break
    return c


# ---------------------------------------------------------------- idées 207 / 78 : verrous et CAS
LDX = re.compile(r'^\t// (lwarx|ldarx)\b')
STX = re.compile(r'^\t// (stwcx\.|stdcx\.)\s')
BR = re.compile(r'^\tif \(.*\) goto (loc_[0-9A-F]{8});$')
LABEL = re.compile(r'^(loc_[0-9A-F]{8}):$')
CAS = re.compile(r'__sync_bool_compare_and_swap')


def compter_verrous(fichiers):
    c = collections.Counter()
    for f in fichiers:
        for fn in fonctions(f['texte']):
            ls = fn['lignes']
            labels = {LABEL.match(l).group(1): i for i, l in enumerate(ls) if LABEL.match(l)}
            n = len(ls)
            for i, l in enumerate(ls):
                m = LDX.match(l)
                if not m:
                    continue
                c[m.group(1)] += 1
                # stwcx./stdcx. suivant
                j = next((q for q in range(i + 1, min(i + 25, n)) if STX.match(ls[q])), None)
                if j is None:
                    continue
                # branche de la boucle après le stwcx. (commentaire mtmsrd et lignes vides entre)
                br = next((q for q in range(j + 1, min(j + 18, n)) if BR.match(ls[q])), None)
                if br is None:
                    continue
                cible = BR.match(ls[br]).group(1)
                boucle = cible in labels and labels[cible] < i
                if boucle:
                    c['boucles ' + m.group(1) + ' ... ' + STX.match(ls[j]).group(1)] += 1
                    inter = '\n'.join(ls[i + 1:j])
                    if re.search(r'// (addi|add|subf) ', inter):
                        c['  %s addition' % m.group(1)] += 1
                    else:
                        c['  %s echange' % m.group(1)] += 1
                else:
                    c['CAS hors boucle'] += 1
            c['__sync_bool_compare_and_swap'] += sum(1 for l in ls if CAS.search(l))
    return c


# ---------------------------------------------------------------- idées 181-185, 222 : boucles d'octets
LOADB = re.compile(r'^(%s)\.u64 = REX_LOAD_U8\((%s)\.u32 \+ 0\);$' % (G, G))
STEP = re.compile(r'^(%s)\.s64 = (%s)\.s64 \+ (-?1);$' % (G, G))
CMP = re.compile(r'^((?:ctx\.)?cr\d)\.compare<(u?int32_t)>\((%s)\.[su]32, (?:(0)|(%s)\.[su]32), xer\);$' % (G, G))
SUB = re.compile(r'^(%s)\.u64 = (%s)\.u64 - (%s)\.u64;$' % (G, G, G))
IF = re.compile(r'^if \((!?)((?:ctx\.)?cr\d)\.eq\) goto (\w+);$')
CTR = re.compile(r'^--((?:ctx\.)?ctr)\.u64;$')
IFCTR = re.compile(r'^if \(((?:ctx\.)?ctr)\.u32 != 0\) goto (\w+);$')
STOREB = re.compile(r'^(REX_STORE_U8)\((%s)\.u32 \+ 0, (%s)\.u8\);$' % (G, G))
IGNORE = re.compile(r'^(?://.*|)$')


def reconnaitre_octets(label, corps):
    ops = []
    for t in corps:
        t = re.sub(r'\s*//.*$', '', t).strip()
        if IGNORE.match(t):
            continue
        for nom, p in (('load', LOADB), ('step', STEP), ('cmp', CMP), ('sub', SUB), ('if', IF),
                       ('ctr', CTR), ('ifctr', IFCTR), ('store', STOREB)):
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
    if len(written) != len(set(written)):
        return None
    pointers = {p for _, p, _ in loads}
    values = {v for v, _, _ in loads}
    if pointers & values or any(steps.get(p, (0, 0))[0] != 1 for p in pointers):
        return None
    if any(k > steps[p][1] for _, p, k in loads):
        return None
    at = {}
    for k, o in enumerate(ops):
        at.setdefault(o[0], []).append(k)
    last = len(ops) - 1
    if len(loads) == 2 and n['sub'] == 1 and not n['store'] and kinds[last] == 'if':
        (a, pa, _), (b, pb, _) = loads
        sub = ops[at['sub'][0]]
        if pa == pb or set(sub[2:4]) != {a, b} or at['sub'][0] < max(k for _, _, k in loads) \
                or len(steps) != 2 or len(at['if']) != 2:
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
                return None
            if c1[3] != a:
                pa, pb = pb, pa
            return 'strcmp'
        if c1[4] == '0' and out[1] == '!' and c1[3] == diff and k1 > at['sub'][0] and back[1] == '!' and c2[4] is None:
            x, y = c2[3], c2[5]
            if x in (pa, pb) and y not in written and k2 > steps[x][1]:
                return 'memcmp'
            if y in (pa, pb) and x not in written and k2 > steps[y][1]:
                return None
        return None
    if len(loads) != 1 or n['sub']:
        return None
    v, p, k0 = loads[0]
    if not n['store']:
        if len(steps) == 1 and n['cmp'] == 1 and n['if'] == 1 and len(ops) == 4:
            c = ops[at['cmp'][0]]
            if c[3] == v and c[4] == '0' and c[1] == ops[last][2] and ops[last][1] == '!' and at['cmp'][0] > k0:
                return 'strlen'
        return None
    if n['store'] != 1:
        return None
    ks = at['store'][0]
    st = ops[ks]
    d = st[2]
    if st[3] != v or d == p or d in values or steps.get(d, (0, 0))[0] != 1 or ks > steps[d][1] or ks < k0:
        return None
    if kinds[last] == 'ifctr':
        if len(steps) == 2 and n['ctr'] == 1 and len(ops) == 6 and ops[at['ctr'][0]][1] == ops[last][1]:
            return 'copy'
        return None
    if n['cmp'] != 1 or n['if'] != 1 or n['ctr']:
        return None
    c = ops[at['cmp'][0]]
    if c[4] != '0' or c[1] != ops[last][2] or ops[last][1] != '!':
        return None
    if c[3] == v and len(steps) == 2 and len(ops) == 6 and at['cmp'][0] > k0:
        return 'strcpy'
    left = c[3]
    if len(steps) == 3 and len(ops) == 7 and steps.get(left, (0, 0))[0] == -1 and at['cmp'][0] > steps[left][1] \
            and left not in (v, d, p):
        return 'copy'
    return None


def compter_boucles_octets(fichiers):
    c = collections.Counter()
    for f in fichiers:
        ls = f['texte'].split('\n')
        for x, l in enumerate(ls):
            m = LABEL.match(l)
            if not m:
                continue
            for y in range(x + 1, min(x + 45, len(ls))):
                if LABEL.match(ls[y]) or ls[y].startswith('}'):
                    break
                if 'goto %s;' % m.group(1) in ls[y]:
                    hit = reconnaitre_octets(m.group(1), ls[x + 1:y + 1])
                    if hit:
                        c[hit] += 1
                    break
    return c


# ---------------------------------------------------------------- idée 124 : XER
def compter_xer(fichiers):
    c = collections.Counter()
    for f in fichiers:
        t = f['texte']
        c['ctx.xer (occurrences)'] += t.count('ctx.xer')
        for fn in fonctions(t):
            if any('ctx.xer' in l for l in fn['lignes']):
                c['fonctions avec ctx.xer'] += 1
    return c


# ---------------------------------------------------------------- idée 254 : petites fonctions appelées
NOT_TINY = re.compile(r'\bstatic\b|thread_local|REX_CALL_INDIRECT|REX_PROMOTED|ppc_trap|REX_LOOP|switch \(|'
                      r'setjmp|longjmp|REX_GUEST_CAS|REX_INTERLOCKED|REX_SYNC|REX_QUERY')
CALLSITE = re.compile(r'(?<![\w:.])(__imp__)?(sub_[0-9A-F]{8})\(ctx, base\);')


def petite(lignes, maxi=8):
    n = sum(bool(INSN.match(l)) for l in lignes)
    texte = [l for l in lignes if not l.startswith('\t//') and l.strip()]
    if not 1 <= n <= maxi or any(NOT_TINY.search(l) for l in texte):
        return False
    vus, appels = set(), []
    for i, l in enumerate(texte):
        m = re.match(r'^(loc_[0-9A-F]+):', l)
        if m:
            vus.add(m.group(1))
        if any(g in vus for g in re.findall(r'goto (loc_[0-9A-F]+)', l)):
            return False
        if re.search(r'\w\(ctx, base\)', l):
            appels.append(i)
    if not appels:
        return True
    if len(appels) > 1 or len(CALLSITE.findall(texte[appels[0]])) != 1:
        return False
    reste = ''.join(texte[appels[0]:])
    reste = reste[reste.index('(ctx, base);') + len('(ctx, base);'):]
    return not re.sub(r'return;|REX_\w+\(\);|[{}\s;]|//[^\n]*', '', reste)


def compter_petites(fichiers):
    c = collections.Counter()
    petites = {}
    for f in fichiers:
        for fn in fonctions(f['texte']):
            n = sum(bool(INSN.match(l)) for l in fn['lignes'])
            if petite(fn['lignes']):
                petites[fn['nom']] = n
    c['petites fonctions (<=8)'] = len(petites)
    c['  dont 1 seule instruction'] = sum(1 for n in petites.values() if n == 1)
    c['  dont 2-4'] = sum(1 for n in petites.values() if 2 <= n <= 4)
    c['  dont 5-8'] = sum(1 for n in petites.values() if 5 <= n <= 8)
    sites = collections.Counter()
    for f in fichiers:
        for m in CALLSITE.finditer(f['texte']):
            nom = m.group(2)
            if nom in petites:
                sites[nom] += 1
    c['sites d appel vers ces fonctions'] = sum(sites.values())
    c['fonctions petites appellees (distinctes)'] = len(sites)
    c['top 8 appels'] = dict(sites.most_common(8))
    return c


# ---------------------------------------------------------------- idées 83 / 86 / 87 / 88 : flottants
CONV_F32 = re.compile(r'^\ttemp\.f32 = float\(((?:ctx\.|l{1,2}_)?f\d+\.f64)\);$')
STORE_TEMP = re.compile(r'^\t((?:REX_STORE_(?:STACK_)?)_?U32)\((.*), temp\.u32\);$')
STORE_F64 = re.compile(r'^\t(REX_STORE_(?:STACK_)?U64)\((.*), ((?:ctx\.|l{1,2}_)?f\d+)\.u64\);$')
TEMP_USE = re.compile(r'(?<![\w.])temp\.')
TEMP_ECRIT = re.compile(r'^\ttemp\.\w+ = (.*)$')
STRETCH_END = re.compile(r'^\s*(?:loc_\w+:|case\b|default:)|[{}]|\(ctx, base\)|REX_CALL')


def temp_mort_apres(ls, k):
    for q in range(k + 1, len(ls)):
        l = ls[q]
        if l.startswith('}'):
            return True
        if l.lstrip().startswith('//') or not TEMP_USE.search(l):
            continue
        w = TEMP_ECRIT.match(l)
        return bool(w) and not TEMP_USE.search(w.group(1))
    return True


def reg_entier(ls, k, reg):
    """Vrai si le registre flottant `reg` a été écrit en entier (u64/s64/u32/s32) sur le droit chemin."""
    w = re.compile(r'(?<![\w.])' + re.escape(reg) + r'(\.\w+)?\s*=[^=]')
    for q in range(k - 1, max(-1, k - 60), -1):
        l = ls[q]
        if l.lstrip().startswith('//'):
            continue
        m = w.search(l)
        if m:
            return m.group(1) in ('.u64', '.s64', '.u32', '.s32')
        if STRETCH_END.search(l):
            return False
    return False


def compter_flottants(fichiers):
    c = collections.Counter()
    for f in fichiers:
        ls = f['texte'].split('\n')
        for i in range(len(ls) - 1):
            # idée 88 : stfs simple : conversion puis magasin par temp
            m = CONV_F32.match(ls[i])
            s = STORE_TEMP.match(ls[i + 1]) if m else None
            if m and s:
                c['paires temp.f32 = float(fN.f64) + REX_STORE_..U32(..., temp.u32)'] += 1
                if temp_mort_apres(ls, i + 1):
                    c['  candidat idée 88 (temp mort apres)'] += 1
                else:
                    c['  garde (temp relu apres)'] += 1
        for i, l in enumerate(ls):
            # idée 86 : stfd
            if l.startswith('\t// stfd '):
                c['stfd (commentaires)'] += 1
                m = None
                for j in range(i + 1, min(i + 5, len(ls))):
                    m = STORE_F64.match(ls[j])
                    if m:
                        break
                if m:
                    c['stfd: REX_STORE_..U64(..., fN.u64)'] += 1
                    reg = m.group(3)
                    if reg_entier(ls, j, reg):
                        c['  garde (fN ecrit en entier avant)'] += 1
                    else:
                        c['  candidat idée 86'] += 1
                else:
                    c['  autre forme'] += 1
            # idée 83 : copie lfs puis stfs du meme registre
            if l.startswith('\t// lfs '):
                c['lfs (commentaires)'] += 1
                reg = l.split()[2].rstrip(',')
                for j in range(i + 1, min(i + 8, len(ls))):
                    s = ls[j]
                    if s.startswith('\t// lfs '):
                        break
                    if s.startswith('\t// stfs '):
                        if s.split()[2].rstrip(',') == reg:
                            c['copies lfs->stfs meme registre (<=6 lignes)'] += 1
                        break
    return c


# ---------------------------------------------------------------- idée 82 : mftb
def compter_mftb(fichiers):
    c = collections.Counter()
    for f in fichiers:
        t = f['texte']
        c['mftb (commentaires)'] += len(re.findall(r'^\t// mftb', t, re.M))
        c['REX_QUERY_TIMEBASE'] += t.count('REX_QUERY_TIMEBASE()')
        for fn in fonctions(t):
            if any('// mftb' in l for l in fn['lignes']):
                c['fonctions avec mftb'] += 1
    return c


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--gen', default=GEN_DEFAUT)
    p.add_argument('--json')
    a = p.parse_args()
    chemins = sorted(glob.glob(os.path.join(a.gen, 'torchlight_recomp.*.cpp')))
    if not chemins:
        sys.exit('aucun fichier torchlight_recomp.*.cpp dans ' + a.gen)
    fichiers = []
    for c in chemins:
        fichiers.append({'nom': os.path.basename(c),
                         'texte': open(c, encoding='utf-8', errors='replace').read()})
    textes = [f['texte'] for f in fichiers]

    mn = collections.Counter()
    for t in textes:
        for l in t.split('\n'):
            m = INSN.match(l)
            if m:
                mn[m.group(1)] += 1

    res = {
        'fichiers': len(fichiers),
        'instructions': sum(mn.values()),
        'mnemoniques': len(mn),
        'mnemoniques_cles': {k: mn.get(k, 0) for k in (
            'bctrl', 'bctr', 'cntlzw', 'cntlzd', 'slw', 'srw', 'sraw', 'lvlx128', 'lvrx128',
            'stvlx128', 'stvrx128', 'vor128', 'lwarx', 'ldarx', 'stwcx.', 'stdcx.', 'mftb',
            'stfs', 'stfd', 'lfs', 'lfd', 'bl', 'mtlr', 'mflr')},
        'idee_41_231_232_r1': compter_r1(textes),
        'idee_93_lr': compter_lr(fichiers),
        'idees_235_236_decalages': compter_decalages(textes),
        'idees_244_246_248_indirects': compter_indirects(fichiers),
        'idee_159_vectoriel': compter_vectoriel(fichiers),
        'idees_207_78_verrous': compter_verrous(fichiers),
        'idees_181_185_222_boucles_octets': compter_boucles_octets(fichiers),
        'idee_124_xer': compter_xer(fichiers),
        'idee_254_petites_fonctions': compter_petites(fichiers),
        'idee_57_stockage_vec': compter_stockage_vec(fichiers),
        'idees_83_86_88_flottants': compter_flottants(fichiers),
        'idee_82_mftb': compter_mftb(fichiers),
    }
    print(json.dumps(res, ensure_ascii=False, indent=2, default=dict))
    if a.json:
        json.dump(res, open(a.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=2, default=dict)


if __name__ == '__main__':
    main()
