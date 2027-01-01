# Linux Vulkan shader bootstrap

This directory builds the **existing, unchanged** `src/shaders_dualpyr.hlsl`
into validated Vulkan 1.1 / SPIR-V 1.3 modules. It is an offline build and
interface check, not a Linux frame-generation executable, GPU benchmark, or
proof of AMD NPU inference. The Windows D3D11 path is unaffected.

## Build and test

On CachyOS/Arch Linux, the required packages are `python`, `glslang` (provides
`glslangValidator`) and `spirv-tools` (provides `spirv-val` and `spirv-dis`).
Use versions available in the system repositories; no SDK or game capture is
needed for this step. The script does not install or download anything.

From the repo root, choose a **new** output directory:

```sh
python3 tools/vulkan-shaders/compile_shaders.py --output /tmp/ally-fg-vulkan-shaders
python3 -m unittest discover -s tools/vulkan-shaders -v
```

The build produces five `.spv` files, readable disassembly and a
`manifest.json` containing the source and module SHA-256 digests, compiler
versions, flags, and reflected descriptors. All modules are passed through
`spirv-val --target-env vulkan1.1` and then checked against the actual Windows
shader interface. Incompatible descriptor bindings, uniform layouts, missing
tools, or compilation errors stop the build without publishing a partial set.
The integration tests require the three tools on PATH and report a skip
otherwise; a skip is not a validated shader build.

Verified offline with glslang 15.2.0 and SPIRV-Tools 2025.1. Generated files
are not checked into git. The portable profile leaves HLSL `min16float` at
relaxed precision; it does not require the Vulkan shaderFloat16 feature.
Native 16-bit arithmetic is a future opt-in profile: with this glslang
version, the unchanged shader fails to compile with
`--hlsl-enable-16bit-types` at the `lock_thin_static_hud` vector conversion.
Keep it disabled until the explicit casts and GPU-equivalence tests are ready.

## Render interface for the future native backend

The D3D11 code draws a fullscreen triangle (three vertices, no vertex buffer)
for the vertex shader and each of the four pixel shaders. Use a Vulkan
graphics pipeline, not a compute dispatch. The offline compiler inverts vertex
Y to match a **positive-height** Vulkan viewport, top-left UV and the HLSL
fragment coordinates. Do not also use a negative-height viewport or manually
flip UV. Disable face culling initially; verify orientation with asymmetric
test images before enabling real capture.

A single fragment-stage descriptor-set layout can cover all four passes.
D3D register classes are separate namespaces; their numeric identities
cannot be reused directly as Vulkan bindings without collisions.

| Vulkan set 0 binding | D3D register | Meaning | Descriptor kind |
| --- | --- | --- | --- |
| 0 | t0 | Full-resolution frame A | sampled image |
| 1 | t1 | Full-resolution frame B | sampled image |
| 2 | t2 | Layer-A motion vectors, 192 × 128 | sampled image |
| 3 | t3 | Layer-B motion vectors, 192 × 128 | sampled image |
| 4 | t4 | Four-way logits, 192 × 128 | sampled image |
| 5 | t5 | Downscaled frame B, 384 × 256 | sampled image |
| 6 | t6 | Downscaled frame A, 384 × 256 | sampled image |
| 7 | s0 | Linear, clamp-to-edge sampler | sampler |
| 8 | b0 | Params, 320 bytes | uniform buffer |

Expected static use per pipeline:

- `vs_main`: no descriptors.
- `ps_downscale`: 0, 7.
- `ps_copy`: 0, 1, 7, 8.
- `ps_extrap`: 0, 1, 2, 5, 7, 8.
- `ps_dualpyr_4tap`: all nine.

The original full-resolution/downscale image format is BGRA8 UNORM
(`VK_FORMAT_B8G8R8A8_UNORM` counterpart); motion/logit images are RGBA16F
(`VK_FORMAT_R16G16B16A16_SFLOAT` counterpart). Query the physical device for
sampled-image and linear-filter support; also query the downscale render-target
format for color attachment support. Do not reinterpret RGB/BGR channel order
or transfer functions without explicit source metadata. Sampled images use
separate sampler descriptors, not combined-image-sampler descriptors.

The UBO ABI reflects the Rust `ParamsCB` contract: offsets
0, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 64.
`uGraph` is exactly 16 float4s with 16-byte stride. The reflection checker
validates types, offsets, array length, and stride. Ring buffer alignment
for dynamic Vulkan UBO offsets must separately obey
`minUniformBufferOffsetAlignment`. Every statically used descriptor must be
valid for its pass, even if a runtime branch sometimes skips sampling it.

## Capture and presentation: follow-up implementation

The desktop and Gamescope pipelines need distinct capture/presentation
integration rather than a direct DXGI-to-PipeWire replacement.

1. First render the five pipelines to offscreen Vulkan images with synthetic
   asymmetric color, motion and logits fixtures. Confirm copy, downscale,
   interpolation alpha endpoints, the HUD and orientation via readback.
2. On Wayland desktop, use the user-authorized
   [XDG ScreenCast portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html):
   select the game window rather than the entire display, start the session,
   and connect through its PipeWire remote FD. Advertise only supported
   formats, preserve timestamps and dynamic size/stride/color metadata, and
   stop if the selected source disappears. Never silently capture other
   windows or the output generated by Ally-FG.
3. For low-copy capture, negotiate DMA-BUF explicitly and query device
   support for
   [external-memory DMA-BUF](https://docs.vulkan.org/refpages/latest/refpages/source/VK_EXT_external_memory_dma_buf.html)
   and the matching DRM modifier. Import only compatible format/plane layouts;
   memory FD ownership transfers on successful
   [Vulkan import](https://docs.vulkan.org/refpages/latest/refpages/source/VkImportMemoryFdInfoKHR.html).
   Duplicate FDs where necessary to keep PipeWire's buffer ownership intact.
   Honor producer/consumer synchronization and buffer lifetime, using
   compatible [external synchronization](https://docs.vulkan.org/guide/latest/extensions/external.html),
   queue-family ownership and image-layout transitions. Initially support a
   bounded CPU-copy path where DMA-BUF import is unavailable; measure it
   separately rather than presenting it as zero-copy.
4. [Gamescope](https://github.com/ValveSoftware/gamescope) is the intended
   handheld gaming integration. It is a nested or embedded compositor with
   its own Vulkan composition/presentation scheduling. Its
   [PipeWire capture code](https://github.com/ValveSoftware/gamescope/blob/master/src/steamcompmgr.cpp)
   is not evidence that an external client can inject interpolated frames
   into scanout, preserve VRR, or isolate an arbitrary game without output
   feedback. Test a controlled nested compositor path first; inspect the
   compositor integration needed to receive generated frames before claiming
   Game Mode, VRR, or zero-copy functionality. Do not emulate Windows HWND
   overlays or bypass compositor capture permissions.

No game/server connection, GPU rendering, PipeWire capture, Gamescope
presentation, NPU inference, latency, or power consumption is qualified by
this directory alone.
