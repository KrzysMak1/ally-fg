# Offscreen Rust shader passes

This standalone crate uses ash and Vulkan 1.3 dynamic rendering. It selects
the first compatible graphics device, requires coherent host-visible buffer
memory and device-local BGRA8 textures, and uses no window or surface.

Each pass owns its device, pipeline, textures, staging buffers, recorded draw
and fence. Construct it once using trusted, ABI-checked vs_main and the
matching fragment shader from the sibling compiler. Never load shader files
from a frame stream or untrusted directory. All frame buffers are tightly
packed BGRA8. Swap red and blue at RGBA boundaries.

* CopyPass runs ps_copy on two 768×512 inputs and selects A or B.
* DownscalePass runs ps_downscale on one input and returns 384×256.
* MotionPass runs ps_extrap or ps_dualpyr_4tap at 768×512. Supply both full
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

## Reproduce from the repository root

Use a fresh output directory and the dependencies in ../vulkan-shaders.
Set VK_DRIVER_FILES or VK_ICD_FILENAMES to the lavapipe ICD manifest to
restrict execution to software. The command below assumes the Khronos
validation layer is installed.

```sh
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
