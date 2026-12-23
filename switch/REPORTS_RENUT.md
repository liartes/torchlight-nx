# Reports cumulés de renut_nx_ultimate_base (branche `renut-reports`)

Objectif (utilisateur, 2026-12-15) : réduire le travail du thread principal (instructions, cycles, attentes). Tout ce qui
réduit l'un des trois à résultat identique est **gardé ensemble jusqu'au bout**, sans A/B par idée ; **un seul A/B global
final** contre la 1.0.6 publiée, les deux en LTO + PGO (session PGO jouée par l'utilisateur).

## Référence

- R = v1.0.6 publiée : `dist/ref-1.0.6/` (zip GitHub MD5 `4b37f5bf…`, `.nro` MD5 `e9340763…`), ELF
  `switch/elf/torchlight-joueurs-1.0.6-20261118-1126.elf`.
- Le profil PGO de la 1.0.6 n'existe plus (`pgo/` absent) : R ne peut pas être reconstruite à l'identique, on compare
  au binaire publié.

## Méthode

- Build sur le Ryzen (`~/renut-tl/`, copie de l'arbre, du SDK et de NVK ; dossier de build `switch/out-c1`, incrémental).
- Chaque couche : outils idempotents (vérifiés en deux passes, empreintes identiques), build Switch, test rapide sur la
  Lite (`tests_ab_torchlight/renut/round.py`, ville au repos, 0 lecture devinée fautive, image correcte, sauvegarde
  vérifiée identique après).
- Mesure finale : `tests_ab_torchlight/renut/`, manches alternées, ms/image en ville (le thread principal y est à 99,7 %
  d'un cœur : la ville est limitée par lui).

## Couches

| Couche | Contenu | Sites | État |
|---|---|---|---|
| C1 | 22 règles de prefetch (lot I), filet du SDK ; SDK avec ports 65 (attente sur adresse) et 218 (handles gardés) | 21 adresses | build Ryzen OK (`.nro` 66 358 823 o, MD5 `e63bcb1e…`) |
| C2 | flush prouvé par le flux + hissé (168), `r1` en 64 bits (41), `lr` d'épilogue (93), décalages/`clz` (235/236) | 10 550 + 325 ; 34 496 ; 1 776 ; 5 196 | build OK |
| C3 | `stfs`/`stfd` depuis l'unité vectorielle (88/86), `stvlx`/`stvrx` (57) | 26 264 ; 2 806 ; 454 | build OK (`.nro` 65 961 511 o, MD5 `7f278115…`, `_start` 0) ; **test Lite OK** (2026-12-15 21:47, ~52 i/s, 0 faute, sauvegarde identique) |
| C4 | traîne (ports 779/790/791/793 du base) : thread auxiliaire sur les cœurs 0/1, 572 chargements choisis par un census en ville (`trail_tune.py --census`, seuil du base 4 %) | 565 écritures (7 adresses sans forme reconnue) | build OK (`.nro` 66 022 951 o, MD5 `1d59ca89…`) ; **test Lite OK** (2026-12-16 08:53, ~52 i/s, 0 faute) ; juge en régime -3,0 / -1,6 % (thread principal) |
| C5 | appels indirects partagés (idées 244/246/248 du base, avec le mot par site de blur-nx CG-08) : un mot de 64 bits par site, une fonction partagée pour le reste, 2 048 cibles devant la table, sortie froide des sites promus | 16 839 sites + 381 promus | build OK (`.nro` 66 018 855 o, MD5 `e3581104…`) ; **test Lite OK** (2026-12-16 09:40, 52-54 i/s, 0 faute, sauvegarde identique) |
| C6 | boucles d'octets huit à la fois (idées 181-185/222 du base ; `switch/tools/boucles_octets.py`, macros dans l'en-tête précompilé) | 491 strcmp, 269 strlen, 238 memcmp, 3 copies, 9 strcpy | build OK (`.nro` 66 129 447 o, MD5 `4cd46e47…`) ; **test Lite OK** (2026-12-16 10:12, 52-53 i/s, 0 faute, ville correcte, sauvegarde identique) |

Exclu (décision utilisateur) : magasins silencieux (lot I5, option `TORCHLIGHT_SILENT_STORES` passée à OFF).

Piège trouvé : `flush_flux.py --redo` suivi de `flush_hissage.py` n'est pas idempotent (28 fichiers changent au second
passage) ; sans `--redo` la chaîne l'est. Important pour le PGO (sources identiques entre `generer` et `utiliser`).

## Build finale et A/B global (2026-12-16)

- Session PGO de l'utilisateur : 12 min de jeu + attente, 5 vidages, 249 `.gcda` (archivés dans `pgo-20261216/` avec le
  journal de la session). Build finale sur le Ryzen `switch/out-final` (LTO + PGO, options de `build_joueurs.sh`) :
  249 objets du code généré et du jeu, 249 profils, 0 manquant, 0 avertissement de non-correspondance ; `_start` 0 ;
  `.nro` MD5 `08bd416e…` (`tests_ab_torchlight/renut/nro/final.nro`).
- Sauvegarde : celle d'après la session (perso en donjon, `renut/save-donjon-20261216`) ne convenait pas ; l'utilisateur
  est rentré en ville et a sauvegardé : `renut/save-avant` (l'ancienne : `save-avant-20261215`).
- Incident : `pcv` (puis `ptm`, `hoc:clk`) a planté (2011-0102) quand un HOME/X/A de fermeture a été envoyé alors que
  le jeu était déjà fermé (A a relancé une vignette) pendant une copie FTP. Rapports dans `renut/crash-20261216/`.
  Aucun plantage sur les 12 lancements/fermetures de l'A/B.
- A/B (`renut/ab_final.sh`, manches F R R F F R, ville, 1020/460,8/1600, 0 faute) : la nouvelle scène est plafonnée à
  60 i/s pour les deux builds (ms/image F 16,507/16,507/16,543, R 16,509/16,507/16,595) ; CPU du thread principal
  F 95,8/95,1/93,8 %, R 96,0/96,4/~ % (inclut l'attente de la synchro, indice faible). Pas d'écart mesurable sur cette
  scène ; l'utilisateur jugera en jouant (décision 2026-12-16). Sauvegarde vérifiée identique après (10/10).
- Ménage (2026-12-16, demande de l'utilisateur) : toutes les anciennes `.nro` supprimées de la carte de la Lite.
- Après l'A/B : journal en `warn` par défaut (`OnPostInitLogging`, sauf `log_verbose` ou `log_level` du toml) ; seules
  des fonctions de démarrage de `torchlight_app.h` perdent leur profil. `.nro` MD5 `f7f1b7f7…` (`nro/final-warn.nro`),
  installé sur la Lite en `torchlight.nro`.

## C4 : la traîne (2026-12-16)

Porté du base (port 795) :
- SDK nfsmw-nx : `sdk/include/rex/trail.h` (tel quel), `sdk/src/core/trail.cpp` (masque du thread auxiliaire 0x3 par défaut,
  `memory_trail_cores` : le cœur 2 est au thread principal ; créé sur le premier cœur du masque), champ `PPCContext::trail`
  (après `v127`), crochets `ThreadStarts`/`ThreadEnds` dans `xthread.cpp` (Execute, Exit, Terminate, destructeur). En plus,
  hors traîne : option CMake `REXGLUE_OUT_DIR` (vide = comme avant) pour qu'une build PC n'écrase pas les bibliothèques de
  `sdk/out/linux-amd64` que chargent les builds de freebuff. État : `switch/patches/nfsmw-sdk-etat-20261216.patch`.
- `switch/tools/prefetch_ahead.py` : genre `trail` (macro `REX_PF_TRAIL` en assembleur, devant le chargement ; chargements
  de vecteurs ; `REX_PF_HAS_TRAIL` et une variable inline de l'en-tête précompilé qui appelle `rex::trail::GameWrites()`
  avant tout thread). Pas les fans (port 787, perdants sur console). Idempotent (vérifié sur le Ryzen).
- `switch/tools/trail_tune.py` : le mode `--census` seul (+ `--minus`) ; `miss_replay.cpp` n'a pas la traîne (les
  enregistrements du lot I2 sont effacés : pas de recherche par le modèle).

Choix des chargements : build census neuve `switch/out-census-c4` (l'ancienne `out-census` ne se reconfigure plus :
fichiers de freebuff-box), session PC de 900 s sur l'écran de l'utilisateur avec la sauvegarde de la Lite
(`switch/census_ville.sh` : menu PC « Load Character », Shakira = 4.TSV, en ville). Census final moins l'instantané de
306 s (le menu et le chargement retirés) : 572 chargements, 79 % des attentes vues ; archivé dans
`census-archive/20261216-C4/`. Estimation des visites par la mesure de la Lite : ~1,6 M/s tous threads (seuil 8 % :
941 K/s, 70 % des attentes ; 20 % : 577 K/s, 58 %).

Console (Lite, 1020/460,8/1600, ville) :
- C4a, 3 chargements provisoires : le thread principal suivi, 100 K visites/s, ordre appris à 99,6 %, juge -5,7 % (12 paires).
- C4, 572 chargements : 1 400 K visites/s, 97,5 % comme la dernière fois, ~785 K lignes demandées/s (PGR3 : 291 K, et perdant) ;
  juge à 30 s (encore en apprentissage) -1,4 % ; un second thread suivi (`XThread…`, 9 % d'un cœur). Sauvegarde identique.
- Session longue (`tests_ab_torchlight/renut/longue.py`, ~14 min en ville) : juge du thread principal en régime **-3,0 %**
  puis **-1,6 %** de CPU par visite avec les demandes (12 paires chacun, seuil -0,5 %) : il garde sa traîne. Le second
  thread : 0 paire, pas de verdict. Sauvegarde 10/10 identique. Le juge compare avec/sans les demandes, pas le coût des
  écritures (8 instructions/visite, ~1,4 M visites/s) : c'est l'A/B global final qui tranche.

## K1 : attentes noyau (2026-12-16) : lot K arrêté

Piles du thread principal en ville (`pilas-archive/20261201-piles-ville-donjon/piles_ville_main.txt`, 18 744
échantillons) : noyau et synchronisation 2,7 % en tout, dont 1,06 % d'attente de variable de condition sous
`sub_821EE1C0` (synchronisation d'image) et ~1,2 % de mutex de l'hôte (`UpdateControllers`, `BillboardsFin`,
`sub_8219D288`). Aucun `NtWaitForSingleObjectEx`/`NtReleaseSemaphore` : pas de sondage de sémaphore, les idées 255-257
n'ont rien à prendre. Le lot K s'arrête là (conclusion prévue par le plan).

## C5 : appels indirects (2026-12-16)

Torchlight n'avait aucun cache par site : chaque `bctrl` lisait la table de répartition (8 octets par instruction
invitée, une ligne et presque une page par cible). `switch/tools/appels_indirects.py` écrit maintenant sur la Switch la
forme du base (`REX_INDIRECT_SHARED`) : un mot de 64 bits par site (section `rex_site_cache`), `RexSiteFind` partagée,
`rex_targets[2048]` (dans le SDK, `xmemory.cpp`), `REX_CALL_INDIRECT_FUNC_AT_COLD` dans la branche « autre cible » des
381 sites promus (248). `Memory::SetFunction` vide la section s'il a été rempli un mot depuis (Torchlight n'écrit la
table qu'au démarrage et au déchargement). Le PC garde le relevé d'avant. `TORCHLIGHT_SITES_PARTAGES_OFF` : l'ancien
appel. Le bloc de l'en-tête précompilé est remplacé (et non plus seulement ajouté) : idempotent (0 écrit au second
passage). Section dans l'ELF : 151 Ko (2 048 + ~16 840 mots).

## Priorité 2 restante : pesée avant portage (2026-12-16)

Méthode : part des échantillons feuilles du thread principal en ville (`piles_ville_main.txt`, 18 744 piles) dans les
fonctions qui contiennent la forme visée : un plafond (la fonction entière), le gain réel n'en est qu'une partie.
- **Vecteurs de pile (268/273/274)** : 26 allers-retours vecteur → pile → scalaire dans 10 fonctions, **0,02 %**. Non porté.
- **Boucles interlocked (207)** : 185 boucles dans 121 fonctions, plafond **0,97 %** (surtout l'allocateur
  `sub_821CD7F8`). Toutes ont la forme `mfmsr; mtmsrd r13,1; lwarx; …; stwcx.; mtmsrd r8,1; bne` (interruptions coupées) que
  l'outil du base ne connaît pas ; et ici `sync`/`lwsync`/`eieio` ne donnent aucun code : le seul ordre est la barrière
  complète de `__sync_bool_compare_and_swap`, à garder (la forme relâchée/acquire du base perdrait l'ordre de `lwsync`
  avant une décrémentation). Gain net estimé ~0,05 % : non porté.
- **Boucles d'octets (181-185/222)** : plafond **0,71 %** (`sub_821C0350` memcmp 0,25 %, fonctions à `strlen`) ; portée
  quand même (décision de l'utilisateur, 2026-12-16) : couche C6 ci-dessous.

## C6 : boucles d'octets (2026-12-16)

`switch/tools/boucles_octets.py` reprend la reconnaissance de `tools/byte_loops.py` du base (mêmes règles : chaque
pointeur avance d'un par tour, chaque octet lu avant que son pointeur avance, une seule étiquette, aucun autre accès)
sur les formes de Torchlight (`REX_LOAD_U8(p.u32 + 0)`, `REX_STORE_U8(d.u32 + 0, v.u8)`, registres `l_`/`ll_` des
passes de registres locaux). Devant la boucle, une ligne `REX_SKIP_*` passe les tours qui ne sortent pas, huit octets à
la fois, et s'arrête devant le dernier : la boucle fait elle-même ce tour, donc registres, champs de condition et sortie
restent les siens. Rien n'est lu au-delà d'une page de 4 Ko que la boucle n'atteindrait pas. Différences avec le base :
pas d'appels « silencieux » en assembleur (idée 233), pas de recensement ; les copies stockent par `REX_STORE_U64/32/16`
(octets dans l'ordre, donc identiques). Macros dans l'en-tête précompilé (pas de changement du SDK) ;
`TORCHLIGHT_BOUCLES_OCTETS_OFF` les rend nulles. Dans `build_switch.sh` après la couche C3 ; idempotente (`--restaurer`).
Test PC des fonctions de saut contre la boucle octet par octet : 2 millions de cas aléatoires (fins de page comprises),
0 écart, ASan propre. 1 010 boucles (contre 286 pour le recognizer de la pesée, plus strict).

Correctif de la traîne (C4) au passage : `trail.cpp` ajoutait 4 Ko aux adresses ≥ 0xE0000000 comme sous Windows ; sur la
Switch `REX_PHYS_HOST_OFFSET` vaut 0 (sans risque pour l'exactitude : seulement un préchargement de la mauvaise ligne pour ces adresses-là).

## Hors campagne : names.toml pour PortZone (liartes/torchlight-nx#2, 2026-12-16)

Demande de l'utilisateur, avant la build finale : à chaque démarrage, `achievements/names.toml` à côté de
`58410A7E.toml` (title_id, puis par succès id, gamerscore, flags, `label_`/`description_`/`locked_<langue>` pour les
langues du jeu), écrit depuis le XDBF de `default.xex` seulement s'il diffère. SDK : `WriteAchievementNames` dans
`src/system/kernel_state.cpp` (appelée par `LoadAchievementsData`), d'après `WriteNamesLocked()` de fnxf_xiii (GPL-3.0) ;
patch d'état régénéré. Vérifié sur la Lite (build instrumentée) : 12 succès, anglais/français/allemand/espagnol (pas
d'italien dans le XDBF), 7 059 octets. Aucun coût en jeu (une fois au démarrage). Le ticket reste à fermer à la publication.

## Build finale : session PGO (2026-12-16)

Build instrumentée sur le Ryzen, `switch/out-pgo` (`-DTORCHLIGHT_PGO=generer -DTORCHLIGHT_LTO=OFF
-DTORCHLIGHT_PILE_NON_VOLATILE=ON -DTORCHLIGHT_OUTILS=OFF -DTORCHLIGHT_MESURE_TLB=OFF`, les options de
`build_joueurs.sh` sauf le LTO), C1-C6 + names.toml : `.nro` 83 176 999 o, MD5 `3e7209e2…` (copie
`tests_ab_torchlight/renut/nro/pgo-gen.nro`/`.elf`, chemins locaux dedans : ne jamais la distribuer). Sur la Lite ; une
manche de contrôle (~40 i/s instrumentée, ville correcte), puis `sdmc:/switch/torchlight/pgo/` vidé (250 fichiers) pour
que la session de l'utilisateur parte de zéro.

## Point d'arrêt du 2026-12-15 au soir (reprise le lendemain)

État exact au moment de l'arrêt :
- Arbre : branche `renut-reports`, dernier commit = ce journal. Arbre de travail propre sauf ce fichier.
- Ryzen : `~/renut-tl/{torchlight,nfsmw-nx,mesa-switch/nvk-sdk}`, build incrémental `~/renut-tl/torchlight/switch/out-c1`
  (ne pas déplacer : chemins absolus dans le cache CMake) contenant C1+C2+C3. Synchro PC → Ryzen :
  rsync de `torchlight` (sans `switch/out-*`, `switch/elf/`, `dist/`, `switch/generated/`) et de `nfsmw-nx` (sans
  `sdk/out/`) ; le code généré du Ryzen reste en place, la chaîne idempotente le repasse. Le script de synchro était dans le
  scratchpad de session (`sync-ryzen.sh`) : le réécrire si perdu.
- Artefacts : `~/renut-tl/nro/c1.{nro,elf}` (Ryzen) ; `tests_ab_torchlight/renut/nro/{c1,c3}.nro`, `c3.elf`.
- Lite (.195) : **C3 est installé en `torchlight.nro`** ; le `.nro` d'origine laissé par freebuff est en
  `torchlight.nro.fb-A` (à remettre en fin de campagne, ou à remplacer par la build finale). Sauvegarde de référence :
  `tests_ab_torchlight/renut/save-avant/` + `save-avant.md5` (10 fichiers), vérifiée identique après la manche C3.
- Scripts console : `tests_ab_torchlight/renut/{pilot,sauvegarde,mesures,round}.py` (FTP .195:5000, sys-botbase :6000,
  identifiants pris dans `../ftp.py`, `ftp.HOTE` forcé à .195).
- Dossiers `switch/out-*` de freebuff-box non supprimables sans droits (attente décision utilisateur/sudo) : `out-j3a`,
  `out-j3b`, `out-pf-off`, `out-piles`, `out-lto89`. À garder : `out-census` (instrumenté), `out-pc` (`image_jeu.bin`),
  `out-pf`, `out-joueurs`.
- **Décision utilisateur (2026-12-15 soir) : on commence par C4 (trail) le 2026-12-16**, les couches moins chères
  (K1, appels indirects, interlocked/boucles d'octets, vecteurs de pile) viennent après. **C4 fait le 2026-12-16** (section C4) ;
  la Lite a maintenant C4 en `torchlight.nro` (`tests_ab_torchlight/renut/nro/c4.{nro,elf}`, Ryzen `~/renut-tl/nro/c4.*`).

## REPRENDRE ICI (2026-12-23) : 1.0.7 préparée, publication à faire

Retour de l'utilisateur sur la build finale : rien à signaler. Préparé le 2026-12-23 :
- `TORCHLIGHT_VERSION` 1.0.7 ; build sur le Ryzen par `OUT=switch/out-final ./switch/build_joueurs.sh` (`OUT` désormais
  réglable), sans `sync_ryzen.sh` : seuls les fichiers modifiés copiés. Tout le code généré a été recompilé
  (`torchlight_pch.h` réécrit à l'identique, donc plus récent), mais le résultat est celui que l'utilisateur a joué
  (`final-warn`) : `.text`, `.data` et symboles identiques, seuls changent la date de build du SDK, l'identifiant de
  build et la version. 249 objets, 249 profils ; `_start` à 0. Pas de nouvel essai sur la Lite.
- `dist/torchlight-nx-1.0.7.zip` : SHA-256 `cfe86b96…`, `.nro` MD5 `9a0e10f6…`, ELF
  `switch/elf/torchlight-joueurs-1.0.7-20261223-2211.elf` ; texte : `dist/RELEASE-1.0.7.md`.
- `switch/patches/nfsmw-sdk.patch` = l'état complet du SDK (l'ancien `nfsmw-sdk-etat-20261216.patch`, qui n'existe plus) ;
  vérifié : appliqué à `66611e3`, il redonne l'arbre de la build.
- README et THIRD_PARTY_NOTICES à jour ; relevés bruts du recensement (`census-archive/**/*.gz`) gardés sur le disque,
  plus versionnés.

Reste, avec l'accord de l'utilisateur : pousser `/srv/freebuff-lab/torchlight-nx` (commit local prêt), créer la release
v1.0.7 (pas de `gh` ici : l'utilisateur la crée), puis fermer liartes/torchlight-nx#2.

## Fait (2026-12-16, ~16 h 30) : retour de l'utilisateur sur la build finale, puis release

Campagne finie (commit `10f36ea`, branche `renut-reports`, rien de poussé). L'utilisateur joue la build finale sur la
Lite et fera son retour en début de prochaine session ; ensuite on prépare la release.

État de la Lite (.195, FTP 5000, sys-botbase 6000) : `/switch/torchlight/` ne contient plus que `torchlight.nro` =
build finale en `warn` (`.nro` MD5 `f7f1b7f7…`, 69 320 231 o ; copies `tests_ab_torchlight/renut/nro/final-warn.{nro,elf}`).
Toutes les autres `.nro` de la carte (fb-A, lotH, lotI4/I5, j3a/j3b, sansRegles, avant-lotI4, pgo-gen, final, ref106)
ont été supprimées à la demande de l'utilisateur ; `final`, `ref106`, `pgo-gen` restent dans `renut/nro/` (à renvoyer
sur la carte avant de relancer `renut/ab_final.sh`). Sauvegarde de référence : `renut/save-avant` (en ville) ; la
progression de l'utilisateur continue : **ne jamais la restaurer sans qu'il le demande**.

À la reprise, dans l'ordre :
1. Recueillir le retour de l'utilisateur (fluidité, combats, plantages éventuels). S'il signale un plantage :
   `/atmosphere/crash_reports` et `fatal_reports` (FTP) et le dernier `/switch/torchlight/logs/torchlight_NNN.log`
   (en `warn` désormais : peu de lignes ; `log_level = "info"` dans un `torchlight.toml` pour plus). Symboliser avec
   `renut/nro/final-warn.elf`.
2. Release (à décider avec l'utilisateur : numéro, a priori 1.0.7, et contenu du texte) :
   - `TORCHLIGHT_VERSION` dans `switch/CMakeLists.txt` (l. 17) : il ne sert qu'aux métadonnées du `.nro` (l. 299), donc
     le profil PGO reste valable. Construire **sur le Ryzen** (le profil vaut pour son `switch/generated`) avec les
     options de `build_joueurs.sh` dans `switch/out-final` (incrémental), ou adapter `build_joueurs.sh` (il construit
     dans `out-joueurs` et zippe dans `dist/`) en gardant `pgo/` du Ryzen ; **ne pas lancer `sync_ryzen.sh` avant**
     (son `--delete` et la synchro de `generated`). Ne pas recopier `pgo/` depuis ailleurs : celui du PC
     (`torchlight/pgo`, archive `pgo-20261216/`) est le même profil.
   - Vérifier : 0 objet sans `.gcda` (comparer `out-*/CMakeFiles/torchlight{,_recomp}.dir/**.obj` aux noms de `pgo/`,
     249 attendus), `_start` à 0, test Lite en ville (`renut/round.py`, ne pas fermer un jeu déjà fermé).
   - Port public `/srv/freebuff-lab/torchlight-nx` (main = 40e40c59, 1.0.6) : y reporter les couches C1-C6, la traîne,
     les appels indirects, les boucles d'octets, names.toml (#2), le journal en `warn`, et l'état du SDK
     (`switch/patches/`). **`git fetch` avant tout** (l'utilisateur modifie parfois le dépôt sur GitHub). Pousser et
     créer la release seulement avec l'accord de l'utilisateur ; fermer liartes/torchlight-nx#2 à la publication.
   - Texte de release : sans chiffres de perf (comme `dist/RELEASE-1.0.6.md`) ; l'A/B final n'a pas montré d'écart
     mesurable (scène plafonnée à 60 i/s), donc ne rien promettre de chiffré.

## REPRENDRE ICI (2026-12-16, ~11 h 30) — FAIT (voir « Build finale et A/B global ») : session PGO de l'utilisateur sur la Lite

Couches C1-C6 faites et commitées (branche `renut-reports`, rien de poussé) ; names.toml (#2) fait. La Lite (.195,
FTP 5000, sys-botbase 6000) a la build instrumentée `out-pgo` (MD5 `3e7209e2…`) en `torchlight.nro`, `pgo/` vide au
départ. **L'utilisateur joue pour de vrai et garde sa progression : ne jamais restaurer l'ancienne sauvegarde.**

À la reprise, dans l'ordre :
1. Demander si la session est finie, sa durée, et s'il est resté 3-4 min après le dernier combat (vidage toutes les
   3 min ; `sdmc:/switch/torchlight/pgo/vidages.txt` en garde la trace).
2. Récupérer `sdmc:/switch/torchlight/pgo/` (FTP, `tests_ab_torchlight/ftp.py`, HOTE .195) dans `torchlight/pgo/`
   (ignoré par git) ; compter les `.gcda` (~250 attendus ; noms `CMakeFiles#torchlight_recomp.dir#generated#…`).
   Archiver une copie (`pgo-20261216/`) et le journal de la session (`/switch/torchlight/logs/`).
3. Sauvegarde : mettre l'ancienne référence de côté (`tests_ab_torchlight/renut/save-avant` → `save-avant-20261215`),
   puis `sauvegarde.py sauver` : la sauvegarde d'après la session devient la référence et la scène de l'A/B.
4. Build finale **sur le Ryzen** (le profil vaut pour son `switch/generated`, qui n'est pas synchronisé depuis le PC) :
   copier `pgo/` vers `ryzen:renut-tl/torchlight/pgo/`, puis
   `OUT=switch/out-final CMAKE_OPTIONS="-DTORCHLIGHT_LTO=ON -DTORCHLIGHT_PILE_NON_VOLATILE=ON -DTORCHLIGHT_PGO=utiliser
   -DTORCHLIGHT_OUTILS=OFF -DTORCHLIGHT_MESURE_TLB=OFF" ./switch/build_switch.sh` (options de `build_joueurs.sh`, sans
   le zip). **Ne pas relancer `switch/sync_ryzen.sh` avant** (son `--delete` retirerait le `pgo/` du Ryzen si le PC ne
   l'a pas ; et les sources doivent rester celles de la build instrumentée). Vérifier le profil : 0 fonction du code
   généré sans profil (seul « number of counters » le perd ; `-Wno-missing-profile` cache un `.gcda` absent).
5. A/B global contre la 1.0.6 publiée (`dist/ref-1.0.6/`, MD5 `e9340763…`) : `tests_ab_torchlight/renut/`, manches
   alternées en ville sur la nouvelle sauvegarde, 1020/460,8/1600, ms/image ; lire « relojes ».
6. Après l'A/B (décision utilisateur 2026-12-16) : `SetDefault("log_level", "warn")` dans `OnPostInitLogging`
   (`src/torchlight_app.h`), pas avant (le profil PGO doit correspondre aux sources de la build instrumentée).
7. Fin de campagne : remettre la build retenue sur la Lite, `torchlight.nro.fb-A` à rendre ou remplacer ; ticket #2
   à fermer à la publication (pas avant).

Copies : `tests_ab_torchlight/renut/nro/` (c1…c6, pgo-gen ; `.nro` + `.elf`). Build : synchro PC → Ryzen
`switch/sync_ryzen.sh`, dossier incrémental `switch/out-c1` (C6) et `switch/out-pgo` (instrumentée).
Si la liste de la traîne change : `switch/census_ville.sh` (PC, écran :0) puis `trail_tune.py --census … --minus …`.
