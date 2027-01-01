# Private neutral-only RIFE C/C++ ownership bridge

This is a distinct FP32 RIFE contract, **not** the old AFGP/DualPyr
RGBA16F texture ABI. It wraps the already validated Rust SC01/SA01
controller, independent outer process owner, RS01/RA01 receiver and
actual Python private supervisor. Default release builds have **no
neutral launch or ABI symbols**. The private implementation exists
under Rust tests or the explicit `neutral-test` development feature.
No production entry point, model execution, GPU/CPU motion fallback,
compositor activation or NPU hardware/presentation qualification.

## Contract

The C API is `include/ally_rife_neutral.h`. The neutral fixture launcher
is fixed to the repository's existing two Python diagnostic fixtures.
Caller chooses only an explicit neutral test mode, generation and
bounded absolute Linux CLOCK_MONOTONIC admission deadline. The report
and profile hashes are synthetic fixture evidence, not hardware trust.
Expected source frames and reduced input provenance still belong to the
trusted host.

* Submit exact PairV1 generation, pair, A/B source IDs, native geometry,
  original PTS and absolute deadline. Native BGRA originals must each
  have exactly width*height*4 bytes; reduced A/B must each have exactly
  1,179,648 bytes LE FLOAT32 NCHW [1,3,256,384] normalized RGB. Actual
  controller separately validates numeric bounds/identity.
* The foreign regions are copied into bounded Rust-owned immutable
  storage. No C pointer is retained. The copied BGRA is retained with
  the exact PairKey and reduced arrays, not reconstructed from reduced
  pixels. A Stage7 reduced-only slot is insufficient for this API if
  the matching native originals are unavailable; never fabricate the
  originals or treat unrelated Stage4 data as them.
* One current pair including COPY/PENDING/READY, no queue replacement;
  another submit while busy is refused. Worker thread owns the actual
  neutral controller and both exact child groups. No C callback,
  reentrancy, NPU/device or shader operation runs in this bridge.
* READY is exposed only after actual staged RS01, accepted RA01,
  matching SA01 and one-shot internal Rust diagnostic consumption.
  Result copies exact LE RGBA32F backward flow (1,572,864 bytes) and
  R32F A mask (393,216 bytes), model/report/profile/field hashes and
  SHA256 of the actual retained BGRA originals. The source hashes are
  copied-byte ownership diagnostics, not authentication. All hardware
  fields are always zero. Status preserves the exact current/last
  PairV1 metadata even on cancellation; it grants no presentation.
* Take is one-shot and requires exact current PairV1 including original
  deadline; mismatched identity cancels the generation. No foreign
  result pointers are retained. Output regions must be disjoint;
  cancellation/deadline is rechecked before and after the bounded copy.
  If invalidated during copy, both original output regions are zeroed
  and success metadata is not written. Other non-OK paths do not
  publish result metadata. Atomic cancellation flag plus state lock
  establish a local linearization point only; host independently
  checks current retained source/deadline before any subsequent use.
* Finish only from idle after at least one successful take, with new
  bounded terminal deadline. Actual controller verifies exact terminal
  status/RS/RA EOF and both independently owned child groups exit-zero
  observation before retirement and reap. COMPLETE is only neutral
  diagnostic transport/process completion.
* Cancel invalidates current state before asynchronous exact group
  retirement. Ordinary terminal failure/cancellation reports
  process_retired=1 only after owner confirms cleanup (including a
  launch failure with no child left). CLEANUP_PENDING retains the
  actual owner/session on the worker, refuses destroy and allows an
  explicit cancel call to retry bounded cleanup. The initial cancel may
  already have queued one coalesced extra bounded retry; after consuming
  that bit the worker waits for another explicit cancel. An unexpected panic
  outside the owned worker loop can leave cleanup unproven; distinct
  CLEANUP_UNKNOWN never claims retired or allows destruction based on
  false proof. The normal worker catches transport/event-loop panics
  while retaining its exact session and attempts cleanup.

## Constraints

Host raw pointers must refer to valid aligned live allocations and full
specified readable/writable bounds, not overlap the opaque handle, and
must not be concurrently mutated during a call. No API can validate an
arbitrary foreign allocation or safely recover from a foreign use-after-
free. All calls must be quiesced before destroy; destroy only consumes a
retired terminal handle with a finished worker, and returns BUSY while
active/cleanup-pending (handle retained). OK and the distinct
PANIC_CONSUMED both consume it; the latter means a known-retired worker
panicked when joined, so never retry or access that pointer. Ordinary
PANIC returned by other calls does not consume. This is not a hard-real-time
render-thread interface: bounded copies, allocations and short state
locks are involved. Use a control thread and keep render/capture
threads asynchronous. No arbitrary numeric PID/group comes from a C
caller. The existing dual-owner invariant (outer survives, exclusive
reaping, no vendor descendants escape their groups) is not a claim
about a real vendor process; those physical/runtime gates remain HOLD.

## Actual tests

```sh
cargo test --locked
cc -std=c11 -Wall -Wextra -Werror -pedantic -Iinclude tests/header.c -fsyntax-only
cargo build --release --locked
# default release: no ally_rife_neutral_* symbols
nm -D --defined-only target/release/libally_rife_ffi.so
cargo build --release --locked --features neutral-test
```

Linux, C++20, Python 3, NumPy and ONNX Runtime for the existing numeric
validator. Test fixture compilation uses C++20, -fno-exceptions,
-ffast-math, warnings-as-errors and actual C ABI function pointers to
the Rust implementation. It submits a neutral pair, immediately
mutates all four foreign buffers (native peer still receives the
original reduced zeros, retained-source hashes match the original
BGRA), checks all flow/mask lanes and evidence, enforces one-shot
consumption, exact canceled identity, and tests successful terminal
process cleanup, cancellation of a live neutral peer and refusal of
mismatched status. Additional Rust ABI tests check invalid launch,
active destroy refusal, explicit consuming joined-worker panic after
actual group retirement, wrong current pair, Ready expiry, absent RA01
with otherwise matching SA01, and retryable cleanup state. No model
session or trained inference is executed.

The separate explicit-test [C++ control-owner handoff](control/README.md) dynamically exercises this neutral ABI with immutable full+reduced pairs. It is not a production launcher or compositor integration.
