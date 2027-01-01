# Read-only early acquire readiness (inactive, no reservation)

Stage9's input copy becomes worker-visible after its same B stock handoff
attempt. The separate pre-handoff candidate boundary after the compositor
owner handles Xwayland/XDG done commits (before app feedback/paint) would
need a new independent, bounded image-acquisition/capture owner. Neither
stock Gamescope nor its Stage0–9 overlay supplies this owner or a backend
ordered M-before-B reservation. This component is a narrower prerequisite:
check exact selected **acquire timeline signal**, not only the earlier
fence callback or an available/submitted fence. It is not a GPU capture,
source lease, game authorization, timer or presentation implementation.

## Exact source and type boundary

The pinned stock `Timeline.cpp`, `CTimelinePoint::CreateEventFd` uses
`drmSyncobjQuery` and compares its signalled point with the requested
acquire point. Its explicit eventfd flags distinguish signal from fence
materialization. In the actual `Timeline.h` the release-point destructor
can signal its timeline; the accepted Stage1 stock wrapper takes a strong
reference to the exact release point only as part of stock ownership.
An independent early owner must not duplicate that lease or accidentally
signal/release a buffer while stock still needs it.

`early_acquire_readiness.hpp` accepts the actual stock `commit_t` shaped
object synchronously, on the serialized compositor owner while ordinary
stock retains it, and its exact `RifeFrameIdentity` from a future selected
observation. It checks matching `RifeCaptureEpochTracker.current()` before
and after, real done/non-abandoned/base-plane stamp, AppID, window,
commit/ready identity, generation/revocation/domain and current texture
commit/extent. It requires the present explicit acquire and nonexpired
release point metadata, but never locks, copies or signals the release
point. Only temporary strong acquire/timeline references keep the exact
query handle stable; stock's acquire destructor does not signal release.
The surface/texture/acquire handle and point are rechecked after the query.
No pointer or external object escapes. This does not independently establish
selected focus/connector identity; those must come from the trusted owner
that constructed the exact current stamp, not a UI or caller-chosen flag.
No change moves the existing Stage8 observation earlier in the stock loop.

The actual query uses one `DRM_IOCTL_SYNCOBJ_QUERY` on the timeline's
existing DRM render fd and one handle, flags **zero**. It does not use
`DRM_SYNCOBJ_QUERY_FLAGS_LAST_SUBMITTED`, wait, eventfd, import, transfer,
signal, duplicate a descriptor, retry or issue a GPU command. A negative
ioctl result (including interrupted or unsupported) fails closed; point
zero or missing/invalid identity is conservatively refused. The syscall can
still incur driver/CPU scheduling latency; this is **not** a hard-real-time
or GPU execution guarantee. There is no render-loop callsite in this tree.

`EarlyAcquireObservation` is a typed diagnostic only. Its positive status
is explicitly `SignalledNoReservation`. The only stock action is
`PassReal`, for every status, including a signalled point. No constructor,
optional token, callback boolean or synthetic fixture can transform that
readiness into a capture or temporal reservation. `early_acquire_observe_with`
and `early_signalled_query_with` are dependency-shaped fixture entrypoints,
not caller-controlled production authority; even forged test results have
no other stock action. This adds neither an early-real hold nor a second
[lookahead policy](REAL-LOOKAHEAD.md).

## Remaining independent GPU and backend ownership

A real early capture owner could use the exact verified acquire point as
one input to a dedicated preallocated source-copy command only after
proving actual imported image layout/queue-family ownership and source
release lifetime (including same-buffer recommits). A stock signalled
point does not establish those. Pinned stock Vulkan has a single queue,
mutable texture family state, ordinary command-buffer allocation and
unbounded descriptor waits. A separate command owner must have validated
preallocated slots, checked submit result, one in-flight source lease,
private completion/reset and cancellation/retirement; if an external queue
is contemplated, both ownership transfers and cross-queue synchronization
need independent proof. Do not retain client content after stock release or
introduce a wait in the stock render loop. The absence of the real
ordered/cancellable M-before-B backend opportunity means stock B must pass
immediately; permission cannot be inferred merely from signalled readiness.
No code here allocates, records, submits, delays, changes client feedback,
executes a model or accesses a real device. Physical driver/NPU/backend
qualification remains HOLD.

## Neutral verification

```sh
GAMESCOPE_SOURCE_DIR=/absolute/pristine/gamescope-7b1e43e0d713808195b561b1544a9c37ad6ad2a0 \
  python3 -B -m unittest discover -s tools/gamescope-integration \
  -p test_early_acquire_readiness_source.py -v
```

The fixture checks the actual patched commit declarations, stock
Timeline.cpp query/signal semantics and compiles against the actual pinned
Timeline.h declarations plus the platform DRM UAPI header. It uses neutral
implementations of the declared timeline classes, checks the exact query
ioctl arguments/flags, verifies actual ioctl failure on an anonymous pipe
(no device), and tests not-signalled/ready, query failure, source mismatch,
missing release metadata, changed acquire/replacement and source revocation.
It checks release refcount unchanged even during the query and all outcomes
remain `PassReal`. It does not simulate or claim a successful real DRM
query, buffer acquire, source copy, presentation or NPU inference.
