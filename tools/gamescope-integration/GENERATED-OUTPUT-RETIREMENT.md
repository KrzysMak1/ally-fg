# Standalone generated output owner and retirement (not wired into Gamescope)

Pinned upstream Gamescope:
[`7b1e43e0d713808195b561b1544a9c37ad6ad2a0`](https://github.com/ValveSoftware/gamescope/tree/7b1e43e0d713808195b561b1544a9c37ad6ad2a0).
`generated_output_pool.hpp` is a fixed two-resource owner-thread helper,
with exact GPU retirement and exact host release tracked separately.
It is not a GPU allocator, render pass, backend adapter, scheduling
authority, Wayland wire sender, model worker, or generated presentation
implementation. **No production source includes it or activates it.**
There is no physical device or NPU test, no CPU/GPU model fallback, no
stock output-ring use, and no generated-source capture.

## Why a dedicated private owner is necessary

- [`RcObjectOverridable` and `PrivateRc`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Lilypad/Utils/Rc.h#L24-L87)
  have distinct public/private counts. The first public reference takes a
  private reference; last public release drops it. A private pool owner
  retains an object without inventing a public-use reference.
- [`CVulkanTexture::AddRef/Release/IsInUse`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/rendervulkan.cpp#L2783-L2811)
  couple the first/last public texture reference to the backend framebuffer
  reference, but framebuffer acquire does not itself retain the underlying
  texture owner. `IsInUse` checks both public counts. The private owner
  must remain across host ownership even when the GPU's texture refs are
  gone. Conversely, zero public refs are not by themselves an actual
  timeline or protocol release event. The eventual adapter should use
  `gamescope::PrivateRc<CVulkanTexture>` and an idle predicate wrapping
  `!texture->IsInUse()` as an additional independent conservative guard,
  not as release evidence.
- [`CWaylandFb::OnCompositorAcquire/Release`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L962-L1015)
  own one public reference via a single acquired boolean, with the actual
  `wl_buffer.release` listener dropping it. No attachment serial is in
  the event. The stock [`Present`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L1702-L1732)
  takes this acquire before actual surface attach, an operation that can
  return early while awaiting configure. Therefore existing acquire/ref
  counts are not an exact attach transaction. Use no repeated attachment
  while a dedicated buffer is outstanding; relay one exact attachment
  token closed by its actual release, not Stage2/6 presentation feedback.
- `wl_buffer.release` means host use of that buffer has ended, not that its
  presentation was successful or when it occurred. GPU write/command
  completion, host release and `wp_presentation` status are distinct.
  The existing lookahead policy still lacks ordered M-before-B authority;
  resource readiness alone is not permission to attach.

## Standalone API and bounds

The caller must supply exactly two **already allocated, verified idle,
dedicated** texture owners with distinct, fixed imported host buffer
proxies, same bounded extent (2..1920 × 2..1080), fixed nonzero device
and connection epochs and initial source generation. Generic `Owner` must
own the underlying texture; future real adapter uses PrivateRc as above.
A null/duplicate owner or buffer, mismatched geometry, invalid epoch or
failed idle check refuses registration before moving ownership. The idle
check is a trusted function on the resource owner thread; it must not
wait or change resource state. The helper allocates its two wrappers once
and accepts no reinitialization. It does not allocate textures or assert
that any imported buffer is compatible with the intended host.

1. `reserve(pair)` records one bounded current-generation real pair and
   unique serial, rejects invalid pairs, stale generation and a second
   prepared candidate. `begin_recording` marks the slot before exposing
   the dedicated texture pointer. An unexposed reservation can be canceled;
   a recording may only be aborted after independently proving no accepted
   submit and actual command-ref reset. Otherwise quarantine.
2. `gpu_submitted` records an exact strictly increasing device sequence.
   `retire_gpu_after_reset` may be called only after actual same-device
   submission completion and actual stock command reset, not a predicted
   GPU deadline or CPU fence guess. Sequence regression invalidates the
   authority and quarantines all registered owners. Wrong epoch cannot
   retire old work. A generated texture can be ready or retired stale
   only after exact sequence and idle check; no waiting in this class.
3. `arm_host_attachment` requires current ready generation, exact idle
   owner and no other armed/outstanding host slot. It marks an uncertain
   attachment intent **before** any possible host wire operation and
   returns exact ticket, connection epoch and resource identities. This
   is only resource lifetime metadata. The caller must independently own
   a backend admission/ordered opportunity and the actual attach+commit
   boundary. `host_committed` must run immediately after that actual
   commit, before any dispatch. `abort_host_before_wire` is legal only
   when absolutely no attach/commit could have reached host, not on
   missing/late/discarded feedback or failed flush. No cancellation once
   commit crossed the wire is claimed.
4. `host_buffer_released` accepts only the unique outstanding exact token,
   same buffer/texture and connection epoch, after the actual host's
   release listener has dropped stock host ownership. A queued but not
   dispatched release, wrong/stale token/epoch/buffer, early release or
   presentation event cannot reclaim this texture. The real adapter must
   retain the exact token in a serialized listener context until that
   release, never infer it from current focus or overwrite it on another
   attach. A conforming host gives release for the one outstanding use;
   `wl_buffer.release` itself has no serial, so a nonconforming duplicate
   after proxy reuse cannot be distinguished by protocol bytes alone.
   The test exercises a stale *token*, not an invented guarantee against
   a malicious/buggy host.
5. Source generation advance drops only unsubmitted/unattached ready
   work and prevents old GPU results becoming eligible. It cannot revoke
   an in-flight GPU job or host attachment. Exact old-generation retirement
   still releases ownership. One host outstanding plus at most one
   candidate is bounded; busy resources drop. Unexpected live public refs
   after a supposedly retired GPU command or host release quarantine
   instead of recycling; a future adapter can preserve exact release
   evidence until temporary owner-thread public refs have dropped, then
   relay it. Do not equate delayed feedback with buffer release.
6. Stop accepting on shutdown or connection/device change; exact old
   retirement can still be relayed, no new work. If the pool object must
   be destroyed with a recording, GPU pending, armed/committed host lease,
   failed idle proof or quarantine still present, it intentionally retains
   that slot and its private owner until process exit. This is preferable
   to freeing possible live GPU/host memory. The eventual integration must
   keep at most one pool and not create another after an incomplete or
   quarantined retirement; otherwise repeated pool creation could leak
   resources without a global bound. Install no owner callbacks until
   their lifetime/detachment contract is independently validated; this
   standalone helper installs none and cannot protect caller-owned
   callback pointers after object destruction. The real release adapter
   should retain a local private backend reference if necessary before
   dropping stock host use and notifying the pool, then detach/guard any
   callback target before destroying the pool. No wait/free of uncertain
   owners to make shutdown appear successful.

## What the actual allocator/backend still needs

Pinned `CVulkanTexture::BInit` creates flippable export resources using
modifier lists and asserts if none are found; selects memory with the
stock allocator's assumptions; exports a DMA-BUF, and sets `m_pBackendFb`
via backend import without rejecting a null result at that point. The
Wayland import path calls `zwp_linux_buffer_params_v1_create_immed`. A
future optional diagnostic allocator must independently verify actual
format/tiling/usage/export feature and modifier compatibility, safe
memory allocation failure handling, exact DMA-BUF plane offsets/strides,
checked non-null backend Fb and host import/lifetime, before furnishing
these dedicated owners. It cannot just call stock `BInit` and assume
recoverable failure or reuse the stock output ring. A generated texture
must have no client buffer/release point or real-source provenance and
must never get inserted as an input commit or recaptured. The standalone
policy grants no actual wire-attachment permission and deliberately
contains no allocator or `Present()` call.

## Tests

Actual exact pinned Lilypad `Rc.h` and `NonCopyable.h` are compiled against
a neutral texture/Fb with the pinned first/last public-ref backend
coupling (not copied production texture or driver execution). Separate
actual libwayland client/server uses a deterministic private socketpair,
real wl_shm buffers, actual wl_surface attach/commit messages and
wl_buffer.release events from an explicit fake host. The fixture proves
a queued-but-not-dispatched release cannot reclaim a slot; after one
actual dispatch the exact owner token retires, and a stale old token
cannot retire the newly attached same proxy. It does not prove display
or physical GPU behavior and deliberately does not implement host
presentation feedback/scheduling.

```sh
GAMESCOPE_SOURCE_DIR=/path/to/pristine-pinned-gamescope \
  python3 tools/gamescope-integration/test_generated_output_source.py
g++ -std=c++23 -fno-exceptions -ffast-math -Wall -Wextra \
  -Wmisleading-indentation -Werror \
  $(pkg-config --cflags wayland-client wayland-server) \
  tools/gamescope-integration/test_generated_output_release.cpp \
  $(pkg-config --libs wayland-client wayland-server) \
  -o /tmp/ally-generated-output-release
timeout 5 /tmp/ally-generated-output-release
```

The pinned owner test rejects duplicate bindings/invalid extents, verifies
private vs public ownership, readiness only after exact GPU-reset proof,
pre-wire abort, busy candidate drop, actual host use despite zero texture
public refs, stale generation and old token rejection, stop/pending GPU
retirement, unsafe destruction retention, early release/invalid submit
quarantine, regressing completion authority, and unexpected public refs
after reported retirement. The private socketpair fixture exercises real
protocol event dispatch, not a speculative backend scheduling contract.

Actual dedicated allocation, real GPU command and backend release
lifetimes, controlled nested Wayland driver/explicit-sync validation,
exact ordered M-before-B/cancel-before-wire authority, and mandatory
physical XDNA execution remain independent HOLDs. See
[REAL-LOOKAHEAD.md](REAL-LOOKAHEAD.md).
