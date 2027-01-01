# Viewport commit metadata prerequisite (inactive)

The pinned outer Gamescope server lacks a viewporter registration, while
its inner Wayland backend requires and actively uses source and destination
rectangles. Advertising the standard global alone is unsafe: stock base
transform uses full texture dimensions, layer extents use full texture,
subsurface/popup transform inherits parent scale, cursor uses whole buffer,
and the duplicate filter may drop a same-buffer viewport-only update.
No global, shader, direct-plane, duplicate, input, stock rendering or
capture behavior is changed here. Actual viewport rendering remains HOLD.

This isolated source patch is based on pinned Gamescope plus reviewed
Stage9 (not appended automatically to the existing patch chain). Explicit
`ALLYFG_VIEWPORT_METADATA=1` enables only a by-value metadata snapshot on
`PrepareCommit`'s Wayland owner thread, after the actual buffer has been
locked. Default leaves the snapshot invalid and performs no wlroots box
query. The pinned wlroots gitlink is
`d783533489e1f75d6886c2ab5c5960090ef268f8`; exact source from its archived
GitHub mirror was verified by blob hashes in the verifier. Its
[`wlr_surface_state`](https://github.com/swaywm/wlroots/blob/d783533489e1f75d6886c2ab5c5960090ef268f8/include/wlr/types/wlr_compositor.h)
contains logical/buffer size, scale/transform, sequence and viewport
flags/raw source and destination. The actual
[`wlr_surface_get_buffer_source_box`](https://github.com/swaywm/wlroots/blob/d783533489e1f75d6886c2ab5c5960090ef268f8/types/wlr_compositor.c)
converts source to buffer coordinates using scale and inverse transform.
The patch stores both raw semantic state (unset flags normalized) and the
actual wlroots buffer-source box, not reconstructed coordinates. It checks
positive bounded sizes, actual locked buffer geometry, transform range,
scale, finite IEEE double bits even with fast-math, destination/logical
agreement and source bounds. Invalid diagnostic metadata never rejects or
changes stock commit processing. The state sequence is not an authority
or monotonic lifetime ID (it can wrap). No pointer or resource ownership
is retained by metadata. Top-level commit stores a const value; the
non-top-level deferred queue copies the immutable snapshot by value (not
into shared texture memo, because viewport is per-commit, not per-buffer).

Actual future support must preserve viewport-only updates and exact
per-commit geometry through cached/held commits and preemptive upscale,
implement source crop plus destination clipping for compute and direct
planes with transform/scale and input/cursor/subsurface/popup coordinate
mapping, and validate actual protocol lifecycle before advertising. This
is not an implementation of those behaviors or a nested host admission.

Neutral strict test:
```sh
g++ -std=c++23 -ffast-math -Wall -Wextra -Werror -pedantic tools/gamescope-integration/test_viewport_metadata.cpp -o /tmp/viewport-metadata
/tmp/viewport-metadata
WLR_SOURCE_DIR=/path/to/exact-pinned-wlroots GAMESCOPE_VIEWPORT_BASE=/path/to/pinned-stage9 python3 -B tools/gamescope-integration/verify_viewport_metadata_source.py
```
The helper fixture is API-shaped, not a wlroots runtime. The verifier
checks actual pinned API blobs and applies the source patch to the five
actual base files. Separately, the hosted full Arch viewport-metadata-only
build completed 718/718 steps and linked at ally-fg
`460d8b6aa774eafec209db1407a58b38231de589`, [run 53216233160/job 164796199028](https://github.com/KrzysMak1/ally-fg/actions/runs/53216233160/job/164796199028). Actual Meson DRM macro count was zero;
ELF SHA-256 `76c2b9ef4bf54451cd527e0f347d3f86fc2adcf47bd4ea40f28f6e19337d9fd3`,
Build ID `fdae690f2722cbffbf335447bb921679ac5a22ab`. The metadata-only
compile is not runtime admission; no actual Wayland global, real surface,
GPU, Steam game or physical NPU is qualified.
