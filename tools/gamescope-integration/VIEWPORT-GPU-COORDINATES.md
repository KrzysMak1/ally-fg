# Inactive GPU viewport coordinates

This standalone coordinate representation consumes the immutable viewport
metadata and all-eight-transform geometry helper. It is not a stock
shader change, public viewporter global, source lease, sampler, frame
composition, direct plane, input/cursor mapping or FG activation.

For independently established destination rectangle in output pixel-edge
coordinates, compute exact integer half-open pixel clip using
`ceil(edge - 0.5)` and clamp to output bounds (pixel center semantics).
The shader does not infer a clip from the full texture size. Destination
fields must be exactly FP32 representable, finite and bounded (minimum
1/256 pixel extent); precision loss near large subpixel coordinates is
HOLD. The normalized UV origin and signed axes encode actual transformed
crop orientation and full destination rectangle; normalize using actual
raw buffer dimensions and clamp to captured UV crop min/max. This is a
coordinate bound only, **not** a guarantee that a linear sampling
footprint does not extend outside the crop. Actual shader sampling and
clipping of the color/alpha contribution still require independent review.
No sampling occurs in the fixture; it writes UV and coverage to a private
synthetic result buffer. A future renderer must use exact per-layer source
metadata and separate destination bounds, not reuse stock
`Layer_t.integerWidth/Height` full-texture assumption. Direct plane and
input/cursor, subsurface/popup, viewport-only commit/cache semantics remain
HOLD. No global capability is advertised.

The std430 record is 80 bytes, with five aligned vec4/ivec4 fields and
compile-time C++ member-offset checks. `viewport_coordinates.comp` is a
standalone compute **diagnostic**, not included in production build.

```sh
g++ -std=c++23 -ffast-math -fno-exceptions -Wall -Wextra -Werror -pedantic tools/gamescope-integration/test_viewport_gpu_coordinates.cpp -o /tmp/viewport-gpu
/tmp/viewport-gpu
glslangValidator -V --target-env vulkan1.1 tools/gamescope-integration/viewport_coordinates.comp -o /tmp/viewport.spv
spirv-val --target-env vulkan1.1 /tmp/viewport.spv
g++ -std=c++23 -ffast-math -fno-exceptions -Wall -Wextra -Werror -pedantic tools/gamescope-integration/test_viewport_gpu_vulkan.cpp -lvulkan -o /tmp/viewport-vk
# Set VK_DRIVER_FILES to an explicitly trusted software CPU-only Vulkan ICD.
# Test itself refuses non-CPU physical devices.
/tmp/viewport-vk /tmp/viewport.spv
```

CPU emulation checks 56,576 pixels across all transforms/scales/asymmetric
fractional crops and destination clipping against the double geometry
reference, plus maximum-edge precision rejection. Actual 64-case software
Vulkan coordinate-only run (17×13 pixels each, CPU device, validated
SPIR-V, sync validation) compares all 14,144 results against that reference,
7,488 covered, max pixel coordinate error 1.55466907e-05. No raw image,
texture, model, physical GPU/NPU, display, presentation or runtime game.
