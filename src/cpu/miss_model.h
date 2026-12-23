// torchlight - modèle des caches de données de la Switch et de l'attente d'un thread (lot I du guide, port de
// renut_nx_ultimate_base app/src/cpu/miss_model.h, batch 3 « game code », idées 204 et 206 ; GPL-3.0, voir
// THIRD_PARTY_NOTICES.md).
//
// Sert aux deux bouts du recensement : le census en direct (src/cpu/miss_census.cpp, build PC) et le rejeu d'un
// enregistrement (tools/miss_replay.cpp, lot I2), pour que les deux disent la même chose.
//
// Cortex-A57 : L1D de 32 Ko, 2 voies, lignes de 64 octets ; L2 de 2 Mo, 16 voies, partagé par les quatre cœurs. Les
// nombres qu'aucun manuel ne donne sont ajustés sur la console (Beautiful Katamari, le titre et les démos, thread
// principal avec cinq jeux de règles de prefetch : 30,5 / 27,0 / 27,2 / 25,9 / 25,2 % d'un cœur ; le modèle dit 30,5 /
// 26,9 / 27,3 / 26,0 / 25,1) : les données du jeu ont 6 des 16 voies de la L2 (le rendu, le pilote, le noyau et le
// code prennent les autres) ; un aller à la mémoire coûte environ 160 cycles à 1 963 MHz (80 ns), un accès à la L2 21
// (mesuré là-bas : 12 ns) ; une dizaine de lignes peuvent être en route vers la L1 et 8 vers la L2 pour les prefetchs.
// Un accès et les instructions autour prennent deux ou trois cycles quand rien n'est en retard ; la fenêtre fait
// environ 16 accès (la file des chargements, plus que les 128 instructions) : un chargement en retard ne bloque le
// thread que lorsqu'il est le plus ancien de ces accès, et un accès à travers un pointeur lui-même en retard ne part
// que quand le pointeur arrive.
//
// Ne mesure pas : ce fichier n'est qu'un modèle, aucun accès invité n'est changé. Il n'est compilé que par le census.
#pragma once

#include <atomic>
#include <cstdint>

namespace torchlight::miss {

constexpr uint32_t kL1Sets = 256, kL2Sets = 2048, kL2MostWays = 16, kMostFills = 32;
// Ce que le rejeu peut recevoir d'autres valeurs (tools/miss_replay.cpp : --l2, --memory, --window).
inline uint64_t kL2Cycles = 21, kMemoryCycles = 160;
inline uint32_t kWindow = 16;
inline uint32_t kFills = 10;      // lignes en route vers la L1
inline uint32_t kFarFills = 8;    // et vers la L2, pour les prefetchs d'un cœur

// La L2 partagée, sans verrou : deux threads dans le même ensemble en même temps peuvent perdre une mise à jour, ce
// qu'un compte supporte.
struct L2 {
  std::atomic<uint32_t> line[kL2Sets][kL2MostWays]{};  // ligne + 1, la plus récente en tête
  int ways = 6;
  bool Touch(uint32_t n) {
    std::atomic<uint32_t>* s = line[n & (kL2Sets - 1)];
    const uint32_t t = n + 1;
    uint32_t carry = t;
    for (int i = 0; i < ways; ++i) {
      const uint32_t old = s[i].load(std::memory_order_relaxed);
      s[i].store(carry, std::memory_order_relaxed);
      if (old == t) return true;
      carry = old;
    }
    return false;
  }
};

// Les pas réguliers d'une ligne : ce que suit le prefetcher du processeur lui-même.
struct Stride {
  uint32_t last = 0, conf = 0;
  int32_t step = 0;
  bool Miss(uint32_t line) {
    const int32_t d = int32_t(line - last);
    conf = d == step && d != 0 && d > -32 && d < 32 ? conf + 1 : 0;
    step = d;
    last = line;
    return conf >= 2;
  }
};

// Un thread. Tag : ce que l'appelant veut retrouver quand le thread attend un accès.
template <class Tag>
struct Thread {
  struct Late {
    uint64_t ready = 0;
    uint32_t when = 0, value = 0;
    bool pointer = false, prefetch = false;  // prefetch : un prefetch qui attend un tampon libre
    Tag tag{};
  };
  uint32_t now = 0;  // accès jusqu'ici
  uint64_t cycles = 0, waited = 0, prefetch_waited = 0, prefetches = 0;
  uint64_t fetched = 0;  // lignes venues de la mémoire, demandées par le programme ou un prefetch : ce que les autres
                         // threads paient

  // L'accès suivant : l'horloge avance, et wait(tag, cycles) dit ce que le thread a attendu.
  template <class Wait>
  void Next(Wait&& wait) {
    ++now;
    cycles += 2 + (now & 1);
    while (tail_ != head_) {
      Late& l = late_[tail_ & 63];
      if (l.ready > cycles) {
        if (now - l.when < kWindow && head_ - tail_ < 60) return;
        const uint64_t stood = l.ready - cycles;
        cycles = l.ready;
        if (l.prefetch) {
          prefetch_waited += stood;
        } else {
          waited += stood;
          wait(l.tag, stood);
        }
      }
      ++tail_;
    }
  }
  struct Result {
    uint64_t ready;
    bool l1_miss, l2_miss;
  };
  // Quand la ligne de ea est là pour cet accès, dont l'adresse est connue au cycle `from`.
  Result Access(L2& l2, Stride& stride, uint32_t ea, uint64_t from = 0) {
    const uint32_t line = ea >> 6;
    uint64_t at = from > cycles ? from : cycles;
    for (uint32_t k = tail_; k != head_; ++k) {
      const Late& l = late_[k & 63];
      if (l.pointer && ea - l.value < 4096u && l.ready > at) at = l.ready;
    }
    if (L1Touch(line)) {
      const Coming& c = coming_[line & 511];
      return {c.line == line && c.ready > at ? c.ready : at, false, false};
    }
    const bool regular = stride.Miss(line), in_l2 = l2.Touch(line) || regular;  // sur un pas : son prefetcher l'avait
                                                                                // déjà amenée
    return {Fetch(line, at, in_l2, false), true, !in_l2};
  }
  // Un autre thread a écrit la ligne : la copie de celui-ci est partie.
  void Lose(uint32_t line) {
    uint32_t* s = l1_[line & (kL1Sets - 1)];
    if (s[0] == line + 1) s[0] = s[1], s[1] = 0;
    else if (s[1] == line + 1) s[1] = 0;
  }
  bool IsLate(uint64_t ready) const { return ready > cycles + 4; }
  void Wait(uint64_t ready, const Tag& tag) { late_[head_++ & 63] = {ready, now, 0, false, false, tag}; }
  // L'accès qui vient d'être fait a chargé ce pointeur : ce qui passe par lui l'attend.
  void Pointer(uint32_t value) {
    if (head_ == tail_) return;
    Late& l = late_[(head_ - 1) & 63];
    if (l.when == now) {
      l.pointer = true;
      l.value = value;
    }
  }
  void Prefetch(L2& l2, uint32_t ea, uint64_t at = 0) {
    ++prefetches;
    cycles += 2;  // l'instruction et son adresse
    const uint32_t line = ea >> 6;
    if (!L1Touch(line)) Fetch(line, at > cycles ? at : cycles, l2.Touch(line), true);
  }
  void PrefetchFar(L2& l2, uint32_t ea, uint64_t at = 0) {  // dans la L2 seulement : aucun tampon de la L1
    ++prefetches;
    cycles += 2;  // l'instruction et son adresse
    const uint32_t line = ea >> 6;
    const uint32_t* s = l1_[line & (kL1Sets - 1)];
    if (s[0] == line + 1 || s[1] == line + 1) return;
    if (l2.Touch(line)) return;
    ++fetched;
    if (at < cycles) at = cycles;
    uint64_t* b = &far_[0];
    for (uint32_t k = 1; k < kFarFills; ++k)
      if (far_[k] < *b) b = &far_[k];
    if (*b > at) Queue(at = *b);
    *b = at + kMemoryCycles;
    coming_[line & 511] = {line, *b};
  }

 private:
  struct Coming {
    uint32_t line = 0xFFFFFFFFu;
    uint64_t ready = 0;
  };
  uint32_t l1_[kL1Sets][2]{};
  Late late_[64];  // late_[tail_..head_), le plus ancien en tête
  uint32_t head_ = 0, tail_ = 0;
  Coming coming_[512];
  uint64_t fill_[kMostFills]{}, far_[kMostFills]{};

  bool L1Touch(uint32_t line) {
    uint32_t* s = l1_[line & (kL1Sets - 1)];
    const uint32_t t = line + 1;
    if (s[0] == t) return true;
    const bool hit = s[1] == t;
    s[1] = s[0];
    s[0] = t;
    return hit;
  }
  // Un prefetch qui ne trouve pas de tampon libre reste dans la fenêtre jusqu'à ce qu'il y en ait un, comme un
  // chargement en retard.
  void Queue(uint64_t ready) {
    if (head_ - tail_ < 62) late_[head_++ & 63] = {ready, now, 0, false, true, {}};
  }
  // Une ligne venue de la L2 ou de la mémoire, demandée à `at` : quand elle est là.
  uint64_t Fetch(uint32_t line, uint64_t at, bool in_l2, bool prefetch) {
    uint64_t* b = &fill_[0];
    for (uint32_t k = 1; k < kFills; ++k)
      if (fill_[k] < *b) b = &fill_[k];
    if (*b > at) {
      at = *b;
      if (prefetch) Queue(at);
    }
    const Coming& c = coming_[line & 511];
    fetched += !in_l2;
    *b = in_l2 ? (c.line == line && c.ready > at ? c.ready : at) + kL2Cycles : at + kMemoryCycles;  // ou encore en
                                                                                                    // route vers la L2
    coming_[line & 511] = {line, *b};
    return *b;
  }
};

// Les derniers pointeurs chargés par un thread : par lequel une adresse passe (0 à 4 095 octets derrière lui, le plus
// récent d'abord).
template <class Site>
struct Pointers {
  static constexpr uint32_t kMost = 256;
  struct Entry {
    uint32_t value = 0, when = 0;
    Site site{};
  } at[kMost];
  uint32_t head = 0;
  struct Source {
    Site site{};
    uint32_t off = 0, lead = 0;
  };
  Source Find(uint32_t ea, uint32_t now) const {
    for (uint32_t k = 1; k <= kMost; ++k) {
      const Entry& l = at[(head - k) & (kMost - 1)];
      if (!l.site) break;
      const uint32_t off = ea - l.value;
      if (off < 4096) return {l.site, off, now - l.when};
    }
    return {};
  }
  // Une entrée par valeur : le premier chargement d'un pointeur depuis un moment est celui depuis lequel un prefetch
  // peut regarder devant.
  void Add(uint32_t value, uint32_t now, Site site) {
    for (uint32_t k = 1; k <= 24; ++k)
      if (at[(head - k) & (kMost - 1)].value == value) return;
    at[head++ & (kMost - 1)] = {value, now, site};
  }
};

}  // namespace torchlight::miss
