# Private Rust SC01/SA01 controller (diagnostic-only)

Exact Python application protocol
`tools/npu-model-port/SUPERVISOR-CONTROL.md` and corrected receipt
commit at repository base `8e249864eff1539dc3e7bdc8b741ae076b511892`.
No production launcher, compositor wiring, model execution or hardware
authority. The outer trusted process owner is separately responsible for
owning both direct native/supervisor groups, their exact cache/evidence,
independent current pair state, and their bounded termination/reaping.

## Transport

Controller transfers five exact owned anonymous endpoints (request and
cancel write, status/result/receipt read) and borrows the two exact native
control endpoints (native input write and output read) for pre-mutation
identity checks. All seven must differ by pipe inode, have correct access
and not alias stdio. Native borrowed descriptors remain unchanged. The
five owned descriptors are consumed on error. Exact atomic status,
receipt and cancellation sizes must fit PIPE_BUF. Only controller-owned
descriptors become nonblocking and CLOEXEC. Rust executable must retain
SIGPIPE ignored (checked; no global handler mutation), and callers must
not independently alter descriptor flags, close owned FDs or change the
signal disposition. A pipe is not authentication against an unknown
writer.

1. ADMITTED SA01 (180 bytes) corroborates the exact independently
   expected report digest/generation/admission deadline. It creates no
   hardware or process trust.
2. Exchange one exact retained Arc/PairKey and two immutable little-endian
   FLOAT32 [1,3,256,384] reduced frames (2,359,296 bytes total). The owner
   is responsible for matching reduction to the original retained BGRA
   data. Validates finite [0,1] and bounds before writing. A scoped writer
   sends exact SC01 header (84 bytes) and both arrays while the existing
   Rust receiver concurrently drains unaccepted RS01. Shared
   current/failure checks and bounded 50ms polls ensure both sides stop
   on error/cancel; no queue, at most 32 pairs.
3. Accept actual RA01 separately, then read SA01 PUBLISHED. The controller
   uses the new read-only receiver accessor only in exact Ready state,
   same retained Arc and current/deadline. SA01 must repeat the exact
   receipt report/profile/field hashes and complete identity. No SA01
   status (even if perfectly formed) may substitute for RA01. Only then
   a one-shot diagnostic callback can see the existing typed RifeInputs;
   receiver current checks still occur immediately before/after use.
   Callback must not present or enqueue a real image.
4. FINISH exact last consumed pair, new bounded terminal deadline, close
   request writer to establish EOF. Compare terminal SA01 DONE report
   and SHA256 chain of all exact accepted PUBLISHED statuses, then require
   exact status EOF and both RS01/RA01 EOF (new Idle-only receiver
   terminal method; data after the last consumed record fails). The
   successful receiver terminal state is distinct from poison. This
   establishes transport completion, **not process exit or physical NPU
   admission**. Cancellation writer remains owned until outer teardown.

All current predicates and the diagnostic callback must themselves be
bounded/nonblocking. Pair current callback is Sync and used on both
scoped transport threads (not the compositor render thread). Any failed
operation, mismatch, panic, cancellation or timeout poisons the entire
controller/receiver, emits best-effort atomic CX01 or cancellation-writer
EOF, and closes all private endpoints. This cannot independently interrupt
vendor Run. The outer direct owner must invalidate its current state and
retire both exact groups; no process-group identification comes from
these pipe records. Cancellation across independent pipes is not atomic.
Actual display submission, hardware/report/profile provenance and
terminal process-exit gates remain external HOLD. The generic controller
does not spawn children. The separate neutral `owned::OwnedNeutralSession`
now combines it with the independently tested dual-group owner; see
OWNED-NEUTRAL.md. The integrated fixture is not a vendor launch path.

## Verification

```sh
cargo test --locked --manifest-path tools/rs01-receiver/Cargo.toml
cargo test --locked --manifest-path tools/rs01-controller/Cargo.toml
cargo build --release --locked --manifest-path tools/rs01-controller/Cargo.toml
```

Linux close_range(CLOSE_RANGE_CLOEXEC), Python 3, NumPy and ONNX Runtime
for the existing Python numeric validator. Set ALLY_TEST_PYTHON to a
Python executable if required. The actual cross-language fixture launches
two direct neutral Python children: the native RFS1/RFR1 wire peer and the
corrected real Python private supervisor, with all seven inherited exact
endpoints, no raw stdout to parent. Parent test owns/reaps exact direct
children; there are no descendants in this fixture. Actual two-group
descendant cleanup remains a separate owner test. The Python fixture
mocks model bytes and report/profile metadata only; no model session,
trained inference, vendor or device access. It returns independently
known neutral fields, not CPU/GPU motion estimation.

Tests exercise normal and two ordered cross-language pairs with actual
RS01/RA01/native control and typed renderer input, terminal chain/EOF,
forged matching PUBLISHED without RA01, changed profile status, truncated
status, trailing terminal status, blocked request writer/reader canceled
by current state, nonfinite input, wrong current and seven-pipe alias
refusal. Receiver tests separately prove Ready-only exact evidence
identity, terminal EOF only after consuming, trailing data refusal and
Finished distinct from poison.
