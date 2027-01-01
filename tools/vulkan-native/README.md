# Offscreen Rust shader passes

This standalone crate uses ash and Vulkan 1.3 dynamic rendering. It selects
the first compatible graphics device, requires coherent host-visible buffer
memory and device-local BGRA8 textures, and uses no window or surface.

Each pass owns its device, pipeline, textures, staging buffers, recorded draw
and fence. Construct it once using trusted, ABI-checked vs_main and the
matching fragment shader from the sibling compiler. Never load shader files
from a frame stream or untrusted directory. All frame buffers are tightly
packed BGRA8. Swap red and blue at RGBA boundaries.

* CopyPass runs ps_copy on two source-sized inputs and selects A or B.
* DownscalePass runs ps_downscale on one input and returns 384×256.
* MotionPass runs ps_extrap or ps_dualpyr_4tap at source resolution. Supply both full
  frames, both downscaled frames, phase in [0,1] and all three model outputs
  through MotionInputs. Bindings 0 through 6 are A, B, flow A, flow B,
  logits, downscaled B, downscaled A. Each model texture is 192×128 packed
  little-endian RGBA16F (196608 bytes). Supply original shader-ready lanes
  and units. The pass checks lengths and finiteness before upload. It cannot
  verify model provenance or tensor semantics.

The production caller must obtain motion from the NPU. This compositor
provides no inference, fallback, AF01 reader, or presentation. Synthetic
tensors exist only in tests. Each call performs synchronous host transfers.
The five-second submission fence wait leaves the pass unusable on failure.
Driver calls and dropping a failed pass can still block indefinitely. If
teardown cannot establish completion or device loss, it retains the raw
resources and loader for process lifetime to avoid freeing live objects.

## Source geometry

The original constructors and MotionInputs::validate default to 768×512.
Use FrameExtent::new(width, height) and the with_extent constructors for
other sizes. Each axis must be positive and the maximum is 1920×1080.
Use MotionInputs::validate_for for independent checks. A pass fixes source
geometry for its lifetime. Construct a replacement before swapping it in
and drop the old pass on geometry changes, including equal-byte reshapes.
Raw byte slices cannot convey stride or detect such reshapes.

DualPyr Params stores source width and height as floats in uRes at bytes 0–7.
There is no invSize field. The original shaders stretch the full normalized
UV domain to 384×256 without cropping or letterboxing. DualPyr motion remains
192×128. The shader converts displacement to UV using its fixed model scale.
At 720p and 1080p the downscale reference averages four bilinear samples at
quarter and three-quarter offsets per destination axis. Fractional sampling
can differ by one 8-bit level from the floating-point reference. The original
768×512 fixture samples exact source centers. Fence tests inject timeout and
device-loss return values into the completion logic without hanging a GPU.

## RIFE midpoint

RifeMidpoint::new takes the shared vs_main, validated rife_compose fragment
entry main and an explicit FrameExtent with both axes at least two. The pass
uses bindings 0 and 1 for native BGRA8 A and B, 2 for interleaved RGBA32F
Ax/Ay/Bx/By and 3 for R32F mask. Only A and B use the linear clamp sampler
at binding 7. There is no uniform buffer. The shader fetches model texels
directly and interpolates with aligned corners.

Supply tightly packed little-endian 384×256 fields through RifeInputs.
The flow limit is ±1,000,000 model pixels per lane, matching pack_fields.py.
Mask is the final A weight in [0,1]. The caller must verify NPU provenance,
frame pairing and interleaving before rendering. Planar NCHW has the same
byte length and cannot be detected by value checks. This backend has no
phase control, sigmoid, inference or DualPyr conversion.

The opt-in RIFE test uses synthetic fields at 720p and 1080p. It checks
both endpoints, a midpoint and opposing signed displacements with a mask
ramp across both axes. The reference allows one level of rounding for RGB
and requires opaque alpha.

## Reproduce from the repository root

Use a fresh output directory and the dependencies in ../vulkan-shaders.
Set VK_DRIVER_FILES or VK_ICD_FILENAMES to the lavapipe ICD manifest to
restrict execution to software. The command below assumes the Khronos
validation layer is installed.

```sh
export RIFE_SPV_DIR="$PWD/tools/vulkan-native/target/rife"
python3 tools/rife-renderer/compile_rife.py --output "$RIFE_SPV_DIR"
export ALLY_SPV_DIR="$PWD/tools/vulkan-native/target/spv"
python3 tools/vulkan-shaders/compile_shaders.py --output "$ALLY_SPV_DIR"
cd tools/vulkan-native
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation cargo test --locked -- --include-ignored --nocapture
```

The ordinary test checks malformed lengths, nonfinite half lanes and invalid
phases without Vulkan. The opt-in tests exercise the 11 C reference cases
plus a swapped-input copy. They check every channel, allowing one code value
of rounding for downscale and motion. Check validation diagnostics separately
from the test exit status.
