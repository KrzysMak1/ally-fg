# Completed Stage-4 slot to async AFGP: standalone adapter candidate

This header is **not wired into Gamescope** and is not included in any
stock compositor patch. Stage 4 is compile-qualified, while real
nested capture/readback and AMD NPU execution remain HOLD. The
existing Stage 4 worker remains its original diagnostic checksum sink.
This candidate cannot activate it, change a renderer, delay a real frame,
create a worker, import a texture or present anything.

## Ownership contract

- Call the adapter exclusively from the *single* CPU worker that owns
  `SnapshotSlots::claim_latest()`. Do not instantiate a second consumer
  alongside the diagnostic worker. The production integration first
  needs genuine validation of the GPU release/completion path.
- After actual stock GPU completion has published a slot, the adapter
  claims the newest exact slot ticket and calls the supplied nonthrowing
  reader only while WorkerBusy. The reader must return the actual
  immutable view of that ticket and trustworthy metadata; it may not
  release the slot, retain aliases or re-enter the adapter. The
  adapter copies exactly 393,216 bytes to its own fixed BGRA buffer
  **before** worker_finished/reclaim. It never keeps the mapped pointer.
  The subsequent AFGP submit copies these owned bytes into the already
  existing Rust-owned queue. The compositor must never invoke this
  copy/FFI path on its timing-critical thread.
- At most one private input buffer and one private 589,824-byte output
  buffer exist. A single latest pending metadata record, accepted
  submission and ready output are tracked. A new selected real capture
  invalidates older pending/accepted/ready work; Busy retains the owned
  pending buffer until a retry or later valid capture replaces it.
  The already existing asynchronous Rust dispatcher separately bounds
  its in-flight request/latest pending/mailbox.
- The adapter does not create, stop or own the opaque C ABI handle.
  The audited control thread must create the actual NPU-only worker,
  validate admission, quiesce the adapter and stop the handle outside
  the render path. A fatal ABI error disables this adapter permanently;
  recreation requires a fresh admitted handle.

## Authority and identity

An external owner must independently establish NPU admission,
GPU/driver admission, and the actual nested capture contract before
arming. The three nonzero evidence IDs in `AfgpAuthority` are externally
supplied lifecycle identifiers, **not an implementation of those
checks or proof from an inference reply**. There is deliberately no
production issuer of these values in this candidate. All positive
IDs in the tests are synthetic and cannot establish hardware. A
failed arm consumes its generation, and only strictly increasing
generations may arm. Disarm immediately on any lost authority,
geometry/focus/surface/connector change, or worker/driver failure.

The owner must supply the actual selected original frame's full
`Domain` and `RealCommit`, a generation matching the admitted pair
epoch, monotonic ready timestamp, and exact original absolute
CLOCK_MONOTONIC deadline. Slot serials come from `SnapshotSlots` and
the adapter checks increasing serial, source ID and timestamps within
the selected generation. Wrong or regressing authority is rejected.
A newer selected frame supersedes old output even if its own data is
invalid. A seed may have no pair; only an explicit, internally
consistent `PairTicket` (matching B, A older, exact midpoint and
deadline) can qualify a READY reply.

The Rust C ABI already validates the actual protocol, fixed payload
sizes and finite numeric fields. The adapter trusts those exact
functions, not arbitrary supplied implementations in production. It
polls the real ABI and accepts a result only when its generation,
actual worker A/B pair, READY kind, exact texture size and original
deadline match the latest admitted expected pair. STATIC or dropped
requests may produce a different actual worker anchor; never infer
adjacency. Older results are drained/dropped. Deadline is checked
before and after copy, submission and poll, and again on one-shot
consumption using the real local monotonic clock. The ABI's
remaining_ns is not permission to extend that deadline.

One synchronous nonthrowing callback can borrow the immutable result
span only during that call. It may not retain it; reentrant
capture/submit/poll/consume are refused, so the output cannot be
overwritten while borrowed. A new capture invalidates old results;
there is no unbounded output queue. Real originals, presentation policy
(including bounded lookahead), clock and backend availability still
require separate owner checks. Returning a span from this candidate is
not proof a midpoint can be rendered or presented.

Future integration also needs a verified stable lifecycle identity
source: the current diagnostic Stage 4 tags are not enough to invent
all of the required Domain epochs/pair/deadline. No pointer-to-epoch
conversion or fake physical authority is provided here.

## Tests

`cargo test --locked --manifest-path tools/afgp-ffi/Cargo.toml` runs the
existing cross-language test-only harness with two independent C++ DSO
fixtures, built only under Rust's Linux cfg(test). The additional owned
adapter fixture uses the actual `SnapshotSlots` state machine, two
owned synthetic BGRA arrays and the existing actual async Rust C ABI
with the neutral normal/slow Python mock child. It also uses a local
controlled ABI call-recording fixture (not a model or runtime backend)
to prove input copy ownership after source reclaim/overwrite and BUSY/
replacement behavior. It checks qualification refusal without a source
read, exact serial/one-shot result, stale/mismatched pairs, two READY
slots selecting newest, deadline expiry, generation cancellation, and
sticky failure. Actual mock results verify STATIC preserves the worker
anchor, wrong expected pairs are rejected, and successful exact
later/new generation replies and deadline drop behavior through the
actual asynchronous C ABI.

No mock entry is exported from the production FFI library. No
trained inference, graphics submission, actual GPU readback, real
presentation, or NPU hardware operation occurs in these tests.
