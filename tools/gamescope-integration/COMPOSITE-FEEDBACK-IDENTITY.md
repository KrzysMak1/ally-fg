# Stage 6 candidate: captured real composite → host feedback identity

Source-only diagnostic after Stage 5, on pinned upstream Gamescope
`7b1e43e0d713808195b561b1544a9c37ad6ad2a0`. No full Stage 6 build or
nested runtime is qualified, no installed compositor change, no extra
feedback requests, generated pixels, scheduling, NPU inference, or
presentation activation. The existing Stage 2 and Stage 4 AppID gates
and Stage 3 capability gate must be explicitly enabled and match the
ordinary real capture for a composite token. Direct Stage 2 tokens and
logs are unchanged.

## Why the existing diagnostics do not intersect

Stage 4 readback records only within the ordinary `vulkan_composite`
command, and the Stage 3 raw proof requires actual ARGB8888. Stage 2
host tokens were restricted to a direct, single, no-backing top-level
Wayland plane. The pinned
[`Layer_t::hasAlpha`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/rendervulkan.hpp#L351-L357)
checks the DRM format's alpha capability, not actual per-pixel opacity;
[`CWaylandConnector::Present`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L1087-L1210)
adds a backing plane when the source has alpha and excludes composite
output from the prior direct identity path. Therefore a Stage 4 raw
ARGB capture cannot produce the prior direct-only Stage 2 token.

## Exact same-call source association

1. `vulkan_composite` clears the new per-FrameInfo association on entry,
   including early returns. The already checked Stage 4 capture ticket
   represents the same real raw layer as the Stage 2 selected base tag.
   After the actual existing `g_device.submit` succeeds, the exact ticket
   and stock sequence must be accepted by `downscale_submitted`; that
   function now reports success or failure rather than exposing a
   potentially quarantined association. No change to scheduling.
2. Only ordinary single-layer, SDR normal output composition, no override,
   no separate output8bpc path, no debug/rotation and the exact still-
   matching selected raw texture are considered. Stage 4 already checks
   no screenshot/PipeWire/repeat/fade/subsurface/overlay/upscale/blur/
   preemptive/override path. Record exact matching AppID/window/commit,
   the actual capture ticket serial, actual stock submit sequence and
   pointer to the actual `compositeImage` target chosen by the stock
   command. The source pointer must match both diagnostics; output must
   be nonnull and distinct from that source. This is a same-call pointer
   comparison, not retained or passed across threads. No texture ownership
   is added and no generated source can be tagged.
3. The nested Wayland full-composite path already obtains the exact stock
   sequence, calls `vulkan_wait(*oCompositeResult,true)`, and obtains the
   output `vulkan_get_last_output_image(false,false)` which it immediately
   attaches to top-level plane 0. Require both the sequence and the actual
   output texture pointer to match the recorded association, never infer
   identity from the ring index alone. The ring's normal index is advanced
   by stock submit, but a future alternate output path or mismatch must
   suppress the token rather than infer equivalence. There is no new GPU
   wait; the existing stock wait remains unchanged.
4. Forward only that verified metadata to existing `CWaylandPlane::Present`
   and the Stage 2 exact feedback-proxy handling: no tag across unmapped,
   pending configure/decor commit, early callback or missing/conflicting
   clock. At explicit host commit the exact proxy is associated, then
   consumed once by its terminal callback. No new Wayland request is
   created. Direct identities have zero extra fields and their original
   log line remains byte-identical. Composite presented/discarded token
   lines append `stock_seq` and `capture_serial` in the same log record.

This correlation identifies **a submitted stock diagnostic capture** and
the actual normal stock output subsequently attached to the host; it is
not evidence that the checksum worker consumed the slot (it may drop a
stale/busy result), that host accepted/displayed the content yet, or that
there is a future connector opportunity. The terminal host feedback
records presented/discarded separately. Even `presented` is host
presentation evidence with its own clock, not a physical panel timing
or NPU attestation. Capture serial and stock sequence are numeric only.

## Verification

```sh
GAMESCOPE_SOURCE_DIR=/path/to/pristine-pinned-gamescope \
ALLY_VULKAN_HEADERS=/usr/include \
  python3 tools/gamescope-integration/test_composite_feedback_source.py
```

The fixture applies all seven patches to pristine pinned inputs and
repeats Stage5 exact SDR plus corrected Stage1/4 lifetime mocks against
the latest source. It compiles the actual new stock-submit branch with
strict GCC no-exceptions/fast-math flags and real token declarations.
It checks positive exact source/sequence/output/ticket association,
rejection of wrong source identity/texture, output pointer, seq, invalid
serial/submit, alternate image path, HDR/debug/rotation, multi-layer,
swapchain/override/nonincrement output and no prior-call reuse. Direct
and composite token table consumption remains exact per proxy; malformed
half correlation is rejected. Source assertions check the real nested
wait, actual ring-selected output pointer, exact plane0 call and stock
attach/commit correlation. The existing real libwayland socketpair test
covers destruction vs callback lifetime separately; no full Wayland
backend TU, nested driver, compositor scheduling or real GPU capture is
qualified by these mocks.

Stage6 intentionally modifies the prior embedded Stage2 identity header
and Stage4 downscale submitted-status helper after the Stage5 correction.
Verify all Stage0–4 standalone headers and shader against their original
patches before applying correction patches, then verify Stage5/6 exact
patch hunks; do not silently regenerate prior stages. No generated
scheduler authority follows from this work. See
[GENERATED-PRESENTATION-HOLD.md](GENERATED-PRESENTATION-HOLD.md).
