# Offscreen Rust copy pass

This standalone crate uses ash and Vulkan 1.3 dynamic rendering. It selects
the first compatible graphics device, requires coherent host-visible buffer
memory and device-local BGRA8 textures, and uses no window or surface.

Create one CopyPass with trusted, ABI-checked vs_main and ps_copy words from
the sibling shader compiler. The unsafe constructor relies on those exact
modules. Never load shader files from a frame stream or untrusted directory.
Each render uploads two tightly packed 768×512 BGRA8 frames, selects A or B
and returns BGRA8 with alpha 255. Convert RGBA by swapping red and blue before
upload and after readback. The queue waits for completion on every call.
Resources and the recorded draw are reused until drop. Queue waits have no
timeout. This diagnostic path has no AF01 reader, inference or presentation.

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
VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation cargo test --locked --test copy -- --ignored --nocapture
```

The opt-in test checks malformed lengths, both C smoke fixture copy modes
and a third submission with swapped inputs. It compares all four channels
at every pixel. Check validation diagnostics separately from the test exit
status.
