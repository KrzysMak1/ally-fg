# Private RS01 / RA01 diagnostic receiver (Linux)

Source wire contract: Python RS01 protocol commit
`1bf11175a52b9acaa6366d0710ab58a3b9eda490` and final separate RA01
receipt contract `d464e51aff93ffd407aceeb8e489ab7c9c8ebb4b`,
`tools/npu-model-port/RS01.md` and `rife_verified_stream.py`.
This standalone library is not wired into the Gamescope compositor, does
not open an NPU/GPU device, and does not qualify hardware or execute a model.

The local process owner must already be trusted to manage the exact private
supervisor process and native child, and exclusively transfer two anonymous,
read-only pipe ends (result and receipt) to the receiver. Both are consumed
on error. It must identify native child FDs, prevent writer inheritance/alias
leaks, and terminate/reap the exact failed session itself. The receiver
checks anonymous pipe identity through Linux procfs/fstat, access mode,
stdio/native pipe aliases, distinct pipe inode, and receipt PIPE_BUF.
No receipt constructor, public byte injection or hardware-authority mint is
provided. A pipe does not authenticate an arbitrary unknown writer. This
library cannot substitute for the absent qualified supervisor/process owner.

The sequence is strictly:

1. Retain the exact two immutable bounded BGRA originals (same Arc identity,
   generation, pair, source IDs, native geometry, original PTS and absolute
   CLOCK_MONOTONIC deadline). Supply the pinned expected compiler report SHA.
2. Stage the fixed 212-byte RS01 header and 1,966,080 field bytes privately
   while the writer runs. This avoids deadlock with ordinary pipe capacity.
   Validate exact midpoint/identity/geometry/deadline, model/report hashes,
   SHA256 of payload and finite bounded backward model-pixel RGBA32F flow
   and R32F sigmoid A mask. No staged fields reach a consumer.
3. Separately accept precisely 212 bytes RA01, whose bytes 12..211 equal
   RS01 and whose payload length is zero. Its producer must have completed
   the tentative write, revalidated report/profile and atomically committed
   the receipt under its current-token/deadline lock. The data pipe alone
   cannot qualify fields.
4. Only then perform one diagnostic callback using the existing
   `ally_vulkan_native::RifeInputs` typed layout. The current callback
   and exact same retained Arc are checked against the monotonic deadline
   before and after the callback. Borrowed fields cannot escape through its
   result type; a callback can copy bytes and must itself be a trusted
   consumer. It must not present or enqueue a real image, since this
   diagnostic has no actual presentation authority/transaction semantics.

One pair may be outstanding; the session has at most 32 pairs, with monotonic
pair/source ordering and unchanged geometry. Invalid, stale, incomplete,
timed-out or canceled transfers close both read ends and discard staging.
Polling uses at most 50 ms slices, not a blocking reader on the compositor
thread. Caller-provided current checks and diagnostic callback must themselves
be bounded and nonblocking. An error after a callback cannot undo its side
effects. Actual process ownership, profile provenance, NPU device/driver
verification and compositor admission remain separate HOLD gates.

## Test

```sh
cargo test --locked --manifest-path tools/rs01-receiver/Cargo.toml
cargo build --release --locked --manifest-path tools/rs01-receiver/Cargo.toml
```

Tests require Linux and Python 3 (standard library only for the test
subprocess). The synthetic Python writer independently packs the normative
wire layout into two inherited private pipes, uses exact atomic receipt
ordering and the neutral field SHA oracle. Rust consumes it with the actual
typed native renderer input validator and verifies the output field hash.
This is not a test of the production Python supervisor nor of real NPU
execution. Other tests exercise fragmented writes, wrong headers/digests
and numeric bounds, partial/late/missing receipts, cancellation, stale
pairs, alias rejection and one-shot diagnostic consumption. No shader
dispatch, device access or production fallback is implemented.

## Control correlation / terminal transport

The Ready-only `diagnostic_receipt_evidence` accessor copies the already
accepted digests only for the exact retained Arc and live deadline/current
predicate; it cannot mint a receipt or expose staged fields.
`diagnostic_finish_eof` requires Idle after at least one consumed pair,
rejects trailing data on either private read end, and closes both only
after actual EOF. Finished transport is distinct from a poisoned receiver,
but does not prove process exit, presentation or hardware authority.
