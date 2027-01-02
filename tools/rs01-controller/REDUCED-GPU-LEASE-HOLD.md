# Reduced-only private GPU lease transport (diagnostic, no activation)

The existing SC01 request carries **two** normalized little-endian FP32
`[1,3,256,384]` arrays (1,179,648 bytes each). RS01, RA01 and SA01 correlate
an exact PairKey and model/compiler-report/per-run-profile/field digests. None
of these wire records carries the native BGRA frames or hashes of them.
The original `RetainedPair` is a **local** requirement for the existing
native renderer diagnostic and stays intact. A GPU texture must never be
represented as an empty/fabricated native pixel buffer or invented hash.

`ReducedDiagnosticController` is a different opt-in Rust control-thread type;
it has no renderer, field read, native frame or existing FFI API. It requires
`new_awaiting_report` and `admit_independent` with the exact current session
and an independently verified fresh report callback. The outer trusted owner
still owns the two real processes and five exclusive pipe endpoints, applies
actual model/SDK/device/counter/all-NPU checks, and retires the groups on any
error. The existing pinned native path and wire version remain unchanged.

`ReducedLease` holds only two immutable owned reduced arrays and the exact
value-only `CompositeLeaseToken` mirrored from `composite_gpu_pair_lease.hpp`.
The owner supplies the exact independent session generation and both SHA256
values for those arrays. Rust validates exact lengths, digest and finite
normalized lanes before sending; no GPU handle or native pixel hash crosses.
The current token must identify two different owned slots, increasing tickets,
stock sequences and commits, same exact app/window/focus/connector/geometry/
refresh, and an acquired-ready interval of 2ns–100ms. The present C++ lease
increments token generation and serial together; the diagnostic session
owner separately provides the SC01 generation. PairKey uses lease serial as
pair ID and stock commit IDs as first/second; **a_pts/b_pts here only represent
acquired-ready monotonic timestamps, not display PTS**. The unchanged original
lease deadline is exactly A.ready_ns + 250ms. No rebasing/renewal.

The first successful consumed pair pins the exact selected domain of the
session. Before any next SC01 write, and again before RS01 read, the previous
B must match next A's domain; an overlapping commit must match the complete
prior B slot/ticket/stock-sequence/stamp and reduced SHA256, not just its ID/
ready time. Nonoverlapping A must strictly advance ticket, sequence, commit
and ready time. A domain or anchor change requires cancellation/new session,
not a different token in the same admitted generation. Only metadata and
reduced digest are retained across exchange, never prior GPU or CPU pixels.

The caller's current predicate is independently owned, bounded, fast, Sync
and reject-only; the existing duplex writer/RS01 reader can invoke it from two
threads. The same Arc remains bound through staging, validating finite/hash
fields, separate RA01 and matching SA01. After that, an independent trusted
owner callback receives the original retained lease only (no wire/hash/path)
and returns the exact independently checked per-run profile digest. The
controller checks current and the original deadline before/after that callback,
requires a nonzero matching profile digest, and discards the accepted field
payload internally. Only then can it return metadata: original token/PairKey,
reduced input digests and admitted model/report/profile/field digests. A stale,
wrong, revoked, timed-out, replayed or mismatched exchange poisons all private
endpoints; no metadata is authorized on that failure. No CPU/GPU model
fallback, no model execution in tests. No result or source hash is published as
proof of real GPU/NPU execution or visual quality.

**HOLD on integration:** the C++ owner must independently retain exact A/B
GPU images, prove the actual source and current lease and preserve ownership
through receipt and eventual separate composition/retirement. The current
C++ diagnostic `claim` callback is synchronous and may reclaim textures on
return; it is not async renderer authority. This Rust type does not start a
worker, attach to Gamescope, implement a C ABI, return field bytes, create a
presentation reservation, or validate physical inference. A future renderer
would need a distinct versioned typed result+GPU resource retirement API,
exact independent GPU image identity and actual backend authority; the existing
native FFI must not be tricked into accepting these lease-only diagnostics.

Neutral tests use actual private SC01/RS01/RA01/SA01 pipes and a separate
fresh synthetic report file; known synthetic profile digest is checked by
independent callback. Negative tests cover invalid tokens/hashes/lane data,
replayed pairs, cross-domain continuation, mismatched overlapping anchor/
digest, exact overlap positive, no receipt, revoked current during transfer or profile check,
profile mismatch, and direct receiver Arc/renderer-mode isolation. They do
not create actual GPU images, execute a model, or qualify physical hardware.
