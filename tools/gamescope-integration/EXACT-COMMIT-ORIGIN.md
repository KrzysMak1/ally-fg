# Import-to-selection lifetime check

This isolated overlay targets Gamescope 7b1e43e0d713808195b561b1544a9c37ad6ad2a0
after Stage0–9. Use a clean tree without the earlier source inspection
patch. Copy early_source_owner.hpp and exact_commit_origin.hpp into
src/AllyFG and apply gamescope-exact-commit-origin.patch with
`git apply --unidiff-zero`. Only for a disposable diagnostic build, define
ALLYFG_EXACT_COMMIT_ORIGIN consistently for **all** translation units
and rebuild from scratch because the commit_t layout changes. The default
builder and stock patch series do not apply this overlay. The independent
`build-pinned-gamescope.sh --profile exact-commit-origin` compile-only
experimental profile performs that separate overlay, exact hashes and
layout-consistent compiler/Ninja dependency checks in a fresh build tree.
It does not run with the early-source-owner profile. The separate hosted
full compile result is recorded below.

## Ownership sequence on the pinned sources

1. wlserver.cpp locks tex->buf before PrepareCommit. steamcompmgr.cpp
   invalidates old texture provenance even before duplicate rejection.
   import_commit stores the buffer and surface, and can reuse a memoized
   texture. commit.cpp allocates the serial and the destructor queues
   wlr_buffer_unlock on the Wayland server.
2. update_wayland_res installs the acquire point. A merged override skips
   the backend association. In the explicit release path, after
   SetReleasePoint and the stock provenance assignment, bind records
   identities using the original ResListEntry_t strong references.
   Binding twice permanently invalidates this per-commit record.
3. paint_window calls inspect before Present on the selected base.
   A public Rc copy holds the exact commit and thus its existing texture
   reference through the synchronous recheck. It cannot escape. No new
   client buffer lock is taken. The original image, linear view, framebuffer,
   surface, buffer, acquire point, timeline and value are checked along
   with current tracker stamps. Addresses are identity comparisons only.
4. CBaseBackendFb::Release can clear the strong release point on the last
   public reference. SetReleasePoint can replace it independently, even
   while a weak observer is live. The release destructor may signal the
   client. Comparing weak control blocks detects replacement but cannot
   exclude aliasing or prove continued backend ownership. The observer
   never locks the release point or extends its lifetime.
5. Timeline.cpp lazily caches ToVkSemaphore. CVulkanDevice imports a
   duplicated opaque fd with flags zero. No semaphore import, readiness
   query, wait or submit occurs here. Stock command-buffer barriers and
   queue ownership remain with stock. The backend exposes no atomic
   release retention plus queue handoff and no M-before-B reservation.
   Even matching evidence yields MissingBackendHandoff. No private copy,
   NPU inference or model fallback occurs.

## Focused verification

From this directory set GAMESCOPE_SOURCE_DIR to the pristine pin and run
`python3 -B -m unittest -v test_exact_commit_origin test_early_source_owner test_early_capture_causality_source`.
The test applies the series, checks disabled text equivalence, and compiles
the actual inserted calls, pinned Rc implementation, Timeline declarations,
selected entry fields and AllyFgBase. Small stand-ins replace the rest of
commit_t, timeline operations, texture, color and Vulkan handles. It tests
the transient public reference count, revocation, replacement, expiry and
rebind. This does not compile all of Gamescope or exercise hardware.

The actual hosted full Arch exact-commit-origin profile passed **718/718**
steps at ally-fg `65ce313040cc674d09bb244272430837bd3acf6a`, [run 53220449162/job 164809545555](https://github.com/KrzysMak1/ally-fg/actions/runs/53220449162/job/164809545555).
ELF SHA-256 `03658c431dc7887f8fb2d70109b09cc7c3ddf4334f0b863681fea41cf4782ddf`,
Build ID `0a86ccb7961712e442e310cdc117ab8688d676a1`. The real omitted-extra
Ninja graph refusal fixture passed, with 28 source images, all 40 Gamescope
C++ layout-macro commands, and actual Ninja dependencies of three consumers
verified after build. Both generated shader headers match previous builds.
See [compile evidence](COMPILE-CI.md#additional-exact-commit-origin-full-build).
This does not qualify source lease retention, backend handoff, physical
hardware, model inference, runtime execution or generated presentation.
