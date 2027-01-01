# Stage 8: owned completed RIFE FP32 reduced-pair diagnostic

**Source/API-shaped tests and actual Stage 0–8 full Arch build passed;
real nested runtime remains HOLD.** Exact Stage 0–8 build 718/718 at
`e41d11a9513863f265ed729efc42d32517dd6f82`, [run 53207521365/job 164768550157](https://github.com/KrzysMak1/ally-fg/actions/runs/53207521365/job/164768550157).
See [compile evidence](COMPILE-CI.md) for executable/headers. Independent
source checks 43/43; no device/driver/runtime qualification follows. This overlay adds no second GPU command, submission,
wait, source buffer reference, NPU call, FFI submission, process launch
or generated presentation. No actual model execution or CPU/GPU model
fallback. No real game data or desktop are used in tests.

## Exact, conservative observed source identity

Optional `ALLYFG_RIFE_PAIR_DIAGNOSTIC=1` is separate from
`ALLYFG_RIFE_INPUT_APPID` and raw capability admission. Both Stage7
gates remain mandatory; conflicting capture modes still disable all
capture. When the new gate is absent, Stage7's validation/checksum
worker remains unchanged in behavior. When enabled but the optional
two-bank allocation fails, no paired diagnostic is made.

The compositor owner records the ordinary selected real base during
`paint_window`, after the existing exact Stage5/7 checks, and
re-observes the current selected last-done commit at the ordinary
end-loop poll before completed slots can be published. The source
commit must be done and un-abandoned, match the current selected
window/main surface, exact texture provenance, SDR metadata and
dimensions, eligible acquire/release and ordinary stock conditions.
The ready timestamp is `commit_t::present_time`, written by
`Signal()` on actual CLOCK_MONOTONIC acquire-ready and published via
stock done-list lock. It is not physical present time. Zero or future
ready timestamps, regressing IDs/time and invalid observations are
rejected.

The owner-only observed key includes app, window sequence, stock
focus-dirty serial, surface and connector identity (pointer equality
only while on the owner thread), connector key, source/output extent,
output refresh/rotation, and original SDR declaration origin.
Only numeric immutable `Domain` and `RealCommit` leave the owner;
no raw client pointer or ownership reference is added to the worker.
A single conservative diagnostic generation advances on any changed
key or revocation; its three Domain epoch fields all change together.
This is **not** an independent proof of true surface/geometry/connector
lifecycle authority, actual scanout or GPU device identity. Unknown
conditions drop the diagnostic. Current exact selected IDs/time and
generation are published with bounded atomic sequence snapshots:
all shared fields atomic, no worker access to owner-only pointers, no
spin or lock on the render path. Owner reads the cancellation watermark
before observation, verifies actual focus serial/current connector
again, and rejects if that watermark changed before publication.
`MakeFocusDirty` brackets the actual stock serial increment with
a single lock-free packed atomic containing both active-transition
count and revocation. Entering and leaving each transition advances
revocation; while active, current and observe refuse eligibility.
Readers recheck the same complete atomic word rather than separately
sampling count and generation. A colliding transition CAS or saturation
conservatively disables the diagnostic for that process; no spin or
lost uncounted transition. The existing output-remake path also
atomically revokes, and ineligible/cached base paths clear observed
state. Other owner changes not proven by this diagnostic are not
authority for real inference/presentation. The worker's current snapshot
cannot succeed once a change has been observed or revoked.

## Exact slot and bounded pair ownership

Stage7's `AllyFgBase` carries a numeric `RifeFrameIdentity` at record.
The exact actual slot ticket, generation, real commit and revocation
are copied into its private storage metadata only after the actual
record succeeds. The actual accepted stock submission sequence is
assigned only after `SnapshotSlots::submitted(ticket)` succeeds.
The original Stage7 command-buffer reset/sequence/semaphore-reference
and host visibility proof, worker claim and release remain unchanged.
The worker checks the exact claimed ticket and stored stock sequence
and reads the existing validated FP32 RGB view **only while WorkerBusy**.

A separate single-worker two-bank store copies **1,179,648B** per
frame to its own fixed memory before WorkerDone. No mapped pointer
survives reclamation. It checks exact current generation/revocation/
commit/ready timestamp before and after the copy and callback, finite
normalized FP32 bits (safe under fast-math), increasing stock sequence,
slot serial, commit ID and ready time, exact same observed Domain and
consecutive observed selected-source serials (global commit IDs
need not be adjacent). Missing/overwritten selected observations,
newer current commit, cancellation, focus or geometry change, invalid
data, and expired diagnostics drop the old pair or seed a fresh anchor.
The 250ms ready-time freshness bound is a **diagnostic only** lifetime
limit, not a future display or SC01 deadline. The actual B current
stamp must still match during one-shot callback; the callback sees only
owned immutable spans, not storage pointers. The only wired callback
computes private checksums and the diagnostic pair count; no bytes
leave Gamescope. There is no queue or per-frame allocation. A very
late capture may produce no pair, intentionally rather than
assuming missing/stale real frames.

The common exact stamp fields (slot ticket, generation, stock
sequence, real commit, revocation) match the separate full-resolution
retention helper's prospective interface. The observed selection
serial is an additional reduced-only adjacency guard. **Real**
RIFE composition/neutral FFI requires both exact original full-size
A/B and these exact reduced FP32 A/B. This overlay neither retains
client buffer refs past stock release nor supplies/invents native
originals. The separate full-resolution copy must co-record with
the same ticket/sequence, validate current/retirement and be jointly
copied before WorkerDone before any future integrated handoff.
Actual process ownership, same-session XDNA proof, real deadlines,
GPU renderer and A/M/B ordering remain separately gated.

## Verification

The source fixture applies the exact Stage0–8 overlay stack, compares
the standalone pair header and both unchanged exact shaders, checks
actual source readiness timestamp definition and lock publication,
owner observation/invalidation and submission-before-sequence and
copy-before-worker-release order. The real API-shaped stock mock
retains the original Stage7 checksum lifetime test with extra mode off,
then enables the paired diagnostic: two exact current reduced slots
produce one owned pair, a third canceled before publication produces
a checksum only, no extra pair. Pure strict C++ tests verify owned
copies survive mapped slot overwrite, exact ticket/seq/current/ready
identity, canceled/stale pairs, generation/resize/skip/expiry and
callback revalidation. A deterministic regression reproduces the old
pre-increment revoke/reopen race (legacy assertion fails), then verifies
paused before/after stock increment, nested transitions, stale in-flight
observation and worker post-copy pause all reject the current stamp.
No actual capture/driver/scheduling/model
capability is inferred.
