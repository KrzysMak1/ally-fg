# Stage10 preparation: standalone neutral C++ control-owner handoff

**Explicit development/neutral-test code only.** This is not a stock
Gamescope patch or a production launch, worker admission, hardware
attestation, model execution or generated presentation path. It
requires the actual Rust neutral FFI at
[`tools/rife-ffi`](../README.md); the default Rust release has no such
symbols and is rejected. The C++ header itself refuses inclusion
without `ALLYFG_EXPLICIT_NEUTRAL_CONTROL_TEST`. There is no automatic
library discovery, environment activation or fallback provider.

The future Stage9 controller's `RifeFullDiagnosticView` is the input
shape: exact reduced A/B stamps and both owned native BGRA frames plus
both planar RGB FP32 arrays. The template checks that structure without
including or modifying any pinned compositor source. The neutral test uses the actual Stage8 `RifeReducedPairView` and
Domain/slot types; a separate strict compile-only fixture instantiates
the same offer template on the actual Stage9 `RifeFullDiagnosticView`
with the existing Vulkan API-shaped declarations. Neither invokes
stock source capture.
Actual Stage9 wiring, validated real source and production process/
hardware admission remain separate HOLDs.

## Exact ownership and identity

* Explicit trusted local **absolute** library path from a reviewed
  neutral-test build only. Check it is a regular file, dlopen locally,
  resolve all eight version-1 symbols and validate API version. This is
  a compatibility guard, not authentication of an arbitrary shared
  object. The caller must trust the binary (including its dependencies);
  no untrusted/user-input library selection.
* The single control owner creates one asynchronous neutral handle with
  independently supplied generation, revocation, neutral fixture enum
  and absolute admission deadline. The generation/revocation is fixed
  for that owner. The external current predicate must independently
  check the exact PairV1 and full capture stamps against the actual
  retained source/current state. The outer owner must explicitly
  request cancellation on authority loss even during idle/admission.
  A nonzero timestamp, generation, revocation or synthetic receipt
  is not hardware or display authority.
* The one **background capture producer**, not the render thread or
  the control owner, offers the exact independently supplied
  `PairV1`. The bridge validates both Domain/source stamps, exact
  original IDs/PTS, consecutive observed selection IDs, increasing
  slot serial/stock sequence, fixed source extent and valid sizes.
  The diagnostic two-frame serial never creates a real presentation
  pair ID/deadline. Native spans must be exactly width×height×4 and
  reduced spans exactly 1,179,648B each; four regions must be disjoint.
  Normalized finite FLOAT32 is checked using little-endian bit patterns
  (no `-ffast-math` floating-point predicates).
* One preallocated bounded bank set (two ≤1920×1080×4 native buffers,
  two fixed reduced arrays, one fixed flow and one fixed mask, about
  21MiB total) is owned atomically Empty → Writing → Offered →
  InFlight → ResultReady → Consuming. The producer uses a single
  CAS to claim; busy never queues/replaces. Copy all four exact spans
  before returning from the borrowed Stage9 view. Check current
  identity/deadline before and after the private copies; no foreign
  pointer survives. The producer performs no FFI or pipe IO, no mutex
  wait, no GPU operation, and no render callback. Copies still take
  time, so this is not a render-thread interface.
* The explicit control thread alone opens/creates/polls/submits/takes/
  finishes/cancels/destroys. After a successful pair, another pair must
  advance both the exact external pair ID and the source diagnostic
  pair serial, and retain the same domain and geometry. For shared B→A, the actual capture stamp plus SHA256 of
  both owned native and reduced bytes must match prior B; if skipped,
  original IDs/PTS and capture sequence/serial/observed IDs must
  increase. No reuse of an already accepted pair, at most 32 consumed
  pairs per session. Current and original absolute deadline are
  rechecked before/after submit, including after any anchor hashing.

## Typed result, cancellation and retirement

The neutral FFI itself accepts actual RS01 data only with matching
RA01 receipt and matching SA01 status; status alone is not data or
hardware. The C++ control owner additionally checks the full polled
identity (including generation-only initial state), result PairV1,
lengths and reserved/hardware fields, expected neutral fixture model/
report/profile hashes and independently computed SHA256 of exact
retained native A, native B and concatenated copied flow+mask.
Backward flow bounds ±383/±255 and mask [0,1] are independently
checked with integer bits. Any mismatch poisons/cancels the session.
No typed result is made Ready if external current/deadline changed
during take or hash validation.

A one-shot control-owner diagnostic callback sees the immutable
exact PairKey+capture identity, retained native frames, typed flow/
mask arrays and evidence only within that invocation. No callbacks
are executed under locks; this design has no shared mutex. The
callback must be bounded, nonthrowing, cannot retain spans, and must
**never present or enqueue a real image**. Current is rechecked
immediately before and after callback/hash use. A callback already
completed before cancellation cannot be retroactively undone; this
is local neutral diagnostic data, never authority to display. The
independently authored current predicate must be safe to run on
both capture producer and control thread, not re-enter the owner.

Any thread may request atomic cancellation, but only the one control
owner calls actual FFI and owns cleanup. No producer mutates a bank
while control holds it; cancellation cannot reclaim a still-writing
producer. Finish requires a successfully consumed pair, empty bank
claimed Closing, idle neutral session and new bounded absolute
deadline. Terminal state is accepted only from exact own handle/key
and `process_retired=1`; COMPLETE/CANCELED/FAILED are distinguishable.
A failed submit may have installed the offered key before failing, so
cleanup accepts only the known prior or attempted identity, never
result consumption on error. CLEANUP_PENDING retains handle and
library and requires an explicit control retry; no automatic retry
loop. Unknown cleanup or ambiguous status is quarantined. Destroy
only after proven retirement and calls quiesced; OK and
PANIC_CONSUMED both consume, other statuses retain. The destroy status
is preserved separately from the terminal phase. Unresolved live
handle on destructor is intentionally quarantined with the loaded
library (best-effort first cancel on control owner only, no unproved
join/unload). Do not abandon and start another controller. The outer
owner must quiesce the producer and every control call before object
destruction. This is not a proof of real vendor descendant ownership.

## Verification

Compile and run from repository root with a trusted local neutral
build and the separate default release build, plus C++23, libdl and
OpenSSL development headers:

```sh
g++ -std=c++23 -fno-exceptions -ffast-math -Wall -Wextra -Werror -pedantic \
    tools/rife-ffi/control/test_neutral_control.cpp -ldl -lcrypto -pthread \
    -o /tmp/ally-rife-neutral-control
# Supply actual explicit feature-built and default release libraries:
timeout 90 /tmp/ally-rife-neutral-control "$NEUTRAL_LIBRARY" "$DEFAULT_LIBRARY"
python3 -B tools/rife-ffi/control/verify_stage9_view.py
```

The test dynamically loads the actual Rust C ABI, refuses the default
symbol-less release, and exercises the actual neutral Python supervisor
and private process-owner/RS01/RA01/SC01 chain. A distinct background
producer copies the full native + reduced spans then mutates all four
foreign arrays immediately. Two exact adjacent pairs verify shared
anchor identity and copied native/reduced bytes, actual result SHA and
numeric bounds, one-shot use and terminal process retirement. Other
cases reject mismatched revocation/observed stamp and stale current,
cancel during input/in-flight and before/during result consumption,
refuse active destroy/finish, reject absent RA01 despite status, and
reject matching shared anchor metadata with different native bytes or
  a replayed source diagnostic serial despite a fresh external pair ID.
All fields and reports are neutral fixtures, not a trained model or
physical NPU. No frame or raw field bytes are emitted to stdout.

## Exact Stage9 diagnostic authority mapper (standalone, never activated)

`DiagnosticAuthority` maps the actual Stage8/9 two-frame metadata into
`ally_rife_pair_v1`, without reading or retaining any pixel spans. Its
immutable session must be explicitly supplied by a trusted local control
owner with a separate nonzero session identity, exact generation,
revocation and `Domain`, absolute diagnostic expiry, and bounded
thread-safe authority and monotonic clock callbacks. It does not derive
permission from AppID or a settings file, and does not authenticate Steam
ownership, hardware, presentation time or a model. Authority must be
revoked on all relevant owner changes, including while admitting/idle;
this mapper is not the eventual owner implementation.

The sole capture worker calls `map(view.reduced, diagnostic_expiry)`
inside the Stage9 owned-pair callback, then may call `bridge.offer(view,
*key)` while all four spans remain valid. The mapper checks actual
`RifeCaptureEpochTracker.current()` before/after, exact A/B domain,
source ready times, capture ticket/sequence, adjacent observed serials,
strictly advancing source diagnostic serial and B identity. Caller
provides the absolute diagnostic expiry; it must be future and not
exceed the earliest source ready time plus 250ms or session expiry.
These are CPU diagnostic bounds, not a physical present deadline.
`a_pts/b_pts` here encode captured commit readiness, not scanout PTS.

Issued PairV1 fields plus exact source stamps are published as one
lock-free atomic snapshot. `DiagnosticAuthority::callback` is suitable
as the bridge Current callback and rejects unissued keys, torn snapshots,
newer B, expired session/pair, revoked authority and invalid current
source. The session clock is also checked after the external authority
callback, including admitting/idle, so time consumed by the callback
cannot extend permission past its absolute expiry. Every issued pair ID
is monotonic, even if the bridge is busy;
no retry of the same captured pair. External permission and stock
current are point checks, not a global atomic presentation transaction.
The host must check `session_current()` during admission/idle, call
`revoke()` and bridge `request_cancel()` on loss, and retain mapper and
callback contexts until both producer and control owner are quiescent.
Never attach this to a live display or permit FFI on the render thread.

The strict standalone C++ test exercises the actual Stage8 tracker,
exact stamp mapping, duplicate/relabelled B, bad epoch/identity, explicit
expiry, current C superseding B, external authority revocation and
revocation during a current snapshot. The compile-only Stage9 fixture
instantiates the exact `RifeFullDiagnosticView` mapper→offer type.
No device, subprocess, model, frames or output is activated by these tests.

## Explicit neutral diagnostic lifecycle (Stage12 standalone source seam)

`DiagnosticLifecycle` owns one separate checked pthread and connects the
actual Stage9 worker callback shape to `DiagnosticAuthority::map` and
Stage10's synchronous owned mailbox offer. It is built only by explicitly
neutral test translation units, with the same mandatory test macro. It
is not an enabled Gamescope hook. The pinned Stage9 source still has no
trusted live selection/session owner that could legitimately instantiate
this object; its static capture env flags and AppID are **not** authority.
No new environment toggle, production library selection or stock build
link dependency is added. Real Steam ownership/publication is separate.

The future **non-render** owner supplies an explicit immutable diagnostic
session, actual `RifeCaptureEpochTracker`, external thread-safe bounded
current callback/context and trusted absolute neutral library path, then
calls `start`. No caller can select a different fixture or model. The
worker alone constructs, starts, polls, consumes, finishes, cancels and
destroys the FFI bridge. While admitting/idle it independently checks
session validity; loss cancels without any captured pair. One pair is the
default; an explicit immutable diagnostic count of 1–32 is also supported.
Only the accepted final pair permanently closes input. Every exact neutral
result is validated then discarded; only a count and actual terminal /
destroy status are exposed. No caller receives raw pixels or model fields.

At the future `StockComputeCapture<Rife>::consume` owned Stage9 callback,
`offer(view, diagnostic_expiry)` is nonwaiting and invokes only the
mapper and bounded synchronous Stage10 CPU copies; `Busy`, `Stale` or
`Closed` must be diagnostic drops, not changes to stock checksum or
presentation. Pointer publication, startup cancellation, active producer
and permanent closure share one atomic gate; the worker never destroys
its bridge before the in-progress offer leaves. The host must revoke and
call `request_cancel` on authority loss, join the existing capture
producer before `shutdown_after_producer_join`, and keep the external
tracker/context and lifecycle object alive until both have quiesced.

Cleanup retries once on explicit `CLEANUP_PENDING`; a five-second
control polling budget and bounded destroy retries end in quarantine if
exact process retirement is not established. This is not a hard
pthread-join timeout: the trusted in-process library and callbacks must
return, and an active capture callback must drain. Do not detach or
force-cancel a thread with borrowed context. A quarantined live library
is retained by the existing bridge rather than declaring success.
`PANIC_CONSUMED` and `OK` are distinguishable actual destroy statuses;
only actual retired process + consumed handle can be `Retired`.

Strict lifecycle tests use the already built neutral fixture Rust library
and its real private process supervisor, with no device or model: checked
pthread denial, symbol-less default library rejection, startup cancellation,
idle external authority loss, actual Stage9-shaped owned pair copy,
one accepted offer, actual no-cancel neutral receipt within the original
250ms real-monotonic pair budget and subsequent terminal COMPLETE (no
timing retries), explicit cancellation,
active-producer drain under
revocation and terminal retirement. The
compile-only test instantiates `offer` with exact Stage9 full view.

## Bounded serial neutral session (not continuous live FG)

The `DiagnosticLifecycle` optional `max_pairs` remains one by default and
refuses zero or above the existing 32-pair bridge/native protocol limit
before process start. There is one control owner/library/session and one
outstanding mailbox pair; no extra per-pair launch or queued next pair.
After each accepted non-final offer the atomic gate is paused. Only after
its exact current RS01/RA01/SA01 result has been taken, validated, consumed
and discarded and the FFI is Idle may the control owner reopen that gate.
CAS requires the paused state with no active producer; permanent closure
or cancellation never reopens. `ready_for_pair()` is a non-authorizing
hint only. Invalid/stale or busy offers do not allocate another slot, and
an identity consumed by the mapper cannot be retried. The last accepted
pair closes admission; its actual terminal FINISH and exact EOF/process
retirement are still required. No restart, unbounded run or fallback.

Session validity is bound to the immutable trusted generation/revocation,
not one real B: a current B may progress in that same epoch during an idle
session callback. Both before/after session current stamps must exist and
match that epoch, and the callback/expiry/revoke restrictions remain.
Individual map/current/receipt/consume decisions still require the exact
B and full pair stamp. A newer real frame while a pair is pending, result
late, invalid report/receipt or any authority loss cancels the entire
current native protocol session (which has no proven per-pair abort/skip).
This deliberately cannot promise sustained FG at game cadence: real live
NPU deadlines, nonblocking per-pair cancellation/recovery and actual
pre-handoff/presentation reservations are still missing. No model or
physical GPU/NPU/Steam/display authority is added.

The strict serial fixture uses the existing actual neutral Rust FFI and
private Python wire supervisor, three serial real-monotonic owned-style
pairs, bounded producer admission and exact final COMPLETE/retirement.
A neutral callback barrier checks Busy while outstanding, same-epoch idle
B progression, stale B replay, final close and a newer real source during
outstanding work causing cancellation with no result count. The fixture
performs no actual model inference, hardware execution, or latency claim.

## Explicit neutral v2 dropped-result acknowledgement prerequisite

The existing neutral v1 serial control still cancels the entire session on
an invalid/late/current-conflicted result. It is unchanged and remains the
default. The separately versioned neutral-only FFI extension exposes
`ally_rife_neutral_drop_api_version()==2`, `create_drop_v2`,
`discard_ready_v2` and `confirm_drop_v2`; its symbols remain absent from the
production/default library. This is a prerequisite, **not** an automatic
stale-result path in the current `NeutralControlBridge` or live lifecycle.
The existing native SC01/RS01/RA01/SA01 protocol is not changed.

The Rust worker's existing exact controller `exchange` and `consume` have
already drained and validated the original native request, payload digest,
RA01 and corroborating SA01/receipt before making its owned READY record.
The opt-in v2 outer owner may request `discard_ready_v2` only for that exact
READY key and before its original absolute deadline. The FFI independently
rehashes the retained flow+mask, checks lengths, exact key and neutral
report metadata, then irrevocably destroys its field buffers without
copying any field to the caller. It returns a versioned metadata-only
acknowledgment (exact retained result/model/report/profile/field/source
hashes, no physical flag), and enters `DROP_ACK_PENDING_V2`. No new pair,
finish or take is admitted. The outer owner must independently validate
the exact expected identity, evidence and its own current-source policy,
then echo the complete acknowledgment using `confirm_drop_v2`. This is a
two-step one-shot transaction; only exact matching ack, still within the
original deadline, advances to Idle and updates last/count. Missing,
changed, late or canceled acknowledgement never enables a new pair.
A v1 handle refuses the new discard functions before mutating state.

A dropped pair's B is **not** reusable as A: the next key must be strictly
nonoverlapping (`next.first > dropped.second`) in addition to the existing
pair ID, geometry and timestamp checks. Native/controller already consumed
that exact dropped transaction; its terminal evidence chain still includes
it. This is not a shortcut around missing or invalid receipt, native
failure, session authority loss, or an expired Run. Original deadlines are
not extended. A higher-level owner must still keep exact capture/source
watermarks and validate the metadata acknowledgment before confirming.
The FFI does not discover or authenticate source selection.

`DiagnosticAuthority::drop_current` is the narrow opt-in outer eligibility
shape: only an exact already issued pair with a strictly newer selected
real B (commit, ready time, observed serial all advance), exact same
immutable generation/revocation/session, original live deadline and
external current callback can be a discard candidate. Recheck exact current
stamp after callback. It is false for current B, forged pair, changed
source/epoch, revoked or expired pair. It never gives fields or permission
to render. A future separate bridge version must integrate this classifier
and the exact two-step acknowledgment, preserving cancellation when any
proof changes while draining/confirming. The existing bridge/lifecycle do
not call it; no implicit change to current cancellation behavior.

Rust neutral fixtures exercise the actual private wire owner, v2 exact
metadata/field hash, no stale field delivery, pending ack blocking,
nonoverlap next real pair and terminal retirement, v1 refusal, wrong ack
and expired unconfirmed ack. Source-level authority fixtures check the
newer-B classifier while existing per-pair `current()` stays false.
Successful neutral tests remain no evidence of real AMD XDNA or live FG.

### Explicit outer neutral v2 integration

The default `NeutralControlBridge` and `DiagnosticLifecycle` still use v1;
only an explicit trusted `drop_current` callback (lifecycle's final `true`
constructor argument) loads and creates the v2 ABI. A stale **submitted**
pair can enter a sticky discard path only while the original absolute deadline
and exact independently issued same-epoch newer-B classification remain
valid. A stale offered-but-not-submitted pair, a pair becoming stale during
`take` or before `consume`, authority/epoch loss, malformed evidence, expiry,
and unsupported symbols still cancel the entire neutral session. No output
or stale fields are delivered. The owner never calls `take` on a classified
discard: it receives metadata only, checks exact key/version/disposition,
reserved bits, byte lengths, pinned neutral model/report/profile and fixed
asymmetric fixture field digest, and rehashes its independently retained
native A/B. It polls exact native drop-pending before echoing the full ack,
then polls exact Idle and revalidates the discard classification before
publishing one `Dropped` event. Neither a positive discard ack nor confirm
alone reopens the producer gate. After this event both Rust and C++ forbid
reusing dropped B as next A; the next pair must be independently issued and
strictly nonoverlapping. The finite lifecycle counts dropped separately from
completed and enforces the same combined bound (1..32), including terminal
FINISH/DONE/EOF. Tests exercise actual three-pair neutral control and lifecycle
with two completed and one deliberately superseded submitted pair. This
remains a fixture-only contract: exact fixed field digest cannot qualify
arbitrary model output, and no stock capture, GPU/NPU model or presentation
activation exists.

### Sustained neutral owner regression

`test_diagnostic_sustained.cpp` exercises the actual v2 outer bridge and
neutral native/receipt process chain for the full 32-pair session limit.
The synthetic source uses varying 1–4 ms A/B observation spacing and
240–250 ms original diagnostic deadlines. Scheduled newer-B observations
occur *after* the exact FFI submission is accepted into the Rust queue,
including more than one missed B; native execution need not have begun;
these are causal fixture transitions, not a measured framerate. It then
checks five independent outstanding-pair invalidations (resize, SDR color
origin/profile change, selected game AppID/window change, trusted session
lease change, and original deadline expiry), each with clean native
retirement before a fresh observed epoch, old-epoch replay rejection and
new exact delivery. All delivered fields must correlate to the expected
session/game/epoch/pair and original native bytes, even after the producer
buffers were overwritten. The fixture prints actual submitted/delivered/
discarded/cancelled counters and verifies clean terminal states, not NPU FPS,
performance, live capture or activation. No runtime API or default behavior
is changed.

This longer diagnostic is deliberately manual: the actual 250 ms authority
freshness ceiling still applies and a loaded host can miss it, failing the
fixture rather than pretending a successful drop or delivery. The shorter
v1/v2 tests remain the standard CI gates. Run with the existing neutral-only
library and the same trusted fixture Python/dependency setup as those tests:

```sh
g++ -std=c++23 -fno-exceptions -ffast-math -Wall -Wextra -Werror -pedantic \
  tools/rife-ffi/control/test_diagnostic_sustained.cpp -ldl -lcrypto -pthread \
  -o /tmp/rife-diagnostic-sustained
timeout 90 /tmp/rife-diagnostic-sustained "$PWD/tools/rife-ffi/target/release/libally_rife_ffi.so"
```

A successful run reports 47 submitted, 28 delivered, 14 exact dropped,
5 cancelled and 11 clean sessions. A missed deadline is a failed diagnostic,
not evidence of an NPU or transport performance regression.
