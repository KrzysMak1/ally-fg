# Inactive viewport geometry mapping

Pure helper following the previously recorded immutable per-commit metadata.
No stock hook, global advertisement, buffer sampling, clipping, rendering,
source authority, scheduling or FG activation. Existing FrameInfo/Layer_t
uses full texture dimensions and scalar axes; the helper does not pretend
those fields can express a cropped rotated source. Future real integration
needs explicit per-layer source rect/orientation and destination clipping
for Vulkan and direct planes, plus input/cache/subsurface/duplicate changes.

Pinned wlroots `d783533489e1f75d6886c2ab5c5960090ef268f8`:
[compositor source](https://github.com/swaywm/wlroots/blob/d783533489e1f75d6886c2ab5c5960090ef268f8/types/wlr_compositor.c) computes transformed buffer extent (swap dimensions on odd transforms), then source rectangle is post-transform/scale surface coordinates; multiply it by buffer scale before inverse transform to raw buffer coordinates. No source uses full transformed buffer. Destination is the logical surface size, or source size / transformed buffer divided by scale with no destination. The helper conservatively rejects nonintegral/no-destination dimensions; ordinary cursor exceptions are not admitted. [box transform](https://github.com/swaywm/wlroots/blob/d783533489e1f75d6886c2ab5c5960090ef268f8/util/box.c) and [inverse transform](https://github.com/swaywm/wlroots/blob/d783533489e1f75d6886c2ab5c5960090ef268f8/util/transform.c) give exact eight orientation mappings. Actual captured wlroots raw buffer box must match computed bounding box exactly; wire coordinates are dyadic fixed 24.8 with integral scale/extents. A mismatch is HOLD, never approximated.

Result describes buffer-edge coordinates, not texel indices. Origin and
signed horizontal/vertical vectors map the entire logical surface rectangle;
`viewport_surface_edge` accepts closed boundaries for geometry checks.
`viewport_output_sample` maps a separately established destination rectangle
half-open, rejects points outside and allows negative output placement. It
is not a GPU sampling/filtering rule, output clip or physical rendering.
The caller must supply actual destination placement, not derive it from full
texture dimensions. No source or destination authority is minted.

Strict neutral test:
```sh
g++ -std=c++23 -ffast-math -fno-exceptions -Wall -Wextra -Werror -pedantic tools/gamescope-integration/test_viewport_geometry.cpp -o /tmp/viewport-geometry
/tmp/viewport-geometry
```
1,536 combinations all transforms, scales, non-square extents, crop/no crop,
destination/no destination, fractional crop/destination, three oriented
corners and center, negative placement, half-open boundary and invalid raw
box; neutral only. No actual source or runtime compositor tested.
