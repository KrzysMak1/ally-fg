# Inactive worker-pending GPU pair lifetime seam

The prior synchronous lease callback receives only immutable copied reduced
FP32 banks and returns tentative consumption/discard. The actual compositor
owner then recycles A and can preserve B as an anchor. That is not safe for
an asynchronous model job which will need both native textures later.

This fourth, separate source alternative adds
gamescope-composite-worker-pending.patch after the exact GPU pair lease
overlay. It changes only the private lease header, with optional
ALLYFG_EXPERIMENTAL_COMPOSITE_WORKER_PENDING and all three previous macro
prerequisites. All earlier source/owner paths are byte-exact with new macro
off. It registers no runtime option, launches no worker, binds no external
callback and uses no C ABI or renderer. The original synchronous claim path
remains unchanged even with the new macro on; future diagnostic test code
must explicitly use the distinct claim_worker method.

## Actual ownership seam

The existing private GPU owner already pins the two native VkImages and
their reduced slots in State::Leased after actual stock GC command reset
and refcount checks. Both the real owner record / poll and shutdown
revoke and call lease.reclaim, but cannot recycle, destroy or reassign
either slot until the lease is idle. No changes to that source owner,
actual stock device or queue. This variant extends the actual lease's
packed exact serial/phase CAS, not an independent classifier; the existing
reclaim continues to admit only terminal Accepted/Rejected/Revoked.
The async path never produces Accepted.

* Exact offered token → async borrowed. Callback only borrows the two
  immutable reduced spans. A future adapter must finish any copy before
  callback return and must not keep spans or native handles.
* Definite NotStarted means verified no worker or continuing use exists;
  callback return permits discard. Started means a job exists; uncertain
  or unknown outcomes are treated as potentially started and revoked.
  The lease remains non-idle in WorkerPending or WorkerRevoked.
* If owner revokes during admission, a later Started/Uncertain ACK still
  enters WorkerRevoked and pins both native slots until actual termination;
  callback return alone does **not** release them. Expiry or clock
  regression after actual start does not convert it to NotStarted.
* Owner current-domain change, new source, expiry or ordinary closure
  invokes lease revocation. Existing fault paths instead early-return
  and quarantine/pin the bounded owner; they do not explicitly revoke.
  There is no worker attached today. A future external controller must
  explicitly revoke on every fault or closure, stop new claims, cancel
  the exact worker and keep the owner alive until all callers join.
  Neither a canceled nor a timed-out job may reclaim just because its
  callback returned.
* Definite terminal cleanup is accepted only for the exact local token
  (serial, generation, full A/B indices/tickets/stock seq/stamps/deadline).
  The CAS pins an intermediate checking phase so owner revoke and token
  comparison cannot recycle concurrently. Wrong identity or ambiguous
  cleanup keeps the actual lease pending; duplicate/early/stale ACKs
  refuse. A verified no-further-use acknowledgment can release even after
  revocation/expiry: this is cleanup only, never current-source authority.
  Both slots retire as discard through existing actual owner validation.

CompositeWorkerDisposition::Pending is only a job-outstanding status;
it cannot guarantee current source following the atomic transition. The
future trusted controller must independently check current/cancel and
deadline. The neutral CompositeWorkerTerminal::ConfirmedNoFurtherUse
is a local typed contract for that trusted controller, not an authenticated
wire receipt: it must be issued only after independently proved exact
worker terminal/cleanup after the admission callback has returned
(including descendants and buffered work), then join every caller before
owner deletion. This
source has **no production caller** or terminal authority. One actual
worker owner must serialize its terminal ACK after claim_worker returns;
callbacks cannot self-authorize cleanup. If cleanup is uncertain or never
arrives, the bounded owner stays quarantined rather than releasing
resources. Owner deletion requires external caller quiescence/join.

## Deferred renderer

No result-ready state, arbitrary sequence/receipt, field output, generated
rendering or presentation grant is added. Even a successful future job is
discard-only here; retaining native A/B through an actual qualified result
and renderer execution requires a later separate, independently verified
contract. The current reduced-only Rust controller deliberately consumes/
discards metadata, and the external raw Vulkan renderer path does not
automatically retain stock command references. The actual pinned stock
CVulkanCmdBuffer::bindTexture stores Rc references in m_textureRefs,
CVulkanDevice::submit associates an exact stock sequence, and
resetCmdBuffers(sequence) calls actual command reset which clears refs.
A renderer attachment must explicitly establish matching actual A/B
command refs, same queue and proper layout/barriers, exact returned
submission and actual GC retirement before releasing either slot. No
numeric sequence or fabricated receipt substitutes for that proof.

## Verification

Run the strict standalone C++23 test and actual stock-owner extracted
source/mock lifecycle test (trusted Vulkan headers, exact pinned sample and
pristine source as in prior tests):

```sh
g++ -std=c++23 -ffast-math -fno-exceptions -Wall -Wextra -Werror -pedantic \
    -pthread tools/gamescope-integration/test_composite_worker_pending.cpp -o /tmp/pending-test
timeout 15 /tmp/pending-test
python3 -B tools/gamescope-integration/verify_composite_worker_pending_source.py \
    /path/to/viewport-sample-source /path/to/pristine-gamescope
```

Actual tests PASS locally: initial started, uncertain/unknown, expiry
after start, concurrent revoke during admission with late Started ACK,
wrong/stale/early/duplicate and uncertain terminal ACK refusal, exact
cleanup discard, and original synchronous acceptance. Actual prior
source owner's record/poll/shutdown and stock copy/refcount mock tests
show two native slots pin while asynchronous job outstanding even after
actual command reset and callback return; shutdown remains refused until
exact cleanup. Valid cleanup retires both, resumes recording, never counts
a renderer/current acceptance. Test-only friend accesses the otherwise
private lease in a temporary actual owner header, not shipped source.
Macro-off exact source bytes are checked. Existing actual software GPU
copy/reduced/lease evidence is unaffected; no new compositor or real GPU
execution is implied. Full hosted compile of this new alternative remains
HOLD; no physical NPU, stock worker or renderer attached.
