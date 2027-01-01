#pragma once
#include "pair_gate.hpp"
#include "present_clock.hpp"

// Pure owner-thread decision contract only. This class has no frame ownership,
// GPU/NPU calls, feedback callbacks, timers or presentation API. Caller owns
// every real commit and must honor the hard release deadline using stock policy.
namespace allyfg::gamescope_integration {
struct LookaheadAuthority {
    uint64_t clock_epoch,connector,pair_epoch,host_serial;
    RealCommit real_a; // exact last real host-presented A, not HeldCommits
    ClockAdmission host_a; // externally bound Regular result for this A/token/epoch
    bool verified_npu,verified_real_delay,verified_ordered_pair;
};
struct LookaheadOpportunity {
    // Externally admitted process-unique atomic backend opportunity. These are
    // real local monotonic target/deadlines supplied by the backend, not a
    // prediction or addition to the reported host refresh interval.
    uint64_t serial,clock_epoch,connector,pair_epoch;
    uint64_t generated_target_ns,decision_by_ns,real_release_by_ns;
    friend bool operator==(const LookaheadOpportunity&,const LookaheadOpportunity&)=default;
};
enum class LookaheadAction {None,Hold,PassReal,ReleaseHeld,ReleaseHeldAndPassReal,OfferMidpointThenReal};
struct LookaheadDecision {
    LookaheadAction action=LookaheadAction::None;
    std::optional<RealCommit> held,incoming;
    std::optional<PairTicket> midpoint;
    uint64_t generated_target_ns=0,decision_by_ns=0,real_release_by_ns=0;
};
class RealLookahead {
public:
    // The caller MUST synchronously handle decisions. Hold does not retain a
    // texture, delay a callback, or own a stock queue. At most one B may be
    // delayed by an independently authorized, bounded real-delay mechanism.
    LookaheadDecision offer_real(const LookaheadAuthority& a,const RealCommit& incoming,
            const PairTicket& ticket,const LookaheadOpportunity& opportunity,uint64_t now) noexcept {
        const bool stale_epoch=!a.clock_epoch||a.clock_epoch<last_clock_epoch_||
            !a.pair_epoch||a.pair_epoch<last_pair_epoch_;
        note_epochs(a);
        const bool valid_now=note_now(now);
        const bool stale_opportunity=!opportunity.serial||opportunity.serial<=last_opportunity_;
        if(opportunity.serial>last_opportunity_) last_opportunity_=opportunity.serial;
        if(state_) {
            // Commit IDs are process-unique. A repeated notification of the
            // same held ID cannot add another real frame, even when its
            // timestamp/domain metadata changed. Release B alone on any such
            // mismatch; never return it as both held and incoming.
            if(incoming.commit_id==state_->real_b.commit_id)
                return same_real(incoming,state_->real_b)&&eligible(incoming)&&valid_now&&
                    ticket==state_->ticket&&opportunity==state_->opportunity?poll(a,now):release();
            auto d=release();d.action=LookaheadAction::ReleaseHeldAndPassReal;d.incoming=incoming;
            if(incoming.commit_id>last_real_id_) last_real_id_=incoming.commit_id;
            remember_released(incoming);return d;
        }
        LookaheadDecision d;
        // Commit IDs and opportunity serials are process-wide. Returning a real
        // to stock or accepting an opportunity consumes its identity forever.
        if(!incoming.commit_id||incoming.commit_id<=last_real_id_) return pass_real(incoming);
        last_real_id_=incoming.commit_id;
        if(stale_opportunity) return pass_real(incoming);
        if(stale_epoch||!valid_now) return pass_real(incoming);
        if(!eligible_authority(a)||a.real_a.commit_id<last_released_id_||a.host_serial<=last_host_serial_||
           !eligible(incoming)||incoming.domain!=a.real_a.domain||
           incoming.commit_id<=a.real_a.commit_id||incoming.ready_ns<=a.real_a.ready_ns||
           now<incoming.ready_ns||now<a.host_a.upper_ns||
           opportunity.clock_epoch!=a.clock_epoch||opportunity.connector!=a.connector||
           opportunity.pair_epoch!=a.pair_epoch) return pass_real(incoming);
        const uint64_t gap=incoming.ready_ns-a.real_a.ready_ns;
        if(gap<2||gap>250'000'000||ticket.epoch!=a.pair_epoch||ticket.a_id!=a.real_a.commit_id||
           ticket.b_id!=incoming.commit_id||ticket.a_ns!=a.real_a.ready_ns||ticket.b_ns!=incoming.ready_ns||
           ticket.midpoint_ns!=ticket.a_ns+gap/2||ticket.deadline_ns<=ticket.b_ns||
           !opportunity.decision_by_ns||now>=opportunity.decision_by_ns||
           opportunity.decision_by_ns>ticket.deadline_ns||
           opportunity.decision_by_ns>opportunity.generated_target_ns||
           opportunity.generated_target_ns<=a.host_a.upper_ns||
           opportunity.generated_target_ns>=opportunity.real_release_by_ns||
           opportunity.real_release_by_ns-incoming.ready_ns>gap) return pass_real(incoming);
        // Every subtraction above is ordered by the preceding comparisons;
        // midpoint addition is bounded by the actual later source timestamp.
        last_host_serial_=a.host_serial;
        state_=State{a,incoming,ticket,opportunity};
        d={};d.action=LookaheadAction::Hold;d.held=incoming;
        d.decision_by_ns=opportunity.decision_by_ns;d.real_release_by_ns=opportunity.real_release_by_ns;
        return d;
    }
    // Caller must poll no later than decision_by_ns even if no model result
    // arrives. Missing the wake guarantee means it must never accept Hold.
    LookaheadDecision poll(const LookaheadAuthority& a,uint64_t now) noexcept {
        note_epochs(a);
        const bool valid_now=note_now(now);
        if(!state_) return {};
        if(!valid_now||!same_authority(a,state_->authority)||
           now>=state_->opportunity.decision_by_ns) return release();
        return {};
    }
    // Matching output only. The caller must independently verify a still
    // available exact atomic backend transaction that puts M BEFORE B, or
    // abandons M before releasing B to stock. This method never queues M and
    // never waits for a later M feedback. No in-flight generated state exists.
    LookaheadDecision result(const LookaheadAuthority& a,const RealCommit& current_b,const PairTicket& ticket,
            bool valid_npu_result,uint64_t opportunity_serial,bool atomic_slot_available,uint64_t now) noexcept {
        auto d=poll(a,now);
        if(d.action!=LookaheadAction::None||!state_) return d;
        if(!eligible(current_b)||!same_real(current_b,state_->real_b)) return release();
        if(ticket!=state_->ticket) return {}; // stale completion cannot enter held pair
        if(!valid_npu_result||!atomic_slot_available||opportunity_serial!=state_->opportunity.serial)
            return release();
        d.action=LookaheadAction::OfferMidpointThenReal;d.held=state_->real_b;d.midpoint=state_->ticket;
        d.generated_target_ns=state_->opportunity.generated_target_ns;
        d.decision_by_ns=state_->opportunity.decision_by_ns;d.real_release_by_ns=state_->opportunity.real_release_by_ns;
        remember_released(state_->real_b);
        state_.reset(); // one-shot: caller must now commit the atomic offer or immediately release real B
        return d;
    }
    LookaheadDecision cancel() noexcept {return release();}
private:
    struct State {LookaheadAuthority authority;RealCommit real_b;PairTicket ticket;LookaheadOpportunity opportunity;};
    static bool eligible(const RealCommit& x) noexcept {
        const auto& d=x.domain;
        return d.app_id&&d.window_seq&&d.surface_epoch&&d.geometry_epoch&&d.display_epoch&&d.sdr_bgra8&&
            d.width>=2&&d.height>=2&&d.width<=1920&&d.height<=1080&&
            x.from_real_surface&&x.done&&!x.abandoned&&x.base_plane&&x.commit_id&&x.ready_ns;
    }
    static bool same_real(const RealCommit& x,const RealCommit& y) noexcept {
        return x.domain==y.domain&&x.commit_id==y.commit_id&&x.ready_ns==y.ready_ns;
    }
    static bool eligible_authority(const LookaheadAuthority& a) noexcept {
        return a.clock_epoch&&a.connector&&a.pair_epoch&&a.host_serial&&a.verified_npu&&
            a.verified_real_delay&&a.verified_ordered_pair&&eligible(a.real_a)&&
            a.host_a.kind==AdmissionKind::Regular&&a.host_a.lower_ns&&
            a.host_a.lower_ns<a.host_a.upper_ns&&a.host_a.upper_ns-a.host_a.lower_ns<=500'000&&
            a.real_a.ready_ns<=a.host_a.lower_ns;
    }
    static bool same_authority(const LookaheadAuthority& a,const LookaheadAuthority& old) noexcept {
        return eligible_authority(a)&&a.clock_epoch==old.clock_epoch&&a.connector==old.connector&&
            a.pair_epoch==old.pair_epoch&&a.host_serial==old.host_serial&&same_real(a.real_a,old.real_a)&&
            a.host_a.lower_ns==old.host_a.lower_ns&&a.host_a.upper_ns==old.host_a.upper_ns;
    }
    bool note_now(uint64_t now) noexcept {
        if(!now||now<last_now_) return false;
        last_now_=now;return true;
    }
    void note_epochs(const LookaheadAuthority& a) noexcept {
        if(a.clock_epoch>last_clock_epoch_) last_clock_epoch_=a.clock_epoch;
        if(a.pair_epoch>last_pair_epoch_) last_pair_epoch_=a.pair_epoch;
    }
    void remember_released(const RealCommit& real) noexcept {
        if(real.commit_id>last_released_id_) last_released_id_=real.commit_id;
    }
    LookaheadDecision pass_real(const RealCommit& real) noexcept {
        remember_released(real);
        LookaheadDecision d;d.action=LookaheadAction::PassReal;d.incoming=real;return d;
    }
    LookaheadDecision release() noexcept {
        LookaheadDecision d;
        if(state_) {
            d.action=LookaheadAction::ReleaseHeld;d.held=state_->real_b;
            d.decision_by_ns=state_->opportunity.decision_by_ns;
            d.real_release_by_ns=state_->opportunity.real_release_by_ns;
            remember_released(state_->real_b);state_.reset();
        }
        return d;
    }
    std::optional<State> state_;
    uint64_t last_real_id_=0,last_opportunity_=0,last_clock_epoch_=0,last_pair_epoch_=0;
    uint64_t last_released_id_=0,last_host_serial_=0,last_now_=0;
};
}
