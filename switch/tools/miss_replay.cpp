// torchlight - une trace des accès mémoire du jeu (census PC, logs/miss_trace.go) repassée dans le modèle de caches de la
// Switch, avec n'importe quel jeu de règles de prefetch (lot I2 ; port de renut_nx_ultimate_base tools/miss_replay.cpp,
// GPL-3.0). Un jeu de règles par seconde et par cœur, pour que switch/tools/prefetch_tune.py en essaie des milliers.
//
//   clang++ -std=c++23 -O3 -I src switch/tools/miss_replay.cpp -o switch/out-census/miss_replay
//   miss_replay TRACE.bin [TRACE.bin ...] --sets ENSEMBLES [--ways 6] [--memory 160] [--l2 21] [--window 16]
//       [--snoop 40] [--fills 10] [--far 8] [--jobs 8] [--loads SITE,...] [--drop THREAD,...]
//       une ligne par ensemble : nom, cycles en tout, lignes venues de la mémoire, puis par thread : cycles, attendus
//       sur des chargements, attendus par des prefetchs, prefetchs
//   miss_replay TRACE.bin [...] --sets ENSEMBLES --census SITES SORTIE   l'attente du premier ensemble, au format du census
//   avec --serve, aussi « mine|ATTENTES|SORTIE » : ATTENTES nomme les sites qui attendent ; SORTIE reçoit ce qui a dit
//       leur adresse auparavant : « <site qui attend> <site antérieur> a|v <distance> <sur 1000 attentes> <accès avant> »
//       (a : depuis son adresse, v : depuis le mot qu'elle a reçu)
//   miss_replay TRACE.bin [...] --serve   les traces restent chargées : les ensembles sur l'entrée standard, puis « go »
//       (leurs lignes, puis « done ») ou « census|SITES|SORTIE », encore et encore (switch/tools/prefetch_tune.py)
//
// ENSEMBLES : « set NOM » puis ses règles, une par ligne, comme app/src/cpu/hot/prefetch_ahead.txt du base mais avec le
// numéro du site dans la trace pour l'adresse : « <site> lines 64 128f », « <site> ahead 128 », « <site> list <lien> ... »,
// « <site> array <pas> ... », « <site> via <pas> <champ> ... », « <site> path2 <pas> <f1> <f2> ... », path3,
// « <site> log <visites> <bits> ... » (ce qui est venu tant de visites plus tard la dernière fois), « <site> logat ... »
// (idem des adresses elles-mêmes), « <site> rel <pas> ... » (pgr4-nx : un mot ajouté à une base avant d'être une adresse,
// --rel FICHIER dit où cette adresse sert).
#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

#include "cpu/miss_model.h"

using namespace torchlight::miss;

struct Access {
  uint32_t ea, value, what;  // what : le site (20 bits), 1 << 20 un magasin, 2 << 20 un prefetch du jeu, le thread << 24
};
struct Rule {
  enum Kind { kLines, kAhead, kList, kLog, kLogAt, kArray, kVia, kRel } kind;  // kVia : path2 et path3 aussi, avec plus de champs
  int step = 0;
  std::vector<int> fields;
  int bits = 0;       // kLog, kLogAt : de ses 2^bits mots (step : combien de visites d'avance)
  int place = 0;      // dans son ensemble
  std::vector<std::pair<int, bool>> off;  // le décalage, et s'il va dans la L2 seulement
};
// Où une avance suit une supposition (switch/tools/prefetch_ahead.py, rex_pf_object_).
static bool Object(uint32_t p) { return p - 0xA0000000u < 0x5FD00000u && (p & 3) == 0; }
struct Set {
  std::string name;
  std::vector<std::pair<uint32_t, Rule>> rules;
};

// Ce que valait un mot de 32 bits à un moment de la trace, d'après ses chargements (le suivant, ou à défaut le dernier
// d'avant).
struct Values {
  struct At {
    uint32_t ea, when, value;
    bool operator<(const At& o) const { return ea != o.ea ? ea < o.ea : when < o.when; }
  };
  std::vector<At> at;
  void Build(const std::vector<Access>& t) {
    at.reserve(t.size() / 3);
    for (size_t i = 0; i < t.size(); ++i)
      if (t[i].value) at.push_back({t[i].ea, uint32_t(i), t[i].value});
    std::sort(at.begin(), at.end());
  }
  uint32_t Get(uint32_t ea, uint32_t when) const {
    auto i = std::lower_bound(at.begin(), at.end(), At{ea, when, 0});
    if (i != at.end() && i->ea == ea) return i->value;
    if (i != at.begin() && (i - 1)->ea == ea) return (i - 1)->value;
    return 0;
  }
};

// Les comptes du census pour un site (seulement avec --census).
struct Line {
  uint16_t off = 0xFFFF;
  uint32_t by = 0;
  uint64_t misses = 0, lead = 0;
};
struct Site {
  uint64_t n = 0, l1 = 0, l2 = 0, stall = 0, regular = 0, gap = 0, gaps = 0, value_regular = 0, chained = 0, behind = 0;
  uint32_t last_ea = 0, last_when = 0, last_value = 0, link = 0, value_old = 0;
  int32_t step = 0, usual = 0, value_step = 0;  // usual : la distance entre deux visites qu'elles avaient pour la plupart
  uint32_t usual_votes = 0;
  uint32_t parent = 0, parent_off = 0, parent_votes = 0, parent_tries = 0, parent_hits = 0;
  Line lines[32];
};
struct Tag {
  uint32_t site = 0;
  Pointers<uint32_t>::Source from{};
};
struct GuestThread {
  Thread<Tag> time;
  Pointers<uint32_t> pointers;
};

static void Count(Site& s, const Pointers<uint32_t>::Source& from, uint32_t by) {
  Line* low = &s.lines[0];
  for (Line& q : s.lines) {
    if (q.off == from.off && q.by == by) {
      ++q.misses;
      q.lead += from.lead;
      return;
    }
    if (q.misses < low->misses) low = &q;
  }
  *low = {uint16_t(from.off), by, low->misses + 1, from.lead * (low->misses + 1)};
}

// Lignes qu'un autre thread a écrites en dernier : la ligne est dans la L1 de ce cœur et doit venir de là (--snoop : ce
// que cela prend de plus qu'un accès à la L2). Par ligne, la plus récente de celles qui partagent une place.
static uint64_t g_snoop = 40;
struct Writers {
  struct At {
    uint32_t line = 0xFFFFFFFFu;
    uint8_t thread = 0;
  };
  std::vector<At> at = std::vector<At>(1 << 18);
  At& Of(uint32_t line) { return at[(line * 0x9E3779B1u) >> 14]; }
};

struct Result {
  uint64_t fetched = 0, accesses[256]{}, cycles[256]{}, waited[256]{}, prefetch_waited[256]{}, prefetches[256]{};
};

// pgr4-nx : ce qui a dit l'adresse d'une attente auparavant. Les derniers accès de chaque thread sont gardés ; à une
// attente d'un des sites demandés, la distance de chacun d'eux à l'adresse qui manque est comptée, depuis sa propre
// adresse et depuis le mot qu'il a chargé. Une distance qui revient encore et encore est une règle : « ahead » ou
// « lines » à cet endroit antérieur, dans une autre fonction, là où l'objet a été touché ou son pointeur lu bien avant.
struct Mine {
  struct Seen {
    uint32_t count = 0;
    uint64_t lead = 0;
  };
  struct Wait {
    uint32_t n = 0, samples = 0, all = 0;  // les attentes de cette trace et les échantillons ; les échantillons de toutes
    std::unordered_map<uint64_t, Seen> by;  // le site antérieur (20 bits), le genre, la distance
  };
  static constexpr uint32_t kBack = 1024, kSamples = 384;
  std::unordered_map<uint32_t, Wait> waits;
  struct Ring {
    std::vector<uint32_t> ea = std::vector<uint32_t>(kBack), value = std::vector<uint32_t>(kBack), site = std::vector<uint32_t>(kBack);
    uint32_t n = 0;
  };
  std::unique_ptr<Ring> rings[256];
  std::vector<uint32_t> mark;  // par site : la dernière attente qui l'a rencontré, pour que seul son dernier accès compte
  uint32_t stamp = 0;

  void Access(uint32_t th, uint32_t site, uint32_t ea, uint32_t value) {
    if (!rings[th]) rings[th] = std::make_unique<Ring>();
    Ring& r = *rings[th];
    const uint32_t k = r.n++ & (kBack - 1);
    r.ea[k] = ea, r.value[k] = value, r.site[k] = site;
  }
  void Late(uint32_t th, uint32_t site, uint32_t ea) {
    const auto it = waits.find(site);
    if (it == waits.end() || !rings[th]) return;
    Wait& w = it->second;
    if (w.samples >= kSamples || (w.n++ & 3) != 0) return;  // une sur quatre, pour que les échantillons ne soient pas tous d'un même moment
    ++w.samples;
    ++w.all;
    ++stamp;
    const Ring& r = *rings[th];
    for (uint32_t back = 1; back <= std::min(r.n, kBack); ++back) {
      const uint32_t k = (r.n - back) & (kBack - 1), from = r.site[k];
      if (from >= mark.size()) mark.resize(from + 4096);
      if (mark[from] == stamp) continue;
      mark[from] = stamp;
      if (back < 12) continue;  // trop tard pour aider
      const auto Add = [&](uint32_t at, uint64_t kind) {
        const int32_t d = int32_t(ea - at);
        if (d <= -65000 || d >= 65000) return;
        Seen& s = w.by[uint64_t(from) << 32 | kind << 31 | uint32_t(d + 65536)];
        ++s.count;
        s.lead += back;
      };
      Add(r.ea[k], 0);
      if (r.value[k] >= 0x10000u) Add(r.value[k], 1);
    }
    if ((w.all & 31) == 0) std::erase_if(w.by, [&](const auto& x) { return x.second.count * 12 < w.all; });
  }
};

static bool g_drop[256];             // threads laissés de côté (--drop) : ceux qui n'attendent presque jamais, pour une recherche plus rapide
static std::vector<uint8_t> g_loads;  // par site : un magasin qui est un chargement maintenant (--loads : tools/silent_stores.py)

// pgr4-nx : les mots qui ne sont pas des pointeurs mais le deviennent quand une base s'y ajoute (le graphe audio de PGR4 :
// les entrées de chaque nœud sont des décalages dans son bloc). --rel : une ligne par mot, « <site du chargement du mot>
// <site du premier accès par la somme> <déplacement> <décalage du mot>> » (switch/tools/prefetch_ahead.py, relative()).
struct Relative {
  uint32_t use = 0;
  int disp = 0, shift = 0;
};
static std::vector<Relative> g_relative;              // par le site du mot
static std::vector<std::vector<uint32_t>> g_used_by;  // par le site de l'accès : les mots

static void Run(const std::vector<Access>& trace, const Values& values, uint32_t sites, const Set& set, int ways, Result& out, std::vector<Site>* census, Mine* mine = nullptr) {
  std::vector<std::vector<const Rule*>> at(sites + 1);
  for (const auto& r : set.rules)
    if (r.first <= sites) at[r.first].push_back(&r.second);
  auto l2 = std::make_unique<L2>();
  l2->ways = ways;
  std::vector<Stride> stride(sites + 1);
  std::unique_ptr<GuestThread> threads[256];
  Stride none;
  Writers writers;
  struct Log {  // celui d'une règle kLog, comme le jeu l'a (rex_pf_log_) et où il se trouve (ses lignes prennent aussi la place des caches)
    std::vector<uint32_t> at, found;
    uint32_t ea = 0, w = 0, r = 0, missed = 0xFFFFFFF0u;
    Stride writes, reads;
  };
  std::vector<Log> logs(set.rules.size());
  struct Word {  // un mot relatif qui vient d'être chargé
    uint32_t ea = 0, value = 0;
    uint8_t thread = 0;
    bool on = false;
  };
  std::vector<Word> words(g_relative.size());
  uint32_t room = 0x10000000u;
  for (size_t k = 0; k < set.rules.size(); ++k)
    if (const Rule& r = set.rules[k].second; r.kind == Rule::kLog || r.kind == Rule::kLogAt) {
      logs[k].at.resize(size_t(1) << r.bits);
      logs[k].found.resize(size_t(1) << (r.bits - 3));
      logs[k].ea = room;
      room += (64u + (4u << r.bits) + (4u << (r.bits - 3)) + 63u) & ~63u;
    }
  for (size_t i = 0; i < trace.size(); ++i) {
    const Access& a = trace[i];
    const uint32_t site = a.what & 0xFFFFF, kind = (a.what >> 20 & 0xF) & ~uint32_t(site < g_loads.size() && g_loads[site]), th = a.what >> 24;
    if (!threads[th]) threads[th] = std::make_unique<GuestThread>();
    GuestThread& g = *threads[th];
    Thread<Tag>& t = g.time;
    if (kind & 2) {
      t.Prefetch(*l2, a.ea);
      t.Prefetch(*l2, a.ea + 64);
      continue;
    }
    ++out.accesses[th];
    t.Next([&](const Tag& l, uint64_t stood) {
      if (!census) return;
      (*census)[l.site].stall += stood;
      if (l.from.site) (*census)[l.from.site].behind += stood;
    });
    const auto Ask = [&](const Rule& r, uint32_t p, uint64_t when) {
      if (p < 0x10000u) return;
      for (const auto& [off, far] : r.off) far ? t.PrefetchFar(*l2, p + uint32_t(off), when) : t.Prefetch(*l2, p + uint32_t(off), when);
    };
    const auto Read = [&](uint32_t ea, uint64_t from) {  // le chargement de l'avance lui-même, son échange d'octets, son test
      t.cycles += 5;     // sept instructions : les tests, l'échange, la somme
      const auto x = t.Access(*l2, none, ea, from);
      if (t.IsLate(x.ready)) t.Wait(x.ready, {});
      return x.ready;
    };
    for (const Rule* r : at[site])
      if (r->kind == Rule::kAhead) Ask(*r, a.ea, 0);
    if (site < g_used_by.size())
      for (const uint32_t from : g_used_by[site]) {
        Word& w = words[from];
        if (!w.on || w.thread != th) continue;
        w.on = false;
        const Relative& q = g_relative[from];
        const uint32_t p = a.ea - uint32_t(q.disp), base = p - (w.value << q.shift);
        if (census && p >= 0x10000u) g.pointers.Add(p, t.now, from);
        for (const Rule* r : at[from])
          if (r->kind == Rule::kRel && ((w.ea ^ (w.ea + uint32_t(r->step))) >> 12) == 0) {
            const uint64_t when = Read(w.ea + uint32_t(r->step), 0);
            Ask(*r, base + (values.Get(w.ea + uint32_t(r->step), uint32_t(i)) << q.shift), when);
          }
      }
    for (const Rule* r : at[site])
      if ((r->kind == Rule::kArray || r->kind == Rule::kVia) && ((a.ea ^ (a.ea + uint32_t(r->step))) >> 12) == 0) {
        uint64_t when = Read(a.ea + uint32_t(r->step), 0);
        uint32_t p = values.Get(a.ea + uint32_t(r->step), uint32_t(i));
        bool there = true;
        for (const int f : r->fields) {
          if (!(there = Object(p))) break;
          when = Read(p + uint32_t(f), when);
          p = values.Get(p + uint32_t(f), uint32_t(i));
        }
        if (there) Ask(*r, p, when);
      }
    const auto Follow = [&](const Rule& rule, uint32_t p, uint64_t from) {
      Log& g = logs[size_t(rule.place)];
      const uint32_t m = uint32_t(g.at.size()) - 1, index = g.ea + 64 + 4 * (m + 1);
      t.cycles += 7;  // une vingtaine d'instructions
      const auto state = t.Access(*l2, none, g.ea, 0);
      const auto was = t.Access(*l2, g.reads, g.ea + 64 + 4 * (g.r & m), state.ready);
      t.Access(*l2, g.writes, g.ea + 64 + 4 * (g.w & m), state.ready);
      if (t.IsLate(was.ready)) t.Wait(was.ready, {});
      const bool same = g.at[g.r & m] == p;
      if (same) ++g.r;
      if (!same || !(g.w & 7)) {
        t.cycles += 12;
        const uint32_t h = (p * 0x9E3779B1u) >> (35 - rule.bits);
        const auto f = t.Access(*l2, none, index + 4 * h, from);
        if (t.IsLate(f.ready)) t.Wait(f.ready, {});
        if (!same) {
          uint32_t d = 1;
          while (d < 8 && !(g.w - g.r > d && g.at[(g.r + d) & m] == p)) ++d;
          if (d < 8) {
            g.r += d + 1;
          } else {
            const uint32_t c = g.found[h];
            if (g.w - g.missed == 1 && g.w - c - 1 < m - 8 && g.at[c & m] == p) g.r = c + 1;
            g.missed = g.w;
          }
          if (g.w - g.r > m - 8) g.r = g.w - m / 2;
        }
        if (!(g.w & 7)) g.found[h] = g.w;
      }
      g.at[g.w++ & m] = p;
      Ask(rule, g.at[(g.r + uint32_t(rule.step) - 1) & m], was.ready);
    };
    for (const Rule* r : at[site])
      if (r->kind == Rule::kLogAt) Follow(*r, a.ea, 0);
    auto x = t.Access(*l2, stride[site], a.ea);
    const bool store = kind & 1;
    if (g_snoop) {
      Writers::At& w = writers.Of(a.ea >> 6);
      if (w.line == a.ea >> 6 && w.thread != th) {
        if (x.l1_miss && !x.l2_miss) x.ready += g_snoop;
        w.line = 0xFFFFFFFFu;     // maintenant partagée, ou celle de ce thread
      }
      if (store) {
        w = {a.ea >> 6, uint8_t(th)};
        for (int k = 0; k < 256 && (k < 16 || threads[k]); ++k)
          if (k != int(th) && threads[k]) threads[k]->time.Lose(a.ea >> 6);
      }
    }
    const bool late = !store && t.IsLate(x.ready);
    if (mine) {
      if (late) mine->Late(th, site, a.ea);
      mine->Access(th, site, a.ea, a.value);
    }
    if (census) {
      Site& s = (*census)[site];
      ++s.n;
      s.l1 += x.l1_miss;
      s.l2 += x.l2_miss;
      Pointers<uint32_t>::Source from;
      if (late || x.l2_miss) from = g.pointers.Find(a.ea, t.now);
      if (from.site && !store && (x.l2_miss || x.ready > t.cycles + 2 * kL2Cycles)) Count((*census)[from.site], from, site);
      if (late) t.Wait(x.ready, {site, from});
    } else if (late) {
      t.Wait(x.ready, {site, {}});
    }
    if (site < words.size() && g_relative[site].use) words[site] = {a.ea, a.value, uint8_t(th), true};
    if (!a.value) continue;
    if (late) t.Pointer(a.value);
    for (const Rule* r : at[site]) {
      if (r->kind == Rule::kLines) Ask(*r, a.value, x.ready);
      if (r->kind == Rule::kLog) Follow(*r, a.value, x.ready);
      if (r->kind == Rule::kList && Object(a.value)) Ask(*r, values.Get(a.value + uint32_t(r->step), uint32_t(i)), Read(a.value + uint32_t(r->step), x.ready));
    }
    if (!census) continue;
    Site& s = (*census)[site];
    const int32_t d = int32_t(a.ea - s.last_ea);
    if (d == s.step && d) ++s.regular;
    if (d == s.usual) ++s.usual_votes;
    else if (!s.usual_votes) s.usual = d, s.usual_votes = 1;
    else --s.usual_votes;
    s.step = d;
    s.last_ea = a.ea;
    if (const uint32_t link = a.ea - s.last_value; link < 4096) {
      if (link == s.link) ++s.chained;
      s.link = link;
    }
    if (const uint32_t gap = t.now - s.last_when; gap < 20000) s.gap += gap, ++s.gaps;
    s.last_when = t.now;
    if (const int32_t vd = int32_t(a.value - s.last_value); vd) {
      if (vd == s.value_step) ++s.value_regular, ++s.value_old;
      else if (!s.value_old) s.value_step = vd, s.value_old = 1, s.value_regular = 1;
      else --s.value_old;
    }
    s.last_value = a.value;
    if (a.value < 0x10000u || a.value >= 0xFFFF0000u) continue;
    ++s.parent_tries;
    if (const auto up = g.pointers.Find(a.ea, t.now); up.site) {
      if (up.site == s.parent && up.off == s.parent_off) ++s.parent_votes, ++s.parent_hits;
      else if (!s.parent_votes) s.parent = up.site, s.parent_off = up.off, s.parent_votes = s.parent_hits = 1;
      else --s.parent_votes;
    }
    g.pointers.Add(a.value, t.now, site);
  }
  for (int k = 0; k < 256; ++k)
    if (threads[k]) {
      const Thread<Tag>& t = threads[k]->time;
      out.cycles[k] += t.cycles;
      out.fetched += t.fetched;
      out.waited[k] += t.waited;
      out.prefetch_waited[k] += t.prefetch_waited;
      out.prefetches[k] += t.prefetches;
    }
}

// Les ensembles jusqu'à la fin du fichier, ou jusqu'à une ligne « go » ou « census|SITES|SORTIE » (ses parties dans
// `order` ; les chemins peuvent contenir des espaces).
static std::vector<Set> ReadSets(std::FILE* f, std::vector<std::string>* order) {
  std::vector<Set> sets;
  static char line[1 << 16];
  while (std::fgets(line, sizeof line, f)) {
    if (order && (!std::strncmp(line, "census|", 7) || !std::strncmp(line, "mine|", 5))) {
      line[std::strcspn(line, "\r\n")] = 0;
      for (char* p = std::strtok(line, "|"); p; p = std::strtok(nullptr, "|")) order->push_back(p);
      break;
    }
    if (char* c = std::strchr(line, '#')) *c = 0;
    std::vector<char*> w;
    for (char* p = std::strtok(line, " \t\r\n"); p; p = std::strtok(nullptr, " \t\r\n")) w.push_back(p);
    if (w.empty()) continue;
    if (order && !std::strcmp(w[0], "go")) {
      order->push_back(w[0]);
      break;
    }
    if (!std::strcmp(w[0], "set")) {
      sets.push_back({w.size() > 1 ? w[1] : "", {}});
      continue;
    }
    if (sets.empty()) sets.push_back({"rules", {}});
    const std::string k = w.size() > 1 ? w[1] : "";
    Rule r{k == "lines" ? Rule::kLines : k == "ahead" ? Rule::kAhead : k == "list" ? Rule::kList : k == "array" ? Rule::kArray : k == "log" ? Rule::kLog : k == "logat" ? Rule::kLogAt : k == "rel" ? Rule::kRel : Rule::kVia};
    size_t x = 2;
    if (r.kind >= Rule::kList) r.step = std::atoi(w.at(x++));
    if (r.kind == Rule::kLog || r.kind == Rule::kLogAt) {
      r.step = std::clamp(r.step, 1, 16);
      r.bits = std::clamp(std::atoi(w.at(x++)), 6, 16);
    }
    if (r.kind == Rule::kVia)
      for (int n = k == "path3" ? 3 : k == "path2" ? 2 : 1; n--;) r.fields.push_back(std::atoi(w.at(x++)));
    for (; x < w.size(); ++x) r.off.push_back({std::atoi(w[x]), w[x][std::strlen(w[x]) - 1] == 'f'});
    r.place = int(sets.back().rules.size());
    sets.back().rules.push_back({uint32_t(std::atoi(w[0])), r});
  }
  return sets;
}

int main(int argc, char** argv) {
  std::vector<const char*> traces;
  const char *sets_path = nullptr, *names = nullptr, *census_path = nullptr;
  bool serve = false;
  int ways = 6, jobs = int(std::max(1u, std::thread::hardware_concurrency()));
  for (int k = 1; k < argc; ++k) {
    const std::string a = argv[k];
    if (a == "--sets") sets_path = argv[++k];
    else if (a == "--serve") serve = true;
    else if (a == "--drop") {
      for (const char* p = argv[++k]; *p; p += std::strcspn(p, ","), p += *p == ',') g_drop[std::atoi(p) & 255] = true;
    }
    else if (a == "--loads") {
      for (const char* p = argv[++k]; *p; p += std::strcspn(p, ","), p += *p == ',') {
        const uint32_t site = uint32_t(std::atoi(p));
        if (g_loads.size() <= site) g_loads.resize(site + 1);
        g_loads[site] = 1;
      }
    }
    else if (a == "--rel") {
      std::FILE* f = std::fopen(argv[++k], "r");
      if (!f) return std::fprintf(stderr, "no %s\n", argv[k]), 1;
      unsigned from, use;
      for (Relative r; std::fscanf(f, "%u %u %d %d", &from, &use, &r.disp, &r.shift) == 4;) {
        if (!from || !use || from >= 1u << 20 || use >= 1u << 20 || r.shift < 0 || r.shift > 31) return std::fprintf(stderr, "%s: not a relative word: %u %u %d %d\n", argv[k], from, use, r.disp, r.shift), 1;
        if (from < g_relative.size() && g_relative[from].use) continue;  // une fois un mot
        r.use = use;
        if (g_relative.size() <= from) g_relative.resize(from + 1);
        if (g_used_by.size() <= use) g_used_by.resize(use + 1);
        g_relative[from] = r;
        g_used_by[use].push_back(from);
      }
      std::fclose(f);
    }
    else if (a == "--ways") ways = std::atoi(argv[++k]);
    else if (a == "--memory") kMemoryCycles = uint64_t(std::atoi(argv[++k]));
    else if (a == "--l2") kL2Cycles = uint64_t(std::atoi(argv[++k]));
    else if (a == "--fills") kFills = std::min(kMostFills, uint32_t(std::atoi(argv[++k])));
    else if (a == "--far") kFarFills = std::min(kMostFills, uint32_t(std::atoi(argv[++k])));
    else if (a == "--snoop") g_snoop = uint64_t(std::atoi(argv[++k]));
    else if (a == "--window") kWindow = uint32_t(std::atoi(argv[++k]));
    else if (a == "--jobs") jobs = std::atoi(argv[++k]);
    else if (a == "--census") names = argv[++k], census_path = argv[++k];
    else traces.push_back(argv[k]);
  }
  if (traces.empty() || (!sets_path && !serve)) return std::puts("miss_replay TRACE.bin ... --sets SETS [--ways N] [--jobs N] [--census SITES OUT]"), 1;
  std::vector<std::vector<Access>> in(traces.size());
  std::vector<Values> values(traces.size());
  uint32_t sites = 0;
  for (size_t k = 0; k < traces.size(); ++k) {
    std::FILE* f = std::fopen(traces[k], "rb");
    if (!f) return std::fprintf(stderr, "no %s\n", traces[k]), 1;
    std::fseek(f, 0, SEEK_END);
#if defined(_WIN32)
    const long long size = _ftelli64(f);
#else
    const long long size = ftell(f);
#endif
    std::rewind(f);
    in[k].resize(size_t(size) / sizeof(Access));
    in[k].resize(std::fread(in[k].data(), sizeof(Access), in[k].size(), f));
    std::fclose(f);
    for (const Access& a : in[k]) sites = std::max(sites, a.what & 0xFFFFFu);
    std::erase_if(in[k], [](const Access& a) { return g_drop[a.what >> 24]; });
    values[k].Build(in[k]);
  }
  std::vector<Set> sets;
  const auto Census = [&](const char* names, const char* census_path) {
    std::vector<Site> c(sites + 1);
    Result r;
    for (size_t k = 0; k < in.size(); ++k) Run(in[k], values[k], sites, sets.at(0), ways, r, &c);
    std::vector<std::string> where(sites + 1);
    if (std::FILE* f = std::fopen(names, "r")) {
      char line[1024];
      while (std::fgets(line, sizeof line, f)) {
        line[std::strcspn(line, "\r\n")] = 0;
        const uint32_t id = uint32_t(std::atoi(line));
        if (const char* q = std::strchr(line, ' '); q && id <= sites) where[id] = q + 1;
      }
      std::fclose(f);
    }
    std::FILE* f = std::fopen(census_path, "w");
    if (!f) return 1;
    for (int k = 0; k < 256; ++k)
      if (r.accesses[k]) std::fprintf(f, "# thread: %llu accesses, %llu cycles, %llu waiting for loads, %llu in %llu prefetches\n", (unsigned long long)r.accesses[k],
                                      (unsigned long long)r.cycles[k], (unsigned long long)r.waited[k], (unsigned long long)r.prefetch_waited[k], (unsigned long long)r.prefetches[k]);
    for (uint32_t i = 1; i <= sites; ++i) {
      const Site& s = c[i];
      if (!s.n || where[i].empty()) continue;
      std::fprintf(f, "%u %s %llu %llu %llu 0", i, where[i].c_str(), (unsigned long long)s.n, (unsigned long long)s.l1, (unsigned long long)(s.stall / kMemoryCycles));
      if (s.behind) {
        std::fprintf(f, " | %d %llu %llu %u %llu %d %llu %llu :", s.usual, (unsigned long long)s.regular, (unsigned long long)(s.behind / kMemoryCycles), s.link,
                     (unsigned long long)s.chained, s.value_step, (unsigned long long)s.value_regular, (unsigned long long)(s.gap / (s.gaps ? s.gaps : 1)));
        for (const Line& l : s.lines)
          if (l.misses) std::fprintf(f, " %d %llu %llu %u", int(l.off), (unsigned long long)l.misses, (unsigned long long)(l.lead / l.misses), l.by);
        std::fputs(" |", f);
        if (s.parent) std::fprintf(f, " ^ %u %u %u %u", s.parent, s.parent_off, s.parent_hits, s.parent_tries ? s.parent_tries : 1);
      }
      std::fputc('\n', f);
    }
    std::fclose(f);
    return 0;
  };
  const auto Dig = [&](const char* asked, const char* path) {
    Mine m;
    if (std::FILE* f = std::fopen(asked, "r")) {
      for (unsigned s; std::fscanf(f, "%u", &s) == 1;) m.waits[s];
      std::fclose(f);
    }
    Result r;
    for (size_t k = 0; k < in.size(); ++k) {
      for (auto& q : m.rings) q.reset();
      for (auto& [site, w] : m.waits) w.n = w.samples = 0;  // chaque trace sa part
      Run(in[k], values[k], sites, sets.at(0), ways, r, nullptr, &m);
    }
    std::FILE* f = std::fopen(path, "w");
    if (!f) return 1;
    for (const auto& [site, w] : m.waits)
      for (const auto& [key, s] : w.by)
        if (w.all >= 24 && s.count * 5 >= w.all)
          std::fprintf(f, "%u %u %c %d %u %llu\n", site, uint32_t(key >> 32), key >> 31 & 1 ? 'v' : 'a', int(uint32_t(key) & 0x7FFFFFFF) - 65536,
                       s.count * 1000 / w.all, (unsigned long long)(s.lead / s.count));
    std::fclose(f);
    return 0;
  };
  const auto Score = [&] {
    std::vector<Result> out(sets.size());
    std::atomic<size_t> next{0};
    std::vector<std::thread> pool;
    for (int j = 0; j < std::min<int>(jobs, int(sets.size())); ++j)
      pool.emplace_back([&] {
        for (size_t i; (i = next++) < sets.size();)
          for (size_t k = 0; k < in.size(); ++k) Run(in[k], values[k], sites, sets[i], ways, out[i], nullptr);
      });
    for (std::thread& t : pool) t.join();
    for (size_t i = 0; i < sets.size(); ++i) {
      uint64_t all = 0;
      for (uint64_t c : out[i].cycles) all += c;
      std::printf("%s %llu fetched:%llu", sets[i].name.c_str(), (unsigned long long)all, (unsigned long long)out[i].fetched);
      for (int k = 0; k < 256; ++k)
        if (out[i].cycles[k] * 100 > all)
          std::printf(" %d:%llu:%llu:%llu:%llu", k, (unsigned long long)out[i].cycles[k], (unsigned long long)out[i].waited[k], (unsigned long long)out[i].prefetch_waited[k],
                      (unsigned long long)out[i].prefetches[k]);
      std::putchar('\n');
    }
  };
  if (!serve) {
    std::FILE* f = std::fopen(sets_path, "r");
    if (!f) return std::fprintf(stderr, "no %s\n", sets_path), 1;
    sets = ReadSets(f, nullptr);
    std::fclose(f);
    if (census_path) return Census(names, census_path);
    Score();
    return 0;
  }
  for (;;) {
    std::vector<std::string> order;
    sets = ReadSets(stdin, &order);
    if (order.empty()) return 0;  // l'entrée s'est terminée
    if (order[0] == "go") Score();
    else if (order[0] == "mine" && order.size() == 3 && !sets.empty()) {
      if (Dig(order[1].c_str(), order[2].c_str())) std::puts("failed");
    }
    else if (order.size() != 3 || sets.empty() || Census(order[1].c_str(), order[2].c_str())) std::puts("failed");
    std::puts("done");
    std::fflush(stdout);
  }
}
