#ifndef ALLY_COMPOSITE_REDUCED_CABI_H
#define ALLY_COMPOSITE_REDUCED_CABI_H
#include <stddef.h>
#include <stdint.h>
/* Test-only same-process little-endian 64-bit Linux ABI. No exported
 * constructor, process launcher, texture handles or renderer/field output.
 * Opaque bridge is valid only for the trusted Rust owner's synchronous call.
 * Identity, both inputs and output must be valid, correctly aligned and
 * mutually disjoint from each other and the opaque bridge, with inputs
 * immutable for this call and live through callback return. The opaque
 * current context is never dereferenced by Rust and may contain identity;
 * its callback must not mutate supplied inputs/output or retain pointers.
 * Current may run on two threads; it must be bounded, thread-safe, return
 * exactly 1 for current, never retain identity or throw/unwind. Exchange may
 * only run on the original control thread, once, and must not be reentered.
 * The scope owner cancels if the outer tentative lease claim is rejected.
 * The result is untouched on failure. OK (0) means diagnostic consumed and
 * fields discarded, never async admission, model or presentation authority. */
#define ALLY_REDUCED_CABI_VERSION 1u
#define ALLY_REDUCED_CABI_BYTES 1179648u
#ifdef __cplusplus
extern "C" {
#endif
typedef struct ally_reduced_pair_v1 {
    uint64_t generation,pair,first,second;
    uint32_t width,height;
    uint64_t a_pts,b_pts,deadline; /* acquisition-ready, NOT display PTS */
} ally_reduced_pair_v1;
typedef struct ally_reduced_stamp_v1 {
    uint32_t app,width,height,refresh;
    uint64_t window,commit,ready_ns,focus,connector_id;
} ally_reduced_stamp_v1;
typedef struct ally_reduced_slot_v1 {
    uint64_t index,ticket,sequence;
    ally_reduced_stamp_v1 stamp;
} ally_reduced_slot_v1;
typedef struct ally_reduced_lease_v1 {
    uint64_t generation,serial,deadline;
    ally_reduced_slot_v1 a,b;
} ally_reduced_lease_v1;
typedef struct ally_reduced_identity_v1 {
    uint32_t version,size,reserved[2];
    ally_reduced_pair_v1 key;
    ally_reduced_lease_v1 lease;
    uint8_t sha_a[32],sha_b[32]; /* reduced FP32 only */
} ally_reduced_identity_v1;
typedef struct ally_reduced_ack_v1 {
    ally_reduced_identity_v1 identity;
    uint32_t consumed_and_discarded,reserved;
} ally_reduced_ack_v1;
typedef int32_t (*ally_reduced_current_v1)(void*,const ally_reduced_identity_v1*);
typedef int32_t (*ally_reduced_exchange_v1)(void*,const ally_reduced_identity_v1*,size_t,
    const uint8_t*,size_t,const uint8_t*,size_t,ally_reduced_current_v1,void*,ally_reduced_ack_v1*,size_t);
#ifdef __cplusplus
}
#define ALLY_REDUCED_ASSERT static_assert
#else
#define ALLY_REDUCED_ASSERT _Static_assert
#endif
ALLY_REDUCED_ASSERT(sizeof(void*)==8,"64-bit Linux ABI");
ALLY_REDUCED_ASSERT(sizeof(ally_reduced_pair_v1)==64,"pair size");
ALLY_REDUCED_ASSERT(offsetof(ally_reduced_pair_v1,a_pts)==40,"pair time offset");
ALLY_REDUCED_ASSERT(sizeof(ally_reduced_stamp_v1)==56,"stamp size");
ALLY_REDUCED_ASSERT(offsetof(ally_reduced_stamp_v1,window)==16,"stamp window offset");
ALLY_REDUCED_ASSERT(sizeof(ally_reduced_slot_v1)==80,"slot size");
ALLY_REDUCED_ASSERT(offsetof(ally_reduced_slot_v1,stamp)==24,"slot stamp offset");
ALLY_REDUCED_ASSERT(sizeof(ally_reduced_lease_v1)==184,"lease size");
ALLY_REDUCED_ASSERT(offsetof(ally_reduced_lease_v1,a)==24&&offsetof(ally_reduced_lease_v1,b)==104,"lease slot offsets");
ALLY_REDUCED_ASSERT(sizeof(ally_reduced_identity_v1)==328,"identity size");
ALLY_REDUCED_ASSERT(offsetof(ally_reduced_identity_v1,key)==16&&offsetof(ally_reduced_identity_v1,lease)==80,"identity offsets");
ALLY_REDUCED_ASSERT(offsetof(ally_reduced_identity_v1,sha_a)==264&&offsetof(ally_reduced_identity_v1,sha_b)==296,"digest offsets");
ALLY_REDUCED_ASSERT(sizeof(ally_reduced_ack_v1)==336&&offsetof(ally_reduced_ack_v1,consumed_and_discarded)==328,"ack size/offset");
#undef ALLY_REDUCED_ASSERT
#endif
