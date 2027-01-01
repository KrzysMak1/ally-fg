# Combined private early native+FP32 capture owner (inactive)

`EarlyRifeCombinedCopy` specializes the actual native `EarlyCopyOwner`
with the private checked RIFE allocator and exact embedded Stage7 shader.
Same physical/logical/queue dispatch and device supplied by one owner; its
compound policy is not accessible independently after construction.
The original `EarlyPrivateCopy` alias still uses the native-only policy.

The exact independently authorized `EarlyCopyLease` is still mandatory:
actual source image **and exact view**, client release and imported
semaphore refs, exclusive FOREIGN GENERAL ownership, synchronized queue
owner and true pre-handoff reservation. No existing stock source owner can
supply those proofs. No stock, Steam, real model or display is activated.

Initialization allocates both private destinations and private compute
resources before admitting any source. Same one command/one actual imported
semaphore wait/fence; no wait, extra submit or stock ring. Idle requires
prior fence success and command reset (or no previous submission); only
then can the private descriptor binding 0 be updated to the exact raw
view. The acquire barrier covers TRANSFER_READ and SHADER_READ, native
copy and exact 24×16 dispatch share the leased source, release covers both
read stages, and one host barrier covers transfer and compute writes to
both buffers. Native-only copy_completed is refused in compound mode.
Both output spans must be exact-sized and disjoint, all FP32 words finite
normalized, exact same ticket/current. Caller buffers must remain private
and unpublished until a true return; two memory copies are not atomic to
external observers. Staleness before copy or invalid arguments write
nothing (earlier caller bytes may remain). Revocation during/after the
copy clears both newly copied regions; bad FP32 drops both before
publication. No mapped pointer escapes.

The existing native owner retains source refs and compound resources
until actual fence/reset, including cancellation. On unknown GPU use or
reset the whole owner is quarantined: native handles/source hold retained,
private allocator marked handed (never destroys); no recovery or reuse is
invented. Clean shutdown only after reset/known unsubmitted state. This is
not a bounded driver latency or physical FG assertion; independent real
source lease/reservation and actual driver evidence remain HOLD.

Strict neutral Vulkan API-shaped combined fixture checks same-device
allocation, exact binding 0 update after prior reset, combined barrier
access/stages, one submit/dispatch per pair, exact native+FP32 copy,
rejection of partial native-only publication, invalid FP32 discard,
cancellation holding source through reset, and both allocator families
quarantined on unknown submit. Native-only and allocator fault fixtures
remain separate. No real GPU or compositor execution.
