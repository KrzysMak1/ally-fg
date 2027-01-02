#pragma once
#include "composite_reduced_pair.hpp"
#include <array>
#include <atomic>
#include <limits>
#include <type_traits>
#include <ctime>
namespace allyfg::gamescope_integration {
// Never public RIFE/SC01/RS01 identity. Native textures stay in the stock
// owner; only diagnostic slot identities and copied reduced CPU bytes here.
struct CompositeLeaseSlot {
    size_t index=0;uint64_t ticket=0,sequence=0;CompositeGpuCopyStamp stamp{};
    friend bool operator==(const CompositeLeaseSlot&,const CompositeLeaseSlot&)=default;
};
struct CompositeLeaseToken {
    uint64_t generation=0,serial=0,deadline=0;
    CompositeLeaseSlot a{},b{};
    friend bool operator==(const CompositeLeaseToken&,const CompositeLeaseToken&)=default;
};
struct CompositeLeaseView {
    CompositeLeaseToken token;
    std::span<const uint8_t> a,b; // callback scope ONLY, no native pointer
};
struct CompositeLeaseRetired { CompositeLeaseToken token;bool accepted=false; };
inline uint64_t composite_lease_now() noexcept {
    timespec t{};
    if(clock_gettime(CLOCK_MONOTONIC,&t)||t.tv_sec<0||t.tv_nsec<0||t.tv_nsec>=1000000000||
       uint64_t(t.tv_sec)>(UINT64_MAX-uint64_t(t.tv_nsec))/1000000000)return 0;
    return uint64_t(t.tv_sec)*1000000000+uint64_t(t.tv_nsec);
}
// Single owner + one hypothetical cooperative worker. No stock worker
// connected. Owner must keep this object alive until all callers join;
// callback must never retain spans or call owner methods. Owner never waits.
class CompositeGpuPairLease final {
    enum class Phase:uint64_t {Idle,Staged,Offered,Borrowed,RevokedBorrowed,Accepted,Rejected,Revoked};
    static constexpr uint64_t mask=15,max_serial=UINT64_MAX>>4;
    static constexpr uint64_t packed(uint64_t serial,Phase p)noexcept{return (serial<<4)|uint64_t(p);}
    static constexpr Phase phase(uint64_t state)noexcept{return Phase(state&mask);}
    static constexpr uint64_t serial(uint64_t state)noexcept{return state>>4;}
public:
    static constexpr uint64_t freshness_ns=250000000; // diagnostic, not display deadline
    CompositeGpuPairLease()=default;
    CompositeGpuPairLease(const CompositeGpuPairLease&)=delete;
    CompositeGpuPairLease& operator=(const CompositeGpuPairLease&)=delete;
    bool idle()const noexcept{return phase(state_.load(std::memory_order_acquire))==Phase::Idle;}
    // Owner only, after BOTH real stock command resets, exact retained slots.
    // No bytes are visible to callback until a later fresh actual owner poll.
    bool stage(CompositeLeaseSlot a,CompositeLeaseSlot b,CompositeGpuCopyStamp current,uint64_t now,
               std::span<const uint8_t> av,std::span<const uint8_t> bv) noexcept {
        if(!idle()||next_serial_==max_serial||generation_==UINT64_MAX||
           a.index>=2||b.index>=2||a.index==b.index||!a.ticket||b.ticket<=a.ticket||
           !a.sequence||b.sequence<=a.sequence||!composite_later(a.stamp,b.stamp)||
           current!=b.stamp||!now||now<b.stamp.ready_ns||a.stamp.ready_ns>UINT64_MAX-freshness_ns||
           now>=a.stamp.ready_ns+freshness_ns||av.size()!=rife_capture_bytes||bv.size()!=rife_capture_bytes)return false;
        std::memcpy(banks_[0].data(),av.data(),av.size());std::memcpy(banks_[1].data(),bv.data(),bv.size());
        if(!composite_reduced_digest(banks_[0])||!composite_reduced_digest(banks_[1]))return false;
        token_={++generation_,++next_serial_,a.stamp.ready_ns+freshness_ns,a,b};
        stage_ns_=now;state_.store(packed(token_.serial,Phase::Staged),std::memory_order_release);return true;
    }
    // Owner only: actual current B recheck on subsequent poll.
    void observe(CompositeGpuCopyStamp current,uint64_t now) noexcept {
        auto s=state_.load(std::memory_order_acquire);
        if(phase(s)==Phase::Idle)return;
        if(!current.valid()||current!=token_.b.stamp||!fresh(now)){revoke();return;}
        if(phase(s)==Phase::Staged){
            (void)state_.compare_exchange_strong(s,packed(token_.serial,Phase::Offered),std::memory_order_acq_rel);
        }
    }
    // Owner only: can communicate this detached value to a future worker.
    std::optional<CompositeLeaseToken> offered_token()const noexcept {
        const auto s=state_.load(std::memory_order_acquire);
        if(phase(s)!=Phase::Offered||serial(s)!=token_.serial)return {};
        return token_;
    }
    // Worker only. Exact serial packed in CAS prevents stale ABA borrowing.
    // No raw span escapes callback by contract; caller lifetime must outlive
    // this invocation. Outcome of callback itself is not a permission grant.
    template<class Clock,class Callback>
    bool claim(CompositeLeaseToken expected,Clock clock,Callback callback) noexcept {
        static_assert(std::is_nothrow_invocable_r_v<uint64_t,Clock>);
        static_assert(std::is_nothrow_invocable_r_v<bool,Callback,CompositeLeaseView>);
        if(!expected.serial||expected.serial>max_serial)return false;
        auto s=packed(expected.serial,Phase::Offered);
        if(!state_.compare_exchange_strong(s,packed(expected.serial,Phase::Borrowed),std::memory_order_acq_rel))return false;
        const auto before=clock();
        bool accepted=false;
        if(expected==token_&&fresh(before)){
            const bool result=callback(CompositeLeaseView{token_,banks_[0],banks_[1]});
            const auto after=clock();accepted=result&&after>=before&&fresh(after);
        }
        s=packed(expected.serial,Phase::Borrowed);
        if(!state_.compare_exchange_strong(s,packed(expected.serial,accepted?Phase::Accepted:Phase::Rejected),std::memory_order_acq_rel)){
            if(s==packed(expected.serial,Phase::RevokedBorrowed))
                state_.store(packed(expected.serial,Phase::Revoked),std::memory_order_release);
            return false;
        }
        return accepted; // tentative; owner rechecks current/deadline before retire
    }
    // Owner only. Borrowed slots cannot be retired until callback returned.
    void revoke() noexcept {
        auto s=state_.load(std::memory_order_acquire);
        for(;;){
            Phase next;
            switch(phase(s)){
                case Phase::Idle:case Phase::Rejected:case Phase::Revoked:case Phase::RevokedBorrowed:return;
                case Phase::Borrowed:next=Phase::RevokedBorrowed;break;
                default:next=Phase::Revoked;break;
            }
            if(state_.compare_exchange_strong(s,packed(serial(s),next),std::memory_order_acq_rel))return;
        }
    }
    std::optional<CompositeLeaseRetired> reclaim(CompositeGpuCopyStamp current,uint64_t now) noexcept {
        // Owner must check exact current B again, even if worker accepted.
        observe(current,now);
        const auto s=state_.load(std::memory_order_acquire);
        if(phase(s)!=Phase::Accepted&&phase(s)!=Phase::Rejected&&phase(s)!=Phase::Revoked)return {};
        CompositeLeaseRetired result{token_,phase(s)==Phase::Accepted&&fresh(now)&&current==token_.b.stamp};
        state_.store(packed(serial(s),Phase::Idle),std::memory_order_release);
        return result;
    }
private:
    bool fresh(uint64_t now)const noexcept{return now&&now>=stage_ns_&&now<token_.deadline;}
    std::array<std::array<uint8_t,rife_capture_bytes>,2> banks_{}; // exactly 2,359,296 bytes
    CompositeLeaseToken token_{};uint64_t generation_=0,next_serial_=0,stage_ns_=0;
    std::atomic<uint64_t> state_{packed(0,Phase::Idle)};
};
static_assert(std::atomic<uint64_t>::is_always_lock_free);
}
