#pragma once
#include <array>
#include <cstdint>
#include <cstddef>
#include <optional>

namespace allyfg::gamescope_integration {
// Prospective DRM owner metadata, NOT stock m_uQueuedPresents or a raw
// ring-context address. The backend must allocate a process-unique cookie
// and keep its immutable callback context alive through actual retirement.
struct DrmRequestDomain {
    uint64_t fd_epoch=0,connector_epoch=0;
    uint32_t connector=0,crtc=0;
    friend bool operator==(const DrmRequestDomain&,const DrmRequestDomain&)=default;
};
enum class DrmRequestKind {Real,Generated};
struct DrmRequestIdentity {
    DrmRequestDomain domain{};
    uint64_t cookie=0,source_generation=0,frame_identity=0;
    uint32_t framebuffer=0;
    DrmRequestKind kind=DrmRequestKind::Real;
    friend bool operator==(const DrmRequestIdentity&,const DrmRequestIdentity&)=default;
};
struct DrmPageflipObservation {
    DrmRequestDomain domain{}; // immutable fd/context domain, not current connector
    uint64_t cookie=0;
    uint32_t crtc=0,sequence=0,sec=0,usec=0; // actual handler args; sequence may wrap
    friend bool operator==(const DrmPageflipObservation&,const DrmPageflipObservation&)=default;
};
enum class DrmIoctlOutcome {Accepted,RefusedNoKernelOwnership,Unknown};
enum class DrmCorrelationState {Ignored,Waiting,Refused,Matched,Quarantined};
struct DrmCorrelation {
    DrmCorrelationState state=DrmCorrelationState::Ignored;
    std::optional<DrmRequestIdentity> visible,previous;
    // Pure correlation, not authority to submit M, hold B, or free an FB.
};
// One serialized control owner of actual request contexts, NOT event ISR
// or an implementation of a backend. Exactly one pending request and one
// last visible identity. A kernel event can precede ioctl return. No
// generated/real sequencing authority, clock conversion, waits or IO.
class DrmRequestCorrelation {
public:
    explicit DrmRequestCorrelation(DrmRequestDomain domain) noexcept:domain_(domain){
        if(!domain.fd_epoch||!domain.connector_epoch||!domain.connector||!domain.crtc)faulted_=true;
    }
    DrmRequestCorrelation(const DrmRequestCorrelation&)=delete;
    DrmRequestCorrelation& operator=(const DrmRequestCorrelation&)=delete;
    bool begin(DrmRequestIdentity id) noexcept {
        if(faulted_||stopped_||pending_||id.domain!=domain_||!id.cookie||id.cookie<=watermark_||
           !id.source_generation||!id.frame_identity||!id.framebuffer||
           (id.kind!=DrmRequestKind::Real&&id.kind!=DrmRequestKind::Generated))return false;
        watermark_=id.cookie;pending_=Pending{id,false,{}};return true;
    }
    DrmCorrelation ioctl_result(DrmRequestIdentity id,DrmIoctlOutcome outcome) noexcept {
        if(faulted_)return quarantine();
        if(pending_&&id.cookie==pending_->id.cookie&&pending_->id!=id)return quarantine();
        if(!pending_||pending_->id!=id){
            const auto* old=resolved(id.cookie);
            return old&&old->id==id&&old->outcome==outcome?DrmCorrelation{}:quarantine();
        }
        if(pending_->accepted||outcome==DrmIoctlOutcome::Unknown)return quarantine();
        if(outcome==DrmIoctlOutcome::RefusedNoKernelOwnership){
            // An event alongside a supposedly rejected request contradicts
            // the owner's ownership evidence. Retain all identities.
            if(pending_->event)return quarantine();
            remember({id,outcome,{}});pending_.reset();return {DrmCorrelationState::Refused,{},{}};
        }
        if(outcome!=DrmIoctlOutcome::Accepted)return quarantine();
        pending_->accepted=true;return match_if_complete();
    }
    DrmCorrelation pageflip(DrmPageflipObservation event) noexcept {
        if(faulted_)return quarantine();
        if(pending_&&event.cookie==pending_->id.cookie&&event.domain!=domain_)return quarantine();
        if(!pending_||event.cookie!=pending_->id.cookie||event.domain!=domain_){
            const auto* old=resolved(event.cookie);
            return old&&old->outcome==DrmIoctlOutcome::Accepted&&old->event&&*old->event==event?DrmCorrelation{}:quarantine();
        }
        if(event.crtc!=domain_.crtc||event.usec>=1'000'000u)return quarantine();
        if(pending_->event){
            // Duplicate identical event cannot publish/retire twice. A
            // contradictory event for the same live cookie is a fault.
            return *pending_->event==event?DrmCorrelation{DrmCorrelationState::Waiting,{},{}}:quarantine();
        }
        pending_->event=event;return match_if_complete();
    }
    // No reliable teardown ownership release follows from a new connector,
    // hotplug or timeout. Never rearm this ledger in another epoch.
    void stop_uncertain() noexcept {stopped_=true;faulted_=true;}
    bool faulted() const noexcept {return faulted_;}
    std::optional<DrmRequestIdentity> visible() const noexcept {return visible_?std::optional<DrmRequestIdentity>{visible_->id}:std::nullopt;}
    std::optional<DrmRequestIdentity> pending() const noexcept {return pending_?std::optional<DrmRequestIdentity>{pending_->id}:std::nullopt;}
private:
    struct Pending {DrmRequestIdentity id;bool accepted=false;std::optional<DrmPageflipObservation> event;};
    DrmCorrelation quarantine() noexcept {faulted_=true;return {DrmCorrelationState::Quarantined,{},{}};}
    struct Resolved {DrmRequestIdentity id;DrmIoctlOutcome outcome;std::optional<DrmPageflipObservation> event;};
    const Resolved* resolved(uint64_t cookie) const noexcept {
        // Current visible evidence remains exact even if refusal history
        // later overwrites its ring entry. No numeric watermark inference.
        if(visible_&&visible_->id.cookie==cookie)return &*visible_;
        for(const auto& item:history_)if(item&&item->id.cookie==cookie)return &*item;
        return nullptr;
    }
    void remember(Resolved record) noexcept {
        history_[next_history_]=record;next_history_=(next_history_+1)%history_.size();
    }
    DrmCorrelation match_if_complete() noexcept {
        if(!pending_->accepted||!pending_->event)return {DrmCorrelationState::Waiting,{},{}};
        const auto previous=visible();
        visible_=Resolved{pending_->id,DrmIoctlOutcome::Accepted,pending_->event};
        remember(*visible_);pending_.reset();
        return {DrmCorrelationState::Matched,visible(),previous};
    }
    const DrmRequestDomain domain_;
    uint64_t watermark_=0;
    std::optional<Pending> pending_;
    std::optional<Resolved> visible_;
    std::array<std::optional<Resolved>,16> history_{};
    std::size_t next_history_=0;
    bool stopped_=false,faulted_=false;
};
}
