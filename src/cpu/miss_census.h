// torchlight - recensement des défauts de cache (option CMake TORCHLIGHT_MISS_CENSUS, build PC ; port de
// renut_nx_ultimate_base app/src/cpu/miss_census.h, batch 3 « game code », idée 173 ; GPL-3.0, voir
// THIRD_PARTY_NOTICES.md).
//
// Chaque chargement et chaque magasin du code généré passent par un modèle des caches de la Switch (L1D de 32 Ko à
// deux voies par thread, L2 de 2 Mo à seize voies partagée), compté par ligne de source : quelles instructions
// invitées ratent, et quels défauts un prefetcher à pas couvre déjà. Et d'où vient chaque adresse qui rate : les
// derniers pointeurs chargés par le thread sont gardés, et un défaut à pointeur + décalage (0 à 4 095 octets) est
// imputé au chargement qui a ramené le pointeur, avec son décalage et combien d'accès plus tôt il a été chargé. C'est
// ce qu'un prefetch demande : la prochaine valeur de quel chargement regarder, et quelles lignes derrière lui.
// miss_census.cpp écrit logs/miss_census.txt ; switch/tools/miss_report.py le lit.
//
// Un défaut n'est pas compté pour un mais par le temps où le thread resterait immobile, en défauts : le modèle a la
// fenêtre du processeur (le résultat d'un chargement peut être en retard d'environ 36 accès avant que tout n'attende),
// ses six tampons de remplissage de ligne et les lignes en route, donc des défauts qui se recouvrent coûtent ce que
// coûte le premier, et un derrière un pointeur lui-même en retard coûte toute la chaîne.
//
// Un enregistrement : tant que logs/miss_trace.go existe, chaque accès va dans logs/miss_trace_<N>.bin (12 octets :
// l'adresse, la valeur reçue par un chargement 32 bits, le site, le genre, le thread ; le fichier est retiré quand il y
// en a assez), et les lignes des sites dans logs/miss_trace_sites.txt. lot I2 : tools/miss_replay.cpp le relit.
//
// Inclus à la fin de l'en-tête précompilé généré (switch/tools/miss_census.py), après toutes les étapes qui
// définissent une macro d'accès. Le lancer avec les copies post-codegen coupées, pour que le census compte le code que
// le joueur exécute.
#pragma once
#if defined(TORCHLIGHT_MISS_CENSUS)
#include <cstdint>

#include <simde/x86/sse4.1.h>

#include "cpu/miss_model.h"

struct RexMissSite;
// Un accès qui rate derrière un pointeur : le décalage en octets (exact : les objets ne sont pas forcément alignés sur
// la ligne de 64 octets, donc le début d'une ligne compté depuis le pointeur est une autre ligne pour un autre objet)
// et la ligne de code qui le fait.
struct RexMissLine {
  uint16_t off = 0xFFFF;
  const RexMissSite* by = nullptr;
  uint64_t misses = 0, lead = 0;  // misses : cycles attendus ; lead : accès entre le chargement du pointeur et cet
                                  // accès, pondérés par les cycles
};
struct RexMissSite {
  const char* file;
  uint32_t line;
  bool store = false;          // un magasin : le tampon de store cache ses défauts, mais un chargement qui suit sur la
                               // ligne attend
  uint32_t registered = 0, id = 0, trace = 0;  // trace : son numéro dans un enregistrement, à partir de 1
  uint64_t n = 0, l1 = 0, l2 = 0;
  uint64_t stall = 0;          // cycles où le thread est resté immobile pour les accès de cette ligne
  uint64_t silent = 0;         // un magasin : combien de fois la mémoire contenait déjà la valeur (lot I5)
  torchlight::miss::Stride stride;
  // comme chargement de pointeurs
  uint32_t last_ea = 0;
  int32_t step = 0;            // la dernière distance entre deux chargements ici, en octets
  int32_t usual = 0;           // la distance habituelle, au vote majoritaire (la dernière peut être le saut vers un
                               // autre tableau)
  uint32_t usual_votes = 0;
  uint64_t regular = 0;        // chargements dont la distance était celle d'avant
  uint32_t last_when = 0, gaps = 0;
  uint64_t gap = 0;            // accès d'un chargement ici au suivant, cumulés sur `gaps` d'entre eux
  uint32_t last_value = 0;
  int32_t value_step = 0;      // la dernière distance entre deux pointeurs chargés ici (objets alloués côte à côte)
  uint32_t value_old = 0;      // une distance vue avant, gardée : ce qu'elles étaient pour la plupart
  uint64_t value_regular = 0;  // pointeurs à cette distance habituelle
  uint32_t link = 0;           // une liste : l'adresse de ce chargement était à `link` octets dans ce qu'il a chargé la
                               // fois d'avant
  uint64_t chained = 0;        // combien de fois, avec le même link
  // Où ce pointeur lui-même se trouve : `parent_off` octets dans la cible du pointeur d'un autre site (au vote
  // majoritaire, par échantillons).
  const RexMissSite* parent = nullptr;
  uint32_t parent_off = 0, parent_votes = 0, parent_tries = 0, parent_hits = 0;
  uint64_t behind = 0;         // cycles attendus derrière les pointeurs chargés par cette ligne
  RexMissLine lines[32];
  RexMissSite* next = nullptr;
};
void RexMissHit(RexMissSite& site, uint32_t ea);
void RexMissLoaded(RexMissSite& site, uint32_t ea, uint32_t value);

// L'accès compté, et où il se trouve depuis base (avec REX_PHYS_HOST_OFFSET, comme les macros du pch : sans lui les
// magasins par la vue 0xE0000000 tombent une page à côté sous Windows).
extern thread_local RexMissSite* rex_miss_last;  // le dernier site passé par le modèle
#define REX_MISS_STORE_(T, SWAP, ea, y) ({ static RexMissSite rex_ms_{__FILE__, __LINE__, true}; const T rex_mv_ = (T)SWAP(y); \
                                           const u32 rex_mea_ = (u32)(ea); RexMissHit(rex_ms_, rex_mea_); \
                                           volatile T* const rex_mp_ = (volatile T*)(base + rex_mea_ + REX_PHYS_HOST_OFFSET(rex_mea_)); \
                                           rex_ms_.silent += *rex_mp_ == rex_mv_; (void)(*rex_mp_ = rex_mv_); })
// Un magasin vectoriel prend son adresse par REX_RAW_ADDR comme un chargement vectoriel : le magasin lui-même dit
// lequel c'était.
[[gnu::always_inline]] static inline void rex_miss_store_v_(const uint8_t* base, simde__m128i* p, simde__m128i v) {
  if ((size_t)((const uint8_t*)p - base) < 0x100002000ull) rex_miss_last->store = true;
  if (rex_miss_last->store && simde_mm_movemask_epi8(simde_mm_cmpeq_epi8(*p, v)) == 0xFFFF) ++rex_miss_last->silent;
  simde_mm_store_si128(p, v);
}
#define REX_MISS_(ea) ({ static RexMissSite rex_ms_{__FILE__, __LINE__}; const u32 rex_mea_ = (u32)(ea); \
                         RexMissHit(rex_ms_, rex_mea_); (size_t)rex_mea_ + REX_PHYS_HOST_OFFSET(rex_mea_); })
#undef REX_LOAD_U8
#undef REX_LOAD_U16
#undef REX_LOAD_U32
#undef REX_LOAD_U64
#define REX_LOAD_U8(x) (*(volatile u8*)(base + REX_MISS_(x)))
#define REX_LOAD_U16(x) __builtin_bswap16(*(volatile u16*)(base + REX_MISS_(x)))
#define REX_LOAD_U32(x) ({ static RexMissSite rex_ms_{__FILE__, __LINE__}; const u32 rex_mea_ = (u32)(x); \
                           RexMissHit(rex_ms_, rex_mea_); \
                           const u32 rex_mv_ = __builtin_bswap32(*(volatile u32*)(base + rex_mea_ + REX_PHYS_HOST_OFFSET(rex_mea_))); \
                           RexMissLoaded(rex_ms_, rex_mea_, rex_mv_); rex_mv_; })
#define REX_LOAD_U64(x) __builtin_bswap64(*(volatile u64*)(base + REX_MISS_(x)))
#undef REX_LOAD_D_U8
#undef REX_LOAD_D_U16
#undef REX_LOAD_D_U32
#undef REX_LOAD_D_U64
#define REX_LOAD_D_U8(r, d) REX_LOAD_U8((u32)(r) + (d))
#define REX_LOAD_D_U16(r, d) REX_LOAD_U16((u32)(r) + (d))
#define REX_LOAD_D_U32(r, d) REX_LOAD_U32((u32)(r) + (d))
#define REX_LOAD_D_U64(r, d) REX_LOAD_U64((u32)(r) + (d))
#undef REX_LOAD_D_U64_R
#undef REX_LOAD_D_U32_R
#define REX_LOAD_D_U64_R(r, d) REX_LOAD_D_U64(r, d)
#define REX_LOAD_D_U32_R(r, d) REX_LOAD_D_U32(r, d)
#undef REX_STORE_U8
#undef REX_STORE_U16
#undef REX_STORE_U32
#undef REX_STORE_U64
#define REX_STORE_U8(x, y) REX_MISS_STORE_(u8, , x, y)
#define REX_STORE_U16(x, y) REX_MISS_STORE_(u16, __builtin_bswap16, x, y)
#define REX_STORE_U32(x, y) REX_MISS_STORE_(u32, __builtin_bswap32, x, y)
#define REX_STORE_U64(x, y) REX_MISS_STORE_(u64, __builtin_bswap64, x, y)
#undef REX_STORE_D_U8
#undef REX_STORE_D_U16
#undef REX_STORE_D_U32
#undef REX_STORE_D_U64
#define REX_STORE_D_U8(r, d, y) REX_STORE_U8((u32)(r) + (d), y)
#define REX_STORE_D_U16(r, d, y) REX_STORE_U16((u32)(r) + (d), y)
#define REX_STORE_D_U32(r, d, y) REX_STORE_U32((u32)(r) + (d), y)
#define REX_STORE_D_U64(r, d, y) REX_STORE_U64((u32)(r) + (d), y)
// Accès vectoriels et dcbz : tous passent par REX_RAW_ADDR, qui devient un accès compté.
#undef REX_RAW_ADDR
#define REX_RAW_ADDR(x) (base + REX_MISS_(x))
// Les prefetchs du jeu (dcbt, dcbtst) : rien ne les attend. Le code généré de torchlight ne les écrit pas encore ;
// les deux fonctions servent au lot I3 (règles de prefetch passées par le modèle).
void RexMissPrefetch(uint32_t ea);
void RexMissPrefetchFar(uint32_t ea);
#define simde_mm_store_si128(p, v) rex_miss_store_v_(base, (simde__m128i*)(p), (v))
#endif
