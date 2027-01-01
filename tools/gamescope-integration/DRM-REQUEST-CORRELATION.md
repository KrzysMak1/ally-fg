# DRM request correlation prerequisite (inactive)

The pinned Gamescope `7b1e43e0d713808195b561b1544a9c37ad6ad2a0`
embedded DRM path has a synchronous one-flip ownership scheme, not a
reservation of two ordered temporal states. The separate Stage2/6 nested
Wayland feedback identities do not supply a DRM request cookie or a real
future host reservation. This component adds an independently testable
DRM request correlation contract, **no backend implementation**.

## Exact stock limitations

`CDRMBackend::Commit` owns one request and uses `DRMPresentCtx` containing
only `ulPendingFlipCount`. Before ioctl it increments pending pageflips,
swaps one global requested framebuffer vector into the queue, increments
`m_uQueuedPresents`, and rotates `m_PresentCtxs[3]`. The request's user_data
is the address of that reusable context. The source explicitly permits
an event to beat ioctl return. On `-EBUSY` or `-EACCES` it rolls back the
single request, swaps the framebuffer vectors back and decrements queued
and pending counts; other errors abort. Thus a counter value or ring
address is not a process-unique immutable accepted request identity.

`page_flip_handler2` receives actual `crtc_id`, 32-bit sequence and raw
seconds/microseconds plus that address. The handler updates **current**
connector's completed count before checking current CRTC, swaps one
**global** queued FB vector into visible and clears old visible refs,
then decrements/notifies the aggregate pending count. `Commit` waits
on that count with no deadline. The handler has no per-request connector
or fd epoch or exact FB owner. Removing the wait, reusing ring entries
across a disconnect, or calling this stock `Present` twice would break
its ownership assumptions. A real accepted M cannot be uncommitted if a
later B ioctl rejects, misses its deadline or is superseded. Atomic KMS
TEST_ONLY checks one request, not reservation of two later flips.

Nested `CWaylandConnector::Present` commits planes and flushes once;
feedback proxy presented/discarded only observes an already committed
submission, with possible host supersession and no withdraw primitive.
The existing `GeneratedOutputPool` separately tracks actual Wayland
buffer use/release. Neither that pool nor this new DRM correlation helper
mints the missing temporal reservation. Do not mix DRM sequence or cookie
with nested feedback tokens or host clock evidence.

## Required backend refactor and new narrow correlation seam

For a future independently qualified nonblocking embedded backend:

1. Owner creates a process-unique, nonwrapping numeric request cookie
   (not queued-present count) and fixed callback context with exact DRM
   file epoch, connector epoch/ID, CRTC ID and one request's FB references.
   Pass that actual lifetime-owned context as ioctl user_data; **do not**
   reuse a context before exact event outcome or independently proven
   kernel retirement. If event delivery is uncertain, quarantine context
   and FB owners. Source generation and frame ID are correlation only.
2. Before ioctl, register the pending immutable context. Kernel event
   thread relays actual matching cookie/context epoch and raw CRTC,
   sequence, sec/usec into a bounded owner queue; never select the current
   connector in the event thread to retire arbitrary refs. The compositor
   owner must independently handle overflow/loss, owner wake and teardown;
   a queue or wake does not create a hard timing guarantee.
3. One request may yield a matching event before or after actual successful
   ioctl return. The future owner may use `DrmRequestCorrelation` to
   reconcile these two facts. `begin` accepts one pending identity, strictly
   advancing cookie. `ioctl_result` requires exact identity and already
   classified definitive acceptance/refusal; unknown or contradictory
   outcomes quarantine. `pageflip` requires exact immutable domain/cookie,
   actual CRTC match and valid microseconds. Only both accepted+matched event
   change the last-visible identity and yield the previous identity for
   independent backend retirement. Prior visible M is **not** retired on
   its own flip, on rejected B or timeout. Correlation is numeric metadata,
   not a framebuffer owner; actual references, release fences and modeset/
   shutdown behavior still require separate proven owner rules.
4. Only an **exact previously matched accepted event** can be ignored as
   a duplicate; an exact already resolved ioctl outcome can also repeat
   without changing ownership. The last visible record (identity and
   event) is retained independently of the bounded 16-outcome history
   ring. A refused request can never have a pageflip. Unknown, unissued
   gaps, contradictory matching/visible cookie evidence, foreign epoch,
   malformed CRTC/time or an evicted historical event are quarantined,
   never treated as retired merely because their numeric cookie is below
   the watermark. The real relay must route matching immutable contexts
   only; loss/incorrect routing is HOLD. On
   uncertain connector/FD/mode change `stop_uncertain()` preserves both
   metadata identities, permanently rejects new requests; no implied free
   and no automatic new ledger. The owner must first establish actual old
   kernel/FB retirement and prevent old callback reuse. Sequence wrap is
   permitted as raw report metadata only, never a request ID or clock proof.
5. Even the completed request ledger **cannot guarantee the next B ioctl**
   will succeed before its hard release deadline. Before real M submission
   require an actual backend-specific ordered reservation guaranteeing B
   handoff or cancel M before crossing the ioctl boundary. No such mechanism
   is implemented by this stock backend. No extra M submission, no pending
   B ownership or game wait, no generation after a missed real handoff.
   Existing [bounded real lookahead](REAL-LOOKAHEAD.md) stays unarmed. A
   cooperative redesigned backend needs a separately reviewed temporal
   scheduling transaction or must retain real-only mode.

The helper has no callback pointers, framebuffer owners, queue, clock,
DRM/Wayland operation, presentation or NPU call. It does not activate
stock capture/presentation and no production code includes it. Actual
nonblocking DRM/KMS result and release ownership, bounded game scheduling,
physical AMD XDNA and nested display remain HOLD.

## Verification

```sh
GAMESCOPE_SOURCE_DIR=/absolute/pristine/gamescope-7b1e43e0d713808195b561b1544a9c37ad6ad2a0 \
  python3 -B -m unittest discover -s tools/gamescope-integration \
  -p test_drm_request_correlation_source.py -v
```

This checks the actual pinned DRM source and Stage0–9 nested source order,
no stock inclusion, and strict neutral C++ event-before-return, acceptance,
refusal, refused→new pending→late event, skipped cookie, contradictory visible
callback/ioctl, exact duplicate, bounded history eviction, epoch/CRTC/time events, sequence wrap,
retirement by exact successor only and uncertain teardown. No ioctl,
actual framebuffer, actual flip, physical timestamp or display is used.
