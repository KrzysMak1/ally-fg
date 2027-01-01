# Completed Stage4 → SC01 reduced RGB input seam (source only)

The existing `afgp_completed_adapter.hpp` submits a single BGRA8 frame to
DualPyr AFGP. RIFE's private SC01 request needs **two** immutable NCHW
float32 RGB tensors and the exact retained source pair, not that AFGP
ABI. This separate, standalone worker adapter does not replace the
Stage4 diagnostic consumer or modify stock Gamescope, compositor,
presentation, or model execution. NPU inference remains mandatory.

## Ownership and qualification

`RifeStage4Adapter` has a single background-worker owner. Its fixed
storage is two 393,216-byte BGRA snapshots and two 1,179,648-byte
normalized input planes plus the 84-byte SC01 header. Allocate the
object on a non-render control thread, not a render-thread stack. There
is one prior seed, one candidate, and no queued/pending model runs. Any
new completed capture invalidates an older candidate before reading.

The caller must supply independently verified NPU, driver and nested
capture admission tokens and a strictly increasing generation with the
exact selected SDR domain/lifetime/geometry. These tokens are external
authority references, not self-certifying evidence. No qualification
means no mapped data read. The sole consumer must obtain the actual
matching Stage4 slot record from `SnapshotSlots::claim_latest`; the
read callback is synchronous and may return only the immutable mapped
bytes while that slot is WorkerBusy. The exact ticket, source ID,
monotonic ready timestamp, generation, domain, eligibility, deadline
and byte length are checked. Copy all bytes before WorkerDone/reclaim;
no mapped pointer survives. A missing, wrong, partial, regressing,
expired or wrong-epoch record cannot seed work. Pair admission requires
the external actual PairTicket plus monotonically increasing external
SC01 pair sequence, with exact A/B commit IDs, ready/PTS values, native
geometry, midpoint and deadline. It does not derive a pair from capture
adjacency alone. Epoch/focus/cancel invalidation must reach the trusted
owner; the `Current` callback must independently check the actual
retained pair and current state. Single-thread `disarm` revokes local
eligibility and does not permit reuse of the revoked generation.

The one-shot `consume` offers two immutable byte spans and an exact
reference SC01 PAIR header, with both original slot tickets and
`RifePairIdentity`. The actual Rust owner reconstructs the header from
its independently retained key; it must compare the exact domain,
generation, pair/source IDs, geometry, PTS and deadline. Borrowed spans
are valid only inside the synchronous callback; it must stage a whole
copy into its own bounded off-render owner, and return true only for
complete acceptance. A failed or partial copy cannot retry. No pipe
writes/Run/transport thread creation here. The owner independently
checks current state before transmission and again before consumption;
this local callback cannot make cross-thread cancellation atomic with
an external write. A subsequent real invalidation must discard queued
or staged bytes there too.

## Normalization and limits

The Stage4 shader stores raw little-endian BGRA8 [256,384] using
`packUnorm4x8(c.bgra * 0.25)`; alpha is ignored, RGB is normalized by
255 as in `tools/npu-model-port/midpoint.py`. For every pixel, pack R/G/B
planes as binary IEEE754 little-endian float32 NCHW [1,3,256,384], A then
B. Constant-evaluated 256-value lookup avoids a fast-math reciprocal
change in the pinned compiler flags. No gamma, resampling, flow or
model inference is performed by this CPU preprocessor. The SC01 pair
is exactly 2,359,296 input bytes; the actual `supervisor_control.py`
parser and `native_rife_stream.input_bytes` validate their contract.

**Important remaining resize HOLD:** Stage4's existing DualPyr four-tap
normalized texture sampler does not implement the `midpoint.py`
`align_corners` resizing policy. Quantization to BGRA8 also discards
fractional channel values. Even when the original extent is 384x256,
four-tap filtering may mix neighbors. The byte-parity fixture compares
identical *already reduced* pixels, not original native source resize or
quality. A future distinct RIFE GPU preprocessing path should use exact
integer source texel coordinates from x*(native_width-1)/383 and
y*(native_height-1)/255, four explicit `texelFetch` reads with clamped
right/bottom indices, bilinear interpolation with appropriate precise
arithmetic, and FP32 planar RGB normalized by 255 (no intermediate
BGRA8 quantization). Query exact feature/memory limits, preserve the
same source and completed slot ownership/lifetime proofs, compare
asymmetric noninteger-scale cases and endpoints against the actual
Python producer, then only admit the RIFE-specific path if verified.
Do not change the existing DualPyr Stage4 shader to make this happen.
The separate [RIFE Vulkan input shader](../rife-vulkan-input/README.md)
now verifies that FP32 conversion on neutral software Vulkan; it is not
yet wired to live Gamescope capture or this diagnostic byte adapter.

Actual raw Stage4 integration is still absent: current stock `Storage`
retains app/window/surface and sequence but not a full independently
retained `RealCommit`/PairTicket and epoch. Its consumer computes a
checksum. Correctly publish those tokens alongside each completed slot,
prove independent current-generation ownership and stage the pair into
the audited Rust controller before considering live activation. Actual
XDNA inference, real host capture, resize/quality and presentation
remain HOLD. No CPU/GPU model fallback.

## Neutral verification

With the repository's NumPy and ONNX Runtime Python dependencies:

```sh
python3 -B tools/gamescope-integration/verify_rife_stage4_input.py
```

This builds actual header code with C++23, `-fno-exceptions`,
`-ffast-math`, pedantic warnings as errors. Tests cover exact WorkerBusy
ownership, copying before reclaimed mapped buffers are overwritten,
provenance mismatches, malformed/partial frames, stale/deadline/epoch
refusals, newer real invalidation, one-shot partial-copy rejection and
revocation. The resulting asymmetric synthetic SC01 packet is parsed
using the actual private Python controller, and its 589,824 float32
values checked byte-for-byte against the genuine `midpoint.prepare`
preprocessing of the same reduced pixels, including all 256 byte values
per color channel and varying ignored alpha. No trained model, ORT
session, vendor executable or actual display/device is opened.
