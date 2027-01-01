#pragma once
#include "drm_request_correlation.hpp"
#include <array>
#include <atomic>
#include <cerrno>
#include <limits>
#include <type_traits>

namespace allyfg::gamescope_integration {
// Passive correlation only. Stock user_data is copied into fixed immutable
// per-request storage; no FB references, queue/wait/submit, timing, or
// permission to insert M. Actual integration must keep the relay at process
// lifetime and never reuse these addresses, including after refused ioctl.
template<class StockContext> class DrmPassiveRelay {
    enum class EventState:unsigned {Empty,Writing,Ready,Consumed};
public:
    static constexpr unsigned capacity=16;
    struct Context {
        StockContext stock{}; // actual stock fields, preserved unmodified
        DrmRequestIdentity identity{};
        int fd=-1;
    private:
        friend class DrmPassiveRelay;
        DrmPageflipObservation event{};
        std::atomic<EventState> state{EventState::Empty};
        std::atomic<bool> refused{false};
        std::atomic<bool>* fault=nullptr;
    };
    DrmPassiveRelay()=default;
    DrmPassiveRelay(const DrmPassiveRelay&)=delete;
    DrmPassiveRelay& operator=(const DrmPassiveRelay&)=delete;
    // Owner thread only. Stop permanently at any unobserved request or
    // topology/FD change after first admission; never reset/rearm.
    Context* begin(DrmRequestDomain domain,int fd,uint64_t generation,uint64_t frame,uint32_t fb,
                   const StockContext& stock) noexcept {
        static_assert(std::is_nothrow_copy_assignable_v<StockContext>);
        started_.store(true);
        poll();
        if(fault_.load()||transitions_.load()||fd<0||!generation||!frame||!fb||used_>=capacity){invalidate();return nullptr;}
        if(!ledger_){ledger_.emplace(domain);fd_=fd;domain_=domain;}
        if(fd!=fd_||domain!=domain_||active_){invalidate();return nullptr;}
        DrmRequestIdentity identity{domain,uint64_t(used_)+1,generation,frame,fb,DrmRequestKind::Real};
        if(!ledger_->begin(identity)){invalidate();return nullptr;}
        auto& context=contexts_[used_++];context.stock=stock;context.identity=identity;context.fd=fd;context.fault=&fault_;
        active_=&context;
        if(fault_.load()||transitions_.load()){invalidate();return nullptr;}
        return active_;
    }
    // Actual event thread. No allocation, locks, waiting, callback to stock,
    // pointer to current connector or mutation of stock count. The immutable
    // context itself supplies exact epoch/cookie; raw fd/crtc are checked.
    static void event(Context* c,int fd,uint32_t seq,uint32_t sec,uint32_t usec,uint32_t crtc) noexcept {
        if(!c||!c->fault)return;
        if(c->fault->load()||fd!=c->fd||crtc!=c->identity.domain.crtc||usec>=1'000'000u||c->refused.load()){
            c->fault->store(true);return;
        }
        EventState expected=EventState::Empty;
        if(!c->state.compare_exchange_strong(expected,EventState::Writing)){c->fault->store(true);return;}
        c->event={c->identity.domain,c->identity.cookie,crtc,seq,sec,usec};
        c->state.store(EventState::Ready);
        // Refusal can race a callback which already passed its first check.
        if(c->refused.load())c->fault->store(true);
    }
    // Owner immediately after actual ioctl. Only known stock refusal codes
    // prove no successful kernel acceptance; any other failure quarantines.
    void ioctl_result(Context* c,int ret) noexcept {
        if(!c)return;
        if(c!=active_||!ledger_){invalidate();return;}
        poll();if(fault_.load()||c!=active_)return;
        const auto outcome=ret==0?DrmIoctlOutcome::Accepted:
            (ret==-EBUSY||ret==-EACCES)?DrmIoctlOutcome::RefusedNoKernelOwnership:DrmIoctlOutcome::Unknown;
        if(outcome==DrmIoctlOutcome::RefusedNoKernelOwnership)c->refused.store(true);
        apply(ledger_->ioctl_result(c->identity,outcome));
        poll();
    }
    // Owner, after stock wait or before next begin. At most one event is
    // relayed; no spin or timeout. Writing remains outstanding until a
    // later poll; stock is never blocked by this helper.
    void poll() noexcept {
        if(fault_.load()){if(ledger_)ledger_->stop_uncertain();return;}
        if(!active_||!ledger_)return;
        auto* c=active_;
        if(c->state.load()!=EventState::Ready)return;
        const auto event=c->event;c->state.store(EventState::Consumed);
        apply(ledger_->pageflip(event));
    }
    void invalidate() noexcept {fault_.store(true);} // any thread; owner observes
    void invalidate_if_started() noexcept {if(started_.load())invalidate();}
    // Topology/FD/mode changes can race first admission. Bracket every
    // actual transition; no spinning, saturating failure stops forever.
    bool begin_transition() noexcept {
        auto old=transitions_.load();
        if(old==std::numeric_limits<unsigned>::max()||!transitions_.compare_exchange_strong(old,old+1)){
            invalidate();return false;
        }
        invalidate_if_started();return true;
    }
    void end_transition(bool counted) noexcept {
        invalidate_if_started();
        if(counted){
            auto old=transitions_.load();
            if(!old||!transitions_.compare_exchange_strong(old,old-1))invalidate();
        }
        invalidate_if_started();
    }

    bool started() const noexcept {return started_.load();}
    bool stopped() const noexcept {return fault_.load();}
    unsigned observed() const noexcept {return observed_;} // owner only
    unsigned refused() const noexcept {return refused_;}   // owner only
    unsigned used() const noexcept {return used_;}
private:
    void apply(DrmCorrelation result) noexcept {
        if(result.state==DrmCorrelationState::Quarantined){invalidate();return;}
        if(result.state==DrmCorrelationState::Matched){++observed_;active_=nullptr;}
        if(result.state==DrmCorrelationState::Refused){++refused_;active_=nullptr;}
    }
    static_assert(std::atomic<EventState>::is_always_lock_free&&std::atomic<bool>::is_always_lock_free&&std::atomic<unsigned>::is_always_lock_free);
    std::array<Context,capacity> contexts_{};
    std::optional<DrmRequestCorrelation> ledger_;
    DrmRequestDomain domain_{};int fd_=-1;
    Context* active_=nullptr;
    unsigned used_=0,observed_=0,refused_=0;
    std::atomic<bool> fault_{false},started_{false};
    std::atomic<unsigned> transitions_{0};
};
}
