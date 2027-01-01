#pragma once
#include <cstdint>
#include <limits>
#include <optional>

// Proposed compositor-thread-owned admission/selection contract. This is not
// a Wayland protocol or an installed Gamescope hook. It neither estimates
// motion nor schedules physical flips.
namespace allyfg::gamescope_integration {

struct Domain {
    std::uint32_t app_id=0;
    std::uint64_t window_seq=0;
    // Compositor-issued lifetime tokens: never use raw pointer values as
    // stable cross-thread tokens. Change on surface, geometry or display reset.
    std::uint64_t surface_epoch=0,geometry_epoch=0,display_epoch=0;
    std::uint32_t width=0,height=0;
    bool sdr_bgra8=false;
    friend bool operator==(const Domain&,const Domain&)=default;
};

struct RealCommit {
    Domain domain{};
    std::uint64_t commit_id=0,ready_ns=0;
    bool from_real_surface=false,done=false,abandoned=false,base_plane=false;
};

struct PairTicket {
    std::uint64_t epoch=0,a_id=0,b_id=0,a_ns=0,b_ns=0,midpoint_ns=0,deadline_ns=0;
    friend bool operator==(const PairTicket&,const PairTicket&)=default;
};

class PairGate {
public:
    // The verified NPU flag must come from the trusted owner-side hardware
    // admission, not a worker claim. Disarm on NPU failure or focus loss.
    void select(Domain domain,bool verified_npu) {
        const bool eligible=verified_npu&&valid_domain(domain)&&!exhausted_;
        if (eligible&&selected_&&*selected_==domain) return;
        if (!eligible&&!selected_) return;
        if (!advance_epoch()) return;
        selected_=eligible?std::optional<Domain>{domain}:std::nullopt;
    }
    void disarm() { select({},false); }

    // Only selected genuinely acquired/done base-plane commits qualify.
    // Use CLOCK_MONOTONIC ready/latch time, not synthetic PTS or app Wall time.
    // deadline_ns is the caller's independently computed presentation deadline.
    std::optional<PairTicket> observe(const RealCommit& frame,std::uint64_t deadline_ns) {
        if (!eligible_frame(frame)) return {};
        if (frame.commit_id<=last_seen_id_) return {}; // duplicates/stale on this epoch
        last_seen_id_=frame.commit_id;
        pending_.reset(); ready_=false; // Newer real commit supersedes old midpoint.
        if (frame.ready_ns<=last_valid_ready_ns_) {
            // Clock regression must not lower the timestamp watermark or allow
            // interpolating across a discontinuity. Seed a new anchor only
            // after the old high-water timestamp has been exceeded.
            anchor_.reset();
            return {};
        }
        last_valid_ready_ns_=frame.ready_ns;
        auto previous=anchor_;
        anchor_=frame;
        if (!previous||deadline_ns<=frame.ready_ns) return {};
        const auto gap=frame.ready_ns-previous->ready_ns;
        if (gap<2||gap>kMaxGapNs) return {};
        pending_=PairTicket{epoch_,previous->commit_id,frame.commit_id,previous->ready_ns,
                            frame.ready_ns,previous->ready_ns+gap/2,deadline_ns};
        return pending_;
    }

    // Results are handed to this method on the compositor thread from a bounded
    // synchronized worker handoff. The ticket is compared exactly.
    bool finish(const PairTicket& ticket,bool valid_fields,bool verified_npu,std::uint64_t now_ns) {
        if (!pending_||*pending_!=ticket||ready_) return false;
        if (!valid_fields||!verified_npu||now_ns<ticket.b_ns||now_ns>ticket.deadline_ns) {
            pending_.reset(); ready_=false; return false;
        }
        ready_=true;
        return true;
    }

    // last_real_presented must be a compositor/connector-observed real frame,
    // NOT HeldCommits or guessed app feedback. This prevents a midpoint
    // from being shown behind an already displayed B. The caller still owns
    // correct A/M/B scheduling, actual Present and buffer lifetimes.
    std::optional<PairTicket> take(std::uint64_t now_ns,const RealCommit& last_real_presented,
                                   bool connector_flip_ready,unsigned presents_in_flight) {
        if (!pending_||!ready_) return {};
        if (now_ns<pending_->b_ns||now_ns>pending_->deadline_ns) {
            pending_.reset();ready_=false;return {};
        }
        if (!eligible_frame(last_real_presented)) return {};
        if (last_real_presented.commit_id>pending_->a_id) {
            pending_.reset();ready_=false;return {}; // never show historical midpoint
        }
        if (last_real_presented.commit_id!=pending_->a_id||
            last_real_presented.ready_ns!=pending_->a_ns||
            !connector_flip_ready||presents_in_flight!=0) return {};
        auto result=pending_;
        pending_.reset();ready_=false; // A failed Present drops this generated image.
        return result;
    }

private:
    // Matches the current offline RIFE profile, not a permanent device limit.
    static constexpr std::uint64_t kMaxGapNs=250'000'000;
    static bool valid_domain(const Domain& d) {
        return d.app_id&&d.window_seq&&d.surface_epoch&&d.geometry_epoch&&d.display_epoch&&d.sdr_bgra8&&
               d.width>=2&&d.height>=2&&d.width<=1920&&d.height<=1080;
    }
    bool eligible_frame(const RealCommit& f) const {
        return selected_&&*selected_==f.domain&&f.from_real_surface&&f.done&&!f.abandoned&&
               f.base_plane&&f.commit_id&&f.ready_ns;
    }
    bool advance_epoch() {
        selected_.reset();anchor_.reset();pending_.reset();ready_=false;
        last_seen_id_=0;last_valid_ready_ns_=0;
        if (epoch_==std::numeric_limits<std::uint64_t>::max()) {
            exhausted_=true;return false;
        }
        ++epoch_;
        return true;
    }
    std::uint64_t epoch_=0,last_seen_id_=0,last_valid_ready_ns_=0;
    bool ready_=false,exhausted_=false;
    std::optional<Domain> selected_;
    std::optional<RealCommit> anchor_;
    std::optional<PairTicket> pending_;
};

} // namespace allyfg::gamescope_integration
