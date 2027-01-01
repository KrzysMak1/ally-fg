# Passive DRM context and bounded event relay (compile-qualified, inactive)

The [DRM request correlation prerequisite](DRM-REQUEST-CORRELATION.md)
requires a real immutable request cookie, actual ioctl outcome and exact
pageflip callback context before any future nonblocking backend work.
Pinned stock Gamescope reuses three `DRMPresentCtx` addresses and one
aggregate count; neither identifies an independently retained kernel
request across an uncertain connector lifetime. No M-before-B reservation
is provided by stock. This standalone overlay is a proposed **passive**
source insertion point and bounded API-shaped owner/relay, not a scheduler.

## Explicitly inactive source overlay

`gamescope-drm-passive-correlation.patch` applies to the actual pinned
Stage0–9 source stack, adding only two helper headers and guarded DRM
source insertions. It is not in the default Stage0–9 compile/apply stack; a separate
experimental profile supplies its guarded Meson flag. Every stock addition is behind
`ALLYFG_EXPERIMENTAL_DRM_PASSIVE_CONTEXT`; stripping those blocks with the
macro off recovers the exact original DRM source bytes. Any future separately authorized runtime diagnostic would additionally need
`ALLYFG_DRM_PASSIVE_CORRELATION=1`, actual Stage8 selected real provenance,
non-modeset pageflip request, unpaused/up-to-date connector, exact current
source stamp and exactly one ordinary DRM request framebuffer. Do not enable this mode for actual use without independent source review
and authorized physical validation. The separate macro-only full build
has been completed; see below. This is not a
new public launch setting or a production capability.

For eligible request observation, the **actual** `m_FbIdsInRequest`
contains the selected DRM framebuffer reference prior to the stock swap;
only its numeric ID is read on the request owner thread. The actual
`FrameInfo_t::allyFgBase.rife` stamp is matched with current tracker. The
ordinary count and ring rotation still occur; stock user_data points to
an immutable copy of the exact `DRMPresentCtx` count inside the passive
owner instead of the reused ring entry only when fully eligible. The macro-on
context copy assignment copies only that stock count and initializes its
atomic passive pointer to null; the stock ring never publishes a passive
pointer. Once all private fields are initialized, a release store publishes
the passive pointer and the persistent event thread acquire-loads it **before
reading any private context or the copied stock count**. An ioctl/kernel wake
is not relied on as a C++ happens-before edge.
No extra framebuffer/texture reference, output image, release signal,
atomic ioctl, clock or thread is created. All stock count increments,
error rollback, framebuffer queue/visible swap, original unbounded wait,
app feedback and callback delivery remain unchanged. The callback first
records passive metadata, then runs the existing stock callback body.
The original wait is deliberately **not** removed or made more frequent.

The passive owner is static process-lifetime storage with 16 context
addresses, **never reused**, even after definitive refusal. Each has an
immutable process-local cookie, actual fd number, conservative fd and
connector epochs, connector/CRTC IDs, numeric real source/FB ID, and
stock count. Epoch counters advance at actual FD open/finish and owner
connector refresh, set/unset, CRTC/mode functions; `DirtyState` is also bracketed. Atomic counted transition guards cover the
entire actual operation with invalidation before/after, including early
return; first admission inside a transition is refused and permanently
stops. A transition beginning after initial admission also stops. Contention
or counter exhaustion quarantines rather than spins. Point checks still do
not prove atomic physical topology. Any observed transition, unobserved stock request
while active, mismatched source/current/epoch, missing slot, uncertain
request outcome or relay failure stops the diagnostic permanently and
stock continues using its ordinary context. The first unqualified request
before diagnostic admission does not enable it. Capacity exhaustion does
not overwrite an already used context. There is no automatic new relay,
no advancement of an old epoch and no inferred connector/driver authority.
The epochs are conservative local observation counters, not proof of
physical connector state or absence of all hardware changes. The backend translation unit is compile-qualified in the separate macro-on
profile, but no runtime topology or real user_data substitution has been
qualified yet.

The event thread receives the actual callback's fd/frame/sec/usec/crtc_id
and its immutable context pointer. One atomic slot per context carries the
raw event; no mutex, blocking, retry, allocation or lookup of the current
connector. An event-before-ioctl-return is preserved until the serialized
request owner can reconcile it with exact actual ioctl result using
`DrmRequestCorrelation`. Rejected `-EBUSY`/`-EACCES` never becomes an
accepted flip; contradictory late events, duplicates or wrong fd/CRTC
stop the relay, including refusal racing the event thread. Only actual
accepted and exact matched event increments the passive observed count.
No buffer is freed by this helper: stock retains all existing ownership.
The static owner is safe only while actual callback context lifetime
covers all events; stock joins its event thread on ordinary shutdown.
Unknown shutdown is not permission to drop kernel-owned memory. There
is no event-loop wait, output/pixel export or model execution added.

## Missing real temporal reservation remains HOLD

Even a fully qualified passive callback cannot guarantee B's next ioctl
will succeed before its deadline if M has already crossed the kernel
handoff. The current stock pageflip handler waits one in-flight request
and provides no cancellable ordered temporal pair transaction. A future
backend refactor needs real immutable per-request framebuffer ownership,
connector/FD lifetime authority, event-owner wake/overflow handling,
bounded real-frame opportunity and actual pre-handoff ordered acceptance
(or cancellation before M can reach the kernel). Do not arm the existing
lookahead policy, delay B, replace application feedback, submit M or
infer anything from this passive count. Real AMD XDNA inference remains
an independent mandatory gate.

## Neutral source qualification

```sh
GAMESCOPE_SOURCE_DIR=/absolute/pristine/gamescope-7b1e43e0d713808195b561b1544a9c37ad6ad2a0 \
  python3 -B -m unittest discover -s tools/gamescope-integration \
  -p test_drm_passive_relay_source.py -v
```

This applies the exact standalone overlay after Stage0–9, confirms the
macro-off DRM source byte identity, exact stock insertion points/epoch
hooks, embedded helper byte identity and no existing stack activation.
The strict C++ fixture uses a matching API-shaped stock context and
actual distinct neutral event threads and a persistent relaxed-mailbox
publication fixture whose only context publication edge is the atomic
release/acquire pointer, checks early/late event/acceptance,
known refusal retaining context, late event fault, mismatched fd, topology
invalidation including first admission during a transition, no context reuse
and capacity refusal. The neutral fixture itself uses neither a real
ioctl, actual compositor execution, KMS/Wayland event nor physical
NPU/device/driver.

Separately, the hosted full Arch DRM-passive-macro-only build completed
718/718 steps at ally-fg `460d8b6aa774eafec209db1407a58b38231de589`, [run 53216233160/job 164796199021](https://github.com/KrzysMak1/ally-fg/actions/runs/53216233160/job/164796199021). The actual compiler argv contained exactly one
`-DALLYFG_EXPERIMENTAL_DRM_PASSIVE_CONTEXT`; ELF SHA-256
`ac641989fd88c6690f58d192d3c55b2314de367e04d9cb1d87fc7ddffe42f126`,
Build ID `a510bbabe8c045c3e02efd2f1d543e1336c2076d`. Both shader headers
matched standard Stage9; full [compile evidence](COMPILE-CI.md) records
all three independent builds. No test ran the compositor, enabled the
runtime diagnostic, issued real KMS ioctls or proved presentation.
