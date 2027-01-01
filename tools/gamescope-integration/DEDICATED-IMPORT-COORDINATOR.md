# Dedicated output allocation/import coordinator: inactive source seam

This standalone owner combines the exact
[unsubmitted Vulkan allocator](DEDICATED-OUTPUT-ALLOCATOR.md),
[async Wayland import](ASYNC-DMABUF-IMPORT.md) and the existing
[GeneratedOutputPool registration type](GENERATED-OUTPUT-RETIREMENT.md).
It does not invoke stock Gamescope, initialize a production pool,
record GPU work, attach, present, run inference or enable any fallback.
There is no physical GPU or real DMA-BUF import qualification.

## Ownership and identity

The future control adapter must supply previously qualified actual
Vulkan device/tranche evidence and the exact live v4+ factory of the
same Wayland connection. It is responsible for current local device
namespace, exact feedback transaction, logical device/dispatch provenance,
serialized owner thread/queue, and the current device epoch, connection
epoch, feedback serial, output generation and dimensions. No source
helper independently establishes these authorities. The coordinator
rejects stale/zero or mismatched identity at start, poll and registration,
and bounds extent to the existing pool's 2..1920 by 2..1080.
The actual allocator runs once; the coordinator owns its complete
handle set and FD, copied dispatch and immutable identity in a stable,
non-moving heap state. The async importer borrows that exact FD and
layout, never a caller-provided unrelated proxy or descriptor. The
owner keeps the FD until safe cleanup or transfer. The sole-use
coordinator cannot begin a replacement even after rejection or retirement.

* While pending, exact failure/expiry/stale identity does not fabricate
  retirement. Feedback/device/generation/geometry replacement invokes
  `invalidate_unattached`: expired-pending waits for the real terminal
  event, already-created but unattached is discarded. A late successful
  import is destroyed without attachment. The complete allocation is
  retained until terminal **healthy drain** or confirmed exact connection
  disconnect. Healthy terminal discard is not `wl_buffer.release` and
  does not qualify reuse of any submitted output.
* Transport failure is not disconnection. Notification/prepare/after
  methods require the original factory pointer, device epoch and
  connection epoch; unrelated identity cannot retire this candidate.
  The actual owner stops dispatch, prepares local proxy cleanup and
  then disconnects that exact display; only after the actual operation
  can it call `after_display_disconnected`. The caller must not merely
  assert disconnection. The allocation remains held across timeout
  and failed transport, including terminal events on failed transport.
* Destruction with an uncertain pending/ready import does not destroy
  its allocation or invalidate userdata: it quarantines the entire
  stable state until process exit. This is intentionally a bounded
  leak for this one-shot instance; a real controller must not abandon
  and create replacements. It must keep at most one outstanding
  dedicated import, and stop after incomplete quarantine. No background
  drain/reuse scheme or automatic reconnect is claimed.

## Exact transfer, not presentation permission

Upon timely exact `created`, `take_registration` rechecks the full
identity and installs the stable internal release listener *before*
transferring the allocation and exact buffer together into a
`GeneratedOutputPool<std::unique_ptr<DedicatedImportedOutput>>::Registration`.
The object address does not change; the registration's owner, buffer,
width/height and immutable identity correspond to that same allocation.
No second take is possible. The registration is still never-submitted
and unattached. Healthy unused registration destruction first destroys
the unused buffer, then releases the exact allocator resources.

The listener intentionally quarantines **any** release at this stage:
there is no actual host attachment authority or exact ticket route
yet. No context points into a future pool or freed controller. A
dropped owner with an unexpected release detaches userdata and retains
the resources instead of calling the allocator destructor. If actual
display teardown occurs after handoff but GPU retirement is unproven,
the future controller can stop dispatch and call
`quarantine_before_display_disconnect` on the exact connection to destroy
only the local proxy and permanently retain the allocation. A normal
owner destructor requires the same live display; never destroy it
after a disconnected display without that preparation.

**Do not initialize/use this as a production pool yet.** The helper's
`initially_unattached` describes this test boundary only, not a real
GPU/reference IdleCheck or proof that an external producer did not
use its handles. Before enabling actual GPU recording or host attach,
the real owner must integrate the exact release-token routing into
this stable listener, prove stock GPU command/reset/retirement and
independent reference-idle conditions, and keep both owners until the
pool's real retirement conditions are met. The pool's existing
quarantine semantics protect uncertain slots; this coordinator
does not extend them into active rendering, replace ticket handling,
or claim atomic generated/real presentation ordering.

## Verification

The shared fault fixture exercises the exact allocator C code through
mock Vulkan PFNs (neutral memfd only) and the actual generated official
linux-dmabuf protocol over the same private libwayland socketpair peer
as the asynchronous import tests. No Vulkan loader is called, no
physical resource, model or desktop.

`test-async-dmabuf.sh` now runs the original wire test, the combined
coordinator case and three separately isolated intentional quarantine
processes. Tests verify same allocation FD/data reaches actual host
wire, exact timely created transfers once with listener installed,
healthy failure frees only after drain, timeout retains through late
created/failed, stale feedback while pending and stale device/geometry
at ready discard, real peer failure and wrong identity cannot free
before exact disconnect, allocator failure and stale start issue no
wire, abandoned pending retains actual resources after late callback,
unexpected release quarantines with no dangling userdata, and
post-transfer exact disconnect quarantine retains the allocation.
No device access or hardware test.
