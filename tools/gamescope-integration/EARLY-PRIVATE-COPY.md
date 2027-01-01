# Conditional pre-handoff private native copy (inactive)

`EarlyPrivateCopy` is a standalone actual Vulkan API command owner, not a
new stock hook, scheduler, reduced FP32 pipeline or physical capture test.
One preallocated private command pool, primary buffer, fence and coherent
host-visible transfer destination; no stock sequence, descriptor ring,
wait, extra command allocation or queue selection on the capture path.
Only exact 2–1920 × 2–1080 BGRA8 native source copy. A real independent
lease and backend reservation are prerequisites, **not implemented**.

Pinned `7b1e43e0d713808195b561b1544a9c37ad6ad2a0`: `CVulkanDevice::commandBuffer`
can allocate; descriptorSet waits `~0ull`; submitInternal uses shared
sequence/queue; generalQueue may alias compute queue; `prepareSrcImage`
and `insertBarrier` import/export external images with GENERAL layout and
FOREIGN queue family for explicit modifiers. `CVulkanTexture::queueFamily`
is bookkeeping, not a source ownership proof. `CTimelinePoint<Release>`
destructor signals client release. These make the Stage9 stock command
contract insufficient for a second early command. No source owner in
this tree can mint the required safe lease/reservation; never infer it
from AppID, signalled acquire observation, flags, or raw image proof.

The future sole externally synchronized Vulkan/stock queue owner explicitly
supplies the actual physical/logical device pairing, queue0/family and
logical foreign/timeline enablement; the helper verifies queue/family and
memory properties. Independent trusted bounded callbacks MUST verify actual
live lease, exclusive FOREIGN GENERAL image ownership, exact imported
permanent acquire semaphore payload, and reservation serial/connector
(current before/after submit). In particular `LeaseCurrent` must bind the exact
live VkImage to the commit and acquire observation, verify its actual 2D content
and extent equal the domain, and independently confirm sample count 1, mip
levels 1 and array layers 1. The raw capability and acquire observation alone
do not prove these facts. Device/loader and lease remain valid even if the helper
object is destroyed with quarantined resources. `keep_alive` must retain exact imported image,
client release point and semaphore until fence/reset; the original stock
owner must independently retain its source if stock still needs B. A
revocation must not withdraw the GPU source lease prematurely. No actual
stock implementation of that contract exists. This helper cannot certify
these callback assertions or physical driver support.

The helper separately requires exact Stage8 current stamp, Stage3 raw
modifier/usage/format proof, raw SDR evidence and Stage11 early signalled
observation, followed by actual Vulkan timeline counter >= requested
point. Submit still waits on the same semaphore/value at ALL_COMMANDS
for the external memory dependency; no CPU wait. Barriers acquire FOREIGN
→ queue, transfer-copy raw BGRA into private buffer, release queue → FOREIGN,
and make transfer writes host-readable. An actual driver call can block;
no bounded wall-clock or scheduler availability claim.

Cancel discards but does not drop source hold until actual fence success
and command reset; then the copy is independently current or discarded.
A completed private buffer can be copied into an explicitly sized caller
buffer on the serialized owner **off timing-critical work**, never exposing
a mapped pointer. Failed/unknown submit or fence/reset quarantines both
resources and source lease; destructor deliberately retains them, not
prematurely signals client release. No automatic reuse or retry. This is
not a device-loss recovery implementation; real device/lease teardown
remains a separate owner responsibility. Native copy is only one part;
private reduced compute and actual pre-handoff owner/reservation remain
HOLD. No presentation, NPU, stock activation or physical hardware claim.

Strict API-shaped fixture checks actual Vulkan structures/dispatch ordering,
non-signalled and missing reservation/layout rejection, exact queue wait,
copy/barriers/fence/reset, one in-flight, cancellation resource retention,
unknown submit quarantine. It uses no actual GPU/import or compositor.
