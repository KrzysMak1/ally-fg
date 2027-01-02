#pragma once
#include "composite_reduced_handoff.hpp"
#include "composite_reduced_cabi.h"
#include <bit>
namespace allyfg::rife_reduced_diagnostic {
static_assert(std::endian::native==std::endian::little);
static_assert(alignof(ally_reduced_identity_v1)==8&&alignof(ally_reduced_ack_v1)==8);
static_assert(gs::rife_capture_bytes==ALLY_REDUCED_CABI_BYTES);
inline ally_reduced_stamp_v1 encode_reduced_stamp(gs::CompositeGpuCopyStamp s)noexcept {
    return {s.app,s.width,s.height,s.refresh,s.window,s.commit,s.ready_ns,s.focus,s.connector_id};
}
inline ally_reduced_slot_v1 encode_reduced_slot(gs::CompositeLeaseSlot s)noexcept {
    return {s.index,s.ticket,s.sequence,encode_reduced_stamp(s.stamp)};
}
inline ally_reduced_identity_v1 encode_reduced_identity(const ReducedIdentity& x)noexcept {
    const auto& k=x.key;const auto& t=x.lease;
    ally_reduced_identity_v1 out{};out.version=ALLY_REDUCED_CABI_VERSION;out.size=sizeof(out);
    out.key={k.generation,k.pair,k.first,k.second,k.width,k.height,k.a_pts,k.b_pts,k.deadline};
    out.lease={t.generation,t.serial,t.deadline,encode_reduced_slot(t.a),encode_reduced_slot(t.b)};
    std::memcpy(out.sha_a,x.sha_a.data(),x.sha_a.size());std::memcpy(out.sha_b,x.sha_b.data(),x.sha_b.size());
    return out;
}
inline bool equal_reduced_identity(const ally_reduced_identity_v1& a,const ally_reduced_identity_v1& b)noexcept {
    // All layout/offset assertions above describe explicit complete fields,
    // no hidden padding on this ABI. Exact comparison includes reserved bytes.
    return std::memcmp(&a,&b,sizeof(a))==0;
}
// Borrowed one-call sink. No path, library lookup, context retention, handle
// construction or process launch. The Rust owner already admitted its exact
// session and supplies independent profile verification; C++ never asserts it.
inline std::optional<ReducedAck> call_reduced_cabi(void* bridge,ally_reduced_exchange_v1 exchange,
    ReducedOffer offer,Session session,CompositeReducedHandoff::Current current,void* context)noexcept {
    if(!bridge||!exchange||!current||offer.a.size()!=gs::rife_capture_bytes||offer.b.size()!=gs::rife_capture_bytes)return {};
    auto key=key_for(session,offer.identity.lease,gs::composite_lease_now());
    if(!key||*key!=offer.identity.key||!current(context,session,offer.identity.lease))return {};
    struct Check{ally_reduced_identity_v1 expected;Session session;gs::CompositeLeaseToken token;
        CompositeReducedHandoff::Current current;void* context;};
    Check check{encode_reduced_identity(offer.identity),session,offer.identity.lease,current,context};
    auto verify=[](void* opaque,const ally_reduced_identity_v1* actual) noexcept -> int32_t {
        const auto& c=*static_cast<const Check*>(opaque);
        if(!actual||!equal_reduced_identity(*actual,c.expected)||!key_for(c.session,c.token,gs::composite_lease_now()))return 0;
        return c.current(c.context,c.session,c.token)&&key_for(c.session,c.token,gs::composite_lease_now())?1:0;
    };
    ally_reduced_ack_v1 ack{};
    if(exchange(bridge,&check.expected,sizeof(check.expected),offer.a.data(),offer.a.size(),offer.b.data(),offer.b.size(),
        verify,&check,&ack,sizeof(ack))!=0||ack.reserved||ack.consumed_and_discarded!=1||
        !equal_reduced_identity(ack.identity,check.expected)||verify(&check,&ack.identity)!=1)return {};
    return ReducedAck{offer.identity,true};
}
}
