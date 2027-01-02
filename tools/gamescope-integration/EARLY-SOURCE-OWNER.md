# Selected B source inspection only

Target Gamescope `7b1e43e0d713808195b561b1544a9c37ad6ad2a0`, after the
exact Stage0–9 series. No change to the default builder. In a disposable
Stage9 tree use `git apply --unidiff-zero` with `gamescope-early-source-owner.patch` and copy
`early_source_owner.hpp` into `src/AllyFG/`. Only defining
`ALLYFG_INSPECT_EARLY_SOURCE` compiles the inspection. No switch enables
copying. The result is deliberately discarded and may optimize away.

In steamcompmgr.cpp paint_window, the selected base branch still holds
lastCommit and layer->tex after rife_observe_selected_base and before
pConnector->Present. This is an observation point for a candidate B.
It does not establish a future present, final layer eligibility, or time
for a midpoint. The hook returns only a rejection reason. No handles,
client refs or unowned layer pointers escape. Run from this directory with

```sh
GAMESCOPE_SOURCE_DIR=/path/to/pristine python3 -B -m unittest -v test_early_source_owner
```

The test applies all patches, compares the disabled source to Stage9,
compiles the inserted call and extracted AllyFgBase with pinned Timeline.h,
and uses stand-ins for commit, texture, color and timeline operations.
It checks weak release replacement, expiry, acquire substitution at the
same point, stale texture association, missing view and revocation.
This is a focused compile and lifetime test. Separately, the hosted full
Arch early-source-owner profile linked **718/718** steps at
`58b3aa2a87ffbae744983503498395d897723c37`, [53219653432/164807008108](https://github.com/KrzysMak1/ally-fg/actions/runs/53219653432/job/164807008108). Its actual five-TU
post-build verification passed with the early-source-only macro;
ELF SHA-256 `86f8e1ad633a4626e1cd04c9ec94e88b3dcb47162bc2f4771e913a38c86cda15`,
Build ID `7412b69f6e7b2f5b386179aabd1a432ec4e91197`. See [compile evidence](COMPILE-CI.md#five-profile-hosted-full-build-and-post-build-verification).
No actual owner lease/copy or runtime execution is established.

## Why the handoff stays blocked

* commit.h and steamcompmgr.cpp retain a texture Rc and explicit acquire.
  Reimport can reassign allyFgSourceCommit. A non-null vkImage and
  linearView belong to CVulkanTexture. The view is destroyed in
  rendervulkan.cpp. Stock can also select srgbView. An independent owner
  needs validated usage, format, color and exact view lifetime.
* backend.cpp CBaseBackendFb::SetReleasePoint replaces the strong point.
  The backend can clear it. Timeline.cpp can signal the client's timeline
  on last release. Matching weak owners cannot exclude aliasing or grant
  a new reference. The hook never locks release. A real owner must
  coordinate stock and private retention through completion or quarantine.
* A valid acquire timeline provides neither a signalled observation nor
  an imported Vulkan wait. The existing readiness check is separate.
  A future owner must bind the exact permanent payload and point.
* rendervulkan.cpp computes barriers from per-command state including
  needsImport, needsExport, discarded, present layout and image queueFamily.
  The external side depends on modifier support (FOREIGN_EXT or EXTERNAL_KHR).
  Stock submits on cmdBuffer->queue(). At selection there is no serialized
  queue grant, established GENERAL layout, or agreement on ownership return
  before reuse or direct scanout. Guessing these would race stock.
* No backend issues the connector epoch, deadline and M-before-B reservation
  required by EarlyCopyTicket. No EarlyRifeCombinedCopy submission, model
  execution, fallback, scheduling change or hardware claim follows.
