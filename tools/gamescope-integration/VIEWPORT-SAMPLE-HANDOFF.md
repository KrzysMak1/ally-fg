# Optional Gamescope viewport diagnostic tile

Apply gamescope-viewport-sample.patch only after the pinned Stage9 chain
and gamescope-viewport-metadata.patch. It is outside the normal profiles.
Build all affected translation units together. Meson generates the additional
compute header. No protocol registration or stock output change is intended.

Only the Stage4 diagnostic selected with ALLYFG_DOWNSCALE_APPID and
ALLYFG_RAW_IMAGE_CAPABILITY=1 can use the new shader. Set both
ALLYFG_VIEWPORT_METADATA=1 and ALLYFG_VIEWPORT_SAMPLE=1 before startup.
The sample switch is process immutable. With sampling off the original
Stage4 code and layout are selected. With sampling on, missing metadata
or unsupported inputs skip the diagnostic instead of sampling the full image.

The eligible source is a single selected live main-surface base commit
already admitted by Stage4 for ordinary full Vulkan composition, with
an alpha-bearing BGRA8 raw SDR texture, premultiplied blending and unit
opacity. All original texture identity, synchronization and queue checks
remain. The owner copies lastCommit's immutable metadata into the same
AllyFgBase aggregate as the commit ID and texture. No surface lookup occurs
in the renderer. Bounds are computed before semaphore import or acquisition
of a diagnostic slot. Each dispatch pushes its own 96-byte record. No
per-texture geometry cache or extra image submission is added.

The entire logical viewport maps to a private 384×256 tile irrespective
of screen placement. The shader reconstructs all four raw UNORM channels
with explicit crop-center replication. No color conversion or alpha
division is performed. The existing diagnostic worker consumes the tile.
This is not the destination on screen, a new source reservation, a fix for
dropped same-buffer commits, or a frame-generation input. No direct plane,
cursor, input or overlay path is changed. No model runs.

## Reproduce

From this directory, point BASE at Stage9 with the metadata patch already
applied, before the sample patch. The source test copies its src directory
to temporary storage and compiles the patched diagnostic class against
API-shaped declarations and real Vulkan headers. It checks disabled and
enabled pipelines, rejection before import, two commits reusing a texture
with different crops, push payloads and existing slot lifetime behavior.

```sh
python3 -B verify_viewport_sample_handoff.py "$BASE"
```

For the synthetic pixel test, use a separate patched source tree PATCHED,
set VK_ICD_FILENAMES exclusively to the lavapipe manifest, and use a shell
with Vulkan development headers, loader, glslang and Vulkan validation layers.

```sh
set -eu
: "${VK_ICD_FILENAMES:?select only lavapipe}"
export VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation
tmp=$(mktemp -d)
glslangValidator -V "$PATCHED/src/shaders/cs_allyfg_viewport_sample.comp" -o "$tmp/tile.spv"
spirv-val "$tmp/tile.spv"
g++ -std=c++23 -O2 test_viewport_handoff_vulkan.cpp -lvulkan -o "$tmp/check"
for i in $(seq 0 15); do
    "$tmp/check" "$tmp/tile.spv" "$i" > "$tmp/tile$((i%2))"
    if [ $((i%2)) = 1 ]; then cmp "$tmp/tile0" "$tmp/tile1"; fi
done
```

Each pair changes texels outside the fractional crop. Require exact
pair equality and at most one code value of CPU-reference deviation per
channel. These tests do not establish compositor execution or GPU support.

Separately, the hosted full Arch viewport-sample profile (with metadata
prerequisite) linked **719/719** at `58b3aa2a87ffbae744983503498395d897723c37`, [53219653432/164807008224](https://github.com/KrzysMak1/ally-fg/actions/runs/53219653432/job/164807008224).
Its actual five-TU post-build dependency and three regenerated shader checks
passed; viewport header SHA-256
`e4c1732a0beb9dbf59187db109d7b6325f6d7d05f7cb680f6e7e85ab927e5f3e`.
ELF SHA-256 `c86e4f1920806a7037801cc674a6750d5aa1e08c259cfb3bce2337040f9c67bd`,
Build ID `0844bb12d6ce7f155678fc6d66e3a3192659e89d`. See [compile evidence](COMPILE-CI.md#five-profile-hosted-full-build-and-post-build-verification).
The build did not activate any protocol, device, model, diagnostic runtime
or physical output.
