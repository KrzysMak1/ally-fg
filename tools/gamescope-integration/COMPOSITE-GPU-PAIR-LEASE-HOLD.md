# Inactive GPU-backed pair lease (private diagnostic only)

Separate source alternative after Stage9 → viewport metadata → sample →
composite copy → composite reduced. Apply
`gamescope-composite-gpu-pair-lease.patch` only to the exact preceding
reduced overlay. It changes the private owner header and rendervulkan.cpp
and adds a private lease header. Build with all three explicit experimental
macros (COMPOSITE_GPU_COPY, COMPOSITE_REDUCED, COMPOSITE_GPU_PAIR_LEASE with
the common ALLYFG_EXPERIMENTAL_ prefix). The missing prerequisite macros
are rejected. No supported CI/profile registration yet. At runtime the
existing reduced diagnostic gate and new ALLYFG_COMPOSITE_GPU_PAIR_LEASE=1
are required; with the additional macro absent both modified previous
source files restore byte-exact. No registered game integration.

## Ownership and qualification

After actual stock timeline completion, command reset and both texture
refcounts returning to one, the existing owner still owns both private full
BGRA **GPU** textures, descriptors and reduced FP32 coherent buffers. It
copies precisely two 1,179,648-byte reduced arrays into one bounded private
heap allocation (2,359,296 bytes plus metadata); it does not allocate or
read back full native images, export a VkImage or FD, attach a client
acquire/release point, run a model, re-submit or present. Both exact slots
become Leased. The staged snapshot is not published until a subsequent
owner poll confirms the actual current B stamp and freshness. A new
candidate record only revokes, never publishes or overwrites a lease. No
owner-side waiting for a worker or new GPU command. Additional allocation
and 2.36 MB copy/validation occur only on this diagnostic path and may add
latency. The existing compute/pair checks still apply.

The token contains local non-reused generation, serial, both slot indices,
ticket serials, stock submission sequences, full selected base stamps and
absolute deadline. Both stamps must be same domain with strictly increasing
commit and acquired-ready clock (existing ≤100ms gap). Actual stock
`commit_t::Signal()` assigns present_time from get_time_in_nanos(),
which uses CLOCK_MONOTONIC; it is acquired-ready, **not** display PTS.
The diagnostic lease's outer freshness deadline is oldest A ready timestamp
+250ms, and expiry fails closed (not a frame scheduling contract). Local
lease generation identifies an offer, not RIFE source/presentation authority.

A single hypothetical cooperative worker can claim by exact serial/state
CAS; a stale serial cannot borrow a new snapshot. Full token equality,
monotonic clock and deadline precede the callback. The callback receives
only const reduced byte spans scoped to that call. Owner revocation during
the callback transitions to RevokedBorrowed; both native slots and immutable
CPU banks remain unavailable to reuse until callback return. A callback
return is only tentative diagnostic acceptance; owner checks actual current
B and deadline again before reclaim. Any invalidation, cancellation or late
result retires with no acceptance. Both slot/ticket/sequence/stamp/refcounts
are rechecked before recycling; mismatches quarantine. On valid diagnostic
acceptance A can retire, B can remain an anchor only while exact current
and its original reduced digest matches. Shutdown refuses while a callback
is outstanding, even after the underlying stock GPU command has reset.
A future actual external worker attachment must explicitly revoke the lease
on any owner fault or closed state, stop new dispatch/claims, and join every
caller before the owner/lease object can be deleted; no callback may retain
spans or GPU references, and a neutral
synchronous callback cannot mint production authority. A worker stalled
forever leaves the bounded lease quarantined, never unsafely freed.

**No worker is connected in stock source.** Every offer constructed by this
inactive mode therefore expires or is revoked and retires without
acceptance; it is a source-ready lifecycle seam, not a feature. No new
production API or callback is exported. Tests insert a friend only into a
temporary copy of the exact source to exercise the otherwise inaccessible
lease state with a neutral worker. No worker, native buffers, opaque handles
or presentation authority cross the existing AF01/SC01/RS01/RA01 FFI.
That FFI binds full owned CPU BGRA and source hashes; a GPU texture-only
pair is **not** equivalent. Future work requires separately reviewed GPU
source provenance and a GPU-backed renderer lease contract, plus actual
source-current authority and NPU gates.

## Evidence

Run the strict standalone C++23 lease state test and exact source overlay
fixture (actual stock source/mock resources), then the actual CPU Vulkan
fixture against a trusted pinned normal sample tree and pristine
7b1e43e0d713808195b561b1544a9c37ad6ad2a0 checkout:

```sh
g++ -std=c++23 -ffast-math -fno-exceptions -Wall -Wextra -Werror -pedantic \
    -pthread tools/gamescope-integration/test_composite_gpu_pair_lease.cpp -o /tmp/pair-lease-test
timeout 15 /tmp/pair-lease-test
python3 -B tools/gamescope-integration/verify_composite_gpu_pair_lease_source.py \
    /path/to/viewport-sample-source /path/to/pristine-gamescope
python3 -B tools/gamescope-integration/verify_composite_gpu_pair_lease_vulkan.py \
    /path/to/viewport-sample-source /path/to/pristine-gamescope
```

As in the preceding software fixture, pin the same trusted lavapipe ICD in
both loader variables and enable Khronos validation plus synchronization
validation. The tests distinguish immutable CPU snapshot from mutable
original neutral arrays, exact serial/generation, wrong/stale token,
expiry before/after callback, cancellation with genuine concurrent borrowed
callback, owner source change after tentative success, and refusal to retire
or destroy pinned stock slots until callback has returned. Both modified
previous source bytes and exact preceding overlay hashes are checked.

Actual local llvmpipe LLVM19.1.7: preceding exact stock copy + actual private
shader path produced 12 exact synthetic BGRA readbacks (33,708,176 bytes,
test-only oracle) and 12 reduced RGB tensors with max absolute error
1.97980918e-7; six actual private GPU pair leases retired, three accepted
and three revoked while the callback was borrowed, no validation diagnostics.
Actual native private VkImages and intrusive references remain on fixture
owner, with actual fence/reset before snapshot. The callback compares
synthetic reduced bytes to the oracle only in the fixture; no real capture.
This is a neutral software GPU proof of resource primitives and lease
state, not full compositor runtime, actual external DMA-BUF, physical GPU,
actual NPU, production title/source authority or generated presentation.
