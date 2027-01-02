#pragma once
#include "../../gamescope-integration/composite_gpu_pair_lease.hpp"
#include <openssl/evp.h>
#include <array>
#include <atomic>
#include <cstring>
#include <optional>
namespace allyfg::rife_reduced_diagnostic {
namespace gs=allyfg::gamescope_integration;
// Distinct local diagnostic contract. No native-image hash, source texture
// handle, renderer output, display PTS or NPU/Steam authority. An actual
// cross-language bridge has not been attached.
using ReducedHash=std::array<uint8_t,32>;
struct Session {uint64_t generation=0,expiry=0;friend bool operator==(const Session&,const Session&)=default;};
struct PairKey {
    uint64_t generation=0,pair=0,first=0,second=0;
    uint32_t width=0,height=0;
    uint64_t a_pts=0,b_pts=0,deadline=0; // diagnostic acquired-ready clocks, NOT display PTS
    friend bool operator==(const PairKey&,const PairKey&)=default;
};
struct ReducedIdentity {
    PairKey key{};
    gs::CompositeLeaseToken lease{};
    ReducedHash sha_a{},sha_b{}; // actual immutable reduced FP32 bytes ONLY
    friend bool operator==(const ReducedIdentity&,const ReducedIdentity&)=default;
};
struct ReducedOffer {
    ReducedIdentity identity;
    std::span<const uint8_t> a,b;
};
// Echo only after synchronous diagnostic consume/cleanup/discard completed.
// Not an async job admission or real model/receipt signal.
struct ReducedAck {ReducedIdentity identity;bool consumed_and_discarded=false;};

inline bool reduced_sha(std::span<const uint8_t> bytes,ReducedHash& out)noexcept{
    if(bytes.size()!=gs::rife_capture_bytes)return false;
    EVP_MD_CTX* ctx=EVP_MD_CTX_new();if(!ctx)return false;
    unsigned n=0;
    const bool ok=EVP_DigestInit_ex(ctx,EVP_sha256(),nullptr)==1&&
        EVP_DigestUpdate(ctx,bytes.data(),bytes.size())==1&&
        EVP_DigestFinal_ex(ctx,out.data(),&n)==1&&n==out.size();
    EVP_MD_CTX_free(ctx);return ok;
}
inline std::optional<PairKey> key_for(Session session,const gs::CompositeLeaseToken& t,uint64_t now)noexcept{
    const auto& a=t.a;const auto& b=t.b;
    if(!session.generation||!session.expiry||!t.generation||!t.serial||!now||
       a.index>=2||b.index>=2||a.index==b.index||!a.ticket||b.ticket<=a.ticket||
       !a.sequence||b.sequence<=a.sequence||!gs::composite_later(a.stamp,b.stamp)||
       a.stamp.ready_ns>UINT64_MAX-gs::CompositeGpuPairLease::freshness_ns||
       t.deadline!=a.stamp.ready_ns+gs::CompositeGpuPairLease::freshness_ns||
       t.deadline>session.expiry||now<b.stamp.ready_ns||now>=t.deadline)return {};
    return PairKey{session.generation,t.serial,a.stamp.commit,b.stamp.commit,
        b.stamp.width,b.stamp.height,a.stamp.ready_ns,b.stamp.ready_ns,t.deadline};
}
// One synchronous diagnostic worker, immutable session, no public API or
// owned process launch. Current and clock must be thread-safe, bounded,
// exact external diagnostic authority and alive through callback return.
// revoke() blocks this adapter's acceptance, not the actual GPU owner:
// the owner must independently revoke its lease, stop claims and join caller.
class CompositeReducedHandoff final {
public:
    using Current=bool(*)(void*,Session,const gs::CompositeLeaseToken&)noexcept;
    using Clock=uint64_t(*)(void*)noexcept;
    using Sink=std::optional<ReducedAck>(*)(void*,ReducedOffer)noexcept;
    CompositeReducedHandoff(Session s,Current current,Clock clock,void* context)noexcept:
        session_(s),current_(current),clock_(clock),context_(context){}
    CompositeReducedHandoff(const CompositeReducedHandoff&)=delete;
    CompositeReducedHandoff& operator=(const CompositeReducedHandoff&)=delete;
    void revoke()noexcept{revoked_.store(true,std::memory_order_release);}
    // Worker only. Acceptance still tentative; owner performs final current
    // and deadline check before reclaim. Do not retain native textures or
    // use this for async inference/result/presentation.
    bool consume(gs::CompositeGpuPairLease& lease,const gs::CompositeLeaseToken& expected,
                 Sink sink,void* sink_context)noexcept{
        if(busy_.test_and_set(std::memory_order_acquire))return false;
        struct Guard {std::atomic_flag& flag;~Guard(){flag.clear(std::memory_order_release);}} guard{busy_};
        if(!sink||!eligible(expected)||expected.serial<=last_serial_||expected.generation<=last_generation_)return false;
        last_serial_=expected.serial;last_generation_=expected.generation; // no retry/replay
        return lease.claim(expected,[this]()noexcept{return clock_(context_);},
            [&](gs::CompositeLeaseView view)noexcept{
                if(view.token!=expected||!eligible(view.token)||view.a.size()!=gs::rife_capture_bytes||
                   view.b.size()!=gs::rife_capture_bytes)return false;
                const auto before=clock_(context_);auto key=key_for(session_,view.token,before);if(!key)return false;
                ReducedIdentity id{*key,view.token,{},{}};
                // Independent hash of both immutable banks; Rust must
                // independently rehash its owned arrays before any send.
                if(!reduced_sha(view.a,id.sha_a)||!reduced_sha(view.b,id.sha_b)||!eligible(view.token))return false;
                const auto after_hash=clock_(context_);if(after_hash<before||!key_for(session_,view.token,after_hash))return false;
                auto ack=sink(sink_context,ReducedOffer{id,view.a,view.b});
                const auto after=clock_(context_);
                return ack&&ack->consumed_and_discarded&&ack->identity==id&&after>=after_hash&&
                       key_for(session_,view.token,after).has_value()&&eligible(view.token);
            });
    }
private:
    bool eligible(const gs::CompositeLeaseToken& t)const noexcept{
        if(revoked_.load(std::memory_order_acquire)||!current_||!clock_||!key_for(session_,t,clock_(context_)))return false;
        return current_(context_,session_,t)&&!revoked_.load(std::memory_order_acquire)&&key_for(session_,t,clock_(context_)).has_value();
    }
    const Session session_;Current current_;Clock clock_;void* context_;
    uint64_t last_serial_=0,last_generation_=0;
    std::atomic<bool> revoked_{false};std::atomic_flag busy_=ATOMIC_FLAG_INIT;
};
}
