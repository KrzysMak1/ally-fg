# Asynchronous AFGP bridge (Linux)

A dedicated thread owns the already-strict local AFGP client. The caller
selects a trusted local worker command and bounded timeout; production has
no alternative model/inference backend. Admission happens on that thread.

The compositor side calls only `try_submit(Frame)` and `poll()`. Submission
moves an already allocated exactly 393216-byte BGRA8 buffer (capacity must
not exceed that size), never copies pixels, and returns ownership on Busy
or rejection. A single latest pending slot replaces older queued work.
At most one request is in flight, one pending, and one finite completion
is in the mailbox. Calls use try_lock and never wait for the worker. Use
strictly increasing source IDs within a monotonically increasing generation;
a generation change invalidates the old mailbox. Each ticket identifies
generation and frame ID and has an absolute monotonic deadline. Late work
is discarded, but if sent, the actual worker's history remains authoritative.

A returned completion can precede a newer pending capture. The compositor
must identify retained actual originals with the exact returned AFGP pair,
check generation, ticket and deadline again at use, and never assume adjacent
IDs or display an expired texture. Static/stale replies do not move the
worker anchor. Replacing pending work never alters the worker anchor.
Failure invalidates pending and mailbox, reports Failed, and requires a
fresh bridge; already handed-off outputs must be invalidated by the
compositor's own generation/health gate. No fallback or fake motion.

Spawn and shutdown/drop belong on a control thread, not a render thread.
Shutdown releases pending/output, waits for at most the bounded in-flight
request and EOF/exit deadline, then joins. The underlying direct child
is reaped; this is not a process sandbox. No C ABI yet: a C++ adapter should
own the dispatcher on the control thread, use an opaque handle, transfer
fixed buffer ownership explicitly and keep ticket/pair/deadline validation
at the compositor boundary. Do not expose a destructor on the render path.

```sh
cargo test --locked --manifest-path tools/afgp-async/Cargo.toml
```

Tests use only a test-local Python mock child. No real NPU, device, model
execution, real-time scheduling or Gamescope integration is claimed.
