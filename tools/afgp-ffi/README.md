# C ABI for the asynchronous original AFGP worker

The standalone crate provides `libally_afgp_ffi.so` and a static library.
See `include/ally_afgp.h`. No runtime-selected alternative inference backend
or production mock. The C interface accepts three explicit absolute UTF-8
paths (trusted Python, exact dualpyr_worker.py entry point, Linux model
directory) and requires opt-in=1. The strict worker performs VitisAI admission
and checks on its own dedicated thread. Successful create only means the
dispatcher was created, not admission or hardware execution.

The compositor gives fixed BGRA frames and absolute Linux CLOCK_MONOTONIC
deadlines (up to 300s ahead), monotonically increasing IDs/generations.
Submit copies one bounded buffer into Rust-owned storage; that copy and
allocation are not hard-real-time guarantees, but queue/worker access is
nonblocking. Poll requires a caller-owned exact-size texture buffer; only
READY fills it, in original little-endian t2/t3/t4 format. The returned
generation and IDs identify the actual worker anchor/current frame;
remaining_ns is sampled before the bounded output copy, not permission
to render after the original deadline. PairGate must verify exact retained
frames, generation, original deadline and independently established NPU
execution. No C status certifies hardware. Invalidate application-held
results on reset or failure. A new generation is accepted by submitting
its next frame. Stop is destructive and must run off the render thread
after quiescing all calls; recreate for a fresh worker.

Foreign callers must supply valid live handles and readable/writable
regions for the full declared length, with correct alignment and no
overlap with each other or the opaque handle. Pointer/null/length/shape
checks cannot establish allocation validity or prevent foreign use-after-
free; these are caller invariants. Nonblocking calls can run concurrently
only with distinct caller-owned buffers; never race destruction. Panics
unwinding within the wrapper are caught and returned as status -5; this
is not a process or memory-safety sandbox for arbitrary native callers.
Errors are numeric and never include raw pixels/textures. Stop consumes the
handle irrespective of returned status.

Build/test from this directory:

```sh
cargo test --locked
cargo build --locked --release
cc -std=c11 -Wall -Wextra -Werror -Iinclude tests/header.c \
  -Ltarget/release -lally_afgp_ffi -Wl,-rpath,"$(pwd)/target/release" -o /tmp/afgp-header
/tmp/afgp-header
```

On Linux the additional `actual_ffi_cpp_host_policy_bridge` unit test
compiles a small C++20 shared fixture with `-fno-exceptions` and loads
it only from Rust's `#[cfg(test)]` module, using the actual
`ally_afgp_submit` / `ally_afgp_poll` C ABI function pointers and the
existing neutral normal/slow Python mock child. No test-only create
function, exported mock symbol, production build dependency or
alternative inference backend is added. Compiler and Python3 must be
available to run these tests. Test output is created in an exclusively
claimed private directory; collisions are refused and cleanup removes
only the known output and empty directory. The C++ fixture owns synthetic BGRA buffers
and passes real ABI completions into the existing HostClockAdmission
and PairGate policies: exact nonadjacent pairs, static-anchor mismatch,
clock conflicts, NPU gate false, generation cancel, deadline expiry,
one-shot use and last-real identity. The positive policy branch uses
explicitly synthetic evidence, not actual verified NPU execution;
the test does not implement a production lookahead scheduler, real
presentation or model. It never uses a compositor or physical device.

The separate `actual_owned_snapshot_adapter_bridge` unit test exercises
the standalone [completed-slot adapter](../gamescope-integration/OWNED-AFGP-ADAPTER.md)
using the real async C ABI with the same trusted neutral mock child.
A controlled call-recording fixture additionally verifies immutable
copy ownership across slot reclaim, replacement on BUSY, bounded
latest result and deadline/lifecycle rejection. No stock compositor
patch includes or activates this adapter, and synthetic evidence IDs
are not hardware qualification.

Rust ABI transfer tests instantiate the existing test-only mock internally,
not via production create. The C fixture checks actual layout/linking and
invalid/no-model-read path. No physical NPU or Gamescope test is claimed.
