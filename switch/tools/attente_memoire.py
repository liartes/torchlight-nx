#!/usr/bin/env python3
"""Lot H : part du temps du thread principal passée sur un chargement (attente mémoire).

Un échantillon du profileur tombe sur l'instruction qui n'avance pas : un échantillon sur un chargement est
un chargement qui attend sa donnée (c'est la mesure du base : « 59 % des échantillons du thread principal sur
un chargement »). Ce script classe les échantillons par type d'instruction, nomme les sites les plus chauds et
agrège par fonction, pour décider si le prédicteur mémoire (lot I) peut rendre quelque chose.

Usage :
  attente_memoire.py rex_pilas.txt[.gz] torchlight.elf ville=0:67141 donjon=76810:153478 \
                     [autres=debut:fin ...] [--thread "Main XThread"] [--natifs <dossier des sources du port>]

`--natifs` lit les `*.cpp` du dossier (hooks `REX_HOOK_RAW(sub_…)` et fonctions définies en colonne 0) et donne la
part de l'attente qui tombe dans du code déjà remplacé par une native — là où une règle du code généré ne s'exécute
jamais et où il faut `REX_PF_SITE_<adresse>`.

Les bornes sont des indices d'échantillons dans le fichier brut (tous threads confondus) : `rex_pilas.txt` n'a
pas d'horodatage, on découpe avec les compteurs « muestras » de `rex_perfil.log` (cumul des bilans de 10 s).
Découpage d'une campagne N scènes : la scène k va de la somme des muestras précédentes à celle qui l'inclut.

Le décodeur AArch64 est volontairement simple (groupes d'encodage, pas de table complète) : il distingue
chargement / écriture (y compris SIMD), branchement, entier, flottant, vecteur, système. Les adresses sont
relatives à l'image (ELF lié à 0), comme dans `rex_pilas.txt`.
"""
import collections
import glob
import gzip
import os
import re
import struct
import subprocess
import sys

THREAD_DEFAUT = "Main XThread"
SYMBOLISEUR = "llvm-symbolizer-20"


def ouvrir(chemin):
    return gzip.open(chemin, "rt", errors="ignore") if chemin.endswith(".gz") else open(chemin, errors="ignore")


class Image:
    """Segments PT_LOAD de l'ELF : vaddr -> octets."""

    def __init__(self, chemin):
        d = open(chemin, "rb").read()
        phoff = struct.unpack_from("<Q", d, 32)[0]
        phsz, phn = struct.unpack_from("<HH", d, 54)
        self.morceaux = []
        for i in range(phn):
            t, _fl, off, va, _pa, fs, _ms, _al = struct.unpack_from("<IIQQQQQQ", d, phoff + i * phsz)
            if t == 1:
                self.morceaux.append((va, fs, d[off:off + fs]))

    def mot(self, adresse):
        for va, taille, octets in self.morceaux:
            if va <= adresse < va + taille - 3:
                return struct.unpack_from("<I", octets, adresse - va)[0]
        return None


def classe(mot):
    """Groupe d'encodage A64 de l'instruction (None si hors image)."""
    if mot is None:
        return "hors image"
    # Groupes A64 (bits 28-25) : x1x0 = chargements et rangements, x101 = registre,
    # x111 = flottant/vecteur, 100x = immédiat, 101x = branchements et système.
    groupe = (mot >> 25) & 0xF
    if mot & 0xFFC00000 == 0xF9800000:  # PRFM
        return "prefetch"
    if groupe in (0b0100, 0b0110, 0b1100, 0b1110):
        simd = (mot >> 26) & 1
        if (mot >> 24) & 0x3F == 0x08:  # LSU : CAS, LDADD, SWP, LDXR/STXR
            return "atomique"
        store = ((mot >> 22) & 1) == 0
        return ("écriture" if store else "lecture") + (" SIMD/FP" if simd else "")
    if groupe in (0b1010, 0b1011):
        if mot & 0xFF000000 == 0xD5000000 or mot & 0xFFE0001F == 0xD4000001:
            return "système"  # mrs, msr, hints, barrières, svc
        return "branchement/appel"
    if groupe in (0b0111, 0b1111):
        if (mot >> 28) & 1 and (mot >> 24) & 0x1F in (0x0E, 0x2E):
            return "vecteur"
        if (mot >> 24) & 0x1F in (0x1E, 0x1F, 0x3E, 0x3F):
            return "flottant"
        return "vecteur"
    if groupe in (0b1000, 0b1001, 0b0101, 0b1101):
        return "entier"
    return "autre"


def symboliser(elf, adresses):
    if not adresses:
        return {}
    entree = "\n".join(hex(a) for a in adresses)
    res = subprocess.run([SYMBOLISEUR, "--obj=" + elf, "--functions=linkage", "--no-inlines", "--demangle"],
                         input=entree, capture_output=True, text=True).stdout
    noms = {}
    for a, bloc in zip(adresses, res.strip("\n").split("\n\n")):
        premiere = bloc.split("\n")[0].strip()
        noms[a] = premiere or "?"
    return noms


def inventaire_natifs(dossier):
    """Fonctions du port qui remplacent du code invité : hooks (REX_HOOK_RAW) et aides des fichiers *_natif.cpp.

    Deux ensembles : les adresses invitées des hooks, et les noms des fonctions définies en colonne 0 dans les
    fichiers de natives du port (BoxVisible, NodeUpdate, FindU16, Render…).
    """
    adresses, noms = set(), set()
    for chemin in glob.glob(os.path.join(dossier, "*.cpp")):
        texte = open(chemin, errors="ignore").read()
        adresses.update(m.lower() for m in re.findall(r"REX_HOOK_RAW\(\s*(sub_[0-9A-Fa-f]+)\s*\)", texte))
        for ligne in texte.split("\n"):
            if not ligne or ligne[0] in " \t/#}":
                continue
            m = re.match(r"[A-Za-z_][\w:<>,*&\s]*?\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", ligne)
            if m and m.group(1) not in ("namespace", "if", "for", "while", "switch", "return", "REX_HOOK_RAW"):
                noms.add(m.group(1))
    return adresses, noms


def est_natif(symbole, adresses, noms):
    if not symbole or symbole == "?":
        return False
    if "torchlight::natif::" in symbole or "torchlight::ogre::" in symbole:
        return True
    m = re.search(r"\b(sub_[0-9A-Fa-f]+)\b", symbole)
    if m and m.group(1).lower() in adresses:
        return True
    dernier = symbole.split("(")[0].split("::")[-1].strip()
    return dernier in noms


def lire(chemin, thread):
    """Échantillons du thread demandé : listes d'adresses, feuille d'abord."""
    echantillons = []
    rang = 0
    with ouvrir(chemin) as f:
        for ligne in f:
            if "|" not in ligne:
                continue
            nom, reste = ligne.split("|", 1)
            champs = reste.split()
            if champs:
                # Le nom porte une priorité entre parenthèses : « Main XThread (F… ».
                if nom.strip().startswith(thread):
                    echantillons.append((rang, [int(c, 16) for c in champs]))
                rang += 1
    return echantillons, rang


def main():
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    source, elf = sys.argv[1], sys.argv[2]
    plages = []
    sauter = False
    for arg in sys.argv[3:]:
        if sauter:
            sauter = False
            continue
        if arg.startswith("--"):
            sauter = True
            continue
        nom, bornes = arg.split("=")
        debut, fin = (int(x) for x in bornes.split(":"))
        plages.append((nom, debut, fin))
    thread = THREAD_DEFAUT
    dossier_natifs = None
    for i, a in enumerate(sys.argv):
        if a == "--thread":
            thread = sys.argv[i + 1]
        if a == "--natifs":
            dossier_natifs = sys.argv[i + 1]

    image = Image(elf)
    echantillons, total_fichier = lire(source, thread)
    tout = [e for _, e in echantillons]
    rangs = [r for r, _ in echantillons]
    print(f"{len(tout)} échantillons du thread « {thread} » sur {total_fichier} du fichier, dans {source}\n")

    ordre = ["lecture", "lecture SIMD/FP", "écriture", "écriture SIMD/FP", "atomique",
             "branchement/appel", "entier", "flottant", "vecteur", "système", "autre", "hors image"]
    entetes = [nom for nom, _, _ in plages]
    par_scene = {}
    classes = {}
    for nom, debut, fin in plages:
        # Les bornes sont des indices du fichier brut : on garde les échantillons du thread qu'elles couvrent.
        ech = [e for r, e in zip(rangs, tout) if debut <= r < fin]
        par_scene[nom] = ech
        classes[nom] = collections.Counter(classe(image.mot(e[0])) for e in ech)

    # Sommeil du plafond de images/s : un thread qui dort n'attend pas la mémoire, il attend la prochaine image.
    # On le sort du dénominateur pour obtenir la part de l'attente dans le temps où le thread travaille.
    sommeil = {}
    for nom, _, _ in plages:
        systeme = sorted({e[0] for e in par_scene[nom] if classe(image.mot(e[0])) == "système"})
        noms = symboliser(elf, systeme)
        dort = {a for a, s in noms.items() if "svcSleepThread" in s or "svcSleep" in s}
        sommeil[nom] = sum(1 for e in par_scene[nom] if e[0] in dort)

    largeur = max(20, *(len(n) for n in entetes))
    print("Part des échantillons par type d'instruction (%)")
    print(f"{'type':<22}" + "".join(f"{n:>{largeur}}" for n in entetes))
    for c in ordre:
        ligne = f"{c:<22}"
        for n in entetes:
            total = len(par_scene[n]) or 1
            ligne += f"{100 * classes[n][c] / total:>{largeur}.2f}"
        print(ligne)
    ligne = f"{'dont sommeil (plafond)':<22}"
    for n in entetes:
        total = len(par_scene[n]) or 1
        ligne += f"{100 * sommeil[n] / total:>{largeur}.2f}"
    print(ligne)
    ligne = f"{'échantillons':<22}"
    for n in entetes:
        ligne += f"{len(par_scene[n]):>{largeur}}"
    print(ligne)

    print("\nAttente de chargement, temps actif (sommeil du plafond exclu)")
    print(f"{'':<22}" + "".join(f"{n:>{largeur}}" for n in entetes))
    for libelle, prefixe in (("échantillons actifs", None), ("lecture (dont SIMD/FP) %", "lecture")):
        ligne = f"{libelle:<22}"
        for n in entetes:
            actifs = len(par_scene[n]) - sommeil[n]
            if prefixe is None:
                ligne += f"{actifs:>{largeur}}"
            else:
                ligne += f"{100 * (classes[n]['lecture'] + classes[n]['lecture SIMD/FP']) / actifs:>{largeur}.2f}" if actifs else " " * largeur
        print(ligne)

    # Sites les plus chauds : l'adresse exacte de l'instruction échantillonnée.
    print("\nSites les plus chauds (instruction échantillonnée, adresse exacte)")
    for nom, _, _ in plages:
        ech = par_scene[nom]
        if not ech:
            continue
        compteur = collections.Counter(e[0] for e in ech)
        chauds = [a for a, _ in compteur.most_common(25)]
        noms = symboliser(elf, chauds)
        print(f"\n  {nom} ({len(ech)} échantillons)")
        print(f"  {'adresse':<12}{'%':>7}  {'type':<18}{'instruction':<16}fonction")
        for a in chauds:
            w = image.mot(a)
            mnem = mnemotechnique(w)
            print(f"  {a:#012x}{100 * compteur[a] / len(ech):>7.2f}  {classe(w):<18}{mnem:<16}{noms.get(a, '?')}")

    if dossier_natifs:
        adresses_natives, noms_natifs = inventaire_natifs(dossier_natifs)
        print("\nPart de l'attente dans du code déjà remplacé par une native")
        print("  (une règle du prédicteur posée dans le code généré ne s'y exécute pas : REX_PF_SITE_<adresse>)")
        for nom, _, _ in plages:
            ech = [e for e in par_scene[nom] if classe(image.mot(e[0])).startswith("lecture")]
            if not ech:
                continue
            noms = symboliser(elf, sorted({e[0] for e in ech}))
            natifs = 0
            for e in ech:
                if est_natif(noms.get(e[0], "?"), adresses_natives, noms_natifs):
                    natifs += 1
            actifs = len(par_scene[nom]) - sommeil[nom]
            print(f"  {nom:<16}{100 * natifs / len(ech):>6.1f} % de l'attente{100 * natifs / actifs:>7.2f} % du temps actif")

    # Agrégat par fonction des seules instructions de chargement : où se trouve l'attente.
    print("\nAttente portée par fonction (échantillons sur un chargement, agrégés)")
    for nom, _, _ in plages:
        ech = [e for e in par_scene[nom] if classe(image.mot(e[0])).startswith("lecture")]
        if not ech:
            continue
        par_adresse = collections.Counter(e[0] for e in ech)
        adresses = sorted(par_adresse)
        noms = symboliser(elf, adresses)
        par_fonction = collections.Counter()
        for a, n in par_adresse.items():
            par_fonction[noms.get(a, "?")] += n
        total_scene = len(par_scene[nom]) or 1
        print(f"\n  {nom} : {len(ech)} chargements sur {len(par_scene[nom])} échantillons "
              f"({100 * len(ech) / total_scene:.2f} %)")
        for fonction, n in par_fonction.most_common(15):
            print(f"    {100 * n / total_scene:>6.2f} % du thread   {100 * n / len(ech):>5.1f} % de l'attente   {fonction}")


def mnemotechnique(mot):
    """Suffisant pour relire le tableau : famille de l'instruction."""
    if mot is None:
        return ""
    nom = classe(mot)
    suffixe = (mot >> 30) & 0x3
    if nom.startswith("lecture"):
        return "ldr/ldp" if not nom.endswith("SIMD/FP") else "ldr q/d/s"
    if nom.startswith("écriture"):
        return "str/stp" if not nom.endswith("SIMD/FP") else "str q/d/s"
    if nom == "branchement/appel":
        return "bl/br/ret"
    if nom == "système":
        return "svc/mrs/msr"
    return {0: "w", 1: "x", 2: "s/w", 3: "d/x"}[suffixe]


if __name__ == "__main__":
    main()
