# External RIFE storage recorder C ABI (inactive diagnostic)

This standalone Linux x86-64 library is an opt-in source seam, not linked to
Gamescope, the production launcher, worker process or display. It performs
only RIFE **composition** using caller-retained native BGRA8 A/B and verified
packed RGBA32F flow/R32F mask. No NPU session, model run, capture, DMA-BUF or
presentation authority is created. Real hardware and production integration
remain HOLD. The existing Rust external recorder's Vulkan device wrapper is
now cloned as a dispatch table (ash Instance/Device are not RAII Vulkan
owners), avoiding self-referential borrowed Rust wrapper pointers.

## Exact trusted caller contract

`ally_rife_external.h` is the C/C++ ABI. Build this separate crate explicitly with `--features neutral-test`;
without that feature it has no ABI exports or dependencies. Its six diagnostic
symbols are not exported by the existing renderer crate. The actual
caller owns the loader, instance, physical/logical device pairing, negotiated
Vulkan >=1.3, actual enabled `shaderStorageImageWriteWithoutFormat`, optional
actual DRM modifier extension enable, same-device compute queue/family,
trusted validated `rife_compose.comp` SPIR-V, and actual target image/view.
The wrapper reconstructs ash dispatch tables from the caller's exact GIPA
and GDPA resolved on that instance. It requires every core PFN that the
recorder/private cleanup calls before allocating; no dynamic loader is opened
or owned by this ABI. Missing symbols fail closed. Keep the actual loader,
instance, device and queue alive for the entire owner lifetime. Raw handles
cannot authenticate caller ownership; no user-spoofable CLI feature flag.
The existing recorder still checks exact physical feature, queue capability,
source geometry, actual target tiling/profile and feature2 bits. The DRM
format2 enumeration now probes capacity 129 while admitting <=128, rejecting
count growth/shrink and duplicate linear modifier rather than accepting a
truncated first-count list. No ordinary owned renderer behavior changes.

All calls are serialized on the owner/control thread, with valid, aligned,
non-overlapping unique output pointers and immutable input spans of exact
length. C callers must not reuse/free the owner pointer, pass forged handles,
or supply arbitrary shader code. The receipt and current-source state is
owned externally; `AllyRifeExternalPair` merely correlates exact generation,
pair, source IDs, native geometry, exact original chronological A/B PTS and
absolute CLOCK_MONOTONIC deadline with a separately
provided expected current key. This struct is **not** an RA01 receipt and
nonzero IDs are not admission. The owner must populate `input` solely from the
actual receipt-verified typed callback, retain source identity and recheck
current/deadline/ownership before actual submit or use. Both native and field
spans are synchronously copied into private storage by the Rust recorder;
no borrowed pixel pointer survives. Pair/source/target/recorder geometry, exact retained PTS (2ns..250ms gap in
ns, excluding reserved maximum) and exact lengths
are checked, then actual RIFE model-pixel finite bounds and mask validation.

The caller owns begun primary command state outside rendering, exact target
layout GENERAL and STORAGE usage, target view identity/BGRA8 UNORM,
nonaliasing image memory and synchronization before/after dispatch. There is
no implicit submit or wait, layout/ownership transition of the target, target
free, or destruction of caller Vulkan objects. The successful ticket is
process-unique owner ID + serial + exact command + input pair, not proof of
GPU completion. Only one outstanding recording; recover its correlation
with `outstanding` if an outer receipt callback later rejects. A result
`RECORDED_EXPIRED` also **has** an outstanding ticket and means discard/reset,
never submit. No ordinary `HOLD` return authorizes submission; if an unexpected
failure occurs after recording, conservatively discard/reset the command and
quarantine owner/device when exact correlation is unavailable.

`retire` requires actual completion (or never submitted) **and** command
reset/free/definitive discard such that it cannot be resubmitted. No boolean
stands in for that proof. Normal `destroy` refuses outstanding work and
leaves caller ownership intact. Explicit terminal `quarantine` consumes the
outstanding handle and intentionally leaks the whole private recorder with
no Vulkan calls. The actual controller must quarantine its device, loader,
target and command too; do not create replacement owners to hide leaks.
If a callback rejects after `record`, never submit; reset/discard+retire.
This ABI does not make an atomic cross-thread current/presentation guarantee.

## Actual neutral software Vulkan fixture

Use trusted locally installed Vulkan headers/loader, glslangValidator,
spirv-val, Rust stable and a CPU-only Mesa lavapipe ICD. From repository root:

```sh
export CARGO_TARGET_DIR="$(mktemp -d)"
export VK_DRIVER_FILES=/trusted/local/lvp_icd.json
export VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation
export VK_LAYER_ENABLES=VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT
cargo build --offline --locked --release --features neutral-test --manifest-path tools/rife-external-ffi/Cargo.toml
glslangValidator -V --target-env vulkan1.3 tools/rife-renderer/rife_compose.comp -o "$CARGO_TARGET_DIR/rife.spv"
spirv-val --target-env vulkan1.3 "$CARGO_TARGET_DIR/rife.spv"
g++ -std=c++23 -Wall -Wextra -Werror -pedantic tools/rife-external-ffi/tests/neutral.cpp \
  -L "$CARGO_TARGET_DIR/release" -Wl,-rpath,"$CARGO_TARGET_DIR/release" \
  -lally_rife_external_ffi -lvulkan -o "$CARGO_TARGET_DIR/fixture"
timeout 12 "$CARGO_TARGET_DIR/fixture" "$CARGO_TARGET_DIR/rife.spv"
# Separate isolated process intentionally leaking one unsubmitted owner:
timeout 12 "$CARGO_TARGET_DIR/fixture" "$CARGO_TARGET_DIR/rife.spv" --quarantine
```

The actual C++ fixture refuses non-CPU devices, creates its own instance,
queue, storage target, command buffer and readback. It checks missing GIPA
and GDPA function refusals, logical feature false, wrong current pair/PTS/geometry, internally invalid chronological PTS or
geometry and missing STORAGE usage, exact one-shot outstanding/ticket owner correlation,
busy destruction refusal, actual two caller submits/reads/resets/retirements
with known 17x11 opaque BGRA result, stale token refusal, and actual caller
teardown after library destruction. The separate quarantine case exits its
own process after one recorded but never submitted command, retaining all
private/caller resources and making no teardown call. No model or real
hardware is used. Existing Rust actual caller-owned software test and the
new exact List2 growth/shrink/duplicate mock remain independently runnable.
