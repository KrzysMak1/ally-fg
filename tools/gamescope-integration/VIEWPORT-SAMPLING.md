# Standalone crop-bounded viewport sampling diagnostic

Inactive software-rendering prerequisite. No stock FrameInfo/renderer,
public viewporter global, direct plane, input/cursor, surface tree,
production crop activation, source lease, model, FG or physical device.

## Exact scope and filter choice

The official [wayland-protocols viewporter XML](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/main/stable/viewporter/viewporter.xml)
(and mirror [exact XML](https://github.com/wayland-mirror/wayland-protocols/blob/main/stable/viewporter/viewporter.xml), blob `1374aeca0657b08dc3180865ccd384b16023f058`)
defines crop then scale, says contents outside the source rectangle are
ignored, and specifies transform/scale before crop coordinates. It does
not require a particular reconstruction filter or define fractional-edge
interpolation weights. This fixture deliberately selects one conservative
filter policy for bilinear point samples: every contributing **texel
center** must be inside the exact half-open captured source rectangle in
raw buffer space. Compute the integer admissible center bounds in double
as `ceil(edge - 0.5)`, then clamp the raw sample position (pixel-edge
coordinate minus 0.5) to first/last admissible centers. Fetch exactly
four bounded integer taps with `texelFetch` and bilinear mix. No tap
outside this center set, no implicit hardware sampler footprint, no mipmap
or buffer-edge-only clamp. Fractional crop edges with partial texel areas
are not area filtering; this is a point-sample policy, not a claim that
all compositor filters must match it. A protocol-valid tiny crop with no
admissible center is explicitly HOLD, so this is not full viewporter
implementation. A center exactly on the right/bottom edge is excluded by
the half-open policy. No actual protocol global is advertised.

The metadata and geometry helper retain all eight orientation mappings,
actual wlroots buffer source rectangle, logical destination and output
half-open clipping. `ViewportSampleBounds` appends exact integer tap
limits to the existing std430 geometry record (96 bytes). The shader
checks actual texture extent/layer and tap bounds and emits transparent
black outside the destination or on invalid descriptor. It explicitly
fetches logical RGBA from either R8G8B8A8_UNORM or B8G8R8A8_UNORM image
views. Synthetic inputs are linear UNORM premultiplied RGBA: RGB already
multiplied by alpha, interpolate all four channels without unpremultiply,
no sRGB/HDR conversion or actual compositing/overlay blend. The output
is premultiplied layer contribution, not a full color-management claim.
Actual stock texture format/colorspace and premultiplied/opaque policy
must be independently proven before any future use.

## Neutral verification

```sh
g++ -std=c++23 -ffast-math -fno-exceptions -Wall -Wextra -Werror -pedantic tools/gamescope-integration/test_viewport_sample_cpu.cpp -o /tmp/viewport-sample-cpu
/tmp/viewport-sample-cpu
glslangValidator -V --target-env vulkan1.1 tools/gamescope-integration/viewport_sample.comp -o /tmp/viewport-sample.spv
spirv-val --target-env vulkan1.1 /tmp/viewport-sample.spv
g++ -std=c++23 -ffast-math -fno-exceptions -Wall -Wextra -Werror -pedantic tools/gamescope-integration/test_viewport_sample_vulkan.cpp -lvulkan -o /tmp/viewport-sample-vk
# Set VK_DRIVER_FILES to a trusted CPU-only software ICD; fixture rejects non-CPU devices.
/tmp/viewport-sample-vk /tmp/viewport-sample.spv rgba
/tmp/viewport-sample-vk /tmp/viewport-sample.spv bgra
```

CPU reference independently enumerates admissible center interval and
uses exact double bilinear reconstruction and actual geometry. Synthetic
asymmetric fractional crop, destination clip and all eight transforms;
paired texture-array layers differ only outside crop by opaque magenta
poison, so any outside tap changes the result. Actual CPU Vulkan texture
transfer, UNORM view, `texelFetch`, synchronization validation and readback:
3,536 samples per format (7,072 total), 1,872 nontransparent per format,
maximum absolute channel error 1.11740121e-06, all outside-poison pairs
bitwise equal. No actual user image/game/compositor or physical device.
This verifies one bounded sampling policy and neutral color/alpha
contribution, not complete protocol, layering or stock integration.
