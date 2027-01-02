#pragma once
#include <atomic>
#include <cstdint>
#include <limits>
#include <memory>
namespace allyfg::gamescope_integration {
// Diagnostic mutation stamp only. The actual backend's existing operations
// are never blocked, postponed or replaced. Overlap/overflow permanently
// poisons observation rather than claiming that a concurrent mutation ended.
class ReleaseBindingEpoch final {
    static constexpr uint64_t poison=std::numeric_limits<uint64_t>::max();
    static_assert(std::atomic<uint64_t>::is_always_lock_free);
    std::atomic<uint64_t> state_{0};
    uint64_t begin() noexcept {
        auto old=state_.load(std::memory_order_acquire);
        if((old&1)||old>=poison-1||
           !state_.compare_exchange_strong(old,old+1,std::memory_order_acq_rel)){
            state_.store(poison,std::memory_order_release);return 0;
        }
        return old+1;
    }
    uint64_t finish(uint64_t odd) noexcept {
        if(!odd)return 0;
        auto expected=odd;
        return state_.compare_exchange_strong(expected,odd+1,std::memory_order_acq_rel)?odd+1:0;
    }
public:
    class Mutation final {
        ReleaseBindingEpoch& epoch_;
        uint64_t odd_;
    public:
        explicit Mutation(ReleaseBindingEpoch& epoch) noexcept:epoch_(epoch),odd_(epoch.begin()){}
        Mutation(const Mutation&)=delete;
        Mutation& operator=(const Mutation&)=delete;
        ~Mutation(){(void)finish();}
        uint64_t finish() noexcept {const auto odd=odd_;odd_=0;return epoch_.finish(odd);}
    };
    uint64_t stable() const noexcept {
        const auto value=state_.load(std::memory_order_acquire);
        return (value&1)?0:value;
    }
};
// An immutable, non-owning record from the exact stock dependency handoff.
// This is NOT a source lease. No weak lock, no strong release/timeline ref,
// no FD ownership, no timeline query/signal or permission to read pixels.
class ReleaseBindingObservation final {
public:
    enum class BindingState {Missing, SamePointer, Invalid, Installed};
private:
    BindingState status_=BindingState::Missing;
    const void *backend_=nullptr,*point_=nullptr,*timeline_=nullptr;
    uint64_t stamp_=0,value_=0;
    uint32_t syncobj_handle_=0;
    int32_t syncobj_fd_=-1;
    std::weak_ptr<const void> point_owner_,timeline_owner_;
    template<class Ref> static bool same(const std::weak_ptr<const void>& stored,const Ref& ref) noexcept {
        return !stored.expired()&&!stored.owner_before(ref)&&!ref.owner_before(stored);
    }
public:
    BindingState status()const noexcept{return status_;}
    uint64_t stamp()const noexcept{return stamp_;}
    static ReleaseBindingObservation same_pointer() noexcept {ReleaseBindingObservation r;r.status_=BindingState::SamePointer;return r;}
    // Only with the ordinary original SetReleasePoint argument still strongly
    // owned by that call. A repeated pointer is deliberately not a fresh handoff.
    template<class Ref> static ReleaseBindingObservation installed(const void* backend,const Ref& point,uint64_t stamp) noexcept {
        ReleaseBindingObservation r;r.status_=BindingState::Invalid;
        if(!backend||!point||!stamp||(stamp&1)||!point->GetPoint())return r;
        const auto& timeline=point->GetTimeline();
        if(!timeline||!timeline->IsValid()||!timeline->GetSyncobjHandle()||timeline->GetSyncobjFd()<0)return r;
        r.status_=BindingState::Installed;r.backend_=backend;r.point_=point.get();r.timeline_=timeline.get();
        r.stamp_=stamp;r.value_=point->GetPoint();r.syncobj_handle_=timeline->GetSyncobjHandle();r.syncobj_fd_=timeline->GetSyncobjFd();
        r.point_owner_=point;r.timeline_owner_=timeline;
        return r;
    }
    // Exact original strong argument is available ONLY in same-call handoff.
    template<class Ref> bool matches_handoff(const void* backend,const Ref& point,uint64_t current)const noexcept {
        if(status_!=BindingState::Installed||backend!=backend_||current!=stamp_||!point||point.get()!=point_||!same(point_owner_,point))return false;
        const auto& timeline=point->GetTimeline();
        return timeline&&timeline.get()==timeline_&&same(timeline_owner_,timeline)&&timeline->IsValid()&&
            value_==point->GetPoint()&&syncobj_handle_==timeline->GetSyncobjHandle()&&syncobj_fd_==timeline->GetSyncobjFd();
    }
    // Later borrowed observation intentionally never locks the weak ref, reads
    // the backend's mutable shared_ptr, or dereferences saved pointer values.
    // A matching epoch proves no observed backend mutation, NOT exclusive
    // timeline ownership, current signal state, buffer identity or a lease.
    template<class Weak> bool matches_observed(const void* backend,const Weak& point,uint64_t current)const noexcept {
        return status_==BindingState::Installed&&backend==backend_&&current==stamp_&&same(point_owner_,point)&&!timeline_owner_.expired();
    }
};
}
