# Third-party notices

torchlight-nx (an unofficial Switch port of Torchlight) is built on the work of other projects. Their licenses apply to their code and to the parts of this
repository derived from it. The rest of this repository is under the GPL-3.0 (`LICENSE`).

## Projects this port is derived from

| Project | Used for | License |
|---|---|---|
| [NFSMW-NX](https://github.com/StevensND/nfsmw-nx) by StevensND (commit `66611e3`), itself derived from [NFSMW Recompiled](https://github.com/madelrandel-blip/NFSMW-Recompiled) by madelrandel-blip | The Switch port this one follows: the modified SDK with its Horizon layer, the build and toolchain setup, the native renderer approach, and the methods behind `src/torchlight_crt.cpp`, `src/torchlight_pgo.cpp`, `src/torchlight_manette.cpp`, `src/torchlight_ogre_natif.cpp` and `switch/tools/` | GPL-3.0 |
| [ReXGlue SDK](https://github.com/rexglue/rexglue-sdk) by Tom Clay, with portions from [Xenia](https://xenia.jp) (Ben Vanik and the Xenia contributors) | Code generator, Xbox 360 kernel and runtime (linked into the NRO and the PC build) | BSD-3-Clause |
| [mesa-switch](https://github.com/danfromtico/mesa-switch) by danfromtico, on top of [Mesa](https://mesa3d.org) | The Vulkan driver (NVK) and shader compiler (NAK) for Horizon, linked into the NRO | MIT (Mesa's licenses per file) |
| [sa2-nx](https://github.com/ChanseyIsTheBest/sa2-nx) by ChanseyIsTheBest | The method and tools behind `switch/tools/appels_indirects.py`, `switch/tools/appels_indirects_promus.py`, `switch/tools/constantes_lecture_seule.py`, `switch/tools/chargements_flottants.py`, `switch/tools/registres_locaux_feuilles.py`, `switch/tools/registres_locaux_boucles.py` and `src/torchlight_appels_indirects.cpp` (indirect calls that usually go to one function turned into guarded direct calls; constants of the game's read-only data folded at build time; single-precision loads byte-swapped in the vector unit; registers as locals in leaf functions and in call-free loops) | GPL-3.0 |
| [renut-nx](https://github.com/ChanseyIsTheBest/renut-nx) by ChanseyIsTheBest | `switch/tools/audit_non_arguments.py` (a copy of its `tools/non_argument_audit.py`), and the methods behind `switch/tools/retour_sans_lr.py`, `switch/tools/decalages_rlwinm.py` and the `non_argument_as_local_keep` list of the code generator in `nfsmw-sdk.patch` (return addresses no longer stored, scratch registers kept in locals with the functions that need them in the context, word rotations written as shifts) | GPL-3.0 |
| [renut_nx_ultimate_base](https://github.com/ChanseyIsTheBest/renut_nx_ultimate_base) by ChanseyIsTheBest (with work from blur-nx, sasrt-nx, culdcept-nx and tw2de_nx) | The methods behind `switch/tools/fmadds_simples.py` and `switch/tools/fmadds_prouvees.py` (single-precision fused multiply-adds rounded once, without the test where the inputs are proven single), `switch/tools/lanes_registre.py` (vector element stores read from the register), the cache-miss census of the memory predictor (`src/cpu/miss_census.{h,cpp}`, `src/cpu/miss_model.h`, `switch/tools/miss_census.py`, `switch/tools/miss_report.py`), its memory predictor (`switch/tools/miss_replay.cpp`, `switch/tools/miss_left.py`, `switch/tools/prefetch_tune.py`, `switch/tools/prefetch_ahead.py`, `switch/tools/trail_tune.py`: the replay of a recording through the model, the search for the prefetch rules, and those rules in the generated code), the unused `switch/tools/silent_stores.py`, the shared form of the indirect calls in `switch/tools/appels_indirects.py`, and the methods behind `switch/tools/flush_flux.py`, `switch/tools/flush_hissage.py`, `switch/tools/pointeur_pile_64.py`, `switch/tools/ecriture_lr_epilogue.py`, `switch/tools/formes_tardives.py`, `switch/tools/magasins_simples.py`, `switch/tools/magasins_doubles.py`, `switch/tools/magasins_vectoriels.py`, `switch/tools/boucles_octets.py` and `switch/tools/census_formes.py` (flush mode checks proven redundant or moved out of loops, full stack pointer and return address writes, shifts, float and unaligned vector stores, byte loops eight bytes at a time); in `nfsmw-sdk.patch`: `rex/trail.h` and `trail.cpp` (the helper thread that prefetches memory), `rex/ppc/float_be.h`, `rex/ppc/vec_unaligned.h`, the event waits on an address (`address_event_core.h`), the read-only game files kept open, the call site words of the indirect calls, the guarded reads of the prefetch rules, the FPSCR write skipped when unchanged and the deferred XAM overlapped delay removed with its event reset | GPL-3.0 |
| [fnxf_xiii](https://github.com/recomp-nx/fnxf_xiii) by masagrator | The achievement names file for PortZone (`WriteAchievementNames` of `sdk/src/system/kernel_state.cpp` in `nfsmw-sdk.patch`, from its `WriteNamesLocked()`) | GPL-3.0 |
| [torchlight-recomp](https://github.com/YaPeL/torchlight-recomp) by YaPeL | The analysis behind skipping more of the game's Xbox Direct3D work in `src/torchlight_trace.cpp` (the vertex and index buffer bindings, the polygon mode and point sprite render states), and the static geometry bucket culling of `src/torchlight_blocs.cpp` (method, layout and box building, from its `src/hooks/bucket_cull*`), and the RTSS per-object listener's lookup in `src/torchlight_ogre_natif.cpp` (from its `src/hooks/rtss_listener_hooks.cpp`), and the cache of missing files of `src/torchlight_fichiers_absents.cpp` (hook point and idea, from its `src/hooks/find_file_hooks.cpp` and `src/hooks/missing_file_cache.*`), and the equipment texture blend loop on the host in `src/torchlight_donnees_natif.cpp` and `switch/tools/melange_natif.py` (hook point, loop state and order of operations, from its `src/hooks/wardrobe_blend*` and `src/guest_abi/wardrobe.h`) | GPL-3.0 |
| [torchlight-rekindled](https://github.com/GreenSwampDweller/torchlight-rekindled) by GreenSwampDweller | The approach behind `src/torchlight_particules.cpp`: Ogre per-object work computed on a group of worker threads before the frame needs it (its `src/render/renderer_poses.cpp`), here applied to the updates of the ParticleUniverse particle systems, and behind `src/torchlight_poses.cpp`, applied to the skeleton poses of the game logic | GPL-3.0 |
| [OGRE](https://www.ogre3d.org) 1.7 (Torus Knot Software and the OGRE contributors) | The native renderer replays the calls of the game's Ogre render system; `src/torchlight_ogre_natif.cpp` rewrites a few Ogre functions (frustum, matrices, animation, automatic shader parameters) with the same results | MIT |

### Changes to these projects

The files in `switch/patches/` are changes to the projects above, to apply on top of the listed commits. Each patch
is under the license of the project it changes, except where the table says otherwise, so it can be reused there:

| Patch | Applies to | License |
|---|---|---|
| `nfsmw-sdk.patch` | `sdk/` of NFSMW-NX (the ReXGlue SDK with its Horizon layer): file reads, input, save data, virtual keyboard, presentation, thread waits, memory prefetching, achievement names | BSD-3-Clause, except the parts taken from the GPL-3.0 projects listed above, which stay under the GPL-3.0 |
| `glslang-verrou.patch` | glslang (`sdk/thirdparty/glslang`) | BSD-3-Clause |
| `mesa-switch-build.patch`, `mesa-switch-zcull-toggle.patch`, `mesa-switch-gpfifo-reserve.patch` | mesa-switch, branch built from `1a8c1a66d6f` | MIT |

## Libraries

Libraries linked into the NRO, fetched from the submodules of ReXGlue SDK v0.10.0 (`tools/fetch_thirdparty.py` of
NFSMW-NX):

| Library | License |
|---|---|
| [FFmpeg](https://ffmpeg.org) (libavcodec, libavutil, used by the SDK), from `wmarti/FFmpeg` at `0604b464c7cb`, as configured by NFSMW-NX | LGPL-2.1-or-later (configured without GPL parts) |
| [libmspack](https://www.cabextract.org.uk/libmspack/) by Stuart Caie (LZX decompression of the game executable) | LGPL-2.1 |
| [glslang](https://github.com/KhronosGroup/glslang) (compiles the game's HLSL shaders on the console) | BSD-3-Clause and others (see its LICENSE.txt) |
| [SPIRV-Tools](https://github.com/KhronosGroup/SPIRV-Tools) | Apache-2.0 |
| [SPIRV-Headers](https://github.com/KhronosGroup/SPIRV-Headers), [Vulkan-Headers](https://github.com/KhronosGroup/Vulkan-Headers) | MIT, Apache-2.0 |
| [Vulkan Memory Allocator](https://github.com/GPUOpen-LibrariesAndSDKs/VulkanMemoryAllocator) | MIT |
| [fmt](https://github.com/fmtlib/fmt), [spdlog](https://github.com/gabime/spdlog) | MIT |
| [xxHash](https://github.com/Cyan4973/xxHash) | BSD-2-Clause |
| [SIMDe](https://github.com/simd-everywhere/simde) | MIT |
| [toml++](https://github.com/marzer/tomlplusplus) | MIT |
| [Dear ImGui](https://github.com/ocornut/imgui) | MIT |
| [o1heap](https://github.com/pavel-kirienko/o1heap) | MIT |
| [utfcpp](https://github.com/nemtrif/utfcpp) | BSL-1.0 |
| [CLI11](https://github.com/CLIUtils/CLI11) | BSD-3-Clause |
| [libnx](https://github.com/switchbrew/libnx) and the devkitA64 runtime (newlib, libstdc++) | ISC; newlib and GCC runtime licenses |
| [zlib](https://zlib.net) 1.3.1 by Jean-loup Gailly and Mark Adler, from devkitPro's portlibs (decompression of the game's data, `src/torchlight_inflate.cpp`) | zlib |

### FFmpeg and libmspack (LGPL)

The NRO links FFmpeg and libmspack statically. They are used unmodified from the SDK tree of NFSMW-NX (its own
changes to FFmpeg are listed in its THIRD_PARTY_NOTICES.md). Everything needed to rebuild and relink the NRO with a
modified version of either library is described in `README.md` (Building) and is available from the projects above.

## Game data

This repository contains no assets or program code from Torchlight. The package checksums in
`src/torchlight_paquet_complet.inc` are SHA-256 hashes, used to verify the player's own copy; they contain no game
data. The game's shaders are compiled on the player's console from the sources the game itself generates.

## Trademarks

Torchlight is a trademark of its respective owner (the game was developed by Runic Games). Nintendo Switch is a
trademark of Nintendo. Xbox 360 and Xbox Live Arcade are trademarks of Microsoft. This project is not affiliated
with or endorsed by any of them.
