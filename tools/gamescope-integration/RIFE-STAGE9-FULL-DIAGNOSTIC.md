# Stage9: exact stock-command native + RIFE FP32 owned-pair diagnostic

Extends the applied Stage7 fixed FP32 input capture and corrected Stage8
observed epoch/revocation/current metadata. This opt-in diagnostic uses
an additional exact native BGRA copy in the very same stock command and
retains both originals alongside both reduced tensors. It does **not**
run the model, launch a subprocess, call the Rust FFI, export pixels,
attach a generated buffer or change presentation. Physical hardware and
production frame generation remain HOLD.

## Explicit mode

All existing modes remain unchanged unless the existing independent
RIFE and pair gates plus the new exact `1` flag are supplied:

```
ALLYFG_RAW_IMAGE_CAPABILITY=1
ALLYFG_RIFE_INPUT_APPID=<exact-selected-appid>
ALLYFG_RIFE_PAIR_DIAGNOSTIC=1
ALLYFG_RIFE_FULL_SOURCE_DIAGNOSTIC=1
```

Stage7 mutual exclusion with native snapshot and DualPyr is unchanged.
Without the new flag, Stage8 uses its original reduced-only store and no
extra allocations/copies. Without the pair flag, setting this new flag
alone cannot enable retention. If optional full preallocation or private
pair-store allocation fails, retain only the existing reduced diagnostic
with no full-pair claims; this is not a model fallback. Both native
staging buffers and owned CPU banks are bounded as documented in
[RIFE-FULL-SOURCE.md](RIFE-FULL-SOURCE.md). Preallocation occurs in the
optional Stage7 capture initialization before any added copy is recorded;
its stock lazy first-use cost and full-frame traffic are additional,
not measured throughput/latency. Do not treat this as zero-copy.

## Real hook and ownership

The Stage9 overlay changes only `src/AllyFG/stock_downscale.hpp` and adds
exact helper headers to the applied stock source, retaining all prior
patch bytes. `StockComputeCapture<Rife>::record` obtains the same actual
Stage7 `SnapshotSlots::Ticket` and current Stage8 immutable `RifeFrameIdentity`
(app/window, observed generation, revocation, source real ID/ready time,
geometry/domain and observed serial). For the opted-in full mode, require
exact current tracker snapshot and call `record_prepared` only **after**
Stage7's exact imported acquire semaphore dependency, strong release
point, ALL_COMMANDS wait flag, `prepareSrcImage`, `insertBarrier`, reduced
dispatch and existing compute→host barrier. The native source remains the
same selected actual raw-BGRA UNORM image with exact Stage7 color evidence
and `TRANSFER_SRC` usage/modifier format features. Copy full source using
`VkBufferImageCopy`, GENERAL layout, transfer→host barrier, and that same
stock command. No extra queue submit, wait, import or retained app ref.
Stock composition still binds the exact source, exports at end, submits
normally, and clears references only after actual completion/reset.

The full copy's metadata extends the exact `RifeFullStamp` by Stage8's
`observed_serial`. The original standalone helper remains compatible
with default zero serial only for its separate neutral tests; the actual
Stage9 path supplies and checks the real nonzero observed serial. After
actual `states_.submitted(ticket)`, correlate the full stamp to the
same stock sequence; any impossible sequence failure quarantines the
owner. `downscale_note_completed` reaches both only after the actual
stock completion/reset. In `poll`, before Stage7 publishes Ready, seal
the full stamp only against the exact currently selected generation,
revocation and immutable real identity. A newer/changed/canceled
observation is sticky discard, not retry under an older token; mere
lack of completion is not approval. Poll cannot synthesize readiness.
The ordinary reduced checksum diagnostic can remain successful even
if the extra native source was refused or became stale, but a full pair
cannot be minted from missing or mismatched native data.

The same sole worker claims the exact Ready ticket and calls
`RifeFullDiagnosticStore::accept`. Both native and reduced immutable
stamps must be identical, including ticket/stock sequence/generation/
revocation/observed serial and all numeric real identity fields. Check
current/freshness before and after the synchronous native copy. The
wrapper reuses Stage8's exact reduced bank store and adjacent observed
serial/monotonic generation/current/freshness checks. If native copy is
absent, malformed or revoked, clear both anchors; no bridging over
missing capture. Its two owned native banks and existing reduced store
both copy before the stock `states_.worker_finished(*ticket)`. Thus
source client release and subsequent mapped-buffer reuse cannot mutate
those owned originals. Stage8's observations and the full-pair checksum
are **diagnostic only**: no invented NPU evidence or presentation deadline,
no generic production pair authority. This wrapper deliberately does
not arm the separate production-candidate `RifeFullPairStore` which
requires actual external NPU/driver/nested admission tokens.

The scoped callback `RifeFullDiagnosticView` supplies Stage8's exact
`RifeReducedPairView` metadata and both native BGRA spans; all four spans
are borrowed during that synchronous callback only. Actual stock code
uses only a private checksum and diagnostic seed/pair counters. Do not
retain/reuse those spans or send them to a model. A separate future
trusted controller would need its own bounded copies, actual external
PairKey/deadline/current admission, real NPU provider proof and output
lifetime/scheduling verification before activation. The corrected Stage8
focus transition bracket remains unchanged, and workers still consult its
current snapshot, including active-transition refusal.

Shutdown joins the existing worker, retains unknown recordings and
pending sequence buffers, and requires exact stock completion/reset
before releasing private full-copy resources. Failure retains/quarantines
the whole StockComputeCapture owner as before. No device idle wait or
new queue operation. No physical target has been touched.

## Source qualification

Apply exact Stage0–9 overlays to pinned Gamescope
`7b1e43e0d713808195b561b1544a9c37ad6ad2a0`. The dedicated strict mock
extends the actual applied Stage8 fixture, not a legacy top-level
header. Verify exact embedded header equality, stock prepared-command
hook/dependency/sequence/seal-before-Ready/owned-copy-before-WorkerDone,
startup refusal and default-off behavior, actual paired same-command
copy+transfer-host barrier and Stage8 observations, active focus
transition cancellation before publication, missing transfer capability
cannot bridge a full pair, unknown record teardown refusal, and safe
release only after known completion/reset. All use actual Vulkan SDK
headers and pinned C++23 `-fno-exceptions -ffast-math` strict flags.

```
GAMESCOPE_SOURCE_DIR=/path/to/pristine/pinned/source \
ALLY_VULKAN_HEADERS=/path/to/vulkan/include \
python3 -B tools/gamescope-integration/test_rife_stage9_source.py -v
```

Standalone helper native/reduced asymmetric copy ownership fixtures still
apply. Source mocks exercise the actual patched code but do not execute
GPU commands or contact a real display. The proposed standard public compile-only workflow applies Stage9 after
Stage8, compares exact embedded helper headers and unchanged Stage8
metadata and both shaders, then builds real pinned Gamescope. No
installation, runtime, paid runner, secret or target device is involved.
**Actual full Stage0–9 Arch compile/link passed 718/718** at ally-fg
`3b3fc1e174478beb06abf558cc15f7acf3e5ef3e`, [run 53208312578/job 164771067928](https://github.com/KrzysMak1/ally-fg/actions/runs/53208312578/job/164771067928).
Exact Stage9 patch SHA-256 `20367c52a7d47bcaf5d8933ba9459dd10d66c3d7d59eeb8efa057d145327cc4b`.
Independent source tests 47/47. [Compile evidence](COMPILE-CI.md) records
actual ELF and unchanged generated shader-header hashes. Controlled real
nested GPU/clock/ownership, NPU and causal scheduler tests remain separate
HOLD qualification gates; no production activation.
