# Private RIFE FP32 resource allocator (unsubmitted only)

Independent checked Vulkan allocator for one preallocated sampler,
descriptor layout/pool/set, pipeline layout and compute pipeline, coherent
mapped FP32 storage buffer. No stock resources, source handle, queue submit,
lease, backend reservation or runtime activation. Only compute-capable
actual queue0/family from explicit logical/physical owner; limits and memory
requirements/type/heap checked. Output binding 1 initialized, source binding
0 deliberately unset. Exact verified Stage7 SPIR-V embedded as words, 6884
bytes SHA256 `20508388c15443589fafafaf25b2b92842e019c60ea820b76127ef5e80468f3d`,
source `tools/rife-vulkan-input/rife_input.comp` SHA256
`558e4dd2184882758637ea75f1e4b272899ca7ea40d7039b79aacccb683f47fa`.
No external shader argument or model. Allocator is owner-thread-only.

Unsubmitted failure unwinds private resources in dependency-safe order.
`quarantine_for_recording()` marks visible handles potentially live before
returning a copy of the handle bundle; no subsequent destruction/reuse by
this allocator. It deliberately retains all transferred resources even on
object destruction. Future compound command owner must implement explicit
retirement based on its real fence and reset, before adding any recording
call; this API cannot certify that authority. No actual source descriptor
update or compute dispatch here. The native+FP32 compound copy remains
inactive, as do external image ownership and reservation.

Strict API-shaped mock checks exact shader words/size, storage size and
binding, all eleven allocation/bind/map failure points, rejected compute
limits, clean unsubmitted destruction and unknown lifetime quarantine.
No real Vulkan device or model is executed by this fixture.
