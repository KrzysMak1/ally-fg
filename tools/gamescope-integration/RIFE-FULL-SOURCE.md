# RIFE full native A/B retention (standalone source candidate)

Existing Stage1 copies native client pixels into an owned coherent
readback buffer only as a checksum diagnostic. Stage4 copies a reduced
BGRA8 texture; Stage7's distinct RIFE profile records planar FP32 RGB.
Neither reduced output alone is enough for the native RIFE compositor:
its receipt-gated `RifeInputs` requires both **original native BGRA8
frames** and validated model fields. An app client buffer may be reused
immediately after stock release; merely retaining a public texture ref
or DMA-BUF handle is not proof of immutable source contents.

This standalone `stock_rife_full_source.hpp` introduces separate
full-resolution private coherent copy storage and a two-bank owned
native+reduced pair collector, **not included by a stock patch**. No
GPU/device/desktop activity was needed to implement it. CPU pixel copy
and preprocessing are not CPU model inference; NPU execution remains
mandatory. This path is not a final zero-copy or latency claim.

## Exact future same-command hook

Pinned Gamescope `7b1e43e0d713808195b561b1544a9c37ad6ad2a0`
`rendervulkan.cpp:1945-2038`: `prepareSrcImage` tracks import/export;
`insertBarrier` includes `VK_ACCESS_TRANSFER_READ_BIT` plus shader read,
GENERAL, stock queue ownership and ALL_COMMANDS scope. `end()` calls
`insertBarrier(true)` and ordinary `bindTexture` retains the exact
source. `reset()` first resets the actual command, then clears texture,
release and dependency refs. Stage1/4 overlays widen the exact acquire
wait to ALL_COMMANDS for readback. Stage6 publishes the correlation of
selected real source, capture serial, stock sequence and actual chosen
composite output; this is not by itself a retained source proof or a
scheduling permit. Stage7 uses the same stock command and one
`SnapshotSlots::Ticket{index,serial}` for the selected RIFE reduced tensor.
The following integration is intentionally left to the reviewed Stage7/8
actual source hook, not inferred from an arbitrary public client ref.

1. Preallocate `RifeFullSourceCopy` (two transfer destination buffers)
   on the trusted owner before optional capture. Exact physical host
   coherent memory and allocation limits are checked. Enable only in
   the independently qualified Stage7 RIFE mode, not the DualPyr or
   ordinary snapshot path. The current Stage7 FP32 path remains unchanged.
2. In that exact selected `StockComputeCapture<Rife>::record` stock
   command, get the actual reserved `SnapshotSlots::Ticket` and the
   independently verified numeric `RealCommit`, generation and Stage8
   focus-dirty/output-remake revocation token. After
   successful Stage7 acquire import/counter check, `AddDependency`,
   strong exact release point, `allyFgTransferWait`, `prepareSrcImage`
   and `insertBarrier`, call `full.record_prepared(states_,ticket,cmd,
   tag,layer,generation,revocation,real)` synchronously before the ordinary composite
   submits the same command. Recheck actual source/tag app, window,
   commit, raw exact image/view/capability, source geometry/queue, import
   proof, exact Stage5/7 `raw_sdr_admitted` original color origin, stock
   LINEAR view, no source/layer HDR metadata, bitwise 1.0 opacity, and
   both acquire/release objects. Exact
   modifier must also advertise TRANSFER_SRC and image usage include it;
   if not, refuse full capture. Uses tightly packed `vkCmdCopyImageToBuffer`
   in GENERAL and transfer→host barrier for exact `width*height*4` bytes.
   No image/client ref is kept in helper storage after this callback;
   no separate queue submit, timeline import, fence wait, or release.
   Helper cannot introspect the stock command's private dependency
   vector or independently verify the passed ticket serial's provenance;
   only the exact Stage7 private entry point may supply these facts.
   If optional full preflight fails, don't claim a full capture or use
   the reduced diagnostic as if full capture succeeded; continue stock.
3. For that successful full copy only, after the exact ordinary stock
   submission and Stage7's `states_.submitted(ticket)`, call
   `full.submitted(states_,ticket,stockSequence)`. After the real stock
   completion query **and** command reset call
   `full.note_completed_after_reset(completedSequence)`. Before Stage7
   `states_.completed(ticket,publish)`, call `full.seal(states_,ticket,
   stockSequence,currentGeneration,currentRevocation,currentDomain)` for that full copy.
   Publish the immutable full stamp through the existing Stage7 slot's
   Ready transition only on exact successful seal/current selection.
   Wrong/late/incomplete/changed-generation or revocation captures cannot provide full
   source evidence. A changed owner epoch/revocation/domain is sticky
   terminal discard for that exact slot, even before completion; later
   reverting token cannot reseal it. Only missing GPU completion can
   retry with unchanged current state. Independently keep actual staging
   owned until known stock completion/reset. A failed submitted/unknown
   sequence quarantines, not reclaims. Stage7's independent semaphore/command-reference lifetime
   checks must remain intact. Stock release is normal: the full pixels
   now exist in private readback, not in the old app client image.
4. Sole Stage7 consumer claims the actual Ready ticket. The reduced
   view callback supplies `RifeReducedCapture{RifeFullStamp stamp,
   span<const uint8_t> fp32_rgb}` with its exact completed slot, actual
   sequence, external generation and revocation, all `RealCommit` numeric identity and
   domain fields. `copy_completed` requires exact identical full stamp
   and WorkerBusy before copying; no mapped pointer survives. The
   existing Ready/WorkerBusy/WorkerDone atomic handoff establishes
   metadata and memory ownership; compositor never revokes Ready or
   WorkerBusy. The combined `RifeFullPairStore` copies both native and
   reduced bytes into its own two banks **before** WorkerDone. No buffer
   reuse or old public texture reference can modify those copies. There
   is one anchor/candidate only, latest new capture invalidates an older
   candidate. Wrong slot, sequence, generation, real identity, malformed
   size/nonfinite/out-of-range FP32 or time discontinuity drops work;
   bitwise field validation remains valid under stock fast-math flags.
5. Pair store requires external NPU, driver and nested admission tokens
   and exact current epoch/domain/revocation. It correlates the supplied
   `RifePairIdentity` (external PairTicket+pair counter, matched native
   source IDs and ready timestamps, floor midpoint, deadline, geometry).
   It never invents adjacent pairs. One-shot `consume` synchronously
   exposes both native BGRA and both reduced FP32 spans, original
   numeric stamps, under exact current callback receiving the pair **and** revocation token. The Rust owner must
   create/own its actual `Arc<RetainedPair>` from complete copied native
   bytes, use the matching grouped SC01 inputs, verify expiry/current
   before sending and receiving, and refuse partial/stale/revoked work.
   Never retain spans or substitute a new source ID/geometry. No transport,
   process launch, inference, output allocation or presentation here.
   Single-worker `disarm` invalidates eligibility; outer owner still must
   invalidate already staged work independently, not assume a callback
   creates atomic cross-thread current state.
6. Shutdown only after the actual Stage7 worker is stopped/joined and
   all recorded full copies are known stock-completed/reset. Unknown
   submit or GPU completion, poisoned slot or outstanding WorkerBusy
   prevents release; retain/quarantine memory instead of waiting or
   freeing in-flight resources. The actual Stage7 owner must keep its
   separate reduced buffers and semaphores alive until independently
   safe. Do not equate absence of a full copy with source retention.

The full copy staging buffers have 8,294,400-byte logical capacity each,
actual allocation capped at 16MiB each. Two private CPU banks have at
most 8,294,400 + 1,179,648 bytes each, with exact size exposed per
native geometry. Stage7 reduced GPU buffers are additional. At 1080p60,
one full readback per real frame is already ~498 MB/s nominal pixel
traffic before CPU copy and re-upload, **not measured bandwidth**. This
is bounded diagnostic retention suitable for proving ownership, not a
production performance target. A later direct GPU-to-private-image
copy + validated same-device image renderer path would avoid full host
readback/re-upload and require fresh memory/barrier/lifetime proof.

## Neutral source qualification

```sh
GAMESCOPE_SOURCE_DIR=/path/to/pristine/gamescope-7b1e43e0 \
ALLY_VULKAN_HEADERS=/path/to/vulkan/include \
python3 -B tools/gamescope-integration/test_rife_full_source.py -v
```

The actual helper headers compile/run with Vulkan SDK declarations and
API-shaped pinned stock mock, C++23, `-fno-exceptions`, `-ffast-math`,
strict warnings. Fixture validates source/tag/capability refusal, exact
transfer copy and barrier, actual slot state/sequence/stock completion,
private native and reduced bytes surviving source/mapped reuse, wrong
sequence and full stamp, nonfinite reduced input, disarm, one-shot pair
and unknown command retirement quarantine. The separate pinned-source
fixture applies exact Stage0–7 overlays and checks actual Stage7 color
predicate, `FrameInfo` raw color/HDR, stock barrier/ownership/reset and
actual submit/sequence source. Mock copy
execution is not GPU execution. No exact Stage7/8 stock patch integration,
full compositor compile of this new helper, real nested source pixels,
actual NPU, model quality, latency or host presentation is qualified.
