# Nested runtime validation preflight (no physical device)

**HOLD for actual Stage-1 readback and later NPU handoff.** The pinned
Gamescope source has compiled in standard Arch CI; that is not running
the compositor. This preflight answers only whether the explicitly
selected software Vulkan driver exposes the prerequisite capabilities.
It does not bring up a compositor, open a DRM/render device, bind
Wayland, capture, or run any inference.

## What was actually measured

A private cloud, explicit Lavapipe ICD test returned one CPU Vulkan
physical device, llvmpipe (LLVM 19.1.7, 256 bits), Vulkan API 1.4.305.
No hardware driver was selected.

| Stock pinned unconditional extension | Measured Lavapipe |
|---|---|
| VK_KHR_external_memory_fd | yes |
| VK_EXT_external_memory_dma_buf | yes |
| VK_KHR_external_semaphore_fd | **no** |
| VK_EXT_robustness2 | yes |

The optional DRM properties and modifier extensions were not advertised;
opaque-FD **timeline** semaphore import/export feature bits were zero.
Core timeline semaphores, scalar block layout, dynamic rendering,
YCbCr conversion, null descriptors and unformatted storage image writes
were available. These are not equivalent to a shared DRM syncobj.
Optional `--verify-create` actually calls `vkCreateDevice` with the exact
four unconditional extensions, only on the already selected CPU device.
It returned `-7` (`VK_ERROR_EXTENSION_NOT_PRESENT`). This is an extension
admission check only, not the full Gamescope device configuration.
No render/compute command was submitted. Metadata checks found no
`/dev/dri`, `/dev/udmabuf` or `/dev/syncobj` paths in this private cloud.

The executable's result is intentionally **HOLD** even if newer
software Vulkan someday advertises every listed extension. It does not
prove a client buffer, an actual DRM render node, timeline import,
compositor lifetime, display or XDNA. Querying the latest CI runner's
software driver would update the measured capability result, not prove
that a host has physical hardware or that capture works.

## Exact source constraints

At [ValveSoftware/gamescope 7b1e43e0](https://github.com/ValveSoftware/gamescope/tree/7b1e43e0d713808195b561b1544a9c37ad6ad2a0),
[`CVulkanDevice::createDevice`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/rendervulkan.cpp#L589-L622)
unconditionally requests those four extensions and returns false for
missing ones. When DRM properties are advertised, it obtains and opens
the real corresponding render node. When not advertised, the
`m_drmRendererFd` remains its initial -1; an extension advertisement alone
does not create that node.

[`CTimeline`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Timeline.cpp#L16-L64)
uses `drmSyncobjFDToHandle(g_device.drmRenderFd(), ...)` for the
client-provided FD and needs a nonzero valid DRM syncobj handle; the
[Wayland importer](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/WaylandServer/LinuxDrmSyncobj.h#L166-L180)
rejects an invalid timeline. Release signals also use the DRM render FD.
The Vulkan scratch timeline for internal graphics work is different,
and cannot replace the actual client acquire/release timeline.
No artificial handle, FD, protocol advertisement, extension bypass,
or implicit sync may be substituted for Stage 1.

The [headless connector](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/HeadlessBackend.cpp)
implements `Present()` as a no-op returning 0. Even a hypothetical
successful headless initialization would not exercise the ordinary
`vulkan_composite` stock snapshot seam. Headless explicitly has no HDR or
VRR, and cannot be a proxy for Gaming Mode.

The [nested Wayland backend](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L2073)
requires parent globals including `zwp_linux_dmabuf_v1` (binds v3 or
higher), compositor, subcompositor, xdg-shell, viewporter, presentation,
relative pointer, pointer constraints and SHM. On a real full composite
it calls `vulkan_composite()` and waits for the stock result; direct
scanout is different. The documented `--force-composition` option can
select full composition for an isolated future fixture but does not
manufacture an imported acquire timeline or real base buffer.
Gamescope itself serves its client-facing syncobj global; even an
external host advertising another explicit-sync protocol cannot provide
Gamescope with a valid local DRM render FD.

## Can private headless Weston solve the problem?

Reviewed current primary Weston source at
[d6035623129df9419e9f7f13bad7fb24c31714f0](https://gitlab.freedesktop.org/wayland/weston/-/tree/d6035623129df9419e9f7f13bad7fb24c31714f0).
Its
[headless backend](https://gitlab.freedesktop.org/wayland/weston/-/blob/d6035623129df9419e9f7f13bad7fb24c31714f0/libweston/backend-headless/headless.c#L611-655)
offers GL, Vulkan, Pixman and noop renderer choices. The explicit-sync
initialization named by that headless source is
`zwp_linux_explicit_synchronization_unstable_v1` for tests, not evidence
of the Wayland DRM syncobj timeline contract. The
[Pixman renderer initializer](https://gitlab.freedesktop.org/wayland/weston/-/blob/d6035623129df9419e9f7f13bad7fb24c31714f0/libweston/renderer-pixman/pixman-renderer.c#L1298-1323)
does not supply the `import_dmabuf` hook; the
[compositor renderer initialization](https://gitlab.freedesktop.org/wayland/weston/-/blob/d6035623129df9419e9f7f13bad7fb24c31714f0/libweston/compositor.c#L11941)
only sets up the linux-dmabuf protocol when that hook exists. Therefore
a plain Pixman headless Weston is not a suitable parent for this
Gamescope backend. GL/Vulkan headless Weston can provide DMA-BUF
capability subject to its renderer/driver, but cannot solve the child's
missing semaphore FD support or absent render-node syncobj identity.
No Weston process was run; this is source, not registry/runtime
attestation. The Weston
[official running guide](https://wayland.pages.freedesktop.org/weston/toc/running-weston.html)
describes the headless backend as a no-input/no-output test facility.

## Repeat the narrow software-only diagnostic

Use a trusted, locally installed or extracted Vulkan loader/header and
Lavapipe manifest. Do not select arbitrary unknown ICDs. For example in
a Linux dev container with development Vulkan package installed:

```sh
cc -std=c11 -Wall -Wextra -Werror -pedantic \
    tools/gamescope-integration/nested_software_probe.c \
    tools/gamescope-integration/dedicated_output_allocator.c -lvulkan \
    -o /tmp/ally-nested-software-probe
python3 tools/gamescope-integration/nested_software_probe.py \
    --icd /path/to/lvp_icd.x86_64.json \
    --probe /tmp/ally-nested-software-probe
# Optional: also perform CPU device extension-admission diagnostic:
python3 tools/gamescope-integration/nested_software_probe.py \
    --icd /path/to/lvp_icd.x86_64.json \
    --probe /tmp/ally-nested-software-probe --verify-create
```

The Python launcher opens the manifest nonblocking and checks the same
descriptor is a regular file before a bounded read; FIFO and malformed
or duplicate-key JSON are refused. Only supported 1.0.0/1.0.1 manifest
fields and the Lavapipe library name are accepted. It clears inherited
display, alternate ICD and layer selection variables, and pins both
`VK_DRIVER_FILES` and legacy `VK_ICD_FILENAMES` to that exact manifest.
The [official Vulkan loader driver documentation](https://github.com/KhronosGroup/Vulkan-Loader/blob/main/docs/LoaderDriverInterface.md)
describes the modern variable taking precedence and elevated processes
ignoring driver overrides, so this diagnostic refuses elevated or
set-ID invocations. The
[loader layer documentation](https://github.com/KhronosGroup/Vulkan-Loader/blob/main/docs/LoaderLayerInterface.md)
describes the newer implicit-layer filters; older loaders may ignore
them. The caller must use a trusted unprivileged loader, installed or
extracted manifest, library, executable and local filesystem without
concurrent hostile changes. Parsing a bounded file is not a security
sandbox: the loader reopens the path and loads libraries, and an
arbitrary manifest or library name is not authenticated by this check. The C
probe checks that exactly one CPU physical device is selected and
refuses non-CPU devices before any logical-device call. It queries only
capabilities by default, does not open any DRM node (the paths are
stat'ed for metadata only), and makes no Vulkan submissions. Exit code
3 denotes completed diagnostics with runtime still HOLD, 2 refuses
invalid/ambiguous invocation, and 1 is a Vulkan query error. No output
ever claims nested or NPU readiness.

A standard hosted compile-only CI runner can recheck software graphics
capabilities without a privileged container, devices, or user session.
It cannot turn a missing render node/syncobj into actual Stage 1
qualification. Existing real headless standalone software Vulkan
shader/renderer tests remain valuable independent graphics evidence.
Neither a no-device compositor startup probe nor a benchmark of CPU
graphics establishes live explicit-sync capture. A future controlled
environment with genuine explicit-sync capability and authorized real
test buffers would need to validate lifetime/recommits/identity and
frame deadlines before handing any pixels to a mandatory real NPU.

Dedicated generated allocation is still HOLD; the exact read-only query and stock import blockers are documented in [GENERATED-OUTPUT-ALLOCATION.md](GENERATED-OUTPUT-ALLOCATION.md).

The read-only RIFE-specific extra allocator gate also emits
`generated_output_rife_formatless_linear=hold` and
`generated_output_rife_allocation_ready=false` on the CPU-only probe.
This is not a GPU dispatch or a device/logical-feature admission.
